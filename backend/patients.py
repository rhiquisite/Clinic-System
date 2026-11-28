from backend.db import cursor


def search(term="", sex=""):
    term = term.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{term}%"
    sql = ("SELECT p.patient_id, p.first_name, p.last_name, p.birthdate, p.sex, p.contact_number, "
           "(SELECT COUNT(*) FROM queue q WHERE q.patient_id = p.patient_id) "
           "FROM patients p WHERE (first_name ILIKE %s OR last_name ILIKE %s "
           "OR (first_name || ' ' || last_name) ILIKE %s OR COALESCE(contact_number,'') ILIKE %s)")
    args = [like, like, like, like]
    if sex in ("Male", "Female"):
        sql += " AND p.sex = %s"
        args.append(sex)
    sql += " ORDER BY last_name, first_name LIMIT 100"
    with cursor() as cur:
        cur.execute(sql, args)
        keys = ("id", "first", "last", "birthdate", "sex", "contact", "visits")
        return [dict(zip(keys, r)) for r in cur.fetchall()]


def delete(patient_id):
    with cursor() as cur:
        cur.execute("DELETE FROM queue WHERE patient_id = %s", (patient_id,))
        cur.execute("DELETE FROM patients WHERE patient_id = %s", (patient_id,))