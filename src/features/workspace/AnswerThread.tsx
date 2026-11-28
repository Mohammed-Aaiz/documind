import { memo, useEffect, useRef, useState, type ReactNode } from 'react';
import type { ChatMessage, ChatSource } from '../../types';
import { apiGetSourceFigure } from '../../lib/api';
import { VoiceSpeakerButton } from '../../components/common/VoiceSpeakerButton';
import { Icon } from './WorkspaceSidebar';
import { AnswerContent } from './AnswerContent';
import {
  answerForReading, isInsufficientAnswer, originalAnswerBlocks, originalAnswerForReading, simplificationFallbackNotice, type OriginalAnswerBlock,
} from './answerPresentation';

type FigureRef = { documentId: string; documentName: string; page: number; regionId: string; caption?: string; itemBoxes?: number[][] };

const DIAGRAM_REQUEST = /\b(?:diagram(?:s)?|sketch(?:es)?|draw(?:ing)?|figure(?:s)?|illustrat\w*)\b/i;
const QUESTION_WORDS = new Set([
  'about', 'and', 'briefly', 'construction', 'describe', 'detail', 'difference', 'diagram', 'draw', 'drawing',
  'explain', 'fig', 'figure', 'following', 'give', 'how', 'label', 'labeled', 'labelled', 'neat', 'show', 'sketch',
  'the', 'using', 'what', 'which', 'with', 'working', 'write',
]);

function subjectWords(text: string): Set<string> {
  const tokens = text.toLowerCase().match(/[a-z][a-z0-9]{2,}/g) ?? [];
  return new Set(tokens.map((word) => word.length > 4 ? word.replace(/s$/, '') : word)
    .filter((word) => !QUESTION_WORDS.has(word) && !word.startsWith('illustrat')));
}

function sourceFigure(question: string, message: ChatMessage): FigureRef | undefined {
  const words = [...subjectWords(question)];
  if (!words.length) return;
  const acronyms = (question.match(/\b[A-Z][A-Z0-9]{1,9}\b/g) ?? []).map((word) => word.toLowerCase());
  const units = message.evidenceSelection?.units;
  for (const source of message.sources ?? []) {
    const { documentId, documentName, page, spatialRegions } = source;
    if (!documentId || !page || !Number.isInteger(page) || !spatialRegions?.length) continue;
    for (const region of spatialRegions) {
      if (region.kind !== 'figure' || !region.id) continue;
      const boundCaption = spatialRegions.find((item) => item.caption_for === region.id)?.text?.trim();
      const associatedText = boundCaption || (region.association ? region.associatedText?.trim() : '');
      if (!associatedText) continue;
      const associationWords = subjectWords(associatedText);
      const captionTokens = new Set(associatedText.toLowerCase().match(/\b[a-z][a-z0-9]*\b/g) ?? []);
      if (acronyms.some((word) => !captionTokens.has(word))) continue;

      // A broad question can use a diagram of a subtopic actually covered by
      // the answer, but a matching word elsewhere on the page isn't enough.
      const matchesQuestion = words.every((word) => associationWords.has(word));
      const matchesSelectedPassage = words.some((word) => associationWords.has(word)) && Array.isArray(units) && units.some((unit) => {
        if (unit?.chunkId !== source.chunkId || typeof unit.text !== 'string') return false;
        const selectedWords = subjectWords(unit.text);
        return [...associationWords].filter((word) => !words.includes(word) && selectedWords.has(word)).length >= 2;
      });
      if (matchesQuestion || matchesSelectedPassage) {
        return { documentId, documentName, page, regionId: region.id, caption: associatedText };
      }
    }
  }
}

function quantityFigure(sources: ChatSource[] = []): FigureRef | undefined {
  for (const { documentId, documentName, page, spatialRegions } of sources) {
    if (!documentId || page == null || !Number.isInteger(page) || page < 1) continue;
    const region = spatialRegions?.find((item) => item.kind === 'figure' && item.id && item.association === 'visual_quantity');
    if (region) {
      const itemBoxes = region.itemBoxCoordinates === 'normalized-in-crop' && Array.isArray(region.itemBoxes)
        ? region.itemBoxes.filter((box) => Array.isArray(box) && box.length === 4 &&
          box.every((value) => Number.isFinite(value) && value >= 0 && value <= 1) && box[2] > box[0] && box[3] > box[1])
        : undefined;
      return { documentId, documentName, page, regionId: region.id, caption: region.associatedText?.trim(), itemBoxes };
    }
  }
}

