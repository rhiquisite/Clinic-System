"""Queue logic. The database is the single source of truth (ordered by queue_number),
so several staff computers always see the same FIFO queue."""
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo
from backend import validators as v
from backend.db import cursor

PH = ZoneInfo("Asia/Manila")
AVG_MINUTES = 10  # rough minutes per patient, used for the wait estimate
MAX_ACTIVE = 2  # max patients called/being served at once
NEXT = {"called": "serving", "serving": "completed"}
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def today():
    return datetime.now(PH).date()


def _fmt(ts):
    return ts.astimezone(PH).strftime("%I:%M %p") if ts else "-"


def register(first, last, birth, sex, contact=None, address=None):
    """Register a patient (re-using an existing record) and issue a ticket."""
    day = today()
    first = v.name(first, "First name")
    last = v.name(last, "Last name")
    if sex not in ("Male", "Female"):
        raise ValueError("Sex must be Male or Female.")
    v.birthdate(birth, day)
    contact = v.contact(contact)
    address = v.address(address)
    code = "".join(secrets.choice(ALPHABET) for _ in range(8))
    with cursor() as cur:
        # Lock first: two computers can't both pass the "already queued" check or share a number.
        cur.execute("SELECT pg_advisory_xact_lock(1001)")
        cur.execute("SELECT patient_id FROM patients WHERE lower(first_name)=lower(%s) "
                    "AND lower(last_name)=lower(%s) AND birthdate=%s", (first, last, birth))
        row = cur.fetchone()
        returning = row is not None
        if returning:  # returning patient: no duplicate record
            pid = row[0]
            cur.execute("SELECT 1 FROM queue WHERE patient_id=%s AND queue_date=%s "
                        "AND status IN ('waiting','called','serving')", (pid, day))
            if cur.fetchone():
                raise ValueError("This patient is already in today's queue.")
            cur.execute("UPDATE patients SET contact_number=COALESCE(%s,contact_number), "
                        "address=COALESCE(%s,address) WHERE patient_id=%s",
                        (contact, address, pid))
        else:
            cur.execute("INSERT INTO patients (first_name, last_name, birthdate, sex, contact_number, address) "
                        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING patient_id",
                        (first, last, birth, sex, contact, address))
            pid = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(MAX(queue_number),0)+1 FROM queue WHERE queue_date=%s", (day,))
        number = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM queue WHERE queue_date=%s AND status='waiting'", (day,))
        ahead = cur.fetchone()[0]
        cur.execute("INSERT INTO queue (patient_id, queue_number, queue_date, ticket_code) "
                    "VALUES (%s,%s,%s,%s)", (pid, number, day, code))
    return {"number": number, "code": code, "name": f"{first} {last}",
            "ahead": ahead, "wait": ahead * AVG_MINUTES, "returning": returning}


def call_next(user_id):
    """Front of the FIFO queue -> called. SKIP LOCKED stops two staff calling the same patient."""
    with cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(1002)")  # serialise calls so the limit can't be beaten
        cur.execute("SELECT COUNT(*) FROM queue WHERE queue_date=%s AND status IN ('called','serving')", (today(),))
        if cur.fetchone()[0] >= MAX_ACTIVE:
            raise ValueError(f"Maximum of {MAX_ACTIVE} patients reached. Complete or cancel one first.")
        cur.execute("SELECT q.queue_id, q.queue_number, p.first_name || ' ' || p.last_name "
                    "FROM queue q JOIN patients p ON p.patient_id = q.patient_id "
                    "WHERE q.queue_date=%s AND q.status='waiting' "
                    "ORDER BY q.queue_number LIMIT 1 FOR UPDATE OF q SKIP LOCKED", (today(),))
        row = cur.fetchone()
        if not row:
            return None
        cur.execute("UPDATE queue SET status='called', time_called=now(), handled_by=%s "
                    "WHERE queue_id=%s", (user_id, row[0]))
    return {"number": row[1], "name": row[2]}


