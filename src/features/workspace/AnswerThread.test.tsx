import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ChatMessage } from '../../types';
import { AnswerThread } from './AnswerThread';
import { answerForReading, conversationMarkdown } from './answerPresentation';
import * as api from '../../lib/api';

afterEach(cleanup);
beforeEach(() => {
  HTMLElement.prototype.scrollIntoView = vi.fn();
});

it('keeps the reader on older messages when an answer arrives', () => {
  const next = { ...baseMessage, id: 'answer-2', text: 'A later answer.' };
  const thread = (messages: ChatMessage[]) => <div className="dm-conversation-body"><AnswerThread messages={messages} /></div>;
  const { container, rerender } = render(thread([baseMessage]));
  const scroller = container.firstElementChild as HTMLDivElement;
  Object.defineProperties(scroller, { scrollHeight: { value: 1000 }, clientHeight: { value: 300 } });
  expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalledTimes(1);

  scroller.scrollTop = 300;
  fireEvent.scroll(scroller);
  rerender(thread([baseMessage, next]));
  expect(screen.getByText('A later answer.')).toBeTruthy();
  expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalledTimes(1);

  scroller.scrollTop = 700;
  fireEvent.scroll(scroller);
  rerender(thread([baseMessage, next, { ...next, id: 'answer-3' }]));
  expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalledTimes(2);
});

describe('professional source presentation', () => {
  const cited = '### 1 [2] [3] [4] [7] [8].\n\nCurrent carries charge [1].\n\n### 2 [1] [5] [6] [7].';
  const sources = Array.from({ length: 8 }, (_, index) => ({
    ...baseMessage.sources![0], chunkId: `chunk-${index}`, documentId: index < 4 ? 'a' : 'b',
  }));

  it('removes valid citation clusters from headings and prose without changing stored text', async () => {
    const message = { ...baseMessage, text: cited, sources };
    const { container } = render(<AnswerThread messages={[message]} />);
    const reading = container.querySelector('.dm-message-text')!.textContent!;
    expect(reading).not.toMatch(/\[\d+\]/);
    expect(screen.getByRole('heading', { name: '1.' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: '2.' })).toBeTruthy();
    expect(screen.queryByText('Passage 8')).toBeNull();
    fireEvent.click(screen.getByText(/Sources · 2 documents/));
    expect(await screen.findByText('Passage 8')).toBeTruthy();
    expect(message.text).toBe(cited);
  });

  it('preserves indexing, code, links, escaped brackets and non-source numbers', () => {
    const literal = 'A[1] and `[2]` and [1](https://example.com) and [2026] and \\[1].\n\n```\n[1]\n```';
    expect(answerForReading(literal, 8)).toBe(literal);
    expect(answerForReading('A fact [1][2].', 2)).toBe('A fact.');
    expect(answerForReading('Unknown [9].', 2)).toBe('Unknown [9].');
    expect(answerForReading('No source [1].', 0)).toBe('No source [1].');
  });

  it('does not hide bracketed content in the user question', () => {
    render(<AnswerThread messages={[{ ...baseMessage, sender: 'user', text: 'Explain A[1] and [1].', sources: [] }]} />);
    expect(screen.getByText('Explain A[1] and [1].')).toBeTruthy();
  });

  it('keeps answer notes available without expanding them by default', async () => {
    const { container } = render(<AnswerThread messages={[{ ...baseMessage, warnings: ['Some evidence was shortened.'] }]} />);
    const notes = container.querySelector('.dm-answer-notes') as HTMLDetailsElement;
    expect(notes.open).toBe(false);
    expect(screen.queryByText('Some evidence was shortened.')).toBeNull();
    fireEvent.click(screen.getByText('Answer notes'));
    expect(await screen.findByText('Some evidence was shortened.')).toBeTruthy();
  });

  it('copies the clean reading answer', async () => {
    const original = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    try {
      render(<AnswerThread messages={[{ ...baseMessage, text: 'Current carries charge [1].' }]} />);
      fireEvent.click(screen.getByRole('button', { name: /Copy/ }));
      await waitFor(() => expect(writeText).toHaveBeenCalledWith('Current carries charge.'));
    } finally {
      if (original) Object.defineProperty(navigator, 'clipboard', original);
      else Reflect.deleteProperty(navigator, 'clipboard');
    }
  });

  it('exports clean answers and a compact source list without repeating full passages', () => {
    const text = conversationMarkdown([
      { ...baseMessage, sender: 'user', text: 'Explain A[1].', sources: [] },
      { ...baseMessage, text: 'Current carries charge [1].', sources: [baseMessage.sources![0], baseMessage.sources![0]] },
      { ...baseMessage, id: 'draft', text: 'Unfinished draft', streaming: true },
    ], 'Student');
    expect(text).toContain('Explain A[1].');
    expect(text).toContain('Current carries charge.');
    expect(text).toContain('### Sources\n\n- biology.pdf · Page 4');
    expect(text.match(/biology\.pdf/g)).toHaveLength(1);
    expect(text).not.toContain('Mitochondria generate ATP');
    expect(text).not.toContain('Unfinished draft');
  });
});

