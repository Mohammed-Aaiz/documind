"""Upload limits and safe duplicate retry dispatch, without filesystem writes."""
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from documents import routes


@pytest.mark.asyncio
async def test_oversized_upload_reads_only_limit_plus_one(monkeypatch):
    monkeypatch.setattr(routes, "settings", SimpleNamespace(max_upload_bytes=8, max_upload_size_mb=1))
    file = SimpleNamespace(read=AsyncMock(return_value=b"123456789"), filename="large.txt")
    db = SimpleNamespace(execute=AsyncMock())
    with pytest.raises(HTTPException) as exc:
        await routes.upload_document(file, SimpleNamespace(id=uuid4()), db)
    assert exc.value.status_code == 413
    file.read.assert_awaited_once_with(9)
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["error", "processing"])
async def test_duplicate_retry_uses_transactional_reprocess(monkeypatch, status):
    user = SimpleNamespace(id=uuid4())
    doc = SimpleNamespace(id=uuid4(), status=status, processing_started_at=None)
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: doc)))
    file = SimpleNamespace(read=AsyncMock(return_value=b"A valid plain text document."), filename="retry.txt")
    expected = object()
    safe_retry = AsyncMock(return_value=expected)
    direct_ingestion = AsyncMock(side_effect=AssertionError("Must use transactional replacement"))
    monkeypatch.setattr(routes, "reprocess_document", safe_retry)
    monkeypatch.setattr(routes, "_process_document", direct_ingestion)
    assert await routes.upload_document(file, user, db) is expected
    safe_retry.assert_awaited_once_with(doc.id, user, db)
    direct_ingestion.assert_not_awaited()
