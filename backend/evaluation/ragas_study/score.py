"""Score explicit captures with local Ragas metrics; never synthesize answers."""
from __future__ import annotations
import argparse
import asyncio
import csv
import json
import math
import time
from pathlib import Path


async def run(args):
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    from ragas.embeddings.base import embedding_factory
    from ragas.metrics.collections import Faithfulness, AnswerRelevancy, ContextPrecision, ContextRecall, AnswerCorrectness

    client = AsyncOpenAI(api_key='ollama', base_url='http://127.0.0.1:11434/v1', timeout=180, max_retries=0)
    llm = llm_factory(args.judge, provider='openai', client=client)
    embedding = embedding_factory('openai', model=args.embedding, client=client)
    metrics = {'faithfulness': Faithfulness(llm=llm), 'answer_relevancy': AnswerRelevancy(llm=llm, embeddings=embedding),
               'context_precision': ContextPrecision(llm=llm), 'context_recall': ContextRecall(llm=llm),
               'answer_correctness': AnswerCorrectness(llm=llm, embeddings=embedding)}
    data = json.loads(args.input.read_text(encoding='utf-8'))
    rows = [r for r in data['rows'] if r['system'] in args.system and r['question_id'] in args.question]
    if not rows:
        raise ValueError('No matching rows; explicit system and question IDs required')
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    for row in rows:
        current = {'question_id': row['question_id'], 'system': row['system'], 'answerability': row['answerability'],
                   'annotation_status': row['annotation_status'], 'capture_kind': row['capture_kind'],
                   'retrieval_ms': row['retrieval_ms'], 'response_ms': row['response_ms'], 'processing_ms': row['processing_ms'], 'metrics': {}}
        results.append(current)
        contexts = row['retrieved_contexts'][:args.max_contexts]
        for name, metric in metrics.items():
            item = {'status': 'not_run', 'value': None, 'reason': None, 'duration_ms': None}
            current['metrics'][name] = item
            if row['answerability'] != 'answerable':
                item.update(status='not_applicable', reason='Unanswerable cases need separate abstention assessment')
                continue
            if name in ('faithfulness', 'answer_relevancy', 'answer_correctness') and not row.get('answer'):
                item.update(status='blocked', reason='Capture contains no answer')
                continue
            if not contexts:
                item.update(status='blocked', reason='Capture contains no contexts')
                continue
            params = {'user_input': row['question'], 'retrieved_contexts': contexts, 'reference': row['reference'], 'response': row.get('answer')}
            keys = {'faithfulness': ('user_input', 'response', 'retrieved_contexts'),
                    'answer_relevancy': ('user_input', 'response'),
                    'context_precision': ('user_input', 'reference', 'retrieved_contexts'),
                    'context_recall': ('user_input', 'reference', 'retrieved_contexts'),
                    'answer_correctness': ('user_input', 'response', 'reference')}[name]
            started = time.perf_counter()
            try:
                result = await asyncio.wait_for(metric.ascore(**{key: params[key] for key in keys}), timeout=args.timeout)
                value = float(result.value)
                if not math.isfinite(value):
                    raise ValueError('Non-finite metric')
                item.update(status='measured_unreviewed', value=value, reason=str(getattr(result, 'reason', '') or '')[:500])
            except Exception as exc:
                item.update(status='failed', reason=f'{type(exc).__name__}: {str(exc)[:300]}')
            item['duration_ms'] = round((time.perf_counter() - started) * 1000)
        # Preserve checkpoints, including failures, in a unique run directory.
        (args.output / 'results.json').write_text(json.dumps({'judge': args.judge, 'embedding': args.embedding,
            'max_contexts': args.max_contexts, 'rows': results}, indent=2), encoding='utf-8')
    with (args.output / 'results.csv').open('x', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['question_id', 'system', 'metric', 'status', 'value', 'duration_ms', 'reason'])
        writer.writeheader()
        for row in results:
            for name, metric in row['metrics'].items():
                writer.writerow({'question_id': row['question_id'], 'system': row['system'], 'metric': name, **metric})
    await client.close()
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--question', action='append', required=True)
    p.add_argument('--system', action='append', required=True)
    p.add_argument('--judge', default='llama3.2:3b')
    p.add_argument('--embedding', default='llama3.2:3b')
    p.add_argument('--max-contexts', type=int, default=3)
    p.add_argument('--timeout', type=int, default=180)
    asyncio.run(run(p.parse_args()))