function SourceFigure({ figure, imageEvidence = false }: { figure: FigureRef; imageEvidence?: boolean }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [dimensions, setDimensions] = useState<{ width: number; height: number } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | null = null;
    let active = true;
    setUrl(null); setFailed(false); setDimensions(null);
    apiGetSourceFigure(figure.documentId, figure.page, figure.regionId, controller.signal).then((blob) => {
      if (!active) return;
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [figure.documentId, figure.page, figure.regionId]);
  const label = imageEvidence ? 'Source image' : 'Source diagram';
  const aspect = dimensions ? dimensions.width / dimensions.height : null;
  const width = dimensions && aspect ? `min(100%, ${dimensions.width}px, ${440 * aspect}px, ${65 * aspect}vh)` : undefined;
  const alt = figure.caption || `${label} from ${figure.documentName}, page ${figure.page}`;
  let image: ReactNode = <p className="dm-source-figure-state" role="status">{failed
    ? imageEvidence ? 'The source image could not be loaded.' : 'The diagram image could not be loaded.'
    : imageEvidence ? 'Loading image…' : 'Loading diagram…'}</p>;
  if (url && figure.itemBoxes?.length) {
    image = <div className="dm-counted-image" style={{ width }}>
      <img src={url} alt={alt} decoding="async" onLoad={({ currentTarget }) => {
        const { naturalWidth, naturalHeight } = currentTarget;
        if (naturalWidth > 0 && naturalHeight > 0) setDimensions({ width: naturalWidth, height: naturalHeight });
      }} />
      {dimensions && figure.itemBoxes.map(([x0, y0, x1, y1], index) =>
        <span aria-hidden="true" key={index} className="dm-counted-image-box" style={{
          left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%`,
        }} />)}
    </div>;
  } else if (url) {
    image = <img src={url} alt={alt} decoding="async" />;
  }
  return <figure className="dm-source-figure" aria-label={label}>
    {image}
    <figcaption>{figure.caption && <span>{figure.caption}</span>}
      <small>{label} · {figure.documentName} · Page {figure.page}</small>
    </figcaption>
  </figure>;
}

function InsufficientAnswer({ message }: { message: ChatMessage }) {
  const noSelection = message.evidenceSelection?.documentScope === 'selected' &&
    Array.isArray(message.evidenceSelection.documentIds) && message.evidenceSelection.documentIds.length === 0;
  if (message.evidenceSelection?.answerStatus === 'insufficient_visual_quantity' && !noSelection) {
    const reason = message.evidenceSelection.visualQuantityReason;
    const detail = reason === 'multiple_images' ? 'Select a single image or specify the page and figure to check.'
      : reason === 'no_image' || reason === 'no_selection' ? 'Select a source with the relevant image or upload it in the source library.'
      : reason === 'unavailable' ? 'Image reading is temporarily unavailable. Try again shortly.'
      : 'Try a clearer crop of the item and its quantity, or an image where each item is clearly visible.';
    return <div className="dm-answer-unavailable"><h3>Couldn’t read a reliable quantity</h3><p>{detail}</p></div>;
  }
  return <div className="dm-answer-unavailable">
    <h3>Not enough evidence</h3>
    <p>{noSelection ? 'Select at least one document in Sources and try again.' : message.sources?.length
      ? 'The retrieved passages did not provide enough relevant material for a complete answer. Try asking about a narrower part of the topic.'
      : 'No usable source passage was found for this question. Check your document selection or add a relevant document.'}</p>
  </div>;
}

function OriginalAnswerContent({ blocks }: { blocks: OriginalAnswerBlock[] }) {
  return <div className="dm-original-answer">{blocks.map((block, index) => {
    if (!block.heading) return <p key={index}>{block.text}</p>;
    const Heading = (block.depth ?? 0) > 0 ? 'h4' : 'h3';
    return <Heading key={index}>{block.text}</Heading>;
  })}</div>;
}

function EvidenceDetails({ title, icon, className = '', renderContent }: { title: string; icon: string; className?: string; renderContent: () => ReactNode }) {
  const [open, setOpen] = useState(false);
  return <details className={`dm-evidence ${className}`} onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary><Icon name={icon} />{title}<Icon name="expand_more" /></summary>
    {open && renderContent()}
  </details>;
}

function SourcePassages({ sources }: { sources: ChatSource[] }) {
  return <div>{sources.map((source, index) => <article key={`${source.chunkId}-${index}`}>
    <strong><span>Passage {index + 1}</span> · {source.documentName}</strong>
    <small>{source.page != null ? `Page ${source.page}` : 'Page not recorded'}{source.section ? ` · ${source.section}` : ''}{source.retrievalPath ? ` · ${source.retrievalPath}` : ''}</small>
    {source.knowledgeGraphPath && <section className="dm-kg-evidence" aria-label="Entity relation evidence">
      <strong>Graph path{source.knowledgeGraphHops != null ? ` · ${source.knowledgeGraphHops} hops` : ''}</strong>
      <p>{source.knowledgeGraphPath}</p>
      {source.knowledgeGraphPredicate && <small>Relation: {source.knowledgeGraphPredicate}</small>}
      {source.knowledgeGraphQuote && <blockquote>{source.knowledgeGraphQuote}</blockquote>}
    </section>}
    <p>{source.content}</p>
  </article>)}</div>;
}

const AnswerCard = memo(function AnswerCard({ message, question, onPlaybackChange, voiceActive }: { message: ChatMessage; question: string; onPlaybackChange?: (playing: boolean) => void; voiceActive?: boolean }) {
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);
  const { originalAnswer, sources, warnings } = message;
  const documentCount = new Set(sources?.map((source) => source.documentId || source.documentName)).size;
  const insufficient = isInsufficientAnswer(message);
  const finalAnswer = message.sender === 'oracle' && !message.streaming && !insufficient;
  const imageQuantity = finalAnswer && message.evidenceSelection?.answerStatus === 'visual_quantity_answer';
  const fallbackNotice = finalAnswer && !imageQuantity ? simplificationFallbackNotice(message) : undefined;
  const showOriginal = finalAnswer && !imageQuantity && (message.answerMode === 'original' || Boolean(fallbackNotice));
  const simpleLabel = message.simplificationStatus === 'partial' ? 'Simple language · some original wording' : 'Simple language';
  const originalBlocks = finalAnswer && message.answerMode ? originalAnswerBlocks(message) : [];
  let readingText = message.text;
  if (showOriginal) {
    readingText = originalBlocks.length ? originalBlocks.map(({ text }) => text).join('\n\n')
      : originalAnswerForReading(fallbackNotice ? originalAnswer || message.text : message.text, message);
  } else if (imageQuantity && originalBlocks.length) {
    readingText = originalBlocks.map(({ text }) => text).join('\n\n');
  } else if (finalAnswer && (!message.answerMode || imageQuantity)) {
    readingText = answerForReading(message.text, sources?.length || 0);
  }
  const diagramRequested = finalAnswer && !imageQuantity && DIAGRAM_REQUEST.test(question);
  const figure = imageQuantity ? quantityFigure(sources) : diagramRequested ? sourceFigure(question, message) : undefined;
  return <article className={`dm-message ${message.sender === 'user' ? 'is-user' : 'is-answer'}`}>
    <div className="dm-message-author"><span className="dm-answer-avatar"><Icon name={message.sender === 'user' ? 'person' : 'auto_awesome'} /></span><strong>{message.sender === 'user' ? 'You' : 'DocuMind'}</strong>{message.marks && !imageQuantity ? <span className="dm-tag">{message.marks} marks</span> : null}{imageQuantity ? <span className="dm-tag">Image evidence</span> : finalAnswer && message.answerMode && <span className="dm-tag">{showOriginal ? 'Original passages' : simpleLabel}</span>}{message.streaming && <span className="dm-tag">Draft · checking when complete</span>}</div>
    {fallbackNotice && <p className="dm-muted dm-small">{fallbackNotice}</p>}
    {insufficient ? <InsufficientAnswer message={message} /> : <div className="dm-message-text">
      {showOriginal && originalBlocks.length ? <OriginalAnswerContent blocks={originalBlocks} />
        : finalAnswer ? <AnswerContent text={readingText} />
        : message.text || <span className="dm-thinking">Finding evidence and preparing your answer…</span>}
    </div>}
    {figure && <SourceFigure key={`${figure.documentId}:${figure.page}:${figure.regionId}`} figure={figure} imageEvidence={imageQuantity} />}
    {diagramRequested && !figure && !/^```text\s*$/m.test(readingText) && <p className="dm-muted dm-small dm-diagram-note">A matching source diagram wasn’t available for this answer.</p>}
    {finalAnswer && !imageQuantity && message.answerMode === 'simple' && !fallbackNotice && originalAnswer && <EvidenceDetails title="Original selected passages" icon="format_quote" renderContent={() => <div className="dm-message-text">
      {originalBlocks.length ? <OriginalAnswerContent blocks={originalBlocks} /> : <AnswerContent text={originalAnswerForReading(originalAnswer, message)} />}
    </div>} />}
    {message.sender === 'oracle' && message.evidenceSelection?.documentScope === 'selected' && Array.isArray(message.evidenceSelection.documentIds) && <p className="dm-muted dm-small">{message.evidenceSelection.documentIds.length} selected {message.evidenceSelection.documentIds.length === 1 ? 'document' : 'documents'} searched.</p>}
    {!!warnings?.length && <EvidenceDetails title="Answer notes" icon="info" className="dm-answer-notes" renderContent={() => <div>{warnings.map((warning, index) => <p className="dm-answer-warning" key={index}>{warning}</p>)}</div>} />}
    {!!sources?.length && <EvidenceDetails title={`${insufficient ? 'Retrieved passages' : 'Sources'} · ${documentCount} ${documentCount === 1 ? 'document' : 'documents'}`} icon="menu_book" renderContent={() => <SourcePassages sources={sources} />} />}
    {finalAnswer && <div className="dm-message-actions">
      <button className="dm-text-button" onClick={async () => { try { await navigator.clipboard.writeText(readingText); setCopied(true); setCopyError(false); } catch { setCopyError(true); } }}><Icon name="content_copy" />{copied ? 'Copied' : 'Copy'}</button>
      <VoiceSpeakerButton text={readingText} onPlaybackChange={onPlaybackChange} disabled={voiceActive} />
      <small>{message.model || message.engine || ''}{message.latencyMs != null ? ` · ${(message.latencyMs / 1000).toFixed(1)}s` : ''}</small>
      {copyError && <span role="status">Clipboard is unavailable.</span>}
    </div>}
  </article>;
});

export const AnswerThread = memo(function AnswerThread({ messages, onPlaybackChange, voiceActive }: { messages: ChatMessage[]; onPlaybackChange?: (playing: boolean) => void; voiceActive?: boolean }) {
  const end = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);
  useEffect(() => {
    const scroller = end.current?.closest('.dm-conversation-body');
    if (!scroller) return;
    const onScroll = () => { followLatest.current = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop < 80; };
    scroller.addEventListener('scroll', onScroll, { passive: true });
    return () => scroller.removeEventListener('scroll', onScroll);
  }, []);
  useEffect(() => {
    if (followLatest.current) end.current?.scrollIntoView({ block: 'end' });
  }, [messages]);
  let question = '';
  return <div className="dm-thread" aria-label="Conversation">{messages.map((message) => {
    if (message.sender === 'user') question = message.text;
    return <AnswerCard key={message.id} message={message} question={question} onPlaybackChange={onPlaybackChange} voiceActive={voiceActive} />;
  })}<div ref={end} /></div>;
});
