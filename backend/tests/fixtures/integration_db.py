"""Integration database lifecycle — authorized by server-enforced least privilege.

Since 2026-10-22 (owner decision, replacing Step 1.6K's blanket refusal) create,
drop and row cleanup are authorized by ``evaluation.lifecycle_authority``: the
role in the target DSN must have ``CREATEDB``, must not be a superuser or a role
creator, must own the database it drops or cleans, and must be unable to reach
the application database.  Every DDL statement runs on that same role's
credentials, so the server enforces exactly what the gate checked.  When the
boundary cannot be established, everything below still refuses.

Provision an explicitly isolated PostgreSQL database for integration tests.

Why this exists
---------------
``tests/integration/rag/test_real_e2e_validation.py`` validates the *real* RAG
pipeline (real PostgreSQL, real pgvector, real embeddings, real Brain, real QA
model) and its first act is to delete every row from ``users``, ``documents``
and ``document_chunks``.  That is only safe when the database it talks to is
provably not the application's own.

This module supplies that isolation.  Its whole lifecycle is:

    resolve target        DOCUMIND_INTEGRATION_DATABASE_URL, else the
                          application's server with a dedicated database name
        ↓
    refuse if identity == application identity
        ↓
    drop + create the database
        ↓
    alembic upgrade head, in a subprocess pinned to that DSN
        ↓
    verify: revision == alembic head, pgvector present, required tables present
        ↓
    yield
        ↓
    drop the database

Safety rules, in order
----------------------
1. :func:`assert_isolated_target` runs *before* the first destructive statement
   — the drop cannot happen until the target has been proven to be somewhere
   else.
2. Isolation is asserted on the complete identity ``(host, port, database)``,
   never on a database name alone.
3. Nothing is written into this process's environment.  Alembic is pointed at
   the isolated database through the environment of its **own subprocess**,
   which is the mechanism ``scripts/setup_db.py`` and
   ``tests/integration/documents/test_table_row_migration.py`` already use.

Provisioning reuses the existing ``psql`` discovery and connection handling in
``tests/fixtures/e2e_config.py``; the application database is used only as the
maintenance connection for ``CREATE DATABASE`` / ``DROP DATABASE``.

Owned by the test layer; never imported by production code.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
from contextlib import contextmanager
from urllib.parse import unquote, urlsplit, urlunsplit

from typing import NamedTuple

from evaluation.isolation import DisposalProof
from evaluation.isolation import assert_creation_authorized as _central_assert_creation_authorized
from evaluation.isolation import assert_disposal_authorized as _central_assert_disposal_authorized
from evaluation.isolation import assert_row_cleanup_authorized as _central_assert_row_cleanup_authorized
from evaluation.isolation import assert_safe_evaluation_target
from evaluation.isolation import record_created_database
from evaluation.isolation import release_database_proof
from evaluation.isolation import database_identity as _central_database_identity
from tests.fixtures import e2e_config
from tests.fixtures.paths import BACKEND_DIR

#: Environment variable naming the database an integration test may use.
INTEGRATION_DATABASE_URL_ENV = "DOCUMIND_INTEGRATION_DATABASE_URL"

#: The dedicated integration database, created on the application's own server.
#: A separate *database* — not a separate cluster — is the smallest isolation
#: that guarantees the destructive validation cannot reach application data.
INTEGRATION_DATABASE_NAME = "documind_integration"

#: Tables the migration chain must produce.  Asserted after ``upgrade head`` so
#: a database that is reachable but unmigrated fails loudly instead of letting
#: the validation run against an empty schema.
REQUIRED_TABLES = frozenset(
    {
        "alembic_version",
        "chat_messages",
        "chat_sessions",
        "document_chunks",
        "document_graph_edges",
        "document_structure_edges",
        "document_structure_elements",
        "document_table_rows",
        "documents",
        "reliability_logs",
        "source_refs",
        "user_settings",
        "users",
        "verification_results",
    }
)

_HEAD_LINE = re.compile(r"^(\S+)\s+\((?:head|mergepoint|branchpoint|effective head)")


# ---------------------------------------------------------------------------
# Target resolution and the safety guard
# ---------------------------------------------------------------------------


def application_database_url() -> str:
    """The DSN the application itself uses (``backend/.env`` wins over ambient).

    Deliberately the *same* resolver the E2E harness uses, so "the application
    database" means one thing across the whole test layer.
    """
    return e2e_config.database_url()


def database_identity(dsn: str) -> tuple[str, int | None, str]:
    """``(host, port, database)`` — delegates to the central guard's parser.

    One parser for the whole evaluation and test layer, so a malformed port or
    an encoded database name is read the same way everywhere.  The password is
    never part of the identity, so it is safe to log.
    """
    return _central_database_identity(dsn)


def _with_database(dsn: str, database: str) -> str:
    """``dsn`` with its database name replaced, everything else preserved."""
    parts = urlsplit(dsn)
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{database}", parts.query, parts.fragment)
    )


def integration_database_url() -> str:
    """The database an integration test targets — explicit, never ambient.

    ``DOCUMIND_INTEGRATION_DATABASE_URL`` overrides everything.  Otherwise the
    target is derived from the application's DSN by swapping in
    :data:`INTEGRATION_DATABASE_NAME`, which keeps it on a server that is known
    to be reachable and carries the same credentials, while guaranteeing the
    database it names is a different one.
    """
    override = os.environ.get(INTEGRATION_DATABASE_URL_ENV)
    if override is not None:
        # An empty override is returned as-is so the guard refuses it.  Falling
        # back to the derived name here would be a silent redirect.
        return override
    return _with_database(application_database_url(), INTEGRATION_DATABASE_NAME)


def assert_isolated_target() -> str:
    """Return the integration DSN, refusing to run against the application's.

    This is the single gate that makes the destructive validation safe.  It
    compares the *complete* identity — host, port and database — of the resolved
    target against the application's, so neither an override that points at the
    live database nor a derived name that happens to collide can slip through.

    Returns the resolved DSN so callers cannot accidentally use an unguarded
    value, and is called before any destructive statement is issued.
    """
    application_dsn = application_database_url()
    target = integration_database_url()

    # Central policy: fails closed on malformed, unsupported, override-carrying,
    # or unidentifiable URLs, and refuses any target whose database name matches
    # the application's (case-insensitively), whatever its host spelling.
    assert_safe_evaluation_target(
        target,
        operation="the integration validation (it drops and recreates its database)",
        application_url=application_dsn,
    )

    # The lifecycle now runs on the target's *own* credentials, so this is no
    # longer about which connection the DDL borrows.  It is kept as a deliberate
    # narrowing: this fixture provisions and verifies on the server the
    # application itself uses, so an override that names some other host is a
    # configuration mistake rather than a supported target.
    target_host, target_port, _ = database_identity(target)
    app_host, app_port, _ = database_identity(application_dsn)
    if (target_host.lower(), target_port) != (app_host.lower(), app_port):
        raise RuntimeError(
            "Refusing to run: the integration target is on a different server "
            f"({target_host}:{target_port}) from the application server "
            f"({app_host}:{app_port}). This fixture provisions the integration "
            "database on the application's own server only. Use the same host and port."
        )

    return target


# ---------------------------------------------------------------------------
# Disposal authorization (connection-bound least privilege, 2026-10-22)
#
# Validating a URL is not permission to destroy a database.  Neither is a database
# name, an environment variable, a Python proof object, nor a target that merely
# differs from the application's.  The permission comes from the PostgreSQL
# server, read from the connection that will do the work
# (``evaluation.lifecycle_authority``): the role must own the database, must not
# be a superuser or a role creator, and must be unable to reach the application
# database.  When that cannot be established, every call below refuses.
# ---------------------------------------------------------------------------


def assert_disposal_authorized(dsn: str, *, proof=None) -> None:
    """Authorize dropping ``dsn``'s database as its own role, or refuse.

    Delegates to the central contract, which opens a probe connection.
    """
    _central_assert_disposal_authorized(
        dsn,
        operation="the integration fixture (it drops the database it created)",
        application_url=application_database_url(),
        proof=proof,
    )


def assert_row_cleanup_authorized(dsn: str, *, proof: DisposalProof | None) -> None:
    """Authorize row deletion inside ``dsn``, or refuse.

    Delegates to the central contract, which verifies the live session: the
    target database, a non-superuser role that owns it, and no path to the
    application database.
    """
    _central_assert_row_cleanup_authorized(
        dsn,
        operation="the integration validation (it deletes rows in the database it created)",
        application_url=application_database_url(),
        proof=proof,
    )


class ProvisionedDatabase(NamedTuple):
    """A database this run created, with the proof that covers it.

    ``dsn`` is the target every destructive statement runs against.  ``proof`` is
    the only evidence accepted for deleting its rows or dropping it.
    """

    dsn: str
    proof: DisposalProof


def assert_authorized_destructive_target() -> str:
    """Return the target only if the server authorizes destroying it.

    Used by the ``__main__ --use-provisioned-database`` path, which cannot
    provision or prove creation.  The server's answer still governs: the role in
    ``DOCUMIND_INTEGRATION_DATABASE_URL`` must own the database and must not be
    able to reach the application database, or this raises.
    """
    dsn = assert_isolated_target()
    assert_disposal_authorized(dsn)
    return dsn


def target_name(dsn: str) -> str:
    """The database name inside ``dsn`` (the thing that gets created/dropped)."""
    name = database_identity(dsn)[2]
    if not name:
        raise RuntimeError(f"integration DSN has no database name: {dsn!r}")
    return name


# ---------------------------------------------------------------------------
# Server availability
# ---------------------------------------------------------------------------


def postgres_available(timeout: float = 2.0) -> bool:
    """True when the application's PostgreSQL server accepts connections."""
    cfg = e2e_config.postgres()
    try:
        with socket.create_connection((cfg.host, cfg.port), timeout=timeout):
            return True
    except OSError:
        return False


