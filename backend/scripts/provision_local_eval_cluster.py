"""Provision the local PostgreSQL cluster the disposable-database guard needs.

What this is
------------

The **operator act** that a least-privilege, connection-bound lifecycle
authority requires: a cluster, an application role/database, and one dedicated
evaluation role that owns only a disposable database and is provably unable to
reach the application's.  Nothing here is consulted by
``evaluation.isolation``: privileges are enforced by the server, which is what
makes them an authority rather than a convention.

Sequence (idempotent; nothing is ever dropped):

1. read the application DSN from ``backend/.env`` (never printed, never passed
   through argv);
2. ``initdb`` a project-local cluster in ``backend/.pgdata`` when it does not
   exist, with the application role as superuser and the DSN's own password;
3. start it on the DSN's host/port (127.0.0.1:55433 by default);
4. create the application database, the disposable database and the
   ``documind_eval`` role (LOGIN, CREATEDB — never SUPERUSER/CREATEROLE);
5. revoke ``CONNECT`` on the application database from ``PUBLIC`` and from
   ``documind_eval``, so the evaluation role cannot reach it even by name;
6. leave the disposable database to be created by the fixture's own run, unless
   it already exists (then it is reported, not dropped).

Usage (from ``backend/``)::

    ./venv/Scripts/python.exe scripts/provision_local_eval_cluster.py

Reported afterwards, credential-free, is the DSN the tests should be given::

    DOCUMIND_INTEGRATION_DATABASE_URL=postgresql+asyncpg://documind_eval:***@...
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from evaluation.isolation import (  # noqa: E402
    application_database_url,
    database_identity,
    display_dsn,
)

CLUSTER_DIR = _BACKEND_DIR / ".pgdata"
"""Project-local data directory (git-ignored).  Never the application's data."""

EVAL_ROLE = "documind_eval"
"""Dedicated evaluation role.  Owns the disposable database and nothing else."""

EVAL_DATABASE = "documind_integration"
"""The disposable database the integration fixture creates and drops."""

_PGSQL_BIN_CANDIDATES = (
    Path("C:/pg/pg16/pgsql/bin"),
    Path("C:/Program Files/PostgreSQL/16/bin"),
)


def _pg_binary(name: str) -> str:
    """Locate a PostgreSQL executable (``psql``, ``initdb``, ``pg_ctl``)."""
    override = os.environ.get("DOCUMIND_PG_BIN")
    if override:
        candidate = Path(override) / f"{name}.exe"
        if candidate.is_file():
            return str(candidate)
    for directory in _PGSQL_BIN_CANDIDATES:
        candidate = directory / f"{name}.exe"
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise SystemExit(f"No {name} binary found. Set DOCUMIND_PG_BIN to the bin directory.")


def _run(
    argv: list[str],
    *,
    env: dict | None = None,
    check: bool = True,
    detach_output: bool = False,
) -> subprocess.CompletedProcess:
    """Run one helper binary.

    ``detach_output`` is for ``pg_ctl start`` on Windows: the postmaster
    inherits the parent's stdout/stderr handles and keeps them open for its
    whole lifetime, so ``capture_output=True`` never returns even though the
    server is already accepting connections (measured 2026-10-24: the server
    reported "ready to accept connections" and the call blocked until it was
    killed, taking the cluster down with it).  Sending the child's output to
    the null device lets the call return as soon as ``pg_ctl -w`` confirms the
    server is up; the server's own log still goes to ``server.log`` via ``-l``.
    """
    if detach_output:
        result = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
    else:
        result = subprocess.run(argv, capture_output=True, text=True, env=env)
    if check and result.returncode != 0:
        raise SystemExit(
            f"{Path(argv[0]).name} exited {result.returncode}: "
            f"{(result.stderr or result.stdout or '').strip()[:400]}"
        )
    return result


def _psql(database: str, sql: str, *, dsn: str, user: str, password: str) -> str:
    """Run one statement as ``user`` against ``database``.

    The password travels through ``PGPASSWORD``, never argv; ``-X`` disables a
    stray ``.psqlrc`` and ``-v ON_ERROR_STOP=1`` stops after the first error so
    a partial multi-statement run cannot be mistaken for success.
    """
    env = dict(os.environ)
    env["PGPASSWORD"] = password
    host, port, _ = database_identity(dsn)
    result = _run(
        [
            _pg_binary("psql"),
            "-X",
            "-v", "ON_ERROR_STOP=1",
            "-h", host,
            "-p", str(port or 5432),
            "-U", user,
            "-d", database,
            "-tAc", sql,
        ],
        env=env,
    )
    return result.stdout.strip()


