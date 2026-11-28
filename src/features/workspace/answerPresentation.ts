import type { ChatMessage } from '../../types';

export function isInsufficientAnswer(message: ChatMessage): boolean {
  const status = message.evidenceSelection?.answerStatus;
  return message.sender === 'oracle' && !message.streaming && (
    message.insufficientContext === true || !message.text.trim() ||
    (typeof status === 'string' && status.startsWith('insufficient_'))
  );
}

export function simplificationFallbackNotice(message: ChatMessage): string | undefined {
  if (message.answerMode !== 'simple') return;
  switch (message.simplificationStatus) {
    case 'rejected': return 'The simpler wording did not pass the source checks.';
    case 'unavailable': return 'Simple language is currently unavailable.';
    case 'unchanged': return 'The original wording was retained.';
  }
}

export type OriginalAnswerBlock = { text: string; heading: boolean; depth?: number };

/** Stored units hold the exact source text, without the answer's citation suffixes. */
export function originalAnswerBlocks(message: ChatMessage): OriginalAnswerBlock[] {
  const units = message.evidenceSelection?.units;
  if (!Array.isArray(units) || !units.every((unit) => typeof unit?.text === 'string' && unit.text.trim())) return [];
  const blocks: OriginalAnswerBlock[] = [];
  const sourceCharacters = new Map<string, string[]>();
  for (let index = 0; index < units.length; index++) {
    const unit = units[index];
    const prior = units[index - 1];
    const heading = unit.kind === 'source_heading';
    if (!heading && prior?.kind === 'source_span' && unit.kind === 'source_span' &&
      typeof unit.chunkId === 'string' && prior.chunkId === unit.chunkId &&
      Number.isInteger(prior.start) && Number.isInteger(prior.end) && Number.isInteger(unit.start) && Number.isInteger(unit.end) &&
      0 <= prior.start && prior.start < prior.end && prior.end <= unit.start && unit.start < unit.end) {
      let characters = sourceCharacters.get(unit.chunkId);
      if (!characters) {
        const source = message.sources?.find((item) => item.chunkId === unit.chunkId);
        characters = Array.from(source?.content ?? '');
        sourceCharacters.set(unit.chunkId, characters);
      }
      const gap = characters.slice(prior.end, unit.start).join('');
      // Python offsets count code points. Join only intact neighboring source
      // units and keep an actual paragraph break as a separate block.
      if (/^\s*$/.test(gap) && !/\n\s*\n/.test(gap) &&
        characters.slice(prior.start, prior.end).join('') === prior.text &&
        characters.slice(unit.start, unit.end).join('') === unit.text) {
        blocks[blocks.length - 1].text += gap + unit.text;
        continue;
      }
    }
    blocks.push({ text: unit.text, heading, depth: typeof unit.depth === 'number' ? unit.depth : undefined });
  }
  return blocks;
}

/** Old answers may have citation suffixes but no exact span records. */
export function originalAnswerForReading(text: string, message: ChatMessage): string {
  return text.split(/(\r?\n\s*\r?\n)/).map((block) => {
    const match = block.match(/^([\s\S]+?)[ \t]+\[(\d+)\]$/);
    if (!match) return block;
    const source = message.sources?.[Number(match[2]) - 1];
    return source && source.content.includes(match[1]) && !source.content.includes(block) ? match[1] : block;
  }).join('');
}

/** Reading/copy/export formatting only; saved answers keep their verified references. */
export function answerForReading(text: string, sourceCount: number): string {
  if (sourceCount < 1) return text;
  return text.split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g).map((part) => {
    if (part.startsWith('`')) return part;
    let changed = false;
    const cleaned = part.replace(/\[(\d{1,3})\](?!\()/g, (marker, number: string, offset: number) => {
      const before = part[offset - 1] || '';
      if (before === '\\' || /[\p{L}\p{N}_]/u.test(before)) return marker;
      const id = Number(number);
      if (id < 1 || id > sourceCount) return marker;
      changed = true;
      return '';
    });
    return changed ? cleaned.replace(/[ \t]+([.,;:!?])/g, '$1').replace(/[ \t]{2,}/g, ' ')
      .replace(/[ \t]+(?=\r?\n)/g, '').replace(/^#{1,6}[ \t]*$/gm, '') : part;
  }).join('');
}

export function conversationMarkdown(messages: ChatMessage[], label: string): string {
  const turns = messages.filter((message) => !message.streaming).map((message) => {
    const answer = message.sender === 'oracle';
    const insufficient = isInsufficientAnswer(message);
    const original = answer && message.answerMode === 'original';
    const imageQuantity = answer && message.evidenceSelection?.answerStatus === 'visual_quantity_answer';
    const fallback = answer && simplificationFallbackNotice(message);
    let body = message.text;
    if (answer && !insufficient) {
      if (imageQuantity) {
        const blocks = originalAnswerBlocks(message);
        body = blocks.length ? blocks.map(({ text }) => text).join('\n\n') : answerForReading(body, message.sources?.length || 0);
      } else if (original || fallback) {
        const blocks = originalAnswerBlocks(message);
        body = blocks.length
          ? blocks.map((block) => block.heading ? `${'#'.repeat((block.depth ?? 0) > 0 ? 4 : 3)} ${block.text}` : block.text).join('\n\n')
          : originalAnswerForReading(fallback ? message.originalAnswer || body : body, message);
      } else if (!message.answerMode) {
        body = answerForReading(body, message.sources?.length || 0);
      }
    }
    const sources = new Set((answer && (!original || imageQuantity) ? message.sources : [])?.map((source) => {
      const name = source.documentName.replace(/[\r\n]+/g, ' ').replace(/[\\`*_<>\[\]]/g, '\\$&');
      return `- ${name}${source.page != null ? ` · Page ${source.page}` : ''}`;
    }));
    const sourceHeading = insufficient ? 'Retrieved passages' : 'Sources';
    return `## ${answer ? 'DocuMind' : 'You'}\n\n${body.trim()}${sources.size ? `\n\n### ${sourceHeading}\n\n${[...sources].join('\n')}` : ''}`;
  });
  return `# DocuMind · ${label}\n\n${turns.join('\n\n---\n\n')}\n`;
}
