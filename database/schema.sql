CREATE TABLE IF NOT EXISTS users (
    user_id SERIAL PRIMARY KEY,
    username VARCHAR(50) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(100) NOT NULL,
    role VARCHAR(10) NOT NULL CHECK (role IN ('admin','staff')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS patients (
    patient_id SERIAL PRIMARY KEY,
    first_name VARCHAR(50) NOT NULL,
    last_name VARCHAR(50) NOT NULL,
    birthdate DATE NOT NULL,
    sex VARCHAR(10) NOT NULL CHECK (sex IN ('Male','Female')),
    contact_number VARCHAR(20),
    address VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS queue (
    queue_id SERIAL PRIMARY KEY,
    patient_id INT NOT NULL REFERENCES patients(patient_id),
    queue_number INT NOT NULL,
    queue_date DATE NOT NULL,
    ticket_code VARCHAR(12) NOT NULL UNIQUE,
    status VARCHAR(10) NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting','called','serving','completed','cancelled')),
    time_registered TIMESTAMPTZ NOT NULL DEFAULT now(),
    time_called TIMESTAMPTZ,
    time_completed TIMESTAMPTZ,
    handled_by INT REFERENCES users(user_id),
    UNIQUE (queue_date, queue_number)
);
CREATE TABLE IF NOT EXISTS login_attempts (
    ip VARCHAR(64) NOT NULL,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS login_attempts_ip_idx ON login_attempts (ip, attempted_at);
ALTER TABLE login_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE patients ENABLE ROW LEVEL SECURITY;
ALTER TABLE queue ENABLE ROW LEVEL SECURITY;
-- Migration for databases created before 'cancelled' existed (safe to re-run):
ALTER TABLE queue DROP CONSTRAINT IF EXISTS queue_status_check;
ALTER TABLE queue ADD CONSTRAINT queue_status_check
    CHECK (status IN ('waiting','called','serving','completed','cancelled'));
-- Migration for databases created before ticket codes existed (safe to re-run):
ALTER TABLE queue ADD COLUMN IF NOT EXISTS ticket_code VARCHAR(12);
UPDATE queue SET ticket_code = upper(substr(md5(random()::text || queue_id::text), 1, 8)) WHERE ticket_code IS NULL;
ALTER TABLE queue ALTER COLUMN ticket_code SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS queue_ticket_code_key ON queue (ticket_code);