def advance(queue_id):
    with cursor() as cur:
        cur.execute("SELECT status FROM queue WHERE queue_id=%s FOR UPDATE", (queue_id,))
        row = cur.fetchone()
        if row is None or row[0] not in NEXT:
            raise ValueError("This patient's status can't be advanced.")
        new = NEXT[row[0]]
        cur.execute("UPDATE queue SET status=%s, time_completed = "
                    "CASE WHEN %s='completed' THEN now() ELSE time_completed END "
                    "WHERE queue_id=%s", (new, new, queue_id))
    return new


def cancel(queue_id):
    """Remove a waiting patient, or mark a called patient as a no-show."""
    with cursor() as cur:
        cur.execute("UPDATE queue SET status='cancelled', time_completed=now() "
                    "WHERE queue_id=%s AND status IN ('waiting','called')", (queue_id,))
        if cur.rowcount == 0:
            raise ValueError("This ticket can't be cancelled.")


def board():
    """(active, waiting) for today, both as lists of dicts."""
    base = ("SELECT q.queue_id, q.queue_number, q.status, p.first_name || ' ' || p.last_name, q.ticket_code "
            "FROM queue q JOIN patients p ON p.patient_id = q.patient_id "
            "WHERE q.queue_date=%s AND q.status {} ORDER BY {}")
    keys = ("id", "number", "status", "name", "code")
    with cursor() as cur:
        cur.execute(base.format("IN ('called','serving')", "q.time_called"), (today(),))
        active = [dict(zip(keys, r)) for r in cur.fetchall()]
        cur.execute(base.format("= 'waiting'", "q.queue_number"), (today(),))
        waiting = [dict(zip(keys, r)) for r in cur.fetchall()]
    return active, waiting


def stats():
    """Today's numbers for the dashboards."""
    with cursor() as cur:
        cur.execute("SELECT status, COUNT(*) FROM queue WHERE queue_date=%s GROUP BY status", (today(),))
        c = dict(cur.fetchall())
        cur.execute("SELECT COALESCE(AVG(EXTRACT(EPOCH FROM (time_called - time_registered)))/60, 0) "
                    "FROM queue WHERE queue_date=%s AND time_called IS NOT NULL", (today(),))
        avg = int(round(float(cur.fetchone()[0])))
        cur.execute("SELECT (SELECT COUNT(*) FROM patients), (SELECT COUNT(*) FROM users WHERE is_active)")
        pt, us = cur.fetchone()
    g = lambda k: c.get(k, 0)
    return {"waiting": g("waiting"), "active": g("called") + g("serving"), "completed": g("completed"),
            "cancelled": g("cancelled"), "total": sum(c.values()), "avg_wait": avg,
            "patients": pt, "users": us}


def ticket(code):
    """Public, privacy-safe view of one ticket: numbers only, no names."""
    with cursor() as cur:
        cur.execute("SELECT queue_number, queue_date, status, time_registered FROM queue WHERE ticket_code=%s", (code,))
        r = cur.fetchone()
        if not r:
            return None
        t = {"number": r[0], "date": r[1], "status": r[2], "time": _fmt(r[3]), "ahead": 0, "wait": 0}
        if r[2] == "waiting":
            cur.execute("SELECT COUNT(*) FROM queue WHERE queue_date=%s AND status='waiting' "
                        "AND queue_number < %s", (r[1], r[0]))
            t["ahead"] = cur.fetchone()[0]
            t["wait"] = t["ahead"] * AVG_MINUTES
        cur.execute("SELECT queue_number FROM queue WHERE queue_date=%s "
                    "AND status IN ('called','serving') ORDER BY time_called DESC LIMIT 1", (r[1],))
        n = cur.fetchone()
        t["now"] = n[0] if n else None
    return t


def history(day):
    with cursor() as cur:
        cur.execute("SELECT q.queue_number, p.first_name || ' ' || p.last_name, q.status, "
                    "q.time_registered, q.time_called, q.time_completed, u.full_name "
                    "FROM queue q JOIN patients p ON p.patient_id = q.patient_id "
                    "LEFT JOIN users u ON u.user_id = q.handled_by "
                    "WHERE q.queue_date=%s ORDER BY q.queue_number", (day,))
        return [{"number": r[0], "name": r[1], "status": r[2], "registered": _fmt(r[3]),
                 "called": _fmt(r[4]), "completed": _fmt(r[5]), "by": r[6] or "-"}
                for r in cur.fetchall()]