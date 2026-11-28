"""Refusal checks for the private exploratory replay entry point."""
from argparse import Namespace
from pathlib import Path

import pytest

from evaluation import exploratory_trace_runner as runner
from evaluation import isolation


VALID_HASHES = ["a" * 64, "b" * 64, "c" * 64]


def args(output, hashes=VALID_HASHES):
    return Namespace(output=output, source_hash=hashes)


def test_invalid_hash_is_refused_before_output_creation(tmp_path):
    output = tmp_path / "private.json"
    with pytest.raises(ValueError, match="three distinct SHA256"):
        runner.validate_args(args(output, ["bad", "b" * 64, "c" * 64]))
    assert not output.exists()


def test_workspace_output_is_refused_before_output_creation(monkeypatch):
    monkeypatch.setenv("DOCUMIND_INTEGRATION_DATABASE_URL", "test-evaluation-url")
    monkeypatch.setenv("DOCUMIND_APPLICATION_DATABASE_URL", "test-application-url")
    output = Path(runner.__file__).resolve().parent / "must-not-be-created-trace.json"
    assert not output.exists()
    with pytest.raises(ValueError, match="outside the workspace"):
        runner.validate_args(args(output))
    assert not output.exists()


@pytest.mark.parametrize("missing", ["DOCUMIND_INTEGRATION_DATABASE_URL", "DOCUMIND_APPLICATION_DATABASE_URL"])
def test_missing_database_configuration_refuses_before_output(monkeypatch, tmp_path, missing):
    monkeypatch.setenv("DOCUMIND_INTEGRATION_DATABASE_URL", "test-evaluation-url")
    monkeypatch.setenv("DOCUMIND_APPLICATION_DATABASE_URL", "test-application-url")
    monkeypatch.delenv(missing)
    output = tmp_path / "private.json"
    with pytest.raises(ValueError, match="database URLs must be set"):
        runner.validate_args(args(output))
    assert not output.exists()


@pytest.mark.asyncio
async def test_failed_database_authorization_does_not_open_output(monkeypatch, tmp_path):
    output = tmp_path / "private.json"
    calls = []

    def refuse(target, *, operation, application_url):
        calls.append((target, application_url, operation))
        raise PermissionError("refused")

    monkeypatch.setattr(isolation, "assert_row_cleanup_authorized", refuse)
    with pytest.raises(PermissionError):
        await runner.capture(args(output), VALID_HASHES, "test-evaluation-url", "test-application-url")
    assert calls == [("test-evaluation-url", "test-application-url", "exploratory trace replay")]
    assert not output.exists()
