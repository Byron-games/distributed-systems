from fastapi import FastAPI, Request, Form, File, UploadFile
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.middleware.sessions import SessionMiddleware
import httpx
import os

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key="your-secret-key")

templates = Jinja2Templates(directory="templates")

AUTH_URL = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001")
FILE_URL = os.getenv("FILE_SERVICE_URL", "http://localhost:8002")

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse("register.html", {"request": request})

@app.post("/register")
async def register(request: Request, username: str = Form(...), email: str = Form(...), password: str = Form(...)):
    async with httpx.AsyncClient() as client:
        response = await client.post(f"{AUTH_URL}/register", json={"username": username, "email": email, "password": password})
    if response.status_code == 200:
        request.session["username"] = username  # Store username for OTP verification
        return RedirectResponse("/otp", status_code=303)

    # Handle different error types
    error_data = response.json()
    error_message = error_data.get("detail", "Registration failed")

    if "email" in error_message.lower() or "gmail" in error_message.lower():
        error_type = "email_validation"
    else:
        error_type = "registration"

    return templates.TemplateResponse("error.html", {
        "request": request,
        "error_type": error_type,
        "error_message": error_message
    })

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
async def login(request: Request, username: str = Form(...), password: str = Form(...)):
    async with httpx.AsyncClient() as client:
        response = await client.post(f"{AUTH_URL}/login", json={"username": username, "password": password})
    if response.status_code == 200:
        request.session["username"] = username  # Simplified session
        return RedirectResponse("/otp", status_code=303)

    error_data = response.json()
    error_message = error_data.get("detail", "Login failed")

    return templates.TemplateResponse("error.html", {
        "request": request,
        "error_type": "login",
        "error_message": error_message
    })

@app.get("/otp", response_class=HTMLResponse)
async def otp_page(request: Request):
    username = request.session.get("username")
    if not username:
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse("otp.html", {"request": request, "username": username})

@app.post("/verify_otp")
async def verify_otp(request: Request, otp: str = Form(...)):
    username = request.session.get("username")
    print(f"=== VERIFY OTP CALLED ===")
    print(f"Username from session: {username}")
    print(f"OTP received: {otp}")
    print(f"AUTH_URL: {AUTH_URL}")
    
    if not username:
        print("ERROR: No username in session")
        return templates.TemplateResponse("error.html", {
            "request": request,
            "error_type": "session_expired",
            "error_message": "Session expired. Please start registration/login again."
        })
    
    try:
        async with httpx.AsyncClient() as client:
            auth_url = f"{AUTH_URL}/verify_otp"
            print(f"Calling: {auth_url}")
            response = await client.post(
                auth_url, 
                json={"username": username, "otp": otp},
                timeout=10.0
            )
            print(f"Response status: {response.status_code}")
            print(f"Response body: {response.text}")
            
            if response.status_code == 200:
                data = response.json()
                request.session["user_id"] = data["user_id"]
                request.session["username"] = username  # Keep username in session too
                print(f"SUCCESS - User ID: {data['user_id']}")
                print(f"Redirecting to /dashboard")
                return RedirectResponse("/dashboard", status_code=303)
            else:
                print(f"Auth service returned error: {response.status_code}")
                error_data = response.json()
                error_message = error_data.get("detail", "OTP verification failed")
                
                # Add helpful hint to error message
                error_message += "\n\nPlease check:\n- Your email for the correct OTP\n- The OTP was entered correctly\n- The OTP hasn't expired (5 minute window)"
                
                return templates.TemplateResponse("error.html", {
                    "request": request,
                    "error_type": "otp_verification",
                    "error_message": error_message
                })
                
    except Exception as e:
        print(f"EXCEPTION during verify_otp: {type(e).__name__}: {str(e)}")
        import traceback
        traceback.print_exc()
        return templates.TemplateResponse("error.html", {
            "request": request,
            "error_type": "otp_verification",
            "error_message": f"Connection error: {str(e)}\n\nPlease try again. If the problem persists, restart the services."
        })

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/", status_code=303)

    async with httpx.AsyncClient() as client:
        user_response = await client.get(f"{AUTH_URL}/user/{user_id}")
        files_response = await client.get(f"{FILE_URL}/list/{user_id}")

    user = user_response.json()
    files = files_response.json()

    # Calculate usage percentage
    usage_percent = (user.get("used_storage", 0) / user.get("storage_quota", 1)) * 100 if user.get("storage_quota", 0) > 0 else 0

    # Add cache control headers to prevent caching
    response = templates.TemplateResponse("dashboard.html", {"request": request, "user": user, "files": files, "usage_percent": usage_percent})
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

