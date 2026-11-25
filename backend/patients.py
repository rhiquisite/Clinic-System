from backend.db import cursor


def search(term=""):
    term = term.strip()[:100].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{term}%"
    with cursor() as cur:
        cur.execute(
            "SELECT p.patient_id, p.first_name, p.last_name, p.birthdate, p.sex, p.contact_number, "
            "(SELECT COUNT(*) FROM queue q WHERE q.patient_id = p.patient_id) "
            "FROM patients p WHERE first_name ILIKE %s OR last_name ILIKE %s "
            "OR (first_name || ' ' || last_name) ILIKE %s "
            "ORDER BY last_name, first_name LIMIT 100", (like, like, like))
        keys = ("id", "first", "last", "birthdate", "sex", "contact", "visits")
        return [dict(zip(keys, r)) for r in cur.fetchall()]


def delete(patient_id):
    with cursor() as cur:
        cur.execute("DELETE FROM queue WHERE patient_id = %s", (patient_id,))
        cur.execute("DELETE FROM patients WHERE patient_id = %s", (patient_id,))
        if cur.rowcount == 0:
            raise ValueError("This patient no longer exists.")