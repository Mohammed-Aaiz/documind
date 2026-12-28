"""Validate the existing unreviewed pilot and adapt historical retrieval traces.

No database, model or network access. Historical captures are never represented
as current production answers; outputs are created exclusively.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    with (gzip.open(path, 'rt', encoding='utf-8') if path.suffix == '.gz' else path.open(encoding='utf-8')) as handle:
        return json.load(handle)


def prepare(dataset, capture, output):
    data = read_json(dataset)
    questions = {q['id']: q for q in data['questions']}
    if len(questions) != len(data['questions']):
        raise ValueError('Duplicate question IDs')
    pages = {(d['id'], p['page']): p for d in data['documents'] for p in d['pages']}
    span_count = 0
    for q in questions.values():
        for unit in q['required_evidence_units']:
            for alternative in unit['alternatives']:
                for span in alternative['all_of']:
                    page = pages[(span['document_id'], span['page'])]
                    text = page['canonical_text']
                    quote = text[span['start_char']:span['end_char']]
                    if quote != span['quote'] or hashlib.sha256(quote.encode()).hexdigest() != span['quote_sha256']:
                        raise ValueError(f"Evidence mismatch in {q['id']}")
                    span_count += 1
    recorded = read_json(capture)
    rows = []
    for record in recorded['records']:
        q = questions[record['question_id']]
        if record['question'] != q['question']:
            raise ValueError(f"Question mismatch in {q['id']}")
        rows.append({'question_id': q['id'], 'category': q['category'], 'answerability': q['answerability'],
                     'question': q['question'], 'reference': q['reference_answer'], 'system': record['system_id'],
                     'capture_status': record['status'], 'capture_kind': 'historical_controlled_retrieval_not_current_production',
                     'production_equivalent': record.get('production_equivalent'), 'context_text': record.get('context_text'),
                     'retrieved_contexts': [e['text'] for e in record.get('excerpts', []) if e.get('text')],
                     'answer': record.get('answer'), 'retrieval_ms': record.get('retrieval_ms'),
                     'response_ms': None, 'processing_ms': None,
                     'limitations': record.get('limitations', []), 'annotation_status': q['status']})
    result = {'status': 'historical_diagnostic_unreviewed', 'dataset_sha256': hashlib.sha256(dataset.read_bytes()).hexdigest(),
              'capture_sha256': hashlib.sha256(capture.read_bytes()).hexdigest(), 'documents': len(data['documents']),
              'questions': len(questions), 'categories': dict(Counter(q['category'] for q in questions.values())),
              'validated_source_spans': span_count, 'rows': rows}
    output.mkdir(parents=True, exist_ok=False)
    with (output / 'historical_capture.json').open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    with (output / 'reference_review.csv').open('x', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['id', 'category', 'answerability', 'question', 'reference_answer', 'supporting_passages', 'review_status'])
        writer.writeheader()
        for q in questions.values():
            passages = [{'document_id': s['document_id'], 'page': s['page'], 'start': s['start_char'], 'end': s['end_char'], 'quote': s['quote']} for u in q['required_evidence_units'] for a in u['alternatives'] for s in a['all_of']]
            writer.writerow({'id': q['id'], 'category': q['category'], 'answerability': q['answerability'], 'question': q['question'], 'reference_answer': q['reference_answer'], 'supporting_passages': json.dumps(passages, ensure_ascii=False), 'review_status': 'draft_unreviewed'})
    return {'documents': result['documents'], 'questions': result['questions'], 'spans': span_count, 'capture_rows': len(rows), 'categories': result['categories']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'pilot_v1' / 'dataset.json')
    parser.add_argument('--capture', type=Path, default=ROOT / 'pilot_live' / 'seven_systems_worktree_retry_20261105.json.gz')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.dataset, args.capture, args.output), indent=2))
