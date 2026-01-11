import sqlite3
import os

# Create database directory if not exists
os.makedirs('database', exist_ok=True)

# Connect to SQLite database
conn = sqlite3.connect('database/database.db')

# Read and execute the init.sql
with open('database/init.sql', 'r') as f:
    sql = f.read()

conn.executescript(sql)
conn.commit()
conn.close()

print("Database initialized successfully!")