def require_postgres() -> None:
    """``pytest.skip`` unless the PostgreSQL server is reachable.

    Only a genuinely absent server skips.  Every other failure — a missing
    ``psql`` binary, a provisioning error, a failed migration, a guard
    violation — raises, so it can never be mistaken for "not applicable".
    """
    import pytest

    if not postgres_available():
        cfg = e2e_config.postgres()
        pytest.skip(f"PostgreSQL not reachable at {cfg.host}:{cfg.port}")


# ---------------------------------------------------------------------------
# Database lifecycle
# ---------------------------------------------------------------------------


def psql_value(dsn: str, sql: str, *, database: str | None = None, timeout: float = 60.0) -> str:
    """Run ``sql`` against ``database`` (default: the one in ``dsn``).

    The connection uses **the credentials in ``dsn``**, not the application's:
    the lifecycle has to run as the least-privileged role the authority
    verified, otherwise the server's privilege boundary would be bypassed by
    borrowing the superuser connection.  ``-t -A`` (tuples only, unaligned)
    makes a single-value query come back as one unadorned line.  The password
    travels through the child's environment, never argv, and never errors.
    """
    parts = urlsplit(dsn)
    env = dict(os.environ)
    password = unquote(parts.password) if parts.password else None
    if password:
        env["PGPASSWORD"] = password
    else:
        env.pop("PGPASSWORD", None)

    result = subprocess.run(
        [
            e2e_config.psql_binary(),
            "-X",
            "-v", "ON_ERROR_STOP=1",
            "-h", parts.hostname or "",
            "-p", str(parts.port or 5432),
            "-U", unquote(parts.username or ""),
            "-d", database if database is not None else database_identity(dsn)[2],
            "-t", "-A",
            "-c", sql,
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"psql exited {result.returncode} against "
            f"{database_identity(dsn)}: {(result.stderr or '').strip()[:400]}"
        )
    return result.stdout.strip()


def database_exists(name: str, *, dsn: str) -> bool:
    """Whether ``name`` exists on ``dsn``'s server, asked as ``dsn``'s own role."""
    return (
        psql_value(
            dsn,
            f"SELECT count(*) FROM pg_database WHERE datname = '{name}'",
            database="postgres",
        )
        == "1"
    )


def _drop_database(dsn: str, proof) -> None:
    """Drop the database named by ``dsn``, as the role that created it.

    The gate reads the DSN passed in, not the environment, so configuration that
    changed after provisioning cannot redirect the drop; the drop itself runs on
    ``dsn``'s own credentials, so the server applies the same ownership rule the
    gate checked.  ``WITH (FORCE)`` ends any leftover connection first, so
    cleanup is not defeated by a stray handle.  Requires PostgreSQL 13+; this
    project targets 16.
    """
    assert_disposal_authorized(dsn, proof=proof)
    name = target_name(dsn)
    psql_value(
        dsn,
        f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)',
        database="postgres",
    )
    # The database is gone, so its lifecycle closes and the proof becomes dead.
    release_database_proof(
        proof,
        operation="the integration fixture (it drops the database it created)",
    )