@app.post("/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    user_id = request.session.get("user_id")
    print(f"=== UPLOAD STARTED ===")
    print(f"User ID: {user_id}")
    print(f"Filename: {file.filename}")
    print(f"Content-Type: {file.content_type}")
    
    if not user_id:
        return templates.TemplateResponse("error.html", {
            "request": request,
            "error_type": "session_expired",
            "error_message": "Please log in first."
        })

    try:
        # Read file content
        file_content = await file.read()
        print(f"File size: {len(file_content)} bytes")
        
        # Get form data including path
        form_data = await request.form()
        upload_path = form_data.get("path", "")
        print(f"Upload path: '{upload_path}'")
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            # For multipart/form-data with both file and form fields
            files = {
                "file": (file.filename, file_content, file.content_type or 'application/octet-stream')
            }
            
            # Form fields as data
            data = {
                "user_id": str(user_id),
                "path": upload_path
            }
            
            print(f"Sending to: {FILE_URL}/upload")
            print(f"Form data: {data}")
            print(f"File: {file.filename}")
            
            response = await client.post(
                f"{FILE_URL}/upload",
                data=data,
                files=files
            )
            
            print(f"Response status: {response.status_code}")
            print(f"Response body: {response.text}")
            
            if response.status_code == 200:
                return RedirectResponse("/dashboard", status_code=303)
            else:
                try:
                    error_detail = response.json()
                except:
                    error_detail = {"detail": response.text}
                    
                print(f"Upload failed with error: {error_detail}")
                return templates.TemplateResponse("error.html", {
                    "request": request,
                    "error_type": "upload",
                    "error_message": f"Upload failed: {error_detail.get('detail', 'Unknown error')}"
                })
                
    except Exception as e:
        print(f"EXCEPTION during upload: {type(e).__name__}: {str(e)}")
        import traceback
        traceback.print_exc()
        return templates.TemplateResponse("error.html", {
            "request": request,
            "error_type": "upload",
            "error_message": f"Upload failed: {str(e)}"
        })

@app.post("/create_folder")
async def create_folder(request: Request, name: str = Form(...)):
    user_id = request.session.get("user_id")
    async with httpx.AsyncClient() as client:
        response = await client.post(f"{FILE_URL}/create_folder", params={"user_id": user_id, "name": name, "path": ""})
    return RedirectResponse("/dashboard", status_code=303)

@app.get("/admin", response_class=HTMLResponse)
async def admin_login_page(request: Request):
    return templates.TemplateResponse("admin_login.html", {"request": request})

@app.post("/admin/login")
async def admin_login(request: Request, password: str = Form(...)):
    # Simple admin password check - in production, use proper authentication
    if password == "admin123":  # Change this to a secure password
        request.session["admin"] = True
        return RedirectResponse("/admin/dashboard", status_code=303)

    return templates.TemplateResponse("error.html", {
        "request": request,
        "error_type": "admin",
        "error_message": "Invalid admin password. Access denied."
    })

@app.get("/admin/dashboard", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    if not request.session.get("admin"):
        return RedirectResponse("/admin", status_code=303)

    async with httpx.AsyncClient() as client:
        # Get all users from auth service
        response = await client.get(f"{AUTH_URL}/admin/users")
        users = response.json() if response.status_code == 200 else []

    return templates.TemplateResponse("admin_dashboard_new.html", {"request": request, "users": users})

@app.delete("/admin/users/{user_id}")
async def delete_user(user_id: int):
    """Delete a user as admin"""
    async with httpx.AsyncClient() as client:
        response = await client.delete(f"{AUTH_URL}/admin/users/{user_id}")

    if response.status_code == 200:
        return response.json()
    else:
        return {"error": response.json()}

@app.post("/admin/logout")
async def admin_logout(request: Request):
    request.session.pop("admin", None)
    return RedirectResponse("/", status_code=303)

@app.get("/download/{file_id}")
async def download_file(file_id: int, request: Request):
    """Download a file by proxying to file service"""
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/", status_code=303)

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{FILE_URL}/download/{file_id}")
            
            if response.status_code == 200:
                # Get the filename from the Content-Disposition header
                content_disposition = response.headers.get("Content-Disposition", "")
                filename = f"file_{file_id}"  # default
                if "filename=" in content_disposition:
                    filename = content_disposition.split("filename=")[1].strip('"')
                
                # Return the file content with appropriate headers
                return Response(
                    content=response.content,
                    media_type="application/octet-stream",
                    headers={
                        "Content-Disposition": f"attachment; filename={filename}"
                    }
                )
            else:
                return templates.TemplateResponse("error.html", {
                    "request": request,
                    "error_type": "download",
                    "error_message": f"Download failed: {response.text}"
                })
    except Exception as e:
        return templates.TemplateResponse("error.html", {
            "request": request,
            "error_type": "download",
            "error_message": f"Download failed: {str(e)}"
        })

@app.post("/delete/{file_id}")
async def delete_file(file_id: int, request: Request):
    """Delete a file by proxying to file service"""
    user_id = request.session.get("user_id")
    if not user_id:
        return RedirectResponse("/", status_code=303)

    try:
        async with httpx.AsyncClient() as client:
            response = await client.delete(f"{FILE_URL}/delete/{file_id}")
            
            if response.status_code == 200:
                return RedirectResponse("/dashboard", status_code=303)
            else:
                return templates.TemplateResponse("error.html", {
                    "request": request,
                    "error_type": "delete",
                    "error_message": f"Delete failed: {response.json().get('detail', 'Unknown error')}"
                })
    except Exception as e:
        return templates.TemplateResponse("error.html", {
            "request": request,
            "error_type": "delete",
            "error_message": f"Delete failed: {str(e)}"
        })