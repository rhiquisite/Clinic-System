from dotenv import load_dotenv
load_dotenv()
from backend.db import cursor

with open("database/schema.sql", encoding="utf-8") as f, cursor() as cur:
    cur.execute(f.read())
print("Tables created.")
