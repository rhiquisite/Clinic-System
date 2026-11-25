import os
import re
from datetime import datetime
from urllib.parse import quote, urlparse

from dotenv import load_dotenv
load_dotenv()

import psycopg2
import segno
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from backend import patients, queueing as qs, users

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key=os.environ["SECRET_KEY"],
                   max_age=1800, same_site="lax", https_only=os.getenv("HTTPS_ONLY") == "1")
T = Jinja2Templates(os.path.join(os.path.dirname(__file__), "..", "frontend", "templates"))

# Staff/admin login is reached ONLY by bookmarking this URL. Nothing on the site links to it.
LOGIN_PATH = "/" + (os.getenv("LOGIN_PATH", "/staff/login").strip().strip("/") or "staff/login")
TICKET_RE = re.compile(r"[A-Z0-9]{8}")

# Edit these for the clinic (later: make them admin-editable).
T.env.globals["clinic"] = {
    "name": os.getenv("CLINIC_NAME", "Marikina City Clinic"),
    "hours": "Mon-Sat, 8:00 AM - 5:00 PM",
    "address": "Calumpang, Marikina City, Metro Manila, 1801",
    "services": ["General consultation", "Check-ups", "Vaccinations"],
    "announcements": ["Please keep your ticket QR code to track your turn."],
    "hero_image": os.getenv("HERO_IMAGE_URL", ""),  # public cloud image URL
}
STATUSES = ("waiting", "called", "serving", "completed", "cancelled")


def page(request, name, status_code=200, **ctx):
    return T.TemplateResponse(request, name, ctx, status_code=status_code)


def back(url, msg, ok=False):
    return RedirectResponse(f"{url}?msg={quote(msg)}" + ("&ok=1" if ok else ""), status_code=303)


def qr_for(request, code):
    return segno.make(str(request.url_for("status", code=code))).svg_inline(scale=5)


# ---------- error handling ----------
def _referer_path(request):
    ref = urlparse(request.headers.get("referer", ""))
    ok = ref.path.startswith("/") and not ref.path.startswith("//") and ref.netloc in ("", request.url.netloc)
    return ref.path if ok else "/"


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, exc):
    # Missing/malformed form or path values: go back with a message, never raw JSON.
    return back(_referer_path(request), "Some of the information entered is missing or invalid.")


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc):
    if exc.status_code == 404:
        return page(request, "404.html", 404)
    if exc.status_code == 405:
        return RedirectResponse("/", 303)
    return await http_exception_handler(request, exc)  # keeps our 303 redirects working


@app.exception_handler(psycopg2.OperationalError)
async def db_down(request: Request, exc):
    print("DB ERROR:", exc)
    return PlainTextResponse("Can't reach the database. Please try again shortly.", status_code=503)


@app.exception_handler(psycopg2.Error)
async def db_error(request: Request, exc):
    print("DB ERROR:", exc)
    return PlainTextResponse("The data could not be saved or loaded. Please check your input and try again.",
                             status_code=500)


@app.exception_handler(Exception)
async def unexpected(request: Request, exc):
    print("UNEXPECTED ERROR:", repr(exc))
    return PlainTextResponse("Something went wrong. Please try again.", status_code=500)


# ---------- access control ----------
def need(*roles):
    def dep(request: Request):
        u = request.session.get("user")
        if not u:
            raise HTTPException(303, headers={"Location": "/"})  # don't reveal where login lives
        if not users.session_valid(u.get("user_id"), u.get("pv")):
            # deactivated, deleted, or password was reset -> forced sign-out
            request.session.clear()
            raise HTTPException(303, headers={
                "Location": "/?msg=" + quote("Your session has ended. Please sign in again.")})
        if u.get("role") not in roles:
            raise HTTPException(303, headers={
                "Location": "/dashboard?msg=" + quote("You don't have access to that page.")})
        return u
    return dep


staff_only, admin_only, any_user = need("staff"), need("admin"), need("staff", "admin")


# ---------- public ----------
@app.get("/")
def landing(request: Request):
    active, waiting = qs.board()
    return page(request, "landing.html", active=active, waiting_count=len(waiting))


@app.get("/api/board")
def api_board():
    """Numbers only (no names) - polled by the landing page."""
    active, waiting = qs.board()
    return {"now": [p["number"] for p in active], "waiting": len(waiting)}


@app.post("/check")
def check(code: str = Form("")):
    code = code.strip().upper()
    if not TICKET_RE.fullmatch(code):
        return back("/", "That ticket code is not valid.")
    return RedirectResponse(f"/t/{code}", status_code=303)


@app.get("/t/{code}")
def status(request: Request, code: str):
    code = code.strip().upper()
    if not TICKET_RE.fullmatch(code):
        return back("/", "That ticket code is not valid.")
    t = qs.ticket(code)
    if t is None:
        return back("/", "Ticket not found. Check the code and try again.")
    return page(request, "status.html", t=t, qr=qr_for(request, code), code=code)


