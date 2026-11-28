"""SQLite tests must never write through the application's configured upload root."""
from pathlib import Path
import uuid
import pytest


def _assert_writer_isolated(isolated_upload_storage):
    from config import get_settings
    from documents import routes
    from storage import file_store
    root = isolated_upload_storage.resolve()
    assert get_settings().upload_path.resolve() == root
    assert routes.settings.upload_path.resolve() == root
    assert file_store.settings.upload_path.resolve() == root
    destination = file_store.save_upload(b"isolated fixture payload", "fixture.txt", str(uuid.uuid4()))
    assert destination.resolve().is_relative_to(root)
    assert destination.read_bytes() == b"isolated fixture payload"


@pytest.mark.asyncio
async def test_sqlite_app_redirects_real_file_writer(app, isolated_upload_storage):
    _assert_writer_isolated(isolated_upload_storage)


@pytest.mark.asyncio
async def test_sqlite_session_redirects_real_file_writer(db_session, isolated_upload_storage):
    _assert_writer_isolated(isolated_upload_storage)
