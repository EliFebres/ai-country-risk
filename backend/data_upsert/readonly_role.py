"""The frontend's read-only role `frontend_ro`: create it, prove what it cannot do, read as it.

The backend never stores the role's login; `prove` and `outlook` act as the role through the
owner's connection in a transaction that is always rolled back.

    python -m backend.main readonly-role create            # idempotent; no password changes
    python -m backend.main readonly-role create --rotate   # a new password, printed once
    python -m backend.main readonly-role prove
    python -m backend.main readonly-role outlook --iso2 PT
"""
from __future__ import annotations

import secrets
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlparse, urlunparse

from backend.util import env

env.load()

from backend.util import db  # noqa: E402

if TYPE_CHECKING:
    from psycopg2.extensions import connection as PgConnection

ROLE = "frontend_ro"
INSTRUCTION = ("put this in the frontend's environment as DATABASE_URL; "
               "it is not stored anywhere, and is not shown again")


def _role_url(owner_url: str, password: str) -> str:
    """Return the owner's URL with the role's user and password; host, database and query kept."""
    p = urlparse(owner_url)
    netloc = f"{ROLE}:{quote(password, safe='')}@{p.hostname}" + (f":{p.port}" if p.port else "")
    return urlunparse(p._replace(netloc=netloc))


def create(rotate: bool = False) -> bool:
    """Make the role if it is missing, apply the grants, print a new login at most once, then prove it.

    The grants: CONNECT, USAGE on `public`, SELECT on every table now and later, no CREATE,
    and the owner a member WITH SET so `prove` and `outlook` can act as the role.

    Args:
        rotate: Give an existing role a new password and print it once.

    Returns:
        The proof's result, True if every attempt behaved as expected.
    """
    password = None
    conn = db.connect()
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), current_user")
            database, owner = cur.fetchone()
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,))
            exists = cur.fetchone() is not None
            attributes = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT"
            if not exists:
                password = secrets.token_urlsafe(32)
                cur.execute(f"CREATE ROLE {ROLE} WITH {attributes} PASSWORD %s", (password,))
            elif rotate:
                password = secrets.token_urlsafe(32)
                # The password alone: a managed host's owner is no superuser, and restating
                # NOSUPERUSER is refused there even when it changes nothing.
                cur.execute(f"ALTER ROLE {ROLE} WITH PASSWORD %s", (password,))
            cur.execute(f'GRANT CONNECT ON DATABASE "{database}" TO {ROLE}')
            cur.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
            cur.execute(f"REVOKE CREATE ON SCHEMA public FROM {ROLE}")
            cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {ROLE}")
            cur.execute(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public '
                        f"GRANT SELECT ON TABLES TO {ROLE}")
            # So `prove` and `outlook` can act as the role without its password.
            cur.execute(f'GRANT {ROLE} TO "{owner}" WITH SET TRUE')
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    done = "created" if not exists else ("password rotated for" if rotate else "kept (password unchanged)")
    print(f"[role] {done} {ROLE} on {database} (owner {owner}); SELECT on all tables, default privileges "
          f"for future tables, {owner} may SET ROLE {ROLE}")
    if password is not None:
        print(f"[role] {INSTRUCTION}:")
        print(_role_url(db.database_url(), password))
    return prove()


def _as_role(conn: PgConnection) -> str:
    """Open the transaction and act as the role in it; return `current_user` as the server reports it."""
    conn.autocommit = False
    with conn.cursor() as cur:
        cur.execute(f"SET LOCAL ROLE {ROLE}")
        cur.execute("SELECT current_user")
        return cur.fetchone()[0]


ATTEMPTS: list[tuple[str, str, bool]] = [
    ("SELECT", "SELECT count(*) FROM risk_snapshot", True),
    ("INSERT", "INSERT INTO country (iso2) VALUES ('ZZ')", False),
    ("UPDATE", "UPDATE country SET iso2 = iso2 WHERE false", False),
    ("DELETE", "DELETE FROM country WHERE false", False),
    ("CREATE", "CREATE TABLE frontend_ro_probe (x int)", False),
]


def prove() -> bool:
    """Check that, as the role, SELECT works and INSERT, UPDATE, DELETE and CREATE are refused (42501).

    A savepoint per attempt and a rollback at the end whatever happened; there is no commit
    here, so an attempt that was wrongly allowed cannot leave a change.

    Returns:
        True if the role was assumed and every attempt behaved as expected.
    """
    import psycopg2
    import psycopg2.errors

    conn = db.connect()
    try:
        try:
            user = _as_role(conn)
        except psycopg2.Error as e:
            user = f"nobody (SET ROLE refused: {e.pgcode} {str(e).strip().splitlines()[0]})"
        ok = user == ROLE
        print(f"[prove] acting as {user} through the owner connection"
              + ("" if ok else f" -> WRONG, expected {ROLE}"))
        if ok:
            with conn.cursor() as cur:
                for name, sql, allowed in ATTEMPTS:
                    cur.execute("SAVEPOINT attempt")
                    try:
                        cur.execute(sql)
                        got = cur.fetchone()[0] if name == "SELECT" else None
                        outcome = "allowed" + (f" (risk_snapshot rows: {got})" if name == "SELECT" else "")
                        passed = allowed
                    except psycopg2.Error as e:
                        outcome = f"refused: {e.pgcode} {str(e).strip().splitlines()[0]}"
                        # Only insufficient_privilege (42501) is a refusal; any other error is not proof.
                        passed = not allowed and isinstance(e, psycopg2.errors.InsufficientPrivilege)
                    cur.execute("ROLLBACK TO SAVEPOINT attempt")
                    ok = ok and passed
                    print(f"[prove] {name:<6} {outcome} -> {'as expected' if passed else 'WRONG'}")
    finally:
        conn.rollback()
        conn.close()
    print(f"[prove] {'PASS' if ok else 'FAIL'}")
    return ok


