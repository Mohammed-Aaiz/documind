"""Read-only preflight for the disposable-database lifecycle authorization.

What this is
------------

A **diagnostic**.  It runs the same authority the isolation gates run
(``evaluation.lifecycle_authority``) and prints its verdict for each capability
the fixture needs — ``create``, ``use`` (row cleanup), ``drop`` — plus the pure
checks that run before it.  The authority opens one short-lived, read-only probe
connection and asks PostgreSQL about the role; this script issues no DDL, creates
nothing and drops nothing.

What this is not
----------------

It grants no authorization.  The verdict comes from the server, and every gate
(`assert_creation_authorized`, `assert_disposal_authorized`,
`assert_row_cleanup_authorized`) asks again on every call.  Nothing this script
prints can be replayed as permission.

Usage (from ``backend/``)::

    ./venv/Scripts/python.exe scripts/check_eval_db_authorization.py

Exit code: ``0`` when ``create`` is authorized (the fixture's first need),
``2`` otherwise.  ``use``/``drop`` are reported separately because they require
the target to exist and be owned by the connected role — true only after a
successful create.
"""

from __future__ import annotations

import os
import shutil
import socket
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from evaluation import lifecycle_authority  # noqa: E402
from evaluation.isolation import (  # noqa: E402
    EVALUATION_DATABASE_URL_ENV,
    application_database_url,
    database_identity,
    describe_identity,
    evaluation_database_url,
)

_PG_BIN_CANDIDATES = (
    Path("C:/pg/pg16/pgsql/bin"),
    Path("C:/Program Files/PostgreSQL/16/bin"),
)


def _psql() -> str | None:
    override = os.environ.get("DOCUMIND_PG_BIN")
    if override and (Path(override) / "psql.exe").is_file():
        return str(Path(override) / "psql.exe")
    for directory in _PG_BIN_CANDIDATES:
        if (directory / "psql.exe").is_file():
            return str(directory / "psql.exe")
    return shutil.which("psql")


def _reachable(host: str, port: int, *, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def main() -> int:
    rows: list[tuple[str, str, str]] = []

    def add(requirement: str, ok: bool, detail: str) -> None:
        rows.append((requirement, "MET" if ok else "MISSING", detail))

    application = database_identity(application_database_url())
    add(
        "application database configured",
        bool(application[0] and application[2]),
        describe_identity(application) if application[2] else "DATABASE_URL names no database",
    )

    override = (os.environ.get(EVALUATION_DATABASE_URL_ENV) or "").strip()
    target_dsn = evaluation_database_url()
    target = database_identity(target_dsn)
    add(
        f"{EVALUATION_DATABASE_URL_ENV} names a separate database",
        bool(override) and bool(target[2]) and target[2].casefold() != application[2].casefold(),
        describe_identity(target) if override else
        "not set — the target derives from DATABASE_URL, whose role is the application's",
    )

    add(
        "psql binary available (the fixture's DDL)",
        bool(_psql()),
        _psql() or "set DOCUMIND_PG_BIN to the PostgreSQL bin directory",
    )

    if target[0] and target[1]:
        add("PostgreSQL reachable at the target", _reachable(target[0], target[1]),
            f"{target[0]}:{target[1]}")
    else:
        add("PostgreSQL reachable at the target", False, "no host/port to probe")

    application_name = application[2]
    verdicts = {}
    for capability, label in (
        (lifecycle_authority.CREATE, "create"),
        (lifecycle_authority.USE, "use (row cleanup / migration)"),
        (lifecycle_authority.DROP, "drop"),
    ):
        verdict = lifecycle_authority.lifecycle_authority(
            target_dsn,
            application_database=application_name,
            operation=f"preflight {label}",
            capability=capability,
        )
        verdicts[capability] = verdict
        add(f"{label} authorized by the server", verdict.authorized,
            f"role {verdict.role or '?'}: {verdict.reason}")

    width = max(len(name) for name, _, _ in rows)
    print("Disposable-database lifecycle authorization — preflight\n")
    for requirement, status, detail in rows:
        print(f"  [{status:<7}] {requirement:<{width}}  {detail}")

    missing = [name for name, status, _ in rows if status != "MET"]
    print(
        f"\n{len(missing)} of {len(rows)} check(s) unmet. "
        "No table, database or row was created, altered or dropped."
    )
    create_ok = verdicts[lifecycle_authority.CREATE].authorized
    if create_ok:
        print(
            "`create` is authorized. `use`/`drop` are authorized only once the target "
            "exists and is owned by the connected role — i.e. after the create succeeds."
        )
    else:
        print(
            "The gates stay closed. Provision the evaluation role with "
            "scripts/provision_local_eval_cluster.py, then point "
            f"{EVALUATION_DATABASE_URL_ENV} at it."
        )
    return 0 if create_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