@app.get("/t/{code}/print")
def ticket_print(request: Request, code: str, auto: int = 0):
    code = code.strip().upper()
    if not TICKET_RE.fullmatch(code):
        return back("/", "That ticket code is not valid.")
    t = qs.ticket(code)
    if t is None:
        return back("/", "Ticket not found. Check the code and try again.")
    return page(request, "ticket.html", t=t, qr=qr_for(request, code), code=code, auto=auto)


@app.get("/display")
def display(request: Request):
    active, waiting = qs.board()
    return page(request, "display.html", active=active, waiting=waiting[:5])


# ---------- login (bookmark-only) ----------
def client_ip(request):
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


@app.get(LOGIN_PATH)
def login_form(request: Request):
    u = request.session.get("user")
    if u and users.session_valid(u.get("user_id"), u.get("pv")):
        return RedirectResponse("/dashboard", 303)
    return page(request, "login.html")


@app.post(LOGIN_PATH)
def login_submit(request: Request, username: str = Form(""), password: str = Form("")):
    if not username.strip() or not password:
        return back(LOGIN_PATH, "Enter your username and password.")
    ip = client_ip(request)
    if users.too_many_failures(ip):  # 5 failures in 5 minutes = locked out
        return back(LOGIN_PATH, "Too many attempts. Try again in a few minutes.")
    user = users.login(username, password)
    if user is None:
        users.record_failure(ip)
        return back(LOGIN_PATH, "Invalid username or password.")
    users.clear_failures(ip)
    request.session.clear()
    request.session["user"] = user
    return RedirectResponse("/dashboard", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", 303)


# ---------- dashboard (role-aware) ----------
@app.get("/dashboard")
def dashboard(request: Request, u=Depends(any_user)):
    active, waiting = qs.board()
    return page(request, "home.html", s=qs.stats(), active=active, waiting=waiting)


# ---------- staff ----------
@app.get("/staff/register")
def register_form(request: Request, u=Depends(staff_only)):
    return page(request, "register.html", result=None, form={})


@app.post("/staff/register")
def register_submit(request: Request, u=Depends(staff_only), first: str = Form(""),
                    last: str = Form(""), birth: str = Form(""), sex: str = Form("Male"),
                    contact: str = Form(""), address: str = Form("")):
    form = {"first": first, "last": last, "birth": birth, "sex": sex,
            "contact": contact, "address": address}
    try:
        b = datetime.strptime(birth, "%Y-%m-%d").date()
    except ValueError:
        return page(request, "register.html", 400, result=None, form=form,
                    error="Enter a valid birthdate.")
    try:
        result = qs.register(first, last, b, sex, contact.strip(), address.strip())
    except ValueError as e:
        return page(request, "register.html", 400, result=None, form=form, error=str(e))
    return page(request, "register.html", result=result, form={})


@app.get("/staff/queue")
def queue_screen(request: Request, u=Depends(staff_only)):
    active, waiting = qs.board()
    return page(request, "queue.html", active=active, waiting=waiting, max_active=qs.MAX_ACTIVE)


@app.post("/staff/queue/call")
def call_next(u=Depends(staff_only)):
    try:
        p = qs.call_next(u["user_id"])
    except ValueError as e:
        return back("/staff/queue", str(e))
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


@app.post("/staff/queue/cancel/{queue_id}")
def cancel(queue_id: int, u=Depends(staff_only)):
    try:
        qs.cancel(queue_id)
    except ValueError as e:
        return back("/staff/queue", str(e))
    return back("/staff/queue", "Ticket cancelled.", ok=True)


# ---------- shared ----------
@app.get("/history")
def history(request: Request, day: str = "", u=Depends(any_user)):
    try:
        d = datetime.strptime(day, "%Y-%m-%d").date() if day else qs.today()
    except ValueError:
        return back("/history", "Date must look like 2026-11-12.")
    rows = qs.history(d)
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    return page(request, "history.html", rows=rows, counts=counts, day=d.isoformat())


# ---------- admin ----------
@app.get("/admin/patients")
def patients_screen(request: Request, q: str = "", u=Depends(admin_only)):
    return page(request, "patients.html", rows=patients.search(q), q=q[:100])


@app.post("/admin/patients/{pid}/delete")
def patient_delete(pid: int, u=Depends(admin_only)):
    try:
        patients.delete(pid)
    except ValueError as e:
        return back("/admin/patients", str(e))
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
    # session_valid() now fails for that user's old sessions (this admin's too, on a self-reset)
    return back("/admin/users", "Password reset. That user has been signed out.", ok=True)


@app.post("/admin/users/{uid}/active")
def user_active(uid: int, u=Depends(admin_only), active: int = Form(...)):
    try:
        users.set_active(uid, bool(active), u["user_id"])
    except ValueError as e:
        return back("/admin/users", str(e))
    return back("/admin/users", "Account updated.", ok=True)