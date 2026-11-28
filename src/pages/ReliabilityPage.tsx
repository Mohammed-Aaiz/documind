import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { Page, ReliabilityQueryData, ReliabilitySourceRef } from '../types';
import { apiGetLastQueryReliability } from '../lib/api';

interface ReliabilityPageProps {
  onNavigate: (page: Page) => void;
}

const GLASS = {
  background: 'rgba(5,7,10,0.70)',
  backdropFilter: 'blur(24px)',
  WebkitBackdropFilter: 'blur(24px)',
  borderTop: '1px solid rgba(255,255,255,0.1)',
  borderLeft: '1px solid rgba(255,255,255,0.1)',
};

type EvidenceLabel =
  | 'SEMANTIC'
  | 'KEYWORD'
  | 'STRUCTURAL CHUNK'
  | 'STRUCTURAL ELEMENT'
  | 'TABLE ROW'
  | 'SECTION'
  | 'HYBRID'
  | 'KNOWLEDGE GRAPH'
  | 'VISUAL REGION'
  | 'NOT REPORTED';

const evidenceLabel = (ref: ReliabilitySourceRef): EvidenceLabel => {
  if (ref.evidenceKind === 'table_row') return 'TABLE ROW';
  if (ref.evidenceKind === 'visual_patch') return 'VISUAL REGION';
  switch (ref.retrievalPath) {
    case 'semantic': return 'SEMANTIC';
    case 'lexical': return 'KEYWORD';
    case 'hybrid': return 'HYBRID';
    case 'section': return 'SECTION';
    case 'knowledge_graph': return 'KNOWLEDGE GRAPH';
    case 'visual_spatial': return 'VISUAL REGION';
    case 'structural': return ref.evidenceKind === 'structure_element' ? 'STRUCTURAL ELEMENT' : 'STRUCTURAL CHUNK';
    default: return 'NOT REPORTED';
  }
};

const EVIDENCE_COLOR: Record<EvidenceLabel, string> = {
  SEMANTIC: '#958ea0',
  KEYWORD: '#958ea0',
  'STRUCTURAL CHUNK': '#4cd7f6',
  'STRUCTURAL ELEMENT': '#a078ff',
  'TABLE ROW': '#ffd166',
  SECTION: '#4cd7f6',
  HYBRID: '#7c9cff',
  'KNOWLEDGE GRAPH': '#a078ff',
  'VISUAL REGION': '#4cd7f6',
  'NOT REPORTED': '#494454',
};

const evidenceColor = (ref: ReliabilitySourceRef): string =>
  EVIDENCE_COLOR[evidenceLabel(ref)];

const statusColor = (s: string) => {
  if (s === 'VERIFIED') return '#4cd7f6';
  if (s === 'MARGINAL') return '#958ea0';
  return '#ffb4ab';
};