const baseMessage: ChatMessage = {
  id: 'answer-1',
  sender: 'oracle',
  text: 'Evidence-based answer.',
  timestamp: '2026-10-27T00:00:00Z',
  sources: [{
    chunkId: 'chunk-1',
    content: 'Mitochondria generate ATP through oxidative phosphorylation.',
    score: 0.7,
    documentId: 'doc-1',
    documentName: 'biology.pdf',
    page: 4,
    retrievalPath: 'hybrid',
    knowledgeGraphPath: 'Mitochondria → performs → oxidative phosphorylation',
    knowledgeGraphHops: 2,
    knowledgeGraphPredicate: 'performs',
    knowledgeGraphQuote: 'Mitochondria generate ATP through oxidative phosphorylation.',
  }],
};

describe('image quantities', () => {
  it('shows the recorded crop and outlines for a measured count', async () => {
    vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: vi.fn().mockReturnValue('blob:count'), revokeObjectURL: vi.fn() }));
    const fetchFigure = vi.spyOn(api, 'apiGetSourceFigure').mockResolvedValue(new Blob(['image'], { type: 'image/png' }));
    const answer: ChatMessage = {
      ...baseMessage, text: 'Two visible items. [1]', answerMode: 'original',
      evidenceSelection: { answerStatus: 'visual_quantity_answer', units: [{ kind: 'visual_observation', text: 'Two visible items.' }] },
      sources: [{ ...baseMessage.sources![0], documentName: 'items.png', page: 1, spatialRegions: [
        { id: 'unrelated', kind: 'figure' },
        { id: 'image', kind: 'figure', association: 'visual_quantity', itemBoxCoordinates: 'normalized-in-crop', itemBoxes: [[0.1, 0.2, 0.3, 0.4], [0.5, 0.6, 0.8, 0.9]] },
      ] }],
    };
    try {
      const { container, unmount } = render(<AnswerThread messages={[answer]} />);
      expect(screen.getByText('Two visible items.')).toBeTruthy();
      const image = await screen.findByAltText('Source image from items.png, page 1');
      Object.defineProperties(image, { naturalWidth: { value: 800 }, naturalHeight: { value: 600 } });
      fireEvent.load(image);
      expect(container.querySelectorAll('.dm-counted-image-box')).toHaveLength(2);
      expect(fetchFigure).toHaveBeenCalledWith('doc-1', 1, 'image', expect.any(AbortSignal));
      expect(screen.queryByText('Original passages')).toBeNull();
      expect(conversationMarkdown([answer], 'Student')).toContain('Two visible items.\n\n### Sources\n\n- items.png · Page 1');
      unmount();
    } finally {
      fetchFigure.mockRestore();
      vi.unstubAllGlobals();
    }
  });

  it('asks the user to narrow an ambiguous image selection', () => {
    render(<AnswerThread messages={[{
      ...baseMessage, evidenceSelection: { answerStatus: 'insufficient_visual_quantity', visualQuantityReason: 'multiple_images' },
    }]} />);
    expect(screen.getByRole('heading', { name: 'Couldn’t read a reliable quantity' })).toBeTruthy();
    expect(screen.getByText('Select a single image or specify the page and figure to check.')).toBeTruthy();
    expect(screen.queryByRole('figure')).toBeNull();
  });
});

