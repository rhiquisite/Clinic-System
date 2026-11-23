import os
import time
from datetime import datetime
from urllib.parse import quote

from dotenv import load_dotenv
load_dotenv()

import psycopg2
import segno
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from backend import hero, patients, queueing as qs, users

BASE = os.path.dirname(__file__)
app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key=os.environ["SECRET_KEY"],
                   max_age=1800, same_site="lax", https_only=os.getenv("HTTPS_ONLY") == "1")
T = Jinja2Templates(os.path.join(BASE, "..", "frontend", "templates"))

# Edit these for the clinic (later: make them admin-editable).
T.env.globals["clinic"] = {
    "name": os.getenv("CLINIC_NAME", "Your Clinic"),
    "hours": "Mon-Sat, 8:00 AM - 5:00 PM",
    "address": "Your clinic address here",
    "services": ["General consultation", "Check-ups", "Vaccinations"],
    "announcements": ["Please keep your ticket QR code to track your turn."],
}


def page(request, name, **ctx):
    return T.TemplateResponse(request, name, ctx)


def back(url, msg, ok=False):
    return RedirectResponse(f"{url}?msg={quote(msg)}" + ("&ok=1" if ok else ""), status_code=303)


@app.exception_handler(psycopg2.OperationalError)
def db_down(request, exc):
    print("DB ERROR:", exc)
    return PlainTextResponse("Can't reach the database. Please try again shortly.", status_code=503)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:  # friendly page; everything else (e.g. the 303 login redirect) is unchanged
        return T.TemplateResponse(request, "404.html", {}, status_code=404)
    return await http_exception_handler(request, exc)


# ---------- access control ----------
def need(*roles):
    def dep(request: Request):
        u = request.session.get("user")
        if not u or u["role"] not in roles or not users.still_active(u["user_id"]):
            request.session.clear()
            raise HTTPException(303, headers={"Location": "/staff/login"})
        return u
    return dep


staff_only, admin_only, any_user = need("staff"), need("admin"), need("staff", "admin")


# ---------- public ----------
@app.get("/")
def landing(request: Request):
    active, waiting = qs.board()
    return page(request, "landing.html", active=active, waiting_count=len(waiting))


@app.get("/hero.jpg")
def hero_image():
    return Response(hero.DATA, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/board")
def api_board():
    """Numbers only, no names (public)."""
    active, waiting = qs.board()
    return {"now": [p["number"] for p in active], "waiting": len(waiting)}


@app.post("/check")
def check(code: str = Form(...)):
    return RedirectResponse(f"/t/{code.strip().upper()}", status_code=303)


@app.get("/t/{code}")
def status(request: Request, code: str):
    t = qs.ticket(code.upper())
    if t is None:
        return back("/", "Ticket not found. Check the code and try again.")
    qr = segno.make(str(request.url_for("status", code=code.upper()))).svg_inline(scale=5)
    return page(request, "status.html", t=t, qr=qr, code=code.upper())


@app.get("/display")
def display(request: Request):
    active, waiting = qs.board()
    return page(request, "display.html", active=active, waiting=waiting[:5])


# ---------- login ----------
@app.get("/staff/login")
def login_form(request: Request):
    return page(request, "login.html")


def client_ip(request):
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


@app.post("/staff/login")
def login_submit(request: Request, username: str = Form(""), password: str = Form("")):
    ip = client_ip(request)
    if users.too_many_failures(ip):  # 5 failures in 5 minutes = locked out
        return back("/staff/login", "Too many attempts. Try again in a few minutes.")
    user = users.login(username, password)
    if user is None:
        users.record_failure(ip)
        return back("/staff/login", "Invalid username or password.")
    users.clear_failures(ip)
    request.session.clear()
    request.session["user"] = user
    return RedirectResponse("/admin/patients" if user["role"] == "admin" else "/staff/queue", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/staff/login", 303)


# ---------- staff ----------
@app.get("/staff/register")
def register_form(request: Request, u=Depends(staff_only)):
    return page(request, "register.html", result=None)


@app.post("/staff/register")
def register_submit(request: Request, u=Depends(staff_only), first: str = Form(""),
                    last: str = Form(""), birth: str = Form(""), sex: str = Form("Male"),
                    contact: str = Form(""), address: str = Form("")):
    try:
        b = datetime.strptime(birth, "%Y-%m-%d").date()
        result = qs.register(first, last, b, sex, contact.strip(), address.strip())
    except ValueError as e:
        msg = "Enter a valid birthdate." if "does not match" in str(e) else str(e)
        return back("/staff/register", msg)
    return page(request, "register.html", result=result)


@app.get("/staff/queue")
def queue_screen(request: Request, u=Depends(staff_only)):
    active, waiting = qs.board()
    return page(request, "queue.html", active=active, waiting=waiting)


@app.post("/staff/queue/call")
def call_next(u=Depends(staff_only)):
    p = qs.call_next(u["user_id"])
    if p is None:
        return back("/staff/queue", "No patients are waiting.")
    return back("/staff/queue", f"Now calling #{p['number']} {p['name']}", ok=True)


@app.post("/staff/queue/advance/{queue_id}")
def advance(queue_id: int, u=Depends(staff_only)):
    try:
        s = qs.advance(queue_id)
    except ValueError as e:
        return back("/staff/queue", str(e))
    return back("/staff/queue", f"Status updated to {s}.", ok=True)


# ---------- shared ----------
@app.get("/history")
def history(request: Request, day: str = "", u=Depends(any_user)):
    try:
        d = datetime.strptime(day, "%Y-%m-%d").date() if day else qs.today()
    except ValueError:
        return back("/history", "Date must look like 2026-11-12.")
    rows = qs.history(d)
    counts = {s: sum(r["status"] == s for r in rows) for s in ("waiting", "called", "serving", "completed")}
    return page(request, "history.html", rows=rows, counts=counts, day=d.isoformat())


# ---------- admin ----------
@app.get("/admin/patients")
def patients_screen(request: Request, q: str = "", u=Depends(admin_only)):
    return page(request, "patients.html", rows=patients.search(q), q=q)


@app.post("/admin/patients/{pid}/delete")
def patient_delete(pid: int, u=Depends(admin_only)):
    patients.delete(pid)
    return back("/admin/patients", "Patient deleted.", ok=True)


@app.get("/admin/users")
def users_screen(request: Request, u=Depends(admin_only)):
    return page(request, "users.html", rows=users.list_users(), me=u["user_id"])


@app.post("/admin/users/create")
def user_create(u=Depends(admin_only), username: str = Form(""), full_name: str = Form(""),
                role: str = Form("staff"), password: str = Form(""), confirm: str = Form("")):
    try:
        if password != confirm:
            raise ValueError("Passwords do not match.")
        users.create_user(username, password, full_name, role)
    except ValueError as e:
        return back("/admin/users", str(e))
    return back("/admin/users", "User created.", ok=True)


@app.post("/admin/users/{uid}/password")
def user_password(uid: int, u=Depends(admin_only), password: str = Form("")):
    try:
        users.reset_password(uid, password)
    except ValueError as e:
        return back("/admin/users", str(e))
    return back("/admin/users", "Password reset.", ok=True)


@app.post("/admin/users/{uid}/active")
def user_active(uid: int, u=Depends(admin_only), active: int = Form(...)):
    try:
        users.set_active(uid, bool(active), u["user_id"])
    except ValueError as e:
        return back("/admin/users", str(e))
    return back("/admin/users", "Account updated.", ok=True)