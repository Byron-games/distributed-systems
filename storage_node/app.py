from fastapi import FastAPI, UploadFile, File, HTTPException
import os
import aiofiles

app = FastAPI()

DATA_DIR = "/app/data"

if not os.path.exists(DATA_DIR):
    os.makedirs(DATA_DIR)

@app.post("/store")
async def store_chunk(chunk: UploadFile = File(...), chunk_hash: str = None):
    if not chunk_hash:
        raise HTTPException(status_code=400, detail="Chunk hash required")

    file_path = os.path.join(DATA_DIR, f"{chunk_hash}.enc")
    content = await chunk.read()

    async with aiofiles.open(file_path, 'wb') as f:
        await f.write(content)

    return {"message": "Chunk stored", "hash": chunk_hash}

@app.get("/retrieve/{chunk_hash}")
async def retrieve_chunk(chunk_hash: str):
    file_path = os.path.join(DATA_DIR, f"{chunk_hash}.enc")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Chunk not found")

    async with aiofiles.open(file_path, 'rb') as f:
        content = await f.read()

    return content

@app.delete("/delete/{chunk_hash}")
def delete_chunk(chunk_hash: str):
    file_path = os.path.join(DATA_DIR, f"{chunk_hash}.enc")
    if os.path.exists(file_path):
        os.remove(file_path)
    return {"message": "Chunk deleted"}