describe('source figures', () => {
  const question: ChatMessage = { ...baseMessage, id: 'q', sender: 'user', text: 'Explain wind turbines with a diagram', sources: [] };
  const figureSource = {
    ...baseMessage.sources![0], documentId: 'doc-figure', documentName: 'wind.pdf', page: 12,
    content: 'Vertical axis wind turbines use blades.',
    spatialRegions: [
      { id: 'figure-unrelated', kind: 'figure' },
      { id: 'figure-1', kind: 'figure' },
      { id: 'caption-1', kind: 'text', text: 'Figure 4. Wind turbines', caption_for: 'figure-1' },
    ],
  };

  it('renders only the linked source figure inline and revokes its object URL on unmount', async () => {
    const create = vi.fn().mockReturnValue('blob:test-figure');
    const revoke = vi.fn();
    vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL: create, revokeObjectURL: revoke }));
    const fetchFigure = vi.spyOn(api, 'apiGetSourceFigure').mockResolvedValue(new Blob(['image'], { type: 'image/png' }));
    try {
      const { unmount } = render(<AnswerThread messages={[question, { ...baseMessage, sources: [figureSource, figureSource] }]} />);
      const diagram = screen.getByRole('figure', { name: 'Source diagram' });
      expect(diagram.closest('details')).toBeNull();
      expect(await screen.findByAltText('Figure 4. Wind turbines')).toBeTruthy();
      expect(fetchFigure).toHaveBeenCalledTimes(1);
      expect(fetchFigure).toHaveBeenCalledWith('doc-figure', 12, 'figure-1', expect.any(AbortSignal));
      expect(screen.getByText('Source diagram · wind.pdf · Page 12')).toBeTruthy();
      expect(screen.queryByText('Passage 1')).toBeNull();
      unmount();
      expect(revoke).toHaveBeenCalledWith('blob:test-figure');
    } finally {
      fetchFigure.mockRestore();
      vi.unstubAllGlobals();
    }
  });

  it('does not promote an unlinked figure from the same page as relevant text', () => {
    const source = { ...figureSource, spatialRegions: [{ id: 'figure-1', kind: 'figure' }] };
    render(<AnswerThread messages={[
      question,
      { ...baseMessage, sources: [source] },
    ]} />);
    expect(screen.queryByRole('figure', { name: 'Source diagram' })).toBeNull();
    expect(screen.getByText(/A matching source diagram wasn’t available/)).toBeTruthy();
  });

  it('matches a two-letter acronym as a complete caption token', async () => {
    const fetchFigure = vi.spyOn(api, 'apiGetSourceFigure').mockRejectedValue(new Error('unavailable'));
    const circuit = { ...figureSource, spatialRegions: [
      { id: 'ac-figure', kind: 'figure', association: 'adjacent_text' as const, associatedText: 'AC circuit' },
    ] };
    try {
      render(<AnswerThread messages={[
        { ...question, text: 'Draw an AC circuit diagram' },
        { ...baseMessage, sources: [circuit] },
      ]} />);
      expect(await screen.findByText('The diagram image could not be loaded.')).toBeTruthy();
      expect(fetchFigure).toHaveBeenCalledWith('doc-figure', 12, 'ac-figure', expect.any(AbortSignal));
    } finally {
      fetchFigure.mockRestore();
    }
  });

  it('displays a subtype diagram when that subtype is actually included in the answer', async () => {
    const fetchFigure = vi.spyOn(api, 'apiGetSourceFigure').mockRejectedValue(new Error('unavailable'));
    const horizontal = { ...figureSource, page: 10, content: 'Horizontal axis wind turbines have a horizontal rotor axis.', spatialRegions: [
      { id: 'horizontal', kind: 'figure', association: 'adjacent_text' as const, associatedText: 'Horizontal Axis Wind Turbines (HAWT)' },
    ] };
    try {
      render(<AnswerThread messages={[
        { ...question, text: 'With neat diagram explain wind energy' },
        { ...baseMessage, text: horizontal.content, sources: [horizontal], evidenceSelection: {
          units: [{ chunkId: horizontal.chunkId, text: horizontal.content }],
        } },
      ]} />);
      expect(await screen.findByText('The diagram image could not be loaded.')).toBeTruthy();
      expect(fetchFigure).toHaveBeenCalledWith('doc-figure', 10, 'horizontal', expect.any(AbortSignal));
      expect(screen.getByText('Horizontal Axis Wind Turbines (HAWT)')).toBeTruthy();
      expect(screen.getByText('Source diagram · wind.pdf · Page 10')).toBeTruthy();
    } finally {
      fetchFigure.mockRestore();
    }
  });

  it('keeps candidate passages behind an evidence disclosure when the search could not answer', async () => {
    const fetchFigure = vi.spyOn(api, 'apiGetSourceFigure');
    const failure = { ...baseMessage, insufficientContext: true, sources: [figureSource] };
    try {
      render(<AnswerThread messages={[question, failure]} />);
      expect(screen.getByRole('heading', { name: 'Not enough evidence' })).toBeTruthy();
      expect(screen.queryByRole('button', { name: /Copy|Read answer aloud/ })).toBeNull();
      expect(screen.queryByRole('figure')).toBeNull();
      expect(fetchFigure).not.toHaveBeenCalled();
      expect(screen.queryByText(figureSource.content)).toBeNull();
      fireEvent.click(screen.getByText(/Retrieved passages · 1 document/));
      expect(await screen.findByText(figureSource.content)).toBeTruthy();
      expect(conversationMarkdown([failure], 'Student')).toContain('### Retrieved passages');
    } finally {
      fetchFigure.mockRestore();
    }
  });
});

