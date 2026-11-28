import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { ReliabilityQueryData } from '../types';
import { ReliabilityPage } from './ReliabilityPage';

// Source assembly records a span-match check. Claim and citation accuracy
// metrics exist only on snapshots that ran the lexical verifier.
const sourceAnswer = {
  question: 'How does calibration affect a sensor?',
  answer: 'Calibration compares a reading to a known reference. [1]',
  qaConfidence: 0,
  retrievalScore: 0.63,
  avgRetrievalScore: 0.51,
  sourceCount: 2,
  uniqueDocuments: 1,
  factualGrounded: false,
  insufficientContext: false,
  generation: {
    engine: 'source',
    model: 'source-assembly-v1',
    marks: 15,
    latencyMs: 324,
    verification: {
      verified: true,
      method: 'stored-source-spans',
      citationReferencesValid: true,
      note: 'Text matches stored source spans or extracted headings; this does not establish OCR fidelity or complete coverage.',
    },
  },
  sources: [{
    id: 'graph-1', documentId: 'doc-1', documentName: 'sensor.pdf', page: 2,
    content: 'Calibration compares a reading to a known reference.', relevanceScore: 0.63, status: 'UNVERIFIED',
    retrievalPath: 'knowledge_graph', knowledgeGraphPath: 'Calibration → Reference', knowledgeGraphHops: 1,
    knowledgeGraphPredicate: 'compares against', knowledgeGraphQuote: 'Calibration compares a reading to a known reference.',
  }, {
    id: 'visual-1', documentId: 'doc-1', documentName: 'sensor.pdf', page: 3,
    content: 'Reference setup', relevanceScore: 0.39, status: 'UNVERIFIED',
    retrievalPath: 'visual_spatial', evidenceKind: 'visual_patch',
    spatialRegions: [{ id: 'figure-1', kind: 'figure', text: 'Reference setup' }],
  }],
} satisfies ReliabilityQueryData;

function renderSnapshot(data: ReliabilityQueryData) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(data))));
  render(<ReliabilityPage onNavigate={vi.fn()} />);
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('renders source-match metadata without inventing generative scores and shows saved provenance', async () => {
  renderSnapshot(sourceAnswer);
  expect(await screen.findByText('Source matched')).toBeTruthy();
  expect(screen.getByText(sourceAnswer.generation.verification.note)).toBeTruthy();
  expect(screen.getByText('Calibration → Reference')).toBeTruthy();
  expect(screen.getByText(/KNOWLEDGE GRAPH.*HOPS 1/)).toBeTruthy();
  expect(screen.getByText('VISUAL REGION')).toBeTruthy();
  expect(screen.getByText('1 page region recorded')).toBeTruthy();
  expect(screen.queryByText(/citation accuracy|claims supported|^0%$/)).toBeNull();
});

it('shows claim statistics when a stored snapshot actually reports them', async () => {
  renderSnapshot({
    ...sourceAnswer,
    qaConfidence: null,
    generation: {
      engine: 'groq',
      verification: { verified: false, supportedClaims: 1, claimCount: 2, citationAccuracy: 0.5, unsupportedClaims: ['Unsupported wording.'] },
    },
  });
  expect(await screen.findByText('Check did not pass')).toBeTruthy();
  expect(screen.getByText('1 of 2 claims supported · 50% citation accuracy')).toBeTruthy();
  expect(screen.getByText('“Unsupported wording.”')).toBeTruthy();
});
