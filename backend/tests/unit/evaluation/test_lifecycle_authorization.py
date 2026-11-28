"""Gate behaviour under the connection-bound lifecycle authority.

These tests are database-free.  They never open a socket, a subprocess or a
server session: the authority's *probe* is the only place a connection is made,
and it is replaced here, so what is exercised is the gate's own decision
procedure around it.

Two properties are tested, and they are different:

* **Fail-closed.**  When no connection can be verified (probe raises, or returns
  no identity) every create, drop and row-cleanup gate refuses.  A URL, an
  environment variable, a database name, an "it does not exist" claim and a
  Python proof object authorize nothing.
* **No caller-side shortcut.**  The gate's URL and name rules run first and
  refuse without consulting the probe at all; ``proof`` is carried, never
  consulted.  A verdict from the probe is the *only* thing that can authorize,
  and it is re-obtained on every call.

The verdict rules themselves (superuser, CREATEDB, ownership, reachability) are
tested in ``test_lifecycle_authority.py``.
"""

from __future__ import annotations

import ast
from pathlib import Path
import socket
import subprocess

import pytest
from sqlalchemy.engine import make_url

from evaluation import isolation
from evaluation import lifecycle_authority as authority_module
from tests.fixtures import integration_db as idb

APPLICATION = "postgresql+asyncpg://documind:app-secret@localhost:55433/documind"
ISOLATED = "postgresql+asyncpg://documind:eval-secret@localhost:55433/documind_integration"
OTHER = "postgresql+asyncpg://documind:eval-secret@localhost:55433/documind_other"

_DESTRUCTIVE_PRIMITIVES = (
    "postgres_available",
    "database_exists",
    "_create_database",
    "_drop_database",
    "provisioned_integration_database",
    "alembic_head",
    "migrate_to_head",
)


def _forbidden(*args, **kwargs):
    raise AssertionError("database, subprocess or socket call attempted by a database-free test")


@pytest.fixture(autouse=True)
def _no_io(monkeypatch):
    """Keep the suite offline and make the probe fail closed unless a test says otherwise."""
    monkeypatch.delenv(idb.INTEGRATION_DATABASE_URL_ENV, raising=False)
    monkeypatch.setattr(idb, "application_database_url", lambda: APPLICATION)
    for name in _DESTRUCTIVE_PRIMITIVES:
        monkeypatch.setattr(idb, name, _forbidden, raising=False)
    monkeypatch.setattr(idb, "psql_value", _forbidden)
    monkeypatch.setattr(subprocess, "run", _forbidden)
    monkeypatch.setattr(socket, "create_connection", _forbidden)
    monkeypatch.setattr(isolation, "application_database_url", lambda **kw: APPLICATION)

    def _no_connection(*args, **kwargs):
        raise ConnectionRefusedError("no server in a database-free test")

    monkeypatch.setattr(authority_module, "_probe", _no_connection)


def _raises(match, callable_, *args, **kwargs):
    with pytest.raises(isolation.UnsafeEvaluationTarget, match=match):
        callable_(*args, **kwargs)


