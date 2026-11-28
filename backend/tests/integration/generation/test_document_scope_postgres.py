"""Real PostgreSQL dense/FTS scope filters over synthetic read-only CTEs."""
import json
import os
import subprocess
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.dialects import postgresql
from chat import rag

pytestmark = pytest.mark.skipif(not os.environ.get("DOCUMIND_TEST_POSTGRES_CONTAINER"), reason="Opt-in PostgreSQL container")

@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["dense", "lexical"])
async def test_scope_and_owner_are_filtered_before_ranking_limit(monkeypatch, kind):
    owner, other, selected, unselected, foreign = [str(UUID(int=i)) for i in range(1, 6)]
    monkeypatch.setattr(rag, "embed_query", lambda query: [1., 0., 0.])
    monkeypatch.setattr(rag, "compatible_embedding_labels", lambda: ("test-model",))
    execute = AsyncMock(return_value=SimpleNamespace(fetchall=lambda: []))
    class DB:
        @asynccontextmanager
        async def begin_nested(self):
            yield
    db = DB()
    db.execute = execute
    if kind == "dense":
        await rag.retrieve_chunks(db, owner, "calibration", top_k=1, document_ids=[selected, foreign])
    else:
        monkeypatch.setattr(rag, "retrieve_chunks", AsyncMock(return_value=[]))
        await rag.retrieve_hybrid_chunks(db, owner, "calibration", top_k=1, document_ids=[selected, foreign])
    query, params = execute.await_args.args
    params = dict(params)
    params["document_ids"] = "{" + ",".join(params["document_ids"]) + "}"
    if "embedding_models" in params:
        params["embedding_models"] = "{test-model}"
    if "candidate_k" in params:
        params["candidate_k"] = 1
    documents = [dict(id=selected, user_id=owner, name="selected.pdf", embedding_status="ready", embedding_model="test-model"),
                 dict(id=unselected, user_id=owner, name="unselected.pdf", embedding_status="ready", embedding_model="test-model"),
                 dict(id=foreign, user_id=other, name="private.pdf", embedding_status="ready", embedding_model="test-model")]
    chunks = [dict(id=str(UUID(int=100+i)), document_id=doc, content=content, embedding=embedding,
                   page=1, heading_path=[], section=None, element_type="paragraph", token_count=5, chunker_version="structure-v2")
              for i, (doc, content, embedding) in enumerate([
                  (selected, "Sensor calibration is required.", "[0.1,0.9,0]"),
                  (unselected, "calibration calibration calibration", "[1,0,0]"),
                  (foreign, "calibration calibration calibration", "[1,0,0]")])]
    prefix = """WITH documents AS (
       SELECT * FROM jsonb_to_recordset(CAST(:docs AS jsonb)) AS d(id uuid,user_id uuid,name text,embedding_status text,embedding_model text)
    ), document_chunks AS (
       SELECT id,document_id,content,embedding::vector AS embedding,page,heading_path,section,element_type,token_count,chunker_version
       FROM jsonb_to_recordset(CAST(:chunks AS jsonb)) AS c(id uuid,document_id uuid,content text,embedding text,page integer,heading_path jsonb,section text,element_type text,token_count integer,chunker_version text)
    ) """
    statement = text(prefix + str(query)).bindparams(docs=json.dumps(documents), chunks=json.dumps(chunks), **params)
    dialect = postgresql.dialect()
    dialect._backslash_escapes = False
    sql = str(statement.compile(dialect=dialect, compile_kwargs={"literal_binds": True}))
    sql = "BEGIN READ ONLY; SELECT jsonb_agg(row_to_json(r)) FROM (" + sql + ") r; ROLLBACK;"
    result = subprocess.run(["docker", "exec", "-i", os.environ["DOCUMIND_TEST_POSTGRES_CONTAINER"],
        "psql", "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-U", "documind", "-d", "documind"],
        input=sql, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout.strip())
    assert len(output) == 1
    assert output[0]["document_id"] == selected
    assert output[0]["content"] == "Sensor calibration is required."
