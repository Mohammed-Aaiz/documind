import { useCallback, useEffect, useRef, useState } from 'react';
import { apiCreateSession, apiGetConversation, apiListSessions, apiStreamConversation, apiDeleteSession, ApiConversationAnswer, ApiConversationTurn } from '../../lib/api';
import type { ChatMessage, ChatSession, WorkspaceMode, WorkspaceTask } from '../../types';
import type { VoiceServerAnswer } from '../../lib/voiceStream';

interface ModeState {
  activeSessionId: string | null; sessions: ChatSession[]; messages: ChatMessage[]; chatInput: string;
  documentIds: string[] | null; answerMode: 'original' | 'simple'; answerFormat: '5' | '10' | '15'; task: WorkspaceTask; busy: boolean; loading: boolean;
  error: string | null; sessionsError: string | null; memoryBackend: string | null;
}
const initial = (mode: WorkspaceMode): ModeState => ({ activeSessionId: null, sessions: [], messages: [], chatInput: '', documentIds: null, answerMode: 'original', answerFormat: '10',
  task: mode === 'student' ? 'answer' : 'synthesis', busy: false, loading: false, error: null, sessionsError: null, memoryBackend: null });
const fresh = () => ({ student: initial('student'), research: initial('research') });

function documentScopeFromHistory(turns: ApiConversationTurn[]): string[] | null {
  const assistant = [...turns].reverse().find((turn) => turn.role === 'assistant');
  const ids = assistant?.metadata?.evidenceSelection?.documentIds;
  return Array.isArray(ids) && ids.every((id) => typeof id === 'string') ? ids : null;
}

function messagesFromHistory(turns: ApiConversationTurn[], answer?: ApiConversationAnswer | VoiceServerAnswer): ChatMessage[] {
  const last = turns.map((turn) => turn.role).lastIndexOf('assistant');
  return turns.map((turn, index) => ({ id: `turn-${index}-${turn.createdAt}`, sender: turn.role === 'user' ? 'user' : 'oracle',
    text: turn.content, timestamp: turn.createdAt,
    ...(turn.role === 'assistant' && turn.metadata ? { ...turn.metadata, engine: turn.metadata.engine as ChatMessage['engine'] } : {}),
    ...(index === last && answer ? {
      sources: answer.sources, verification: answer.verification, warnings: answer.warnings,
      engine: answer.engine as ChatMessage['engine'], model: answer.model, marks: answer.marks,
      insufficientContext: answer.insufficientContext,
      answerMode: answer.answerMode, originalAnswer: answer.originalAnswer,
      simplificationStatus: answer.simplificationStatus, evidenceSelection: answer.evidenceSelection,
      latencyMs: 'latencyMs' in answer ? answer.latencyMs : undefined,
    } : {}) }));
}

