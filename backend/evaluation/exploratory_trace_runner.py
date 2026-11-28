"""Private exploratory replay, only against a separately provisioned evaluation DB.

This is not a capture of prior UI runs. See ``--help`` and the accompanying
README. Never pass credentials on the command line or print trace contents.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path

QUESTIONS = (
    ("sequence", ("Explain Vertical Axis Wind Turbines (VAWT) with a neat diagram.", "what is kestrel field")),
    ("control", ("what is kestrel field",)),
    ("otec", ("what is ocean thermal energy conversion and explain its types.",)),
    ("calibration", ("For the Kestrel platform, what reference is used to calibrate the frame and which power rail supplies the IMU?",)),
)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path, help="new private JSON file, containing document text and prompts")
    p.add_argument("--source-hash", required=True, action="append", help="expected source SHA256; supply exactly three distinct hashes")
    return p


def validate_args(args):
    hashes = [value.lower() for value in args.source_hash]
    if len(set(hashes)) != 3 or len(hashes) != 3 or any(len(s) != 64 or any(c not in "0123456789abcdef" for c in s) for s in hashes):
        raise ValueError("exactly three distinct SHA256 hashes are required")
    if not args.output.is_absolute() or not args.output.parent.is_dir():
        raise ValueError("output must be an absolute path in an existing private directory")
    output = args.output.resolve()
    repo_root = Path(__file__).resolve().parents[2]
    if output == repo_root or repo_root in output.parents:
        raise ValueError("output must be outside the workspace")
    if output.exists():
        raise FileExistsError("output already exists")
    target = os.environ.get("DOCUMIND_INTEGRATION_DATABASE_URL", "")
    application = os.environ.get("DOCUMIND_APPLICATION_DATABASE_URL", "")
    if not target or not application:
        raise ValueError("both isolated and actual application database URLs must be set in the environment")
    return hashes, target, application


def write_new(path, payload):
    # Exclusive creation: never overwrite an existing run. File permissions and
    # safe storage are the operator's responsibility, particularly on Windows.
    with path.open("x", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, default=str)


async def capture(args, hashes, target, application):
    # Validate the caller's asserted actual app target independently before any
    # writes. This refuses roles able to connect to the app DB, superusers and
    # unowned evaluation DBs. Caller must provide the *actual* app URL.
    from evaluation.isolation import assert_row_cleanup_authorized
    await asyncio.to_thread(assert_row_cleanup_authorized, target, operation="exploratory trace replay", application_url=application)

    import main  # register the same model mappings, no application startup
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from storage.database import _asyncpg_engine_args
    from documents.models import Document, DocumentChunk
    from chat.models import ChatSession
    from generation.diagnostic_capture import capture_into
    from orchestration.service import stream_with_memory
    from config import get_settings

    url, options = _asyncpg_engine_args(target)
    engine = create_async_engine(url, connect_args=options)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    settings = get_settings()
    manifest = {"kind": "private_exploratory_isolated_replay", "not_prior_ui_capture": True,
                "run_status": "incomplete",
                "started_at": datetime.now(timezone.utc).isoformat(), "source_hashes": hashes,
                "settings": {"answer_provider": settings.answer_provider, "groq_model": settings.groq_model,
                             "groq_context_tokens": settings.groq_context_tokens,
                             "conversation_history_limit": settings.conversation_history_limit,
                             "workspace": "student", "task": "answer", "marks": 10, "top_k": 5},
                "code_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (
                    Path("orchestration/service.py"), Path("generation/service.py"),
                    Path("generation/reranking.py"), Path("generation/diagnostic_capture.py"),
                    Path("generation/provider_prompt.py"), Path("generation/providers.py"),
                    Path("generation/topic_context.py"))},
                "limitations": ["No provenance comparison against the running server is implied.",
                                "Graph, spatial and database index identity are not fingerprinted here.",
                                "Provider output and availability can vary between runs."], "cases": []}
    try:
        async with sessions() as db:
            docs = (await db.execute(select(Document).where(Document.content_hash.in_(hashes)))).scalars().all()
            if len(docs) != 3 or {d.content_hash.lower() for d in docs} != set(hashes) or len({d.user_id for d in docs}) != 1:
                raise ValueError("expected exactly three matching documents belonging to one user")
            user_id = docs[0].user_id
            all_docs = (await db.execute(select(Document).where(Document.user_id == user_id))).scalars().all()
            if len(all_docs) != 3 or any(d.status != "ready" for d in all_docs):
                raise ValueError("the isolated owner must have exactly the three ready documents")
            manifest["documents"] = [{"id": str(d.id), "name": d.name, "hash": d.content_hash,
                                      "status": d.status, "chunker_version": d.chunker_version,
                                      "parser_version": d.parser_version, "embedding_model": d.embedding_model,
                                      "chunk_count": d.chunk_count, "updated_at": str(d.updated_at)} for d in docs]
            chunks = (await db.execute(select(DocumentChunk).where(DocumentChunk.document_id.in_([d.id for d in docs]))
                       .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index, DocumentChunk.id))).scalars().all()
            chunk_data = [{"id": str(c.id), "document_id": str(c.document_id), "index": c.chunk_index,
                           "page": c.page, "content": c.content,
                           "embedding": c.embedding.tolist() if hasattr(c.embedding, "tolist") else c.embedding,
                           "heading_path": c.heading_path, "section": c.section, "element_type": c.element_type,
                           "chunker_version": c.chunker_version} for c in chunks]
            manifest["chunk_fingerprint_sha256"] = hashlib.sha256(json.dumps(chunk_data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            await db.rollback()

        for name, questions in QUESTIONS:
            case = {"case": name, "turns": []}
            manifest["cases"].append(case)
            async with sessions() as db:
                try:
                    sid = uuid.uuid4()
                    db.add(ChatSession(id=sid, user_id=user_id, workspace="student"))
                    await db.flush()
                    for question in questions:
                        events, final = [], None
                        turn = {"question": question, "events": events, "status": "incomplete"}
                        case["turns"].append(turn)
                        try:
                            with capture_into(events):
                                async for event in stream_with_memory(db, user_id=str(user_id), session_id=str(sid),
                                                                      question=question, top_k=5, answer_format=10,
                                                                      workspace="student", task="answer"):
                                    if event["event"] == "final":
                                        result = event["data"]
                                        final = asdict(result) if is_dataclass(result) else str(result)
                            turn.update(status="completed" if final is not None else "incomplete", final=final)
                        except Exception as exc:
                            turn["error_type"] = type(exc).__name__
                            break
                finally:
                    # The real conversation code writes sessions, turns and a
                    # reliability upsert; rollback the isolated transaction.
                    await db.rollback()
        manifest["run_status"] = ("completed" if all(t["status"] == "completed" for c in manifest["cases"]
                                   for t in c["turns"]) and len(manifest["cases"]) == len(QUESTIONS)
                                  and all(len(c["turns"]) == len(qs) for c, (_, qs) in zip(manifest["cases"], QUESTIONS))
                                  else "incomplete")
    except Exception as exc:
        manifest["error_type"] = type(exc).__name__
        raise
    finally:
        await engine.dispose()
        manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_new(args.output, manifest)
    return manifest["run_status"]


def main():
    args = parser().parse_args()
    try:
        hashes, target, application = validate_args(args)
        status = asyncio.run(capture(args, hashes, target, application))
    except Exception as exc:
        # Do not reveal DSNs, provider messages, document text or credentials.
        print(f"Replay refused or failed: {type(exc).__name__}")
        raise SystemExit(1) from None
    print(f"Private replay status: {status}; inspect the output and limitations.")
    if status != "completed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