export const ReliabilityPage: React.FC<ReliabilityPageProps> = () => {
  const [data, setData] = useState<ReliabilityQueryData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);

  const fetchData = useCallback(async () => {
    if (request.current) return;
    const abort = new AbortController();
    request.current = abort;
    try {
      setLoading(true);
      setError(null);
      const raw = await apiGetLastQueryReliability(abort.signal);
      if (!abort.signal.aborted) setData(raw.question ? raw : null);
    } catch (err) {
      if (!abort.signal.aborted) setError(err instanceof Error ? err.message : 'Failed to load reliability data');
    } finally {
      if (request.current === abort) {
        request.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void fetchData();
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [fetchData]);

  const generation = data?.generation;
  const verification = generation?.verification;
  const sourceMatch = verification?.method === 'stored-source-spans';
  // Source assembly records no model confidence. Older rows may store a numeric
  // default even though no extractive QA model scored the answer.
  const confidencePercent = !generation && typeof data?.qaConfidence === 'number'
    ? Math.round(data.qaConfidence * 100) : null;
  const verificationLabel = verification?.verified === undefined
    ? 'Not reported' : verification.verified
      ? sourceMatch ? 'Source matched' : 'Check passed'
      : sourceMatch ? 'Source match unavailable' : 'Check did not pass';
  const answerInfo = [
    generation?.model,
    generation?.marks ? `${generation.marks}-mark` : null,
    typeof generation?.latencyMs === 'number' ? `${generation.latencyMs} ms` : null,
  ].filter(Boolean).join(' · ');
  const verificationMetrics = [
    typeof verification?.supportedClaims === 'number' && typeof verification.claimCount === 'number'
      ? `${verification.supportedClaims} of ${verification.claimCount} claims supported` : null,
    typeof verification?.citationAccuracy === 'number'
      ? `${Math.round(verification.citationAccuracy * 100)}% citation accuracy` : null,
  ].filter(Boolean).join(' · ');
  const unsupportedClaims = Array.isArray(verification?.unsupportedClaims) ? verification.unsupportedClaims.slice(0, 2) : [];
  const groundingLabel = data
    ? data.insufficientContext
      ? 'Insufficient'
      : data.factualGrounded
        ? 'Grounded'
        : generation ? 'Not assessed' : 'Ungrounded'
    : 'No Data';
  const groundingColor = data
    ? data.insufficientContext
      ? '#ffb4ab'
      : data.factualGrounded
        ? '#4cd7f6'
        : '#958ea0'
    : '#555';
  const groundingBarWidth = data
    ? data.insufficientContext
      ? 0
      : data.factualGrounded
        ? 100
        : 0
    : 0;

  // The structural count includes both element-level sources and table rows (all
  // report retrievalPath "structural"), so the chunk-level remainder subtracts
  // both. Every operand is backend-computed — never invented here.
  const structuralChunkCount = data &&
    data.structuralSourceCount !== undefined &&
    data.structuralElementSourceCount !== undefined &&
    data.tableRowSourceCount !== undefined
    ? Math.max(
        0,
        data.structuralSourceCount -
          data.structuralElementSourceCount -
          data.tableRowSourceCount,
      )
    : undefined;

  return (
    <div className="pt-28 px-4 sm:px-8 pb-8 min-h-screen relative z-10 flex flex-col gap-8">

      {/* Header */}
      <header className="flex flex-col items-start gap-4 sm:flex-row sm:justify-between sm:items-end">
        <div>
          <h2 className="font-bold text-on-surface mb-2" style={{ fontFamily: 'Geist', fontSize: '56px', lineHeight: 1.1, letterSpacing: '-0.04em' }}>
            Reliability Center
          </h2>
          <p className="font-body-base text-on-surface-variant max-w-2xl">
            Evidence and verification reported for the most recent query.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={fetchData}
            disabled={loading}
            className="px-4 py-2 rounded-lg flex items-center gap-2 text-cyber-cyan hover:bg-surface-bright/10 transition-colors"
            style={{ ...GLASS, border: '1px solid rgba(255,255,255,0.1)' }}
          >
            <span className="material-symbols-outlined text-[16px]">refresh</span>
            <span className="font-label-code text-label-code">REFRESH</span>
          </button>
          <div className="px-4 py-2 rounded-lg flex items-center gap-2" style={{ ...GLASS, border: '1px solid rgba(255,255,255,0.1)' }}>
            <span className="w-2 h-2 rounded-full bg-cyber-cyan" />
            <span className="font-label-code text-label-code text-cyber-cyan">LATEST QUERY</span>
          </div>
        </div>
      </header>

      {loading && (
        <div className="flex items-center justify-center py-20">
          <span className="material-symbols-outlined text-electric-violet animate-spin text-[32px]">progress_activity</span>
          <span className="ml-3 font-body-base text-on-surface-variant">Loading reliability data...</span>
        </div>
      )}

      {error && (
        <div className="rounded-xl p-6" style={{ ...GLASS, border: '1px solid rgba(255,180,171,0.3)' }}>
          <span className="font-body-base text-on-surface">{error}</span>
        </div>
      )}

      {!loading && !error && data && (
        <div className="grid grid-cols-12 gap-8 flex-1">

          {/* Cognitive Pathway Tracer — col-span-8 */}
          <div className="col-span-12 xl:col-span-8 rounded-xl relative overflow-hidden flex flex-col" style={{ ...GLASS, minHeight: 500 }}>
            {/* Header bar */}
            <div className="p-6 flex justify-between items-center z-10 absolute top-0 w-full"
              style={{ background: 'rgba(5,7,10,0.40)', backdropFilter: 'blur(12px)', borderBottom: '1px solid rgba(255,255,255,0.05)' }}>
              <h3 className="font-semibold text-on-surface" style={{ fontFamily: 'Geist', fontSize: '24px' }}>
                Last Query Pathway
              </h3>
            </div>

            {/* Node map canvas */}
            <div className="flex-1 w-full relative flex items-center justify-center pt-24 pb-6 px-6">
              <div className="w-full h-full relative">
                {/* Nodes in horizontal flow */}
                <div className="flex flex-wrap items-start justify-center gap-5 sm:absolute sm:inset-0 sm:flex-nowrap sm:items-center sm:justify-between sm:gap-0 sm:px-8">

                  {/* QUESTION node */}
                  <div className="flex flex-col items-center gap-2 z-10">
                    <div className="w-16 h-16 rounded-full flex items-center justify-center"
                      style={{ background: 'rgba(40,42,46,0.80)', backdropFilter: 'blur(4px)', border: '1px solid rgba(255,255,255,0.1)', boxShadow: '0 0 20px rgba(255,255,255,0.05)' }}>
                      <span className="material-symbols-outlined text-outline">help_center</span>
                    </div>
                    <span className="font-label-caps text-label-caps text-on-surface-variant">QUESTION</span>
                    {data.question && (
                      <span className="font-body-xs text-on-surface-variant max-w-[120px] text-center truncate" title={data.question}>
                        {data.question.length > 30 ? data.question.slice(0, 30) + '…' : data.question}
                      </span>
                    )}
                  </div>

                  {/* Connector 1 */}
                  <div className="hidden sm:block h-px flex-1 relative mx-2" style={{ background: 'linear-gradient(90deg, rgba(73,68,84,0.6), rgba(139,92,246,0.5))' }}>
                    <div className="absolute -top-1.5 left-1/4 w-3 h-3 rounded-full bg-electric-violet" style={{ boxShadow: '0 0 10px #8B5CF6' }} />
                  </div>

                  {/* RETRIEVAL node */}
                  <div className="flex flex-col items-center gap-2 z-10 sm:mt-20">
                    <div className="w-20 h-20 rounded-full flex items-center justify-center"
                      style={{ background: 'rgba(40,42,46,0.80)', backdropFilter: 'blur(4px)', border: '1px solid rgba(139,92,246,0.5)', boxShadow: '0 0 30px rgba(139,92,246,0.2)' }}>
                      <span className="material-symbols-outlined text-electric-violet text-[32px]">database_search</span>
                    </div>
                    <span className="font-label-caps text-label-caps text-electric-violet">RETRIEVAL</span>
                    <span className="font-body-xs text-on-surface-variant">{data.sourceCount} chunks</span>
                  </div>

                  {/* Connector 2 */}
                  <div className="hidden sm:block h-px flex-1 relative mx-2" style={{ background: 'linear-gradient(90deg, rgba(139,92,246,0.5), rgba(6,182,212,0.5))' }} />

                  {/* EVIDENCE node */}
                  <div className="flex flex-col items-center gap-2 z-10 sm:mb-10">
                    <div className="w-16 h-16 rounded-full flex items-center justify-center"
                      style={{ background: 'rgba(40,42,46,0.80)', backdropFilter: 'blur(4px)', border: `1px solid ${data.factualGrounded ? 'rgba(6,182,212,0.5)' : 'rgba(255,180,171,0.3)'}`, boxShadow: `0 0 20px ${data.factualGrounded ? 'rgba(6,182,212,0.2)' : 'rgba(255,180,171,0.1)'}` }}>
                      <span className={`material-symbols-outlined ${data.factualGrounded ? 'text-cyber-cyan' : 'text-red-400'}`}>policy</span>
                    </div>
                    <span className={`font-label-caps text-label-caps ${data.factualGrounded ? 'text-cyber-cyan' : 'text-red-400'}`}>EVIDENCE</span>
                    <span className="font-body-xs text-on-surface-variant">{groundingLabel}</span>
                  </div>

                  {/* Connector 3 */}
                  <div className="hidden sm:block h-px flex-1 relative mx-2" style={{ background: 'linear-gradient(90deg, rgba(6,182,212,0.5), rgba(160,120,255,0.5))' }}>
                    <div className="absolute -top-1.5 right-1/4 w-3 h-3 rounded-full bg-cyber-cyan" style={{ boxShadow: '0 0 10px #06B6D4' }} />
                  </div>

                  {/* ANSWER node */}
                  <div className="flex flex-col items-center gap-2 z-10">
                    <div className="w-24 h-24 rounded-full flex items-center justify-center"
                      style={{ background: 'rgba(40,42,46,0.90)', backdropFilter: 'blur(8px)', border: data.insufficientContext ? '2px solid #ffb4ab' : '2px solid #a078ff', boxShadow: data.insufficientContext ? '0 0 40px rgba(255,180,171,0.3)' : '0 0 40px rgba(160,120,255,0.3)' }}>
                      <span className={`material-symbols-outlined text-[40px]`} style={{ color: data.insufficientContext ? '#ffb4ab' : '#a078ff' }}>
                        {data.insufficientContext ? 'warning' : 'check_circle'}
                      </span>
                    </div>
                    <span className="font-label-caps text-label-caps font-bold" style={{ color: data.insufficientContext ? '#ffb4ab' : '#a078ff' }}>ANSWER</span>
                    {data.answer && (
                      <span className="font-body-xs text-on-surface-variant max-w-[140px] text-center truncate" title={data.answer}>
                        {data.answer.length > 30 ? data.answer.slice(0, 30) + '…' : data.answer}
                      </span>
                    )}
                  </div>
                </div>

                {/* Floating data labels */}
                <div className="mt-3 sm:mt-0 sm:absolute top-1/4 left-1/3 w-28 p-3 rounded text-center"
                  style={{ ...GLASS, border: '1px solid rgba(255,255,255,0.1)' }}>
                  <span className="font-label-code text-label-code text-electric-violet block mb-1">Retrieval</span>
                  <span className="font-body-sm text-on-surface">{data.retrievalScore.toFixed(3)}</span>
                </div>
                <div className="mt-3 sm:mt-0 sm:absolute bottom-1/3 right-1/4 w-28 p-3 rounded text-center"
                  style={{ ...GLASS, border: '1px solid rgba(255,255,255,0.1)' }}>
                  <span className="font-label-code text-label-code text-cyber-cyan block mb-1">Avg Score</span>
                  <span className="font-body-sm text-on-surface">{data.avgRetrievalScore.toFixed(3)}</span>
                </div>
              </div>
            </div>
          </div>

          {/* Right metrics column — col-span-4 */}
          <div className="col-span-12 xl:col-span-4 flex flex-col gap-8">

            {/* Answer Confidence */}
            <div className="rounded-xl p-6 flex flex-col justify-between relative overflow-hidden" style={{ ...GLASS, height: '192px' }}>
              <div className="absolute top-0 right-0 w-32 h-32 rounded-full blur-3xl pointer-events-none"
                style={{ background: 'rgba(139,92,246,0.10)' }} />
              <div className="relative z-10">
                <div className="flex justify-between items-start mb-2">
                  <h3 className="font-label-caps text-label-caps text-outline">Answer Confidence</h3>
                  <span className="material-symbols-outlined text-electric-violet text-[20px]">psychology_alt</span>
                </div>
                <p className="font-body-sm text-on-surface-variant">Confidence score, when the answering method reports one.</p>
              </div>
              <div className="flex items-end gap-3 mt-4 relative z-10">
                {confidencePercent === null ? <span className="text-on-surface font-semibold">Not reported</span> : (
                  <span className="text-on-surface font-bold leading-none" style={{ fontFamily: 'Geist', fontSize: '52px', letterSpacing: '-0.05em' }}>
                    {confidencePercent}%
                  </span>
                )}
              </div>
            </div>

            {/* Factual Grounding */}
            <div className="rounded-xl p-6 flex flex-col justify-between relative overflow-hidden" style={{ ...GLASS, height: '192px' }}>
              <div className="absolute bottom-0 left-0 w-32 h-32 rounded-full blur-3xl pointer-events-none"
                style={{ background: 'rgba(6,182,212,0.10)' }} />
              <div className="relative z-10">
                <div className="flex justify-between items-start mb-2">
                  <h3 className="font-label-caps text-label-caps text-outline">Factual Grounding</h3>
                  <span className="material-symbols-outlined text-cyber-cyan text-[20px]">verified</span>
                </div>
                <p className="font-body-sm text-on-surface-variant">Factual assessment reported for the answer.</p>
              </div>
              <div className="flex items-center gap-4 mt-4 relative z-10">
                <div className="px-4 py-2 rounded inline-flex" style={{ border: `1px solid ${groundingColor}40`, background: `${groundingColor}15` }}>
                  <span className="font-semibold" style={{ color: groundingColor, fontFamily: 'Geist', fontSize: '24px' }}>{groundingLabel}</span>
                </div>
                {(!generation || data.factualGrounded) && <div className="flex-1 h-2 rounded-full overflow-hidden" style={{ background: 'rgba(29,32,35,1)' }}>
                  <div className="h-full rounded-full transition-all" style={{ width: `${groundingBarWidth}%`, background: groundingColor }} />
                </div>}
              </div>
            </div>

            {generation && (
              <div className="rounded-xl p-6 flex flex-col gap-3 relative" style={GLASS}>
                <div className="relative z-10">
                  <div className="flex justify-between items-start mb-2">
                    <h3 className="font-label-caps text-label-caps text-outline">Answer Verification</h3>
                    <span className="material-symbols-outlined text-cyber-cyan text-[20px]">fact_check</span>
                  </div>
                  {answerInfo && <p className="font-body-sm text-on-surface-variant">{answerInfo}</p>}
                </div>
                <div className="relative z-10">
                  <div className="flex flex-wrap items-center gap-3">
                    <span
                      className="px-3 py-1 rounded"
                      style={{
                        fontFamily: 'JetBrains Mono',
                        fontSize: '11px',
                        color: verification?.verified ? '#4ade80' : '#fbbf24',
                        border: '1px solid currentColor',
                      }}
                    >
                      {verificationLabel}
                    </span>
                    {verificationMetrics && <span className="font-body-xs text-on-surface-variant">{verificationMetrics}</span>}
                  </div>
                  {verification?.note && <p className="mt-2 font-body-xs text-on-surface-variant">{verification.note}</p>}
                  {unsupportedClaims.map((claim, index) => (
                    <p key={index} className="mt-1 text-red-300" style={{ fontFamily: 'Inter', fontSize: '10px' }}>
                      “{claim}”
                    </p>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Evidence Breakdown — backend-computed provenance for this query */}
          <div className="col-span-12 rounded-xl p-6 flex flex-col gap-6" style={GLASS}>
            <div className="flex flex-wrap justify-between items-start gap-6">
              <div className="max-w-2xl">
                <h3 className="font-semibold text-on-surface" style={{ fontFamily: 'Geist', fontSize: '24px' }}>
                  Evidence Breakdown
                </h3>
                <p className="font-body-sm text-on-surface-variant mt-1">
                  Retrieval paths recorded for the sources used in this answer.
                </p>
              </div>

            </div>

            <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-7 gap-4">
              {[
                {
                  label: 'Semantic sources',
                  value: data.semanticSourceCount ?? 'Not reported',
                  color: EVIDENCE_COLOR.SEMANTIC,
                  hint: 'Found by pgvector similarity alone.',
                },
                {
                  label: 'Structural chunk sources',
                  value: structuralChunkCount ?? 'Not reported',
                  color: EVIDENCE_COLOR['STRUCTURAL CHUNK'],
                  hint: 'Chunks reached through the document graph alone.',
                },
                {
                  label: 'Structural element sources',
                  value: data.structuralElementSourceCount ?? 'Not reported',
                  color: EVIDENCE_COLOR['STRUCTURAL ELEMENT'],
                  hint: 'Persisted document_structure_elements rows.',
                },
                {
                  label: 'Table row sources',
                  value: data.tableRowSourceCount ?? 'Not reported',
                  color: EVIDENCE_COLOR['TABLE ROW'],
                  hint: 'Compact table rows admitted by the query gate.',
                },
                {
                  label: 'Hybrid sources',
                  value: data.hybridSourceCount ?? 'Not reported',
                  color: EVIDENCE_COLOR.HYBRID,
                  hint: 'Found independently by both paths.',
                },
                {
                  label: 'Maximum structural hops',
                  value: data.structuralHopMax ?? 'Not reported',
                  color: EVIDENCE_COLOR['STRUCTURAL CHUNK'],
                  hint: 'Deepest graph expansion among the evidence.',
                },
                {
                  label: 'Path agreement',
                  value: data.pathAgreement === undefined ? 'Not reported' : data.pathAgreement ? 'YES' : 'NO',
                  color: data.pathAgreement === true ? EVIDENCE_COLOR.HYBRID : EVIDENCE_COLOR.SEMANTIC,
                  hint: 'At least one source supported by both paths.',
                },
              ].map((tile) => (
                <div
                  key={tile.label}
                  className="rounded-lg p-4 flex flex-col gap-2"
                  style={{ background: 'rgba(5,7,10,0.45)', border: `1px solid ${tile.color}33` }}
                >
                  <span className="font-label-caps text-label-caps text-outline">{tile.label}</span>
                  <span
                    className="font-bold leading-none"
                    style={{ fontFamily: 'Geist', fontSize: '32px', color: tile.color }}
                  >
                    {tile.value}
                  </span>
                  <span className="font-body-xs text-on-surface-variant">{tile.hint}</span>
                </div>
              ))}
            </div>

            <p className="font-body-xs text-on-surface-variant m-0">
              These counts describe <span className="text-on-surface">which path supplied each source</span>. They do not by
              themselves show which path determined the answer, and structural evidence is not claimed to have changed the
              answer unless the backend's own per-source provenance supports it. Section and element-type provenance is shown
              when the source recorded it at ingestion; legacy chunks that recorded none read{' '}
              <span className="text-on-surface">—</span> rather than an invented value.
            </p>
          </div>

          {/* Source References table — col-span-12 */}
          <div className="col-span-12 rounded-xl flex flex-col overflow-hidden" style={GLASS}>
            <div className="p-6 flex justify-between items-center"
              style={{ background: 'rgba(5,7,10,0.40)', backdropFilter: 'blur(12px)', borderBottom: '1px solid rgba(255,255,255,0.05)' }}>
              <div>
                <h3 className="font-semibold text-on-surface" style={{ fontFamily: 'Geist', fontSize: '24px' }}>
                  Source References &amp; Traceability
                </h3>
                <p className="font-body-sm text-on-surface-variant mt-1">
                  {data.sources.length} source{data.sources.length !== 1 ? 's' : ''} from {data.uniqueDocuments} document{data.uniqueDocuments !== 1 ? 's' : ''}
                </p>
                {/* The path/provenance counts previously inlined here moved
                    into the dedicated "Evidence Breakdown" section below,
                    where all six backend-computed signals are shown together. */}
              </div>
            </div>
            <div className="overflow-x-auto" tabIndex={data.sources.length ? 0 : undefined} role="region" aria-label="Source references">
              {data.sources.length === 0 ? (
                <div className="p-8 text-center">
                  <span className="material-symbols-outlined text-outline text-[48px] mb-3 block">search_off</span>
                  <p className="font-body-base text-on-surface-variant">
                    No source references yet. Ask a question in the workspace to see real evidence here.
                  </p>
                </div>
              ) : (
                <table className="w-full text-left">
                  <thead>
                    <tr style={{ borderBottom: '1px solid rgba(73,68,84,0.3)' }}>
                      <th className="font-label-caps text-label-caps text-outline p-4 font-normal">Document</th>
                      <th className="font-label-caps text-label-caps text-outline p-4 font-normal">Relevance</th>
                      <th className="font-label-caps text-label-caps text-outline p-4 font-normal">Content Snippet</th>
                      <th className="font-label-caps text-label-caps text-outline p-4 font-normal">Page</th>
                      <th className="font-label-caps text-label-caps text-outline p-4 font-normal">Evidence</th>
                      <th className="font-label-caps text-label-caps text-outline p-4 font-normal text-right">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.sources.map((ref, i) => (
                      <tr
                        key={ref.id}
                        className="hover:bg-surface-bright/10 transition-colors cursor-pointer group"
                        style={{ borderBottom: i < data.sources.length - 1 ? '1px solid rgba(73,68,84,0.2)' : 'none' }}
                      >
                        <td className="p-4 font-label-code text-label-code text-on-surface flex items-center gap-3">
                          <span className="material-symbols-outlined text-outline group-hover:text-cyber-cyan transition-colors">
                            description
                          </span>
                          <span className="max-w-[180px] truncate" title={ref.documentName}>{ref.documentName}</span>
                        </td>
                        <td className="p-4">
                          <div className="flex items-center gap-2">
                            <span className="font-body-sm text-on-surface-variant">{ref.relevanceScore.toFixed(2)}</span>
                            <div className="w-16 h-1 rounded-full overflow-hidden" style={{ background: 'rgba(29,32,35,1)' }}>
                              <div className="h-full rounded-full"
                                style={{ width: `${ref.relevanceScore * 100}%`, background: ref.status === 'MARGINAL' ? '#958ea0' : '#8B5CF6' }} />
                            </div>
                          </div>
                        </td>
                        <td className="p-4 max-w-[220px] align-top">
                          <span className="font-body-sm text-on-surface-variant block truncate" title={ref.content}>
                            {ref.content || '—'}
                          </span>
                          {/* Element-level provenance the endpoint does report.
                              Heading/section and element type are not returned
                              today, so they render as not-reported ('—') rather
                              than an invented value. */}
                          {ref.evidenceKind === 'structure_element' && (
                            <span className="font-label-code text-label-code text-outline block mt-1">
                              TYPE {ref.elementType ?? '—'} · SECTION {ref.section ?? '—'}
                            </span>
                          )}
                          {/* Table-row provenance — exact persisted values only;
                              a value the backend did not report reads '—'. */}
                          {ref.evidenceKind === 'table_row' && (
                            <span
                              className="font-label-code text-label-code block mt-1"
                              style={{ color: EVIDENCE_COLOR['TABLE ROW'] }}
                            >
                              TABLE ROW · ROW {ref.rowIndex ?? '—'} · TABLE {ref.tableElementId ?? '—'}
                            </span>
                          )}
                          {ref.knowledgeGraphPath && <p className="mt-1 text-sm break-words">{ref.knowledgeGraphPath}</p>}
                          {ref.knowledgeGraphPredicate && <p className="mt-1 text-sm">Relation {ref.knowledgeGraphPredicate}</p>}
                          {ref.knowledgeGraphQuote && <blockquote className="mt-1 text-sm break-words">“{ref.knowledgeGraphQuote}”</blockquote>}
                          {!!ref.spatialRegions?.length && (
                            <p className="mt-1 text-sm">
                              {ref.spatialRegions.length} page {ref.spatialRegions.length === 1 ? 'region' : 'regions'} recorded
                            </p>
                          )}
                          {ref.evidenceKind === 'table_row' && (
                            <span className="font-label-code text-label-code text-outline block mt-1">
                              SECTION {ref.section ?? '—'} · HEADER REPEATED{' '}
                              {ref.headerRepeated === true
                                ? 'Yes'
                                : ref.headerRepeated === false
                                  ? 'No'
                                  : '—'}{' '}
                              · PATH {ref.retrievalPath ?? '—'}
                            </span>
                          )}
                        </td>
                        <td className="p-4 font-body-sm text-on-surface-variant">
                          {ref.page !== null ? ref.page : '—'}
                        </td>
                        <td className="p-4">
                          <span
                            className="inline-flex items-center gap-2 px-2 py-1 rounded font-label-code text-label-code whitespace-nowrap"
                            style={{
                              color: evidenceColor(ref),
                              background: `${evidenceColor(ref)}1a`,
                              border: `1px solid ${evidenceColor(ref)}33`,
                            }}
                          >
                            <span
                              className="w-1.5 h-1.5 rounded-full shrink-0"
                              style={{ background: evidenceColor(ref) }}
                            />
                            {evidenceLabel(ref)}
                            {ref.structuralHops !== null && ref.structuralHops !== undefined
                              ? ` · HOP ${ref.structuralHops}`
                              : ''}
                            {ref.knowledgeGraphHops != null ? ` · HOPS ${ref.knowledgeGraphHops}` : ''}
                          </span>
                        </td>
                        <td className="p-4 text-right">
                          <span className="inline-flex items-center gap-1 font-label-code text-label-code" style={{ color: statusColor(ref.status) }}>
                            <span className="w-1.5 h-1.5 rounded-full" style={{ background: statusColor(ref.status) }} />
                            {ref.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}

      {!loading && !error && !data && (
        <div className="rounded-xl p-12 text-center" style={GLASS}>
          <span className="material-symbols-outlined text-outline text-[64px] mb-4 block">analytics</span>
          <h3 className="font-semibold text-on-surface mb-2" style={{ fontFamily: 'Geist', fontSize: '28px' }}>No Query Data</h3>
          <p className="font-body-base text-on-surface-variant max-w-md mx-auto">
            Ask a question in the workspace to see real reliability data here. All metrics come from the actual RAG pipeline — nothing is fabricated.
          </p>
        </div>
      )}
    </div>
  );
};