def _create_database(dsn: str, name: str) -> None:
    """Create ``name`` as ``dsn``'s role, after the server-bound authority allows it.

    The application database's name remains prohibited independently, and an
    existing name is never adopted.
    """
    _central_assert_creation_authorized(
        _with_database(dsn, name),
        operation="creating an integration database",
        application_url=application_database_url(),
    )
    application_name = database_identity(application_database_url())[2]
    if not name or name.casefold() == application_name.casefold():
        raise RuntimeError(
            f"Refusing to create {name!r}: it is empty or the application database's name."
        )
    # CREATE DATABASE cannot run from inside the database being created.
    psql_value(dsn, f'CREATE DATABASE "{name}"', database="postgres")


# ---------------------------------------------------------------------------
# Schema provisioning
# ---------------------------------------------------------------------------


def _alembic_env(dsn: str) -> dict:
    """A child-process environment pinned to ``dsn``.

    ``migrations/env.py`` resolves its URL from settings, and a real environment
    variable outranks ``backend/.env``; passing it through the subprocess's own
    environment is therefore what aims Alembic at the isolated database.  This
    process's environment is left untouched.

    The URL is normalised to the **async** driver the application actually uses.
    Without that, ``env.py`` takes its synchronous branch, which imports
    ``psycopg2`` — a package this project neither declares nor installs (found
    2026-10-24: ``alembic upgrade head`` on a freshly provisioned disposable
    database died with ``ModuleNotFoundError: No module named 'psycopg2'``).
    """
    env = dict(os.environ)
    env["DATABASE_URL"] = _async_dsn(dsn)
    return env


