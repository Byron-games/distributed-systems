from fastapi import FastAPI, HTTPException, Depends
from sqlalchemy import create_engine, Column, Integer, String, Boolean, BigInteger, TIMESTAMP
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
import bcrypt
import pyotp
import os
from pydantic import BaseModel
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import os
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # dotenv not available, use environment variables directly
    pass

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./database/database.db")

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    email = Column(String, unique=True, index=True)
    password_hash = Column(String)
    otp_secret = Column(String)
    is_verified = Column(Boolean, default=False)
    storage_quota = Column(BigInteger, default=104857600)  # 100MB
    used_storage = Column(BigInteger, default=0)

class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str

class LoginRequest(BaseModel):
    username: str
    password: str

class OTPVerifyRequest(BaseModel):
    username: str
    otp: str

app = FastAPI()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def send_otp_email(email: str, otp: str, username: str):
    """Send OTP via email"""
    try:
        # Email configuration - in production, use environment variables
        smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_username = os.getenv("SMTP_USERNAME", "your-email@gmail.com")
        smtp_password = os.getenv("SMTP_PASSWORD", "your-app-password")

        # Create message
        msg = MIMEMultipart()
        msg['From'] = smtp_username
        msg['To'] = email
        msg['Subject'] = f"OTP for Distributed File System - {username}"

        body = f"""
        Hello {username},

        Your One-Time Password (OTP) for Distributed File System is:

        {otp}

        This OTP will expire in 5 minutes.

        If you didn't request this OTP, please ignore this email.

        Best regards,
        Distributed File System Team
        """

        msg.attach(MIMEText(body, 'plain'))

        # Send email
        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()
        server.login(smtp_username, smtp_password)
        text = msg.as_string()
        server.sendmail(smtp_username, email, text)
        server.quit()

        print(f"✅ OTP email sent to {email} for user {username}")
        return True
    except Exception as e:
        print(f"❌ Failed to send email to {email}: {str(e)}")
        # For demo purposes, print OTP to console as fallback with clear formatting
        print("\n" + "="*80)
        print(f"📧 EMAIL FALLBACK - OTP for {username} ({email}):")
        print(f"🔑 OTP CODE: {otp}")
        print(f"⏰ Valid for: 5 minutes")
        print("="*80 + "\n")
        return False

def validate_email(email: str) -> bool:
    """Validate if email is a valid Gmail account (simplified for demo)"""
    try:
        # Check if it's a Gmail account
        if not email.lower().endswith('@gmail.com'):
            return False

        # Basic email format validation
        import re
        email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        if not re.match(email_pattern, email):
            return False

        # For demo purposes, accept all Gmail addresses without network validation
        # In production, you would implement proper email validation
        return True

    except Exception as e:
        print(f"Email validation error for {email}: {e}")
        return False

@app.post("/register")
def register(request: RegisterRequest, db: Session = Depends(get_db)):
    # Validate email format
    if not validate_email(request.email):
        raise HTTPException(status_code=400, detail="Invalid email format. Only Gmail addresses are allowed.")

    # Check if user exists
    if db.query(User).filter(User.username == request.username).first():
        raise HTTPException(status_code=400, detail="Username already exists")
    if db.query(User).filter(User.email == request.email).first():
        raise HTTPException(status_code=400, detail="Email already exists")

    # Hash password
    password_hash = bcrypt.hashpw(request.password.encode(), bcrypt.gensalt()).decode()

    # Generate OTP secret
    otp_secret = pyotp.random_base32()

    # Create user
    user = User(username=request.username, email=request.email, password_hash=password_hash, otp_secret=otp_secret)
    db.add(user)
    db.commit()
    db.refresh(user)

    # Generate OTP
    totp = pyotp.TOTP(otp_secret)
    otp = totp.now()

    # Send OTP via email - attempt verification but don't fail registration
    email_sent = send_otp_email(request.email, otp, request.username)

    if email_sent:
        return {"message": "User registered successfully. OTP sent to your email.", "user_id": user.id}
    else:
        # Email failed but allow registration for demo purposes
        print(f"⚠️  Email verification failed for {request.email}, but registration allowed for demo")
        return {"message": "User registered. Email verification failed - check console for OTP to verify.", "user_id": user.id}

@app.post("/login")
def login(request: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == request.username).first()
    if not user or not bcrypt.checkpw(request.password.encode(), user.password_hash.encode()):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Check if user is verified
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Account not verified. Please complete registration first.")

    # Generate OTP
    totp = pyotp.TOTP(user.otp_secret)
    otp = totp.now()

    # Send OTP via email
    email_sent = send_otp_email(user.email, otp, user.username)

    # Always print OTP for demo/testing
    print("\n" + "="*80)
    print(f"🔐 LOGIN OTP for {request.username}:")
    print(f"🔑 CODE: {otp}")
    print("="*80 + "\n")

    return {"message": f"{'OTP sent to your email.' if email_sent else 'Check console for OTP.'}", "requires_otp": True}

@app.post("/verify_otp")
def verify_otp(request: OTPVerifyRequest, db: Session = Depends(get_db)):
    print(f"=== AUTH SERVICE VERIFY OTP ===")
    print(f"Username: {request.username}")
    print(f"OTP: {request.otp}")
    
    user = db.query(User).filter(User.username == request.username).first()
    if not user:
        print("ERROR: User not found")
        raise HTTPException(status_code=404, detail="User not found. Please register first.")

    print(f"User found: {user.username}, verified: {user.is_verified}")
    print(f"OTP secret: {user.otp_secret}")

    # Verify the OTP with more tolerance for time skew
    totp = pyotp.TOTP(user.otp_secret)
    current_otp = totp.now()
    print(f"Current valid OTP: {current_otp}")
    
    # Increase time window tolerance to 2 (5 minutes total)
    if not totp.verify(request.otp, valid_window=2):
        print("OTP verification: FAILED")
        raise HTTPException(
            status_code=401, 
            detail=f"Invalid OTP code. Expected: {current_otp} (for testing only). Please check your email and try again."
        )
    
    print("OTP verification: SUCCESS")

    # Mark user as verified if first time
    if not user.is_verified:
        user.is_verified = True
        db.commit()
        print("User marked as verified (registration)")
    else:
        print("User already verified (login)")
    
    return {"message": "Authentication successful.", "user_id": user.id, "token": "dummy_jwt"}

@app.get("/user/{user_id}")
def get_user(user_id: int, db: Session = Depends(get_db)):
    user = db.query(User).get(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "storage_quota": user.storage_quota,
        "used_storage": user.used_storage
    }

@app.get("/admin/users")
def get_all_users(db: Session = Depends(get_db)):
    """Admin endpoint to get all users"""
    users = db.query(User).all()
    return [{"id": user.id, "username": user.username, "email": user.email, "is_verified": user.is_verified, "storage_quota": user.storage_quota, "used_storage": user.used_storage} for user in users]

@app.delete("/admin/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db)):
    """Admin endpoint to delete a user"""
    user = db.query(User).get(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    db.delete(user)
    db.commit()
    return {"message": f"User {user.username} deleted successfully"}