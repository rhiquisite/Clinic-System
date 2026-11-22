# Clinic Queue - Web App (FastAPI + Postgres)

## Structure
```
clinic_web/
  backend/    FastAPI routes (main.py), queue logic, users, patients, db connection
  frontend/   templates/ (HTML pages)
  database/   schema.sql
  scripts/    setup_db.py, create_admin.py
```

## Setup (run all commands from the clinic_web folder)
1. `pip install -r requirements.txt`
2. Copy `.env.example` to `.env` and fill it in
3. `python -m scripts.setup_db`   (creates the tables from database/schema.sql)
4. `python -m scripts.create_admin`
5. `uvicorn backend.main:app --reload`

| URL | Who | Purpose |
|---|---|---|
| `/` | public | clinic info, "Check my queue", now serving |
| `/t/<code>` | public | ticket + QR + live position (numbers only) |
| `/display` | waiting-room TV | now serving / next 5 (numbers only) |
| `/staff/login` | staff + admin | bookmark this; redirects by role |
| `/staff/register`, `/staff/queue` | staff | register, call next, advance status |
| `/admin/patients`, `/admin/users` | admin | records, accounts |
| `/history` | staff + admin | queue history by date |

Use a NEW database (or add `ticket_code` to your old queue table); the desktop app is untouched.

## Deploy to Vercel
See the steps in the chat. Set env vars DATABASE_URL, SECRET_KEY, HTTPS_ONLY=1, CLINIC_NAME in
Vercel -> Project Settings -> Environment Variables. Entrypoint is set in pyproject.toml.
Keep requirements.txt and pyproject.toml dependencies in sync.
