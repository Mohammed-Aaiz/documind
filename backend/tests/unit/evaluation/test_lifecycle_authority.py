"""Verdict rules of the connection-bound lifecycle authority.

The probe (the only code that opens a connection) is replaced, so these tests
are database-free: what is under test is the decision the module makes from the
server's answer, and the refusal it produces from every unverifiable state.
"""

from __future__ import annotations

import pytest

from evaluation import lifecycle_authority as la

ISOLATED = "postgresql+asyncpg://documind_eval:eval-secret@localhost:55433/documind_integration"
APPLICATION_DB = "documind"

LEAST_PRIVILEGED = {
    "database": "postgres",
    "role": "documind_eval",
    "is_super": False,
    "is_createrole": False,
    "is_createdb": True,
    "can_reach_application": False,
    "owner": "documind_eval",
}


def _with_probe(monkeypatch, **overrides):
    """Install a probe that answers with ``LEAST_PRIVILEGED`` plus ``overrides``."""
    facts = dict(LEAST_PRIVILEGED)
    facts.update(overrides)
    seen: list[str] = []

    def _probe(dsn, application_database, target_database):
        seen.append(dsn)
        return dict(facts)

    monkeypatch.setattr(la, "_probe", _probe)
    return seen


def _verdict(monkeypatch, capability, **overrides):
    # A ``use`` probe runs inside the target, so the session is there by default.
    if capability == la.USE:
        overrides.setdefault("database", "documind_integration")
    seen = _with_probe(monkeypatch, **overrides)
    verdict = la.lifecycle_authority(
        ISOLATED,
        application_database=APPLICATION_DB,
        operation="test",
        capability=capability,
    )
    return verdict, seen


# ---------------------------------------------------------------------------
# Fail closed
# ---------------------------------------------------------------------------


def test_an_unreachable_server_refuses_every_capability(monkeypatch):
    def _down(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(la, "_probe", _down)
    for capability in (la.CREATE, la.DROP, la.USE):
        verdict = la.lifecycle_authority(
            ISOLATED,
            application_database=APPLICATION_DB,
            operation="test",
            capability=capability,
        )
        assert verdict.authorized is False
        assert "no connection-bound authority could be established" in verdict.reason
        assert "TimeoutError" in verdict.reason


def test_an_empty_probe_answer_refuses(monkeypatch):
    monkeypatch.setattr(la, "_probe", lambda *a, **k: {})
    verdict = la.lifecycle_authority(
        ISOLATED,
        application_database=APPLICATION_DB,
        operation="test",
        capability=la.DROP,
    )
    assert verdict.authorized is False
    assert "returned no identity" in verdict.reason


def test_an_unknown_capability_is_refused_without_a_probe(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(la, "_probe", lambda *a, **k: calls.append(a) or {})
    verdict = la.lifecycle_authority(
        ISOLATED,
        application_database=APPLICATION_DB,
        operation="test",
        capability="destroy-everything",
    )
    assert verdict.authorized is False
    assert calls == []


def test_a_use_probe_without_a_database_name_is_refused_without_a_probe(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(la, "_probe", lambda *a, **k: calls.append(a) or {})
    verdict = la.lifecycle_authority(
        "postgresql+asyncpg://documind_eval:eval-secret@localhost:55433/",
        application_database=APPLICATION_DB,
        operation="test",
        capability=la.USE,
    )
    assert verdict.authorized is False
    assert calls == []


# ---------------------------------------------------------------------------
# Privilege rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("capability", [la.CREATE, la.DROP, la.USE])
def test_a_superuser_is_always_refused(monkeypatch, capability):
    verdict, _ = _verdict(monkeypatch, capability, is_super=True)
    assert verdict.authorized is False
    assert "is a superuser" in verdict.reason


@pytest.mark.parametrize("capability", [la.CREATE, la.DROP, la.USE])
def test_a_role_creator_is_always_refused(monkeypatch, capability):
    verdict, _ = _verdict(monkeypatch, capability, is_createrole=True)
    assert verdict.authorized is False
    assert "can create roles" in verdict.reason


@pytest.mark.parametrize("capability", [la.CREATE, la.DROP, la.USE])
def test_a_role_that_can_reach_the_application_database_is_refused(monkeypatch, capability):
    verdict, _ = _verdict(monkeypatch, capability, can_reach_application=True)
    assert verdict.authorized is False
    assert "can connect to the application database" in verdict.reason
    # The message names a database, never a credential.
    assert "eval-secret" not in verdict.reason


def test_create_needs_createdb(monkeypatch):
    verdict, _ = _verdict(monkeypatch, la.CREATE, is_createdb=False)
    assert verdict.authorized is False
    assert "lacks CREATEDB" in verdict.reason


def test_create_is_authorized_for_a_bounded_createdb_role(monkeypatch):
    verdict, _ = _verdict(monkeypatch, la.CREATE)
    assert verdict.authorized is True
    assert verdict.role == "documind_eval"
    assert verdict.database == "documind_integration"


def test_drop_refuses_a_database_that_does_not_exist(monkeypatch):
    verdict, _ = _verdict(monkeypatch, la.DROP, owner=None)
    assert verdict.authorized is False
    assert "does not exist" in verdict.reason


def test_drop_refuses_a_database_owned_by_someone_else(monkeypatch):
    verdict, _ = _verdict(monkeypatch, la.DROP, owner="postgres")
    assert verdict.authorized is False
    assert "does not own" in verdict.reason


@pytest.mark.parametrize("capability", [la.DROP, la.USE])
def test_ownership_authorizes_drop_and_use(monkeypatch, capability):
    verdict, _ = _verdict(monkeypatch, capability, database="documind_integration")
    assert verdict.authorized is True


def test_use_refuses_a_session_connected_elsewhere(monkeypatch):
    verdict, _ = _verdict(monkeypatch, la.USE, database="postgres")
    assert verdict.authorized is False
    assert "its identity cannot be proven" in verdict.reason


# ---------------------------------------------------------------------------
# Probe targeting: create/drop run outside the target, use runs inside it
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("capability", [la.CREATE, la.DROP])
def test_create_and_drop_probe_the_maintenance_database(monkeypatch, capability):
    _, seen = _verdict(monkeypatch, capability)
    assert len(seen) == 1
    assert seen[0].endswith(f"/{la.MAINTENANCE_DATABASE}")
    assert seen[0].startswith("postgresql://")  # driver suffix removed


def test_use_probes_the_target_database(monkeypatch):
    _, seen = _verdict(monkeypatch, la.USE)
    assert len(seen) == 1
    assert seen[0].endswith("/documind_integration")
    assert seen[0].startswith("postgresql://")


def test_the_capability_and_operation_are_reported_back(monkeypatch):
    verdict, _ = _verdict(monkeypatch, la.DROP)
    assert verdict.capability == la.DROP
    assert verdict.operation == "test"
