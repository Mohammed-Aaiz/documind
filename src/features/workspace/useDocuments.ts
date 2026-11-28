import { useCallback, useEffect, useRef, useState } from 'react';
import { apiDeleteDocument, apiListDocuments, apiUploadDocument, apiReprocessDocument, ApiDocument } from '../../lib/api';
import type { DocumentFile, DocumentStatus } from '../../types';
import { SOURCE_UPLOAD_EXTENSIONS } from './config';

const statuses: DocumentStatus[] = ['uploading', 'processing', 'ready', 'partial', 'error'];
function documentFile(doc: ApiDocument): DocumentFile {
  return { id: doc.id, name: doc.name, type: doc.fileType as DocumentFile['type'], chunkCount: doc.chunkCount,
    size: doc.fileSize < 1048576 ? `${Math.ceil(doc.fileSize / 1024)} KB` : `${(doc.fileSize / 1048576).toFixed(1)} MB`,
    status: statuses.includes(doc.status as DocumentStatus) ? doc.status as DocumentStatus : 'unknown' };
}

export function useDocuments(identity: string) {
  const [files, setFiles] = useState<DocumentFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [filesLoading, setFilesLoading] = useState(false);
  const [reprocessing, setReprocessing] = useState<string | null>(null);
  const identityRef = useRef(identity); identityRef.current = identity;
  const mutation = useRef(0);
  const refreshRequest = useRef<{ abort: AbortController; version: number; promise: Promise<void> } | null>(null);
  const refreshFiles = useCallback(async () => {
    if (!identity || identityRef.current !== identity) return;
    const version = mutation.current;
    const pending = refreshRequest.current;
    if (pending?.version === version) return pending.promise;
    pending?.abort.abort();
    const abort = new AbortController();
    setFilesLoading(true);
    const current = () => !abort.signal.aborted && identityRef.current === identity && refreshRequest.current?.abort === abort;
    const promise = Promise.resolve().then(async () => {
      if (!current()) return;
      try {
        const documents = await apiListDocuments(abort.signal);
        if (current() && version === mutation.current) {
          const next = documents.map(documentFile);
          setFiles((previous) => previous.length === next.length && next.every((doc, index) => {
            const prior = previous[index];
            return prior.id === doc.id && prior.name === doc.name && prior.type === doc.type &&
              prior.size === doc.size && prior.chunkCount === doc.chunkCount && prior.status === doc.status;
          }) ? previous : next);
          setListError(null);
        }
      } catch (error) {
        if (current() && version === mutation.current) setListError(error instanceof Error ? error.message : 'Could not load your documents.');
      } finally {
        if (current()) {
          refreshRequest.current = null;
          setFilesLoading(false);
        }
      }
    });
    refreshRequest.current = { abort, version, promise };
    return promise;
  }, [identity]);
  useEffect(() => {
    identityRef.current = identity;
    mutation.current++;
    setFiles([]); setUploading(false); setFilesLoading(false); setUploadError(null); setListError(null); setReprocessing(null);
    if (identity) void refreshFiles();
    return () => {
      if (identityRef.current === identity) identityRef.current = '';
      refreshRequest.current?.abort.abort();
      refreshRequest.current = null;
    };
  }, [identity, refreshFiles]);
  const hasProcessingFiles = files.some((file) => file.status === 'processing');
  useEffect(() => {
    if (!hasProcessingFiles || !identity) return;
    const refreshVisible = () => { if (!document.hidden) void refreshFiles(); };
    const timer = window.setInterval(refreshVisible, 4000);
    document.addEventListener('visibilitychange', refreshVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshVisible);
    };
  }, [hasProcessingFiles, identity, refreshFiles]);
  const addFiles = useCallback(async (raw: File[]) => {
    if (!identity) return;
    setUploading(true); setUploadError(null);
    for (const file of raw) {
      if (identityRef.current !== identity) return;
      const extension = /\.[^.]+$/.exec(file.name.toLowerCase())?.[0];
      if (!extension || !SOURCE_UPLOAD_EXTENSIONS.includes(extension)) {
        setUploadError('Choose a PDF, DOCX, TXT, PNG, or JPEG file.');
        continue;
      }
      try { const uploaded = documentFile(await apiUploadDocument(file)); if (identityRef.current === identity) { mutation.current++; setFiles((items) => [uploaded, ...items.filter((item) => item.id !== uploaded.id)]); } }
      catch (error) { if (identityRef.current === identity) setUploadError(error instanceof Error ? error.message : 'Upload failed.'); }
    }
    if (identityRef.current === identity) setUploading(false);
  }, [identity]);
  const removeFile = useCallback(async (id: string) => {
    try { await apiDeleteDocument(id); if (identityRef.current === identity) { mutation.current++; setFiles((items) => items.filter((item) => item.id !== id)); } }
    catch (error) { if (identityRef.current === identity) setUploadError(error instanceof Error ? error.message : 'Could not delete this document.'); }
  }, [identity]);
  const reprocessFile = useCallback(async (id: string) => {
    if (reprocessing) return;
    setReprocessing(id); setUploadError(null);
    try {
      const document = documentFile(await apiReprocessDocument(id));
      if (identityRef.current === identity) { mutation.current++; setFiles((items) => items.map((item) => item.id === id ? document : item)); }
    } catch (error) { if (identityRef.current === identity) setUploadError(error instanceof Error ? error.message : 'Could not retry processing.'); }
    finally { if (identityRef.current === identity) setReprocessing(null); }
  }, [identity, reprocessing]);
  return { files, uploading, uploadError, listError, filesLoading, reprocessing, refreshFiles, addFiles, removeFile, reprocessFile };
}