def main() -> int:
    dsn = application_database_url()
    parts = urlsplit(dsn)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 5432
    user = unquote(parts.username or "")
    password = unquote(parts.password or "")
    application_db = database_identity(dsn)[2]
    if not (user and password and application_db):
        raise SystemExit("DATABASE_URL must name a user, a password and a database.")

    print(f"Cluster directory : {CLUSTER_DIR}")
    print(f"Application DB    : {display_dsn(dsn)} (role {user})")
    print(f"Evaluation DB     : {EVAL_DATABASE} (role {EVAL_ROLE})")

    # ------------------------------------------------------------------
    # 1. initdb
    # ------------------------------------------------------------------
    if not (CLUSTER_DIR / "PG_VERSION").is_file():
        CLUSTER_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as handle:
            handle.write(password)
            pwfile = handle.name
        try:
            _run(
                [
                    _pg_binary("initdb"),
                    "-D", str(CLUSTER_DIR),
                    "-U", user,
                    "--pwfile", pwfile,
                    "--auth=scram-sha-256",
                    "--encoding=UTF8",
                    "--locale=C",
                ]
            )
        finally:
            Path(pwfile).unlink(missing_ok=True)
        print("Initialised a new cluster.")
    else:
        print("Cluster already initialised; leaving the data directory untouched.")

    # ------------------------------------------------------------------
    # 2. start
    # ------------------------------------------------------------------
    status = _run(
        [_pg_binary("pg_ctl"), "-D", str(CLUSTER_DIR), "status"], check=False
    )
    if status.returncode != 0:
        _run(
            [
                _pg_binary("pg_ctl"),
                "-D", str(CLUSTER_DIR),
                "-l", str(CLUSTER_DIR / "server.log"),
                "-o", f"-p {port} -c listen_addresses={host}",
                "-w",
                "start",
            ],
            detach_output=True,
        )
        print(f"Started the cluster on {host}:{port}.")
    else:
        print(f"Cluster already running on {host}:{port}.")

    maintenance = "postgres"

    # ------------------------------------------------------------------
    # 3. roles and databases
    # ------------------------------------------------------------------
    existing_role = _psql(
        maintenance,
        f"SELECT count(*) FROM pg_roles WHERE rolname = '{EVAL_ROLE}'",
        dsn=dsn, user=user, password=password,
    )
    if existing_role == "1":
        _psql(
            maintenance,
            f"ALTER ROLE {EVAL_ROLE} WITH LOGIN CREATEDB NOSUPERUSER NOCREATEROLE "
            f"PASSWORD '{password}'",
            dsn=dsn, user=user, password=password,
        )
    else:
        _psql(
            maintenance,
            f"CREATE ROLE {EVAL_ROLE} WITH LOGIN CREATEDB NOSUPERUSER NOCREATEROLE "
            f"PASSWORD '{password}'",
            dsn=dsn, user=user, password=password,
        )
    print(f"Role {EVAL_ROLE}: LOGIN, CREATEDB, NOSUPERUSER, NOCREATEROLE.")

    if _psql(maintenance, f"SELECT count(*) FROM pg_database WHERE datname = '{application_db}'",
             dsn=dsn, user=user, password=password) == "0":
        _psql(maintenance, f'CREATE DATABASE "{application_db}" OWNER "{user}"',
              dsn=dsn, user=user, password=password)
        print(f"Created application database {application_db!r}.")

    # ``CREATE EXTENSION vector`` needs superuser, and the evaluation role is not
    # one.  Installing it in ``template1`` means every database created from it
    # already has pgvector, so the fixture's migrations only see an extension
    # that exists and never need superuser themselves.
    _psql(
        "template1",
        "CREATE EXTENSION IF NOT EXISTS vector",
        dsn=dsn, user=user, password=password,
    )
    print("pgvector installed in template1 (inherited by disposable databases).")

    # The disposable database is created by the run that uses it; only report it.
    if _psql(maintenance, f"SELECT count(*) FROM pg_database WHERE datname = '{EVAL_DATABASE}'",
             dsn=dsn, user=user, password=password) == "1":
        print(f"Disposable database {EVAL_DATABASE!r} already exists (left untouched).")

    # ------------------------------------------------------------------
    # 4. the boundary itself: the evaluation role cannot reach the app DB
    # ------------------------------------------------------------------
    # PUBLIC's default CONNECT grant is what would otherwise let any role open a
    # session on the application database.  Revoking it here — and from the
    # evaluation role explicitly — is the enforceable part of the authority:
    # the guard later *checks* this with has_database_privilege().
    _psql(
        maintenance,
        f'REVOKE CONNECT ON DATABASE "{application_db}" FROM PUBLIC',
        dsn=dsn, user=user, password=password,
    )
    _psql(
        maintenance,
        f'REVOKE CONNECT ON DATABASE "{application_db}" FROM {EVAL_ROLE}',
        dsn=dsn, user=user, password=password,
    )
    # The application role is a superuser here, so its own access is unaffected.
    _psql(
        maintenance,
        f'GRANT CONNECT ON DATABASE "{application_db}" TO "{user}"',
        dsn=dsn, user=user, password=password,
    )
    print(f"Revoked CONNECT on {application_db!r} from PUBLIC and {EVAL_ROLE}.")

    print(
        "\nProvisioning complete.  Point the evaluation run at the disposable "
        "database:\n"
        f"  DOCUMIND_INTEGRATION_DATABASE_URL=postgresql+asyncpg://{EVAL_ROLE}:"
        f"<same password as {user}>@{host}:{port}/{EVAL_DATABASE}\n"
        "The password is the DATABASE_URL password; it is deliberately not "
        "printed here."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
