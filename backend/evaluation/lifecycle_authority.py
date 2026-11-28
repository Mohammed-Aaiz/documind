"""Connection-bound, least-privilege authorization for disposable-database lifecycles.

The authority model
-------------------

Step 1.6K made every lifecycle operation (create, drop, row cleanup) refuse
unconditionally, because no *enforceable* authority existed: an environment
variable, a URL, a registry or a Python proof object is a declaration, not a
boundary.  This module supplies the boundary the project can actually enforce —
**the PostgreSQL server's own privilege system, read from the connection that
will perform the operation**.

An operation is authorized exactly when, on that live connection:

1. the connection reaches the database the caller named (``current_database()``
   equals it) — so a DSN whose parameters redirect the session is refused;
2. the connected role is neither superuser nor a role creator — so it cannot
   grant itself anything;
3. the connected role cannot connect to the **application** database
   (``has_database_privilege(current_user, <application>, 'CONNECT')`` is
   false), so the application's data is out of reach at the server;
4. for ``create``: the role has ``CREATEDB``;
5. for ``drop``: the role owns the database (``pg_database.datdba``), so it can
   only remove what it created;
6. for ``use`` (row cleanup / migration inside an existing database): the role
   connects to that database and owns it.

Nothing is inferred from URL text, from a caller-supplied object or from the
environment.  Any error — no server, bad credentials, timeout — refuses (fail
closed), and the reason is returned so the caller can print it.

Operator obligations
--------------------

The privileges above are created by an operator act, not by this module:
``scripts/provision_local_eval_cluster.py`` creates the evaluation role with
``LOGIN CREATEDB NOSUPERUSER NOCREATEROLE`` and revokes ``CONNECT`` on the
application database from ``PUBLIC`` and from that role.

What this is not
----------------

It does not prove the target database is empty, that its contents are
disposable, or that the operator intended the run.  It proves only that the
credentials in use cannot reach the application database and cannot remove a
database they did not create.  A superuser DSN is refused for that reason, even
if it is the isolated database.
"""

from __future__ import annotations

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

#: Capabilities a caller can ask for.  Each implies a different server check.
CREATE = "create"
DROP = "drop"
USE = "use"

#: The database a create/drop probe connects to.  Neither operation can run from
#: inside the database being created or removed.
MAINTENANCE_DATABASE = "postgres"

#: Seconds before the probe gives up.  Short on purpose: an unreachable server
#: must refuse quickly, not stall a test run.
PROBE_TIMEOUT_SECONDS = float(5.0)

_PROBE_SQL = """
SELECT
    current_database() AS database,
    current_user AS role,
    (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS is_super,
    (SELECT rolcreaterole FROM pg_roles WHERE rolname = current_user) AS is_createrole,
    (SELECT rolcreatedb FROM pg_roles WHERE rolname = current_user) AS is_createdb,
    has_database_privilege(current_user, $1, 'CONNECT') AS can_reach_application,
    (SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = $2) AS owner
"""


@dataclass(frozen=True)
class LifecycleAuthority:
    """The server's answer to "may this connection do this?", with its reason."""

    authorized: bool
    operation: str
    capability: str
    database: str
    role: str
    reason: str

    def refusal(self) -> str:
        """Refusal text for an ``UnsafeEvaluationTarget`` message."""
        return self.reason


def _asyncpg_dsn(dsn: str, database: str) -> str:
    """``dsn`` with the SQLAlchemy driver suffix removed and ``database`` set."""
    parts = urlsplit(dsn)
    scheme = parts.scheme.replace("+asyncpg", "")
    return urlunsplit((scheme, parts.netloc, f"/{database}", parts.query, ""))


async def _query(dsn: str, application_database: str, target_database: str) -> dict:
    import asyncpg  # imported here so importing this module stays cheap

    connection = await asyncpg.connect(
        dsn,
        timeout=PROBE_TIMEOUT_SECONDS,
        server_settings={
            "application_name": "documind-lifecycle-authority",
            "statement_timeout": "4000",
        },
    )
    try:
        row = await connection.fetchrow(
            _PROBE_SQL, application_database, target_database
        )
        return dict(row or {})
    finally:
        await connection.close()


def _probe(dsn: str, application_database: str, target_database: str) -> dict:
    """Run the probe, synchronously, from any thread (including an event loop).

    Callers include async code (the integration fixture) and sync code (the
    evaluation runners, which call the guard before any engine exists).  A
    private event loop on a worker thread serves both and never nests an event
    loop inside a running one.
    """
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="lifecycle-probe") as pool:
        future = pool.submit(asyncio.run, _query(dsn, application_database, target_database))
        return future.result(timeout=PROBE_TIMEOUT_SECONDS * 3)


