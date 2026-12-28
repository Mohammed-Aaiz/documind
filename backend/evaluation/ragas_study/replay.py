"""Replay current source assembler on historical retrieved chunks, offline.

This is a component diagnostic, not current full-pipeline or baseline output.
"""
import argparse
import gzip
import json
import time
from pathlib import Path
from chat.rag import SourceChunk
from generation.source_answers import assemble_source_answer


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--capture', type=Path, required=True)
    p.add_argument('--dataset', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--question', action='append', required=True)
    p.add_argument('--system', action='append', required=True)
    args = p.parse_args()
    with gzip.open(args.capture, 'rt', encoding='utf-8') as f:
        captures = json.load(f)
    dataset = json.loads(args.dataset.read_text(encoding='utf-8'))
    questions = {q['id']: q for q in dataset['questions']}
    rows = []
    for record in captures['records']:
        if record['question_id'] not in args.question or record['system_id'] not in args.system:
            continue
        q = questions[record['question_id']]
        chunks = [SourceChunk(chunk_id=f"historical-excerpt-{i}", content=e['text'], score=0.0,
                   document_id=e['document_id'], document_name='College Physics (first edition)', page=e['page'])
                  for i, e in enumerate(record.get('excerpts', [])) if e.get('text')]
        started = time.perf_counter()
        row = {'question_id': q['id'], 'category': q['category'], 'answerability': q['answerability'],
               'question': q['question'], 'reference': q['reference_answer'], 'system': record['system_id'],
               'capture_kind': 'historical_retrieval_plus_current_assembler_component_replay',
               'annotation_status': q['status'], 'retrieved_contexts': [c.content for c in chunks],
               'retrieval_ms': None, 'response_ms': None, 'processing_ms': None, 'answer': None}
        try:
            assembled = assemble_source_answer(q['question'], chunks, record['marks'])
            row.update(answer=assembled.answer, assembly_ms=round((time.perf_counter() - started) * 1000, 2), status='replayed')
        except Exception as exc:
            row.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        rows.append(row)
    if not rows:
        raise ValueError('No matching cases')
    with args.output.open('x', encoding='utf-8') as f:
        json.dump({'status': 'diagnostic_unreviewed_not_full_pipeline', 'rows': rows}, f, indent=2, ensure_ascii=False)
    print(json.dumps([{'question_id': r['question_id'], 'system': r['system'], 'status': r['status'], 'assembly_ms': r.get('assembly_ms'), 'answer_chars': len(r.get('answer') or '')} for r in rows], indent=2))


if __name__ == '__main__':
    main()
