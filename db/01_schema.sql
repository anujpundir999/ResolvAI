CREATE TABLE employees (
    id          TEXT PRIMARY KEY CHECK (id ~ '^E[0-9]{3}$'),
    name        TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    phone       TEXT NOT NULL,
    department  TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'employee' CHECK (role IN ('employee', 'hr'))
);

CREATE TABLE leave_balances (
    employee_id TEXT NOT NULL REFERENCES employees(id),
    leave_type  TEXT NOT NULL CHECK (leave_type IN ('casual', 'sick', 'earned')),
    total       INT  NOT NULL CHECK (total >= 0),
    used        INT  NOT NULL DEFAULT 0 CHECK (used >= 0 AND used <= total),
    PRIMARY KEY (employee_id, leave_type)
);

CREATE TABLE tickets (
    id          SERIAL PRIMARY KEY,
    employee_id TEXT NOT NULL REFERENCES employees(id),
    category    TEXT NOT NULL CHECK (category IN ('HR', 'IT')),
    summary     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
