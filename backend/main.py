import os
import re
from datetime import datetime
from urllib.parse import quote

from dotenv import load_dotenv
load_dotenv()

import psycopg2
import segno
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from backend import patients, queueing as qs, users

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key=os.environ["SECRET_KEY"],
                   max_age=1800, same_site="lax", https_only=os.getenv("HTTPS_ONLY") == "1")
FRONTEND = os.path.join(os.path.dirname(__file__), "..", "frontend")
HERO_PATH = os.path.join(FRONTEND, "img", "hero.jpg")
MAX_ACTIVE = qs.MAX_ACTIVE
T = Jinja2Templates(os.path.join(FRONTEND, "templates"))

LOGIN_PATH = os.getenv("LOGIN_PATH", "/staff/login")
if not LOGIN_PATH.startswith("/"):
    LOGIN_PATH = "/" + LOGIN_PATH


def _has_img(name):
    return os.path.exists(os.path.join(FRONTEND, "img", name))


# Edit these for the clinic (later: make them admin-editable).
T.env.globals["login_path"] = LOGIN_PATH
T.env.globals["clinic"] = {
    "name": os.getenv("Marikina City Clinic", "Marikina City Clinic"),
    "hours": "Mon-Sat, 8:00 AM - 5:00 PM",
    "address": "Calumpang, Marikina City, Metro Manila, 1801",
    "services": ["General consultation", "Check-ups", "Vaccinations"],
    "announcements": ["Please keep your ticket QR code to track your turn."],
    "privacy_email": os.getenv("PRIVACY_EMAIL", ""),
    # Uses your own files in frontend/img when present, otherwise the built-in logo.
    "logo": "/logo.png" if _has_img("logo.png") else "/logo.svg",
    "favicon": "/favicon.png" if _has_img("favicon.png") else "/favicon.svg",
    # frontend/img/hero.jpg if present, else HERO_IMAGE_URL, else the built-in gradient
    "hero": "/hero.jpg" if os.path.exists(HERO_PATH) else os.getenv("HERO_IMAGE_URL", ""),
}
STATUSES = ("waiting", "called", "serving", "completed", "cancelled")
LOGO_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="16" fill="#1664af"/>'
            '<path d="M27 14h10v13h13v10H37v13H27V37H14V27h13z" fill="#fff"/></svg>')


def page(request, name, **ctx):
    return T.TemplateResponse(request, name, ctx)


def back(url, msg, ok=False):
    return RedirectResponse(f"{url}?msg={quote(msg)}" + ("&ok=1" if ok else ""), status_code=303)


def base_url(request):
    """Public address for QR codes (honours the proxy headers Vercel sends)."""
    env = os.getenv("PUBLIC_URL")
    if env:
        return env.rstrip("/")
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc)
    return f"{proto}://{host.split(',')[0].strip()}"


def qr_for(request, code):
    return segno.make(f"{base_url(request)}/t/{code}").svg_inline(scale=5, dark="#0f2a43", border=1)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    ctype = resp.headers.get("content-type", "")
    if ctype.startswith(("text/html", "application/json")):  # never cache pages that may show patient data
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.exception_handler(psycopg2.OperationalError)
def db_down(request, exc):
    print("DB ERROR:", exc)
    return PlainTextResponse("Can't reach the database. Please try again shortly.", status_code=503)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:  # friendly page; other codes (e.g. 303 login redirects) keep default behavior
        return T.TemplateResponse(request, "404.html", {}, status_code=404)
    return await http_exception_handler(request, exc)


def _file(folder, name, mime, cache="public, max-age=300"):
    try:
        with open(os.path.join(FRONTEND, folder, name), "rb") as f:
            return Response(f.read(), media_type=mime, headers={"Cache-Control": cache})
    except OSError:
        raise HTTPException(404)


@app.get("/app.css", include_in_schema=False)
def app_css():
    return _file("static", "app.css", "text/css")


@app.get("/app.js", include_in_schema=False)
def app_js():
    return _file("static", "app.js", "application/javascript")


