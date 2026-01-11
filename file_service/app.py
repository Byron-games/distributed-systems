from fastapi import FastAPI, UploadFile, File, HTTPException, Depends, Form
from sqlalchemy import create_engine, Column, Integer, String, Boolean, BigInteger, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
import os
import hashlib
import httpx
import asyncio
from cryptography.fernet import Fernet
import zipfile
import io
from typing import List, Optional

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./database/database.db")
STORAGE_NODES = os.getenv("STORAGE_NODES", "http://localhost:8003,http://localhost:8004,http://localhost:8005").split(",")

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class FileRecord(Base):
    __tablename__ = "files"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer)
    name = Column(String)
    path = Column(String)
    size = Column(BigInteger)
    is_folder = Column(Boolean, default=False)
    parent_id = Column(Integer)

class FileChunk(Base):
    __tablename__ = "file_chunks"
    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer)
    chunk_index = Column(Integer)
    storage_node_url = Column(String)
    chunk_hash = Column(String)
    encrypted = Column(Boolean, default=True)

# Encryption key (in real app, use proper key management)
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "dGVzdC1rZXktZm9yLWRlbW8tcHVycG9zZXMtb25seQ==")  # Fixed key for testing
ENCRYPTION_KEY = ENCRYPTION_KEY.encode() if isinstance(ENCRYPTION_KEY, str) else ENCRYPTION_KEY
cipher = Fernet(ENCRYPTION_KEY)

app = FastAPI()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_storage_node(chunk_index: int):
    return STORAGE_NODES[chunk_index % len(STORAGE_NODES)]

@app.post("/upload")
async def upload_file(
    user_id: int = Form(...), 
    file: UploadFile = File(...),
    path: str = Form(""),  # Changed from Form(...) to Form("") - optional with default
    db: Session = Depends(get_db)
):
    print(f"=== FILE SERVICE UPLOAD ===")
    print(f"Received user_id: {user_id}")
    print(f"Received path: '{path}'")
    print(f"Received file: {file.filename}")
    
    # Check quota
    user_quota = db.execute(text("SELECT storage_quota, used_storage FROM users WHERE id = :user_id"), {"user_id": user_id}).fetchone()
    if not user_quota:
        raise HTTPException(status_code=404, detail="User not found")
    quota, used = user_quota
    
    # Read file content
    content = await file.read()
    file_size = len(content)
    
    if used + file_size > quota:
        raise HTTPException(status_code=400, detail="Storage quota exceeded")

    # Create file record
    file_record = FileRecord(user_id=user_id, name=file.filename, path=path, size=file_size, is_folder=False)
    db.add(file_record)
    db.commit()
    db.refresh(file_record)

    # Split into chunks (1MB each)
    chunk_size = 1024 * 1024
    chunks = [content[i:i+chunk_size] for i in range(0, len(content), chunk_size)]

    # Distribute chunks
    async with httpx.AsyncClient() as client:
        tasks = []
        for i, chunk in enumerate(chunks):
            # Encrypt chunk
            encrypted_chunk = cipher.encrypt(chunk)
            chunk_hash = hashlib.sha256(encrypted_chunk).hexdigest()
            node_url = get_storage_node(i)

            # Save chunk info
            chunk_record = FileChunk(file_id=file_record.id, chunk_index=i, storage_node_url=node_url, chunk_hash=chunk_hash)
            db.add(chunk_record)

            # Upload to node
            tasks.append(client.post(f"{node_url}/store", files={"chunk": encrypted_chunk}, params={"chunk_hash": chunk_hash}))

        await asyncio.gather(*tasks)

    db.commit()

    # Update used storage
    db.execute(text("UPDATE users SET used_storage = used_storage + :size WHERE id = :user_id"), {"size": file_size, "user_id": user_id})
    db.commit()

    return {"message": "File uploaded", "file_id": file_record.id, "chunks": len(chunks)}

@app.post("/create_folder")
def create_folder(user_id: int, name: str, path: str, db: Session = Depends(get_db)):
    folder = FileRecord(user_id=user_id, name=name, path=path, size=0, is_folder=True)
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return {"message": "Folder created", "folder_id": folder.id}

@app.get("/list/{user_id}")
def list_files(user_id: int, path: str = "", db: Session = Depends(get_db)):
    files = db.query(FileRecord).filter(FileRecord.user_id == user_id, FileRecord.path.startswith(path)).all()
    return [{"id": f.id, "name": f.name, "path": f.path, "size": f.size, "is_folder": f.is_folder} for f in files]

@app.delete("/delete/{file_id}")
async def delete_file(file_id: int, db: Session = Depends(get_db)):
    file_record = db.query(FileRecord).get(file_id)
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")

    # Delete chunks
    chunks = db.query(FileChunk).filter(FileChunk.file_id == file_id).all()
    async with httpx.AsyncClient() as client:
        tasks = [client.delete(f"{chunk.storage_node_url}/delete/{chunk.chunk_hash}") for chunk in chunks]
        await asyncio.gather(*tasks)

    # Update storage
    db.execute(text("UPDATE users SET used_storage = used_storage - :size WHERE id = :user_id"), {"size": file_record.size, "user_id": file_record.user_id})

    db.delete(file_record)
    db.commit()
    return {"message": "File deleted"}

@app.get("/download/{file_id}")
async def download_file(file_id: int, db: Session = Depends(get_db)):
    file_record = db.query(FileRecord).get(file_id)
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")

    chunks = db.query(FileChunk).filter(FileChunk.file_id == file_id).order_by(FileChunk.chunk_index).all()

    async with httpx.AsyncClient() as client:
        tasks = [client.get(f"{chunk.storage_node_url}/retrieve/{chunk.chunk_hash}") for chunk in chunks]
        responses = await asyncio.gather(*tasks)

    content = b""
    for response in responses:
        encrypted_chunk = response.content
        chunk = cipher.decrypt(encrypted_chunk)
        content += chunk

    from fastapi.responses import Response
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename={file_record.name}"}
    )

@app.post("/zip/{user_id}")
def zip_files(user_id: int, file_ids: List[int], zip_name: str, db: Session = Depends(get_db)):
    # For simplicity, assume zipping files in root
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w') as zip_file:
        for file_id in file_ids:
            file_record = db.query(FileRecord).get(file_id)
            if file_record and file_record.user_id == user_id:
                # Get content (simplified)
                chunks = db.query(FileChunk).filter(FileChunk.file_id == file_id).order_by(FileChunk.chunk_index).all()
                content = b""
                for chunk in chunks:
                    # In real, retrieve from nodes
                    pass  # Simplified
                zip_file.writestr(file_record.name, content)

    zip_content = zip_buffer.getvalue()
    # Upload zip as new file
    # Similar to upload_file
    return {"message": "Zip created"}

@app.post("/share/{file_id}")
def share_file(file_id: int, user_id: int, db: Session = Depends(get_db)):
    file_record = db.query(FileRecord).get(file_id)
    if not file_record or file_record.user_id != user_id:
        raise HTTPException(status_code=404, detail="File not found")

    share_link = f"share_{file_id}_{hashlib.md5(str(file_id).encode()).hexdigest()[:8]}"
    # In real app, store in shares table
    return {"share_link": share_link}