describe('AnswerThread graph evidence', () => {
  it('shows graph path, hop count, predicate, and the exact evidence quote', async () => {
    render(<AnswerThread messages={[baseMessage]} />);

    fireEvent.click(screen.getByText(/Sources · 1 document/));
    expect(await screen.findByRole('region', { name: 'Entity relation evidence' })).toBeTruthy();
    expect(screen.getByText('Graph path · 2 hops')).toBeTruthy();
    expect(screen.getByText('Mitochondria → performs → oxidative phosphorylation')).toBeTruthy();
    expect(screen.getByText('Relation: performs')).toBeTruthy();
    expect(screen.getAllByText('Mitochondria generate ATP through oxidative phosphorylation.')).toHaveLength(2);
  });

  it('does not imply a knowledge graph path for ordinary evidence', async () => {
    const message: ChatMessage = {
      ...baseMessage,
      sources: [{ ...baseMessage.sources![0], knowledgeGraphPath: null, knowledgeGraphQuote: null }],
    };
    render(<AnswerThread messages={[message]} />);

    fireEvent.click(screen.getByText(/Sources · 1 document/));
    expect(await screen.findByText('Passage 1')).toBeTruthy();
    expect(screen.queryByRole('region', { name: 'Entity relation evidence' })).toBeNull();
  });
});


