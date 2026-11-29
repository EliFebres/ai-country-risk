"""The frontend's read-only role: create it, then prove what it cannot do.

    python -m backend.main readonly-role create
    python -m backend.main readonly-role prove

`create` is idempotent. It makes `frontend_ro` (LOGIN, a generated password),
grants CONNECT on the database, USAGE on `public`, SELECT on every table, and
default privileges so a table the owner creates later is readable too. It
writes the role's connection string to `backend/.env` as
`READONLY_DATABASE_URL` and never prints the password. Re-running it rotates
the password and rewrites that line; a line under the name it had before there
was one database (`OLD_VAR`) is replaced by it.

`prove` connects as the role and shows SELECT works while INSERT, UPDATE,
DELETE and CREATE each raise. Every attempt is in a transaction rolled back
afterwards, so even a grant that was wrong would leave nothing behind.
"""
from __future__ import annotations

import os
import re
import secrets
from urllib.parse import quote, urlparse, urlunparse

from backend.util import env

env.load()

from backend.util import db, paths  # noqa: E402

ROLE = "frontend_ro"
VAR = "READONLY_DATABASE_URL"
#: The name `VAR` had before there was one database; `create` replaces its line.
OLD_VAR = "PROD_" + VAR
ENV_FILE = paths.BACKEND_DIR / ".env"


def _role_url(owner_url: str, password: str) -> str:
    p = urlparse(owner_url)
    netloc = f"{ROLE}:{quote(password, safe='')}@{p.hostname}" + (f":{p.port}" if p.port else "")
    return urlunparse(p._replace(netloc=netloc))


def _write_env(url: str) -> None:
    """Write `VAR` into backend/.env: over its own line, else over the old name's, else appended.

    Either way no line under the old name is left behind.
    """
    text = ENV_FILE.read_text(encoding="utf-8")
    line = f"{VAR}='{url}'"
    pattern = re.compile(rf"^{VAR}=.*$", re.MULTILINE)
    old = re.compile(rf"^{OLD_VAR}=.*$", re.MULTILINE)
    if pattern.search(text):
        text = pattern.sub(lambda _m: line, text)
    elif old.search(text):
        text = old.sub(lambda _m: line, text, count=1)
    else:
        text = text.rstrip("\n") + "\n" + line + "\n"
    text = re.sub(rf"^{OLD_VAR}=.*(\r?\n|$)", "", text, flags=re.MULTILINE)
    ENV_FILE.write_text(text, encoding="utf-8")


def create() -> None:
    password = secrets.token_urlsafe(32)
    conn = db.connect()
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), current_user")
            database, owner = cur.fetchone()
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,))
            verb = "ALTER" if cur.fetchone() else "CREATE"
            cur.execute(f"{verb} ROLE {ROLE} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                        f"NOINHERIT PASSWORD %s", (password,))
            cur.execute(f'GRANT CONNECT ON DATABASE "{database}" TO {ROLE}')
            cur.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
            cur.execute(f"REVOKE CREATE ON SCHEMA public FROM {ROLE}")
            cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {ROLE}")
            cur.execute(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public '
                        f"GRANT SELECT ON TABLES TO {ROLE}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    _write_env(_role_url(db.database_url(), password))
    os.environ[VAR] = _role_url(db.database_url(), password)
    print(f"[role] {verb.lower()}d {ROLE} on {database} (owner {owner}); SELECT on all tables, "
          f"default privileges for future tables; {VAR} written to backend/.env")


def prove() -> bool:
    import psycopg2

    url = (os.getenv(VAR) or "").strip()
    if not url:
        raise SystemExit(f"{VAR} is not set; run `readonly-role create` first")
    attempts = [
        ("SELECT", "SELECT count(*) FROM risk_snapshot", True),
        ("INSERT", "INSERT INTO country (iso2) VALUES ('ZZ')", False),
        ("UPDATE", "UPDATE country SET iso2 = iso2 WHERE false", False),
        ("DELETE", "DELETE FROM country WHERE false", False),
        ("CREATE", "CREATE TABLE frontend_ro_probe (x int)", False),
    ]
    ok = True
    conn = psycopg2.connect(url)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_user")
            print(f"[prove] connected as {cur.fetchone()[0]}")
        for name, sql, allowed in attempts:
            try:
                with conn.cursor() as cur:
                    cur.execute(sql)
                    got = cur.fetchone()[0] if name == "SELECT" else None
                outcome = "allowed" + (f" (risk_snapshot rows: {got})" if name == "SELECT" else "")
                passed = allowed
            except psycopg2.Error as e:
                outcome = f"refused: {e.pgcode} {str(e).strip().splitlines()[0]}"
                passed = not allowed
            finally:
                conn.rollback()
            ok &= passed
            print(f"[prove] {name:<6} {outcome} -> {'as expected' if passed else 'WRONG'}")
    finally:
        conn.close()
    print(f"[prove] {'PASS' if ok else 'FAIL'}")
    return ok


def run_readonly_role(action: str) -> None:
    """`main.py readonly-role {create,prove}`; a failed proof exits 1."""
    db.announce()
    if action == "create":
        create()
    elif not prove():
        raise SystemExit(1)