def _source_body(path, name):
    text = path.read_text(encoding="utf-8")
    node = next(n for n in ast.walk(ast.parse(text))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    return ast.get_source_segment(text, node)


def _constructed_proof(dsn=ISOLATED, lifecycle="caller-lifecycle"):
    return isolation.DisposalProof(isolation.database_identity(dsn), object(), lifecycle)


# ---------------------------------------------------------------------------
# No verifiable connection: every gate refuses
# ---------------------------------------------------------------------------


def test_creation_refuses_when_no_connection_can_be_verified():
    _raises(
        "missing enforceable create authorization",
        isolation.assert_creation_authorized,
        ISOLATED,
        operation="test create",
        application_url=APPLICATION,
        database_exists=False,
    )


def test_creation_refuses_an_existing_name_before_any_probe(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(authority_module, "_probe", lambda *a, **k: calls.append(a) or {})
    _raises(
        "already exists",
        isolation.assert_creation_authorized,
        ISOLATED,
        operation="test create",
        application_url=APPLICATION,
        database_exists=True,
    )
    assert calls == []


def test_creation_refuses_the_application_database_before_any_probe(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(authority_module, "_probe", lambda *a, **k: calls.append(a) or {})
    _raises(
        "shares the database name",
        isolation.assert_creation_authorized,
        APPLICATION,
        operation="test create",
        application_url=APPLICATION,
        database_exists=False,
    )
    assert calls == []


@pytest.mark.parametrize("proof", [None, _constructed_proof(), _constructed_proof(OTHER)])
def test_disposal_refuses_without_a_verified_connection(proof):
    _raises(
        "no enforceable disposal boundary",
        isolation.assert_disposal_authorized,
        ISOLATED,
        operation="test drop",
        application_url=APPLICATION,
        proof=proof,
    )


@pytest.mark.parametrize("proof", [None, _constructed_proof(), _constructed_proof(OTHER)])
def test_row_cleanup_refuses_without_a_verified_connection(proof):
    _raises(
        "no enforceable disposal boundary",
        isolation.assert_row_cleanup_authorized,
        ISOLATED,
        operation="test cleanup",
        application_url=APPLICATION,
        proof=proof,
    )


def test_the_refusal_names_the_boundary_that_could_not_be_established():
    with pytest.raises(isolation.UnsafeEvaluationTarget) as raised:
        isolation.assert_disposal_authorized(
            ISOLATED, operation="test drop", application_url=APPLICATION
        )
    message = str(raised.value)
    assert "no connection-bound authority could be established" in message
    assert "ConnectionRefusedError" in message
    # The refusal never echoes a credential.
    assert "eval-secret" not in message


def test_row_cleanup_refuses_the_application_database_without_a_probe(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(authority_module, "_probe", lambda *a, **k: calls.append(a) or {})
    _raises(
        "never cleaned up",
        isolation.assert_row_cleanup_authorized,
        APPLICATION,
        operation="test cleanup",
        application_url=APPLICATION,
        proof=_constructed_proof(APPLICATION),
    )
    assert calls == []


def test_configuration_changes_never_enable_a_lifecycle(monkeypatch):
    monkeypatch.setenv(idb.INTEGRATION_DATABASE_URL_ENV, OTHER)
    monkeypatch.setenv("DATABASE_URL", OTHER)
    monkeypatch.setenv("DOCUMIND_INTEGRATION_DISPOSABLE_DATABASE", "documind_other")
    for dsn in (ISOLATED, OTHER):
        _raises(
            "no enforceable disposal boundary", isolation.assert_row_cleanup_authorized,
            dsn, operation="cleanup", application_url=APPLICATION,
            proof=_constructed_proof(),
        )


# ---------------------------------------------------------------------------
# A server verdict is the only authorization, and a proof is never one
# ---------------------------------------------------------------------------


def _verified(monkeypatch, **overrides):
    """Replace the probe with a server answer for a least-privileged role."""
    facts = {
        "database": "postgres",
        "role": "documind_eval",
        "is_super": False,
        "is_createrole": False,
        "is_createdb": True,
        "can_reach_application": False,
        "owner": "documind_eval",
    }
    facts.update(overrides)

    def _probe(dsn, application_database, target_database):
        return dict(facts)

    monkeypatch.setattr(authority_module, "_probe", _probe)
    return facts


def test_a_verified_least_privileged_connection_authorizes_a_drop(monkeypatch):
    _verified(monkeypatch)
    identity = isolation.assert_disposal_authorized(
        ISOLATED, operation="test drop", application_url=APPLICATION
    )
    assert identity == isolation.database_identity(ISOLATED)


def test_authorization_is_not_required_to_carry_a_proof(monkeypatch):
    _verified(monkeypatch)
    for proof in (None, _constructed_proof(), _constructed_proof(OTHER)):
        isolation.assert_disposal_authorized(
            ISOLATED, operation="test drop", application_url=APPLICATION, proof=proof
        )


def test_record_created_database_is_bookkeeping_and_authorizes_nothing():
    proof = isolation.record_created_database(ISOLATED)
    assert proof.identity == isolation.database_identity(ISOLATED)
    # With no verified connection the gate still refuses, proof in hand.
    _raises(
        "no enforceable disposal boundary",
        isolation.assert_disposal_authorized,
        ISOLATED,
        operation="test drop",
        application_url=APPLICATION,
        proof=proof,
    )


def test_a_constructed_proof_cannot_overturn_a_server_refusal(monkeypatch):
    _verified(monkeypatch, is_super=True)
    _raises(
        "is a superuser",
        isolation.assert_disposal_authorized,
        ISOLATED,
        operation="test drop",
        application_url=APPLICATION,
        proof=_constructed_proof(),
    )


def test_releasing_a_proof_grants_nothing_back(monkeypatch):
    proof = _constructed_proof()
    isolation.release_database_proof(proof, operation="test release")
    _raises(
        "no enforceable disposal boundary",
        isolation.assert_row_cleanup_authorized,
        ISOLATED,
        operation="test cleanup",
        application_url=APPLICATION,
        proof=proof,
    )


def test_row_cleanup_authorizes_only_the_database_the_session_is_in(monkeypatch):
    _verified(monkeypatch, database="postgres")  # session is elsewhere
    _raises(
        "its identity cannot be proven",
        isolation.assert_row_cleanup_authorized,
        ISOLATED,
        operation="test cleanup",
        application_url=APPLICATION,
    )


def test_row_cleanup_authorizes_a_verified_session_in_the_target(monkeypatch):
    _verified(monkeypatch, database="documind_integration")
    identity = isolation.assert_row_cleanup_authorized(
        ISOLATED, operation="test cleanup", application_url=APPLICATION
    )
    assert identity == isolation.database_identity(ISOLATED)


# ---------------------------------------------------------------------------
# Engine binding: the engine must target the database the gate approved
# ---------------------------------------------------------------------------


def test_matching_engine_is_checked_against_the_same_rules(monkeypatch):
    engine = make_url(ISOLATED).set(drivername="postgresql+asyncpg")
    from types import SimpleNamespace

    resource = SimpleNamespace(url=engine)
    _raises(
        "no enforceable disposal boundary", isolation.assert_engine_bound_to_proof,
        resource, ISOLATED, operation="test cleanup", application_url=APPLICATION,
    )


def test_engine_for_a_different_database_is_refused_before_authorization(monkeypatch):
    from types import SimpleNamespace

    _verified(monkeypatch)
    resource = SimpleNamespace(url=make_url(OTHER).set(drivername="postgresql+asyncpg"))
    with pytest.raises(isolation.UnsafeEvaluationTarget, match="different target"):
        isolation.assert_engine_bound_to_proof(
            resource, ISOLATED, operation="test cleanup", application_url=APPLICATION
        )


def test_a_matching_engine_on_a_verified_target_is_authorized(monkeypatch):
    from types import SimpleNamespace

    _verified(monkeypatch, database="documind_integration")
    resource = SimpleNamespace(url=make_url(ISOLATED).set(drivername="postgresql+asyncpg"))
    isolation.assert_engine_bound_to_proof(
        resource, ISOLATED, operation="test cleanup", application_url=APPLICATION
    )


# ---------------------------------------------------------------------------
# Fixture-level delegation and operation ordering
# ---------------------------------------------------------------------------


def test_fixture_drop_gate_precedes_sql_from_source_only():
    body = _source_body(Path(idb.__file__), "_drop_database")
    assert body.index("assert_disposal_authorized(dsn, proof=proof)") < body.index("psql_value(")


def test_fixture_row_cleanup_delegates_to_the_same_gate(monkeypatch):
    _raises(
        "no enforceable disposal boundary",
        idb.assert_row_cleanup_authorized, ISOLATED, proof=_constructed_proof(),
    )
    _verified(monkeypatch, database="documind_integration")
    idb.assert_row_cleanup_authorized(ISOLATED, proof=None)


def test_provisioning_creation_gate_precedes_database_and_socket_io():
    body = _source_body(Path(idb.__file__), "provisioned_integration_database")
    assert body.index("assert_isolated_target()") < body.index("_central_assert_creation_authorized(")
    assert body.index("_central_assert_creation_authorized(") < body.index("postgres_available()")
    assert body.index("_central_assert_creation_authorized(") < body.index(
        "database_exists(name, dsn=dsn)"
    )


def test_create_primitive_requires_authority_before_sql():
    body = _source_body(Path(idb.__file__), "_create_database")
    assert body.index("_central_assert_creation_authorized(") < body.index("psql_value(")
    # The DDL must run on the verified role's own credentials.
    assert "psql_value(dsn," in body


def test_isolated_fixture_requires_authority_before_reachability_probe():
    body = _source_body(Path(idb.__file__), "isolated_database")
    assert body.index("_central_assert_creation_authorized(") < body.index("require_postgres()")


def test_run_full_validation_guard_precedes_imports_engine_and_sessions():
    path = Path(idb.__file__).parents[1] / "integration/rag/test_real_e2e_validation.py"
    body = _source_body(path, "run_full_validation")
    assert body.index("assert_row_cleanup_authorized(") < body.index("from sqlalchemy")
    assert body.index("assert_engine_bound_to_proof(") < body.index("async with session_factory()")
    assert body.index("async with session_factory()") < body.index("DELETE FROM")