describe('source-preserving answers', () => {
  it('shows exact headings and text, keeping PDF brackets and hiding inserted citation numbers', async () => {
    const heading = 'Horizontal Axis Wind Turbines (HAWT)';
    const first = 'The rotor axis is horizontal.';
    const second = 'See rating table [1] for specifications.';
    const sourceText = `${first} ${second}`;
    const message: ChatMessage = {
      ...baseMessage, answerMode: 'original', text: `${heading} [2]\n\n${first} [2]\n\n${second} [2]`,
      sources: [baseMessage.sources![0], { ...baseMessage.sources![0], chunkId: 'rotor', content: sourceText }],
      evidenceSelection: { units: [
        { text: heading, kind: 'source_heading', depth: 0 },
        { text: first, kind: 'source_span', chunkId: 'rotor', start: 0, end: first.length },
        { text: second, kind: 'source_span', chunkId: 'rotor', start: first.length + 1, end: sourceText.length },
      ] },
    };
    const { container } = render(<AnswerThread messages={[message]} />);
    expect(screen.getByRole('heading', { name: heading })).toBeTruthy();
    expect(container.querySelector('.dm-original-answer p')?.textContent).toBe(sourceText);
    expect(container.querySelector('.dm-message-text')?.textContent).not.toContain('[2]');
    const exported = conversationMarkdown([message], 'Student');
    expect(exported).toContain(`### ${heading}\n\n${sourceText}`);
    expect(exported).not.toContain('[2]');
    expect(exported).not.toContain('### Sources');
    expect(screen.queryByText('Passage 2')).toBeNull();
    fireEvent.click(screen.getByText(/Sources · 1 document/));
    expect(await screen.findByText('Passage 2')).toBeTruthy();
  });

  it('removes only a supported terminal citation from older answers without source units', () => {
    const text = 'Ratings are given in table [1].';
    const source = { ...baseMessage.sources![0], content: text };
    const message = { ...baseMessage, answerMode: 'original' as const, text: `${text} [1]`, sources: [source] };
    const { container } = render(<AnswerThread messages={[message]} />);
    expect(container.querySelector('.dm-message-text')?.textContent).toBe(text);
    expect(conversationMarkdown([message], 'Student')).toContain(text);
  });
  it('shows simple wording with the original evidence available alongside it', async () => {
    render(<AnswerThread messages={[{ ...baseMessage, answerMode: 'simple', simplificationStatus: 'checked',
      text: '### How it works [1]\n\nEasy words [1].', originalAnswer: 'Original technical wording [1].' }]} />);
    expect(screen.getByText('Simple language')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'How it works [1]' })).toBeTruthy();
    expect(screen.queryByText(/Original technical wording/)).toBeNull();
    fireEvent.click(screen.getByText('Original selected passages'));
    expect(await screen.findByText(/Original technical wording/)).toBeTruthy();
  });

  it.each([
    ['rejected', 'The simpler wording did not pass the source checks.'],
    ['unavailable', 'Simple language is currently unavailable.'],
    ['unchanged', 'The original wording was retained.'],
  ])('shows original passages when simplification is %s', (status, notice) => {
    const message: ChatMessage = {
      ...baseMessage, answerMode: 'simple', simplificationStatus: status,
      text: 'Operation [1]\n\nSettings are given in table [1]. [1]',
      evidenceSelection: { units: [
        { text: 'Operation', kind: 'source_heading' },
        { text: 'Settings are given in table [1].', kind: 'source_span' },
      ] },
    };
    const { container } = render(<AnswerThread messages={[message]} />);
    expect(screen.getByText('Original passages')).toBeTruthy();
    expect(screen.getByText(notice)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Operation' })).toBeTruthy();
    expect(container.querySelector('.dm-original-answer p')?.textContent).toBe('Settings are given in table [1].');
    expect(screen.queryByText('Original selected passages')).toBeNull();
    expect(conversationMarkdown([message], 'Student')).toContain('### Operation\n\nSettings are given in table [1].');
  });

  it('identifies answers that retain some original wording and keeps their excerpts available', () => {
    render(<AnswerThread messages={[{ ...baseMessage, answerMode: 'simple', simplificationStatus: 'partial',
      text: 'Easy words [1].', originalAnswer: 'Original technical wording [1].' }]} />);
    expect(screen.getByText('Simple language · some original wording')).toBeTruthy();
    expect(screen.getByText('Easy words [1].')).toBeTruthy();
    expect(screen.getByText('Original selected passages')).toBeTruthy();
  });
});