def _async_dsn(dsn: str) -> str:
    """``dsn`` with the ``postgresql+asyncpg`` driver, whatever it arrived as."""
    from sqlalchemy.engine import make_url

    url = make_url(dsn)
    return url.set(drivername="postgresql+asyncpg").render_as_string(
        hide_password=False
    )


def alembic_head() -> str:
    """The head revision of the migration chain, read from the real CLI."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        timeout=180,
    )
    heads = [
        match.group(1)
        for line in result.stdout.splitlines()
        if (match := _HEAD_LINE.match(line.strip()))
    ]
    if result.returncode != 0 or len(heads) != 1:
        raise RuntimeError(
            "could not determine a single alembic head "
            f"(exit {result.returncode}, heads={heads}):\n{result.stderr.strip()[:400]}"
        )
    return heads[0]


def migrate_to_head(dsn: str) -> None:
    """Bring the isolated database to ``head`` using the normal migration path."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=_alembic_env(dsn),
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed (exit {result.returncode}) on the "
            f"isolated database:\n{result.stdout.strip()[-600:]}\n"
            f"{result.stderr.strip()[-600:]}"
        )


def inspect_schema(dsn: str) -> dict:
    """Real database facts about the isolated target: revision, vector, tables.

    Deliberately synchronous.  Provisioning runs from a fixture, and creating or
    closing an event loop there disturbs the loop pytest-asyncio manages for the
    tests that follow it — so this reads the catalogs through ``psql`` instead of
    standing up an async engine of its own.
    """
    return {
        "revision": psql_value(dsn, "SELECT version_num FROM alembic_version"),
        "vector": psql_value(
            dsn, "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        ),
        "tables": set(
            filter(
                None,
                psql_value(
                    dsn,
                    "SELECT string_agg(tablename, ',') FROM pg_tables "
                    "WHERE schemaname = 'public'",
                ).split(","),
            )
        ),
    }


def verify_schema(dsn: str, *, expected_revision: str) -> dict:
    """Assert the isolated database really is migrated PostgreSQL + pgvector.

    Raises rather than skipping: a reachable-but-unmigrated database would let
    the validation run against an empty schema and report meaningless results.
    """
    report = inspect_schema(dsn)
    report["expected_revision"] = expected_revision

    if report["revision"] != expected_revision:
        raise RuntimeError(
            f"isolated database is at revision {report['revision']!r}, "
            f"expected {expected_revision!r}"
        )
    if not report["vector"]:
        raise RuntimeError(
            "pgvector is not installed in the isolated database "
            "(the validation needs real vector columns)"
        )

    missing = sorted(REQUIRED_TABLES - report["tables"])
    if missing:
        raise RuntimeError(f"isolated database is missing tables: {missing}")

    return report


# ---------------------------------------------------------------------------
# Lifecycle entry points
# ---------------------------------------------------------------------------


#: Flag telling the validation module to use an already-provisioned database
#: instead of provisioning one itself (standalone runs against a database that
#: was set up by the caller).
USE_PROVISIONED_DATABASE_FLAG = "--use-provisioned-database"

# NOTE: the validation no longer runs in a child process.  It used to, because
# ``tests/conftest.py`` monkey-patched the production ORM column types in place
# for SQLite; the validation needs the genuine PostgreSQL metadata and the rest
# of the suite needed the patched one, so the two could not share a process.
# SQLite compatibility now lives in dialect-scoped rules installed on the SQLite
# test engine, so the validation runs in-process and this helper is gone.


@contextmanager
def provisioned_integration_database():
    """Create, migrate, verify and drop a database this run owns.

    Provisioning is authorized by the server: the role in the target DSN must
    have ``CREATEDB``, must not be a superuser or role creator, and must be
    unable to reach the application database.  ``dsn`` is never the application
    database, and an existing name is refused rather than adopted.
    """
    dsn = assert_isolated_target()
    # The create gate runs before any socket, subprocess or SQL: it cannot pass
    # on a URL alone, and it refuses a role the server cannot be shown to bound.
    _central_assert_creation_authorized(
        dsn,
        operation="provisioning an integration database",
        application_url=application_database_url(),
    )
    name = target_name(dsn)
    identity = database_identity(dsn)
    application = database_identity(application_database_url())

    print(f"[integration-db] application database : {application}")
    print(f"[integration-db] integration database : {identity}")

    if not postgres_available():
        raise RuntimeError(
            f"PostgreSQL is not reachable at {identity[0]}:{identity[1]}; "
            "the integration database cannot be provisioned"
        )

    # Creation authorization, now with the server's own answer about whether the
    # name is free: an existing database is refused rather than adopted.
    _central_assert_creation_authorized(
        dsn,
        operation="the integration fixture (it creates the database)",
        application_url=application_database_url(),
        database_exists=database_exists(name, dsn=dsn),
    )
    _create_database(dsn, name)
    # Only now does this run hold evidence that it created ``name``.
    proof = record_created_database(dsn)
    try:
        head = alembic_head()
        migrate_to_head(dsn)
        report = verify_schema(dsn, expected_revision=head)
        print(
            f"[integration-db] provisioned {name}: "
            f"revision={report['revision']} pgvector={report['vector']} "
            f"tables={len(report['tables'])}"
        )
        yield ProvisionedDatabase(dsn, proof)
    finally:
        _drop_database(dsn, proof)
        print(f"[integration-db] dropped {name}")


try:  # pragma: no cover - pytest is present in every supported environment
    import pytest
except Exception:  # pragma: no cover
    pytest = None

if pytest is not None:  # pragma: no cover - exercised by the test module

    @pytest.fixture(scope="module")
    def isolated_database():
        """Module-scoped isolated database: provision, migrate, drop.  Yields a ProvisionedDatabase."""
        # Authorization must refuse before require_postgres can open a socket.
        dsn = assert_isolated_target()
        _central_assert_creation_authorized(
            dsn,
            operation="the isolated database fixture",
            application_url=application_database_url(),
        )
        require_postgres()
        with provisioned_integration_database() as provisioned:
            yield provisioned