@app.get("/logo.svg", include_in_schema=False)
@app.get("/favicon.svg", include_in_schema=False)
def logo_svg():
    return Response(LOGO_SVG, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/logo.png", include_in_schema=False)
def logo():
    return _file("img", "logo.png", "image/png", "public, max-age=86400")


@app.get("/favicon.png", include_in_schema=False)
def favicon_png():
    return _file("img", "favicon.png", "image/png", "public, max-age=86400")


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico():
    return _file("img", "favicon.ico", "image/x-icon", "public, max-age=86400")


@app.get("/hero.jpg", include_in_schema=False)
def hero():
    return _file("img", "hero.jpg", "image/jpeg", "public, max-age=86400")


# ---------- access control ----------
def need(*roles):
    def dep(request: Request):
        u = request.session.get("user")
        if not u or u["role"] not in roles or not users.still_active(u["user_id"]):
            request.session.clear()
            raise HTTPException(303, headers={"Location": LOGIN_PATH})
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
    active, waiting = qs.board()
    return JSONResponse({"now": [p["number"] for p in active], "waiting": len(waiting),
                         "next": [p["number"] for p in waiting[:5]]})


@app.post("/check")
def check(code: str = Form(...)):
    code = re.sub(r"[^A-Za-z0-9]", "", code).upper()[:12]
    if not code:
        return back("/", "Enter your ticket code.")
    return RedirectResponse(f"/t/{code}", status_code=303)


@app.get("/t/{code}")
def status(request: Request, code: str):
    code = code.upper()
    t = qs.ticket(code)
    if t is None:
        return back("/", "Ticket not found. Check the code and try again.")
    return page(request, "status.html", t=t, qr=qr_for(request, code), code=code)


@app.get("/t/{code}/print")
def ticket_print(request: Request, code: str, auto: int = 0):
    code = code.upper()
    t = qs.ticket(code)
    if t is None:
        return back("/", "Ticket not found. Check the code and try again.")
    return page(request, "ticket.html", t=t, qr=qr_for(request, code), code=code, auto=auto)


@app.get("/display")
def display(request: Request):
    active, waiting = qs.board()
    return page(request, "display.html", active=active, waiting=waiting[:5])


# ---------- login ----------
@app.get(LOGIN_PATH)
def login_form(request: Request):
    if request.session.get("user"):
        return RedirectResponse("/dashboard", 303)
    return page(request, "login.html")


def client_ip(request):
    fwd = (request.headers.get("x-vercel-forwarded-for") or request.headers.get("x-real-ip")
           or request.headers.get("x-forwarded-for", ""))
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


@app.post(LOGIN_PATH)
def login_submit(request: Request, username: str = Form(""), password: str = Form("")):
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
    return RedirectResponse(LOGIN_PATH, 303)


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
                    contact: str = Form(""), address: str = Form(""), consent: str = Form("")):
    try:
        if not consent:
            raise ValueError("Confirm that the patient has seen the Data Privacy Notice.")
        b = datetime.strptime(birth, "%Y-%m-%d").date()
        result = qs.register(first, last, b, sex, contact.strip(), address.strip())
    except ValueError as e:
        msg = "Enter a valid birthdate." if "does not match" in str(e) else str(e)
        form = {"first": first, "last": last, "birth": birth, "sex": sex, "contact": contact,
                "address": address, "consent": consent}
        return page(request, "register.html", result=None, form=form, error=msg)
    return page(request, "register.html", result=result)


@app.get("/staff/queue")
def queue_screen(request: Request, u=Depends(staff_only)):
    active, waiting = qs.board()
    return page(request, "queue.html", active=active, waiting=waiting, max_active=MAX_ACTIVE)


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
    if d > qs.today():
        return back("/history", "Future dates are not allowed.")
    rows = qs.history(d)
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    return page(request, "history.html", rows=rows, counts=counts,
                day=d.isoformat(), today=qs.today().isoformat())


# ---------- admin ----------
@app.get("/admin/patients")
def patients_screen(request: Request, q: str = "", sex: str = "", u=Depends(admin_only)):
    return page(request, "patients.html", rows=patients.search(q, sex), q=q, sex=sex)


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