# The four queries of the frontend's /api/outlook route (frontend/app/lib/risk-server.ts, fetchOutlook):
# keep them identical to that file, since they show what the role reads there.
OUTLOOK_SQL = ("SELECT run_date, headed_text, horizon_4w, horizon_12w, confidence, drivers, changes_since_last, "
               "lessons_version FROM country_outlook WHERE country_iso2 = %s ORDER BY run_date DESC LIMIT 1")
WATCH_SQL = ("SELECT title, kind, due_date, question, expected_direction, importance, first_seen_run_date "
             "FROM watch_item WHERE country_iso2 = %s AND status = 'open' ORDER BY importance DESC NULLS LAST, "
             "(due_date IS NULL) ASC, due_date ASC NULLS LAST, title ASC LIMIT 5")
GRADES_SQL = ("SELECT variant, count(*) FROM snapshot_diagnostic WHERE kind = 'outlook-eval' "
              "AND country_iso2 = %s AND variant IN ('4w','12w') GROUP BY variant")
PRECISION_SQL = ("SELECT payload->>'precision_12w' FROM snapshot_diagnostic WHERE kind = 'watch-eval' "
                 "AND country_iso2 = %s ORDER BY run_date DESC LIMIT 1")


def _direction(horizon: Any) -> str:
    """Return a stored horizon's direction, or the value itself when it is not a dict."""
    return (horizon.get("direction") or "?") if isinstance(horizon, dict) else str(horizon)


def outlook(iso2: str) -> bool:
    """Read and print one country's outlook as the role, with the frontend's SQL.

    The same transaction shape as `prove`: `SET LOCAL ROLE`, always rolled back, no commit.

    Args:
        iso2: The country's ISO2 code, any case, surrounding spaces ignored.

    Returns:
        True if the outlook was read; False if the role was not assumed or there is no outlook row.
    """
    iso2 = iso2.strip().upper()
    conn = db.connect()
    try:
        user = _as_role(conn)
        if user != ROLE:
            print(f"[outlook] acting as {user}, expected {ROLE}")
            return False
        with conn.cursor() as cur:
            cur.execute(OUTLOOK_SQL, (iso2,))
            row = cur.fetchone()
            if row is None:
                print(f"[outlook] no outlook row for {iso2}")
                return False
            cur.execute(WATCH_SQL, (iso2,))
            watch = cur.fetchall()
            cur.execute(GRADES_SQL, (iso2,))
            grades = dict(cur.fetchall())
            cur.execute(PRECISION_SQL, (iso2,))
            precision = cur.fetchone()
    finally:
        conn.rollback()
        conn.close()
    run_date, headed, h4, h12, confidence = row[:5]
    print(f"[outlook] {iso2} as {ROLE}: run_date {run_date}; 4w {_direction(h4)}, 12w {_direction(h12)}; "
          f"confidence {confidence}")
    print(f"[outlook] headed_text: {(headed or '')[:90]}")
    print(f"[outlook] open watch items: {len(watch)}")
    for title, kind, due, question, _direction_expected, importance, _first in watch:
        print(f"[outlook]   {kind} importance {importance} due {due or '-'} {question or '-'}: {(title or '')[:70]}")
    print(f"[outlook] grades: 4w {grades.get('4w', 0)}, 12w {grades.get('12w', 0)}")
    print(f"[outlook] watch precision_12w: {precision[0] if precision and precision[0] is not None else 'none yet'}")
    return True


def run_readonly_role(action: str, rotate: bool = False, iso2: str = "PT") -> None:
    """Run `main.py readonly-role {create,prove,outlook}`.

    Args:
        action: `create`, `prove` or `outlook`.
        rotate: With `create`, give an existing role a new password.
        iso2: With `outlook`, the country to read.

    Raises:
        SystemExit: If `--rotate` comes without `create`, the proof fails or there is no outlook.
    """
    if rotate and action != "create":
        raise SystemExit("--rotate goes with `readonly-role create` only")
    db.announce()
    if action == "create":
        ok = create(rotate=rotate)
    elif action == "prove":
        ok = prove()
    else:
        ok = outlook(iso2)
    if not ok:
        raise SystemExit(1)