def lifecycle_authority(
    dsn: str,
    *,
    application_database: str,
    operation: str,
    capability: str,
) -> LifecycleAuthority:
    """Decide whether this connection may perform ``capability``; never raises.

    ``capability`` is :data:`CREATE`, :data:`DROP` or :data:`USE`.  The returned
    object is the whole answer: ``authorized`` plus the reason, which states the
    failed check by name so a refusal is actionable.
    """
    started = time.perf_counter()
    parts = urlsplit(dsn)
    target_database = (parts.path or "").lstrip("/")
    role = parts.username or ""

    def _refuse(reason: str, *, db: str | None = None, user: str | None = None) -> LifecycleAuthority:
        return LifecycleAuthority(
            authorized=False,
            operation=operation,
            capability=capability,
            database=db or target_database,
            role=user or role,
            reason=reason,
        )

    if capability not in (CREATE, DROP, USE):
        return _refuse(f"unknown lifecycle capability {capability!r}")

    # Create and drop cannot run from inside the target database; a use probe
    # must run inside it (that is what proves the connection is the one used).
    probe_database = MAINTENANCE_DATABASE if capability in (CREATE, DROP) else target_database
    if capability == USE and not target_database:
        return _refuse("the target names no database, so its identity cannot be proven")

    try:
        facts = _probe(
            _asyncpg_dsn(dsn, probe_database), application_database, target_database
        )
    except Exception as exc:  # noqa: BLE001 - every failure refuses by design
        elapsed = round((time.perf_counter() - started) * 1000)
        return _refuse(
            "no connection-bound authority could be established "
            f"({type(exc).__name__} after {elapsed} ms); a connection that cannot be "
            "verified cannot authorize a lifecycle operation"
        )

    if not facts:
        return _refuse("the authority probe returned no identity; refusing")

    connected_database = facts.get("database") or ""
    connected_role = facts.get("role") or ""
    if capability == USE and connected_database != target_database:
        return _refuse(
            f"the session is connected to {connected_database!r}, not to the target "
            f"{target_database!r}; its identity cannot be proven",
            db=connected_database, user=connected_role,
        )

    if facts.get("is_super"):
        return _refuse(
            f"role {connected_role!r} is a superuser; its privileges are unbounded, so "
            "it cannot be shown to be confined to a disposable target",
            user=connected_role,
        )
    if facts.get("is_createrole"):
        return _refuse(
            f"role {connected_role!r} can create roles; it could grant itself access to "
            "the application database",
            user=connected_role,
        )
    if facts.get("can_reach_application"):
        return _refuse(
            f"role {connected_role!r} can connect to the application database "
            f"{application_database!r}; the target is not isolated from it",
            user=connected_role,
        )

    owner = facts.get("owner")
    if capability == CREATE:
        if not facts.get("is_createdb"):
            return _refuse(
                f"role {connected_role!r} lacks CREATEDB, so it cannot create the "
                f"disposable database {target_database!r}",
                user=connected_role,
            )
        return LifecycleAuthority(
            authorized=True,
            operation=operation,
            capability=capability,
            database=target_database,
            role=connected_role,
            reason=(
                f"role {connected_role!r} may create databases and cannot reach the "
                f"application database {application_database!r}"
            ),
        )

    # Drop and use both require ownership: a role may only destroy what it owns.
    if owner is None:
        return _refuse(
            f"the target database {target_database!r} does not exist, so it cannot be "
            "used or removed",
            user=connected_role,
        )
    if owner != connected_role:
        return _refuse(
            f"role {connected_role!r} does not own {target_database!r} (owner: "
            f"{owner!r}); it can only remove a database it created",
            user=connected_role,
        )

    return LifecycleAuthority(
        authorized=True,
        operation=operation,
        capability=capability,
        database=target_database,
        role=connected_role,
        reason=(
            f"role {connected_role!r} owns {target_database!r} and cannot reach the "
            f"application database {application_database!r}"
        ),
    )


__all__ = [
    "CREATE",
    "DROP",
    "USE",
    "LifecycleAuthority",
    "MAINTENANCE_DATABASE",
    "PROBE_TIMEOUT_SECONDS",
    "lifecycle_authority",
]