export function useWorkspaceChats(workspace: WorkspaceMode, identity: string) {
  const [states, setStates] = useState(fresh);
  const stateRef = useRef(states); stateRef.current = states;
  const modeRef = useRef(workspace); modeRef.current = workspace;
  const epoch = useRef(0);
  const scopes = useRef(new Map<string, string[] | null>());
  const controller = useRef<AbortController | null>(null);
  const pendingList = useRef<{ mode: WorkspaceMode; epoch: number; abort: AbortController; promise: Promise<void> } | null>(null);
  const update = useCallback((mode: WorkspaceMode, patch: Partial<ModeState> | ((previous: ModeState) => Partial<ModeState>)) => {
    setStates((previous) => {
      const next = { ...previous, [mode]: { ...previous[mode], ...(typeof patch === 'function' ? patch(previous[mode]) : patch) } };
      stateRef.current = next; return next;
    });
  }, []);
  const cancelMessage = useCallback(() => {
    const previousEpoch = epoch.current;
    epoch.current++; controller.current?.abort(); controller.current = null;
    pendingList.current?.abort.abort(); pendingList.current = null;
    update(modeRef.current, (state) => ({ busy: false, loading: false,
      chatInput: state.busy ? state.messages.find((message) => message.id === `user-${previousEpoch}`)?.text ?? state.chatInput : state.chatInput,
      messages: state.messages.filter((message) => !message.streaming && message.id !== `user-${previousEpoch}`) }));
  }, [update]);
  const refreshSessions = useCallback(async (mode = modeRef.current) => {
    const requestEpoch = epoch.current;
    const pending = pendingList.current;
    if (pending?.mode === mode && pending.epoch === requestEpoch) return pending.promise;
    pending?.abort.abort();
    const abort = new AbortController();
    update(mode, { loading: true });
    const current = () => requestEpoch === epoch.current && !abort.signal.aborted && pendingList.current?.abort === abort;
    const promise = Promise.resolve().then(async () => {
      if (!current()) return;
      try {
        const sessions = await apiListSessions(mode, abort.signal);
        if (current()) update(mode, { sessions: sessions.filter((session) => (session.workspace ?? 'student') === mode), sessionsError: null });
      } catch (error) {
        if (current()) update(mode, { sessionsError: error instanceof Error ? error.message : 'Could not load chats.' });
      } finally {
        if (pendingList.current?.abort === abort) {
          pendingList.current = null;
          if (requestEpoch === epoch.current && !abort.signal.aborted) update(mode, { loading: false });
        }
      }
    });
    pendingList.current = { mode, epoch: requestEpoch, abort, promise };
    return promise;
  }, [update]);
  useEffect(() => {
    epoch.current++; controller.current?.abort(); scopes.current.clear(); setStates(fresh());
    return () => {
      epoch.current++;
      controller.current?.abort();
      controller.current = null;
      pendingList.current?.abort.abort();
      pendingList.current = null;
    };
  }, [identity]);
  useEffect(() => { if (identity) void refreshSessions(workspace); }, [workspace, identity, refreshSessions]);

  const startNewConversation = useCallback(async () => {
    cancelMessage(); const mode = modeRef.current; const requestEpoch = epoch.current;
    update(mode, { loading: true, error: null });
    try {
      const session = await apiCreateSession(mode);
      if (requestEpoch !== epoch.current) return;
      scopes.current.set(`${mode}:${session.id}`, null);
      update(mode, (state) => ({ activeSessionId: session.id, messages: [], chatInput: '', documentIds: null, sessions: [session, ...state.sessions] }));
    } catch (error) { if (requestEpoch === epoch.current) update(mode, { error: error instanceof Error ? error.message : 'Could not create a chat.' }); }
    finally { if (requestEpoch === epoch.current) update(mode, { loading: false }); }
  }, [cancelMessage, update]);

  const openConversation = useCallback(async (id: string) => {
    cancelMessage(); const mode = modeRef.current; const requestEpoch = epoch.current;
    const abort = new AbortController();
    controller.current = abort;
    update(mode, { activeSessionId: id, messages: [], documentIds: null, loading: true, error: null });
    try {
      const result = await apiGetConversation(id, mode, abort.signal);
      if (requestEpoch === epoch.current) update(mode, { messages: messagesFromHistory(result.messages), documentIds: scopes.current.has(`${mode}:${id}`) ? scopes.current.get(`${mode}:${id}`)! : documentScopeFromHistory(result.messages), memoryBackend: result.memoryBackend });
    } catch (error) { if (requestEpoch === epoch.current) update(mode, { activeSessionId: null, documentIds: null, error: error instanceof Error ? error.message : 'Could not load this chat.' }); }
    finally {
      if (requestEpoch === epoch.current) {
        controller.current = null;
        update(mode, { loading: false });
      }
    }
  }, [cancelMessage, update]);

  const deleteConversation = useCallback(async (id: string) => {
    cancelMessage(); const mode = modeRef.current; const requestEpoch = epoch.current;
    try {
      await apiDeleteSession(id, mode);
      scopes.current.delete(`${mode}:${id}`);
      if (requestEpoch === epoch.current) update(mode, (state) => ({ sessions: state.sessions.filter((session) => session.id !== id),
        ...(state.activeSessionId === id ? { activeSessionId: null, messages: [], documentIds: null } : {}) }));
    } catch (error) { if (requestEpoch === epoch.current) update(mode, { error: error instanceof Error ? error.message : 'Could not delete chat.' }); }
  }, [cancelMessage, update]);

  const sendMessage = useCallback(async () => {
    const mode = modeRef.current; const current = stateRef.current[mode];
    const text = current.chatInput.trim();
    if (!text || current.busy || current.loading || controller.current) return;
    if (current.documentIds?.length === 0) {
      update(mode, { error: 'Choose at least one source in the library before asking a question.' });
      return;
    }
    const requestEpoch = ++epoch.current;
    const abort = new AbortController(); controller.current = abort;
    update(mode, { busy: true, error: null });
    let sessionId = current.activeSessionId;
    const draftId = `draft-${requestEpoch}`;
    try {
      if (!sessionId) {
        const session = await apiCreateSession(mode);
        if (requestEpoch !== epoch.current) return;
        sessionId = session.id;
        scopes.current.set(`${mode}:${session.id}`, current.documentIds);
        update(mode, (state) => ({ activeSessionId: session.id, sessions: [session, ...state.sessions] }));
      }
      update(mode, (state) => ({ chatInput: '', messages: [...state.messages,
        { id: `user-${requestEpoch}`, sender: 'user', text, timestamp: new Date().toISOString() },
        { id: draftId, sender: 'oracle', text: '', timestamp: new Date().toISOString(), streaming: true }] }));
      const answer = await apiStreamConversation(sessionId, { question: text, workspace: mode, task: current.task, answerFormat: current.answerFormat, answerMode: current.answerMode, documentIds: current.documentIds }, (delta) => {
        if (requestEpoch !== epoch.current) return;
        update(mode, (state) => ({ messages: state.messages.map((message) => message.id === draftId ? { ...message, text: message.text + delta } : message) }));
      }, abort.signal);
      if (requestEpoch !== epoch.current) return;
      update(mode, { messages: messagesFromHistory(answer.history, answer), memoryBackend: answer.memoryBackend });
      // The server preview is the first user turn, so later replies do not change it.
      if (!current.sessions.find((session) => session.id === sessionId)?.preview) void refreshSessions(mode);
    } catch (error) {
      if (requestEpoch !== epoch.current || abort.signal.aborted) return;
      update(mode, (state) => ({ messages: state.messages.filter((message) => message.id !== draftId && message.id !== `user-${requestEpoch}`), chatInput: text,
        error: error instanceof Error ? error.message : 'The answer is unavailable. Please retry.' }));
    } finally {
      if (requestEpoch === epoch.current) { update(mode, { busy: false }); controller.current = null; }
    }
  }, [update, refreshSessions]);

  const applyVoiceAnswer = useCallback((answer: VoiceServerAnswer) => {
    update(workspace, { messages: messagesFromHistory(answer.history, answer), memoryBackend: answer.memoryBackend });
    const state = stateRef.current[workspace];
    if (!state.sessions.find((session) => session.id === state.activeSessionId)?.preview) void refreshSessions(workspace);
  }, [workspace, update, refreshSessions]);
  const setDocumentIds = useCallback((documentIds: string[] | null) => {
    const id = stateRef.current[workspace].activeSessionId;
    if (id) scopes.current.set(`${workspace}:${id}`, documentIds);
    update(workspace, { documentIds });
  }, [workspace, update]);
  const current = states[workspace];
  return { ...current, sessionsLoading: current.loading, chatError: current.error, isSending: current.busy,
    isConversationMode: current.activeSessionId !== null, startNewConversation, openConversation, deleteConversation,
    sendMessage, cancelMessage, applyVoiceAnswer, refreshSessions,
    setChatInput: (chatInput: string) => update(workspace, { chatInput }),
    setDocumentIds,
    setAnswerMode: (answerMode: 'original' | 'simple') => update(workspace, { answerMode }),
    setAnswerFormat: (answerFormat: '5' | '10' | '15') => update(workspace, { answerFormat }),
    setTask: (task: WorkspaceTask) => update(workspace, { task }),
    setMemoryBackend: (memoryBackend: string) => update(workspace, { memoryBackend }),
    backToHomepage: () => { cancelMessage(); update(workspace, { activeSessionId: null, messages: [], documentIds: null }); },
  };
}
