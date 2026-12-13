import React, { useRef, useState } from 'react';
import {
  CheckCircle2,
  Download,
  Eye,
  EyeOff,
  FileText,
  Loader2,
  Paperclip,
  Star,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '../api/client';
import type { ProfileDocument } from '../types/api';
import { useToast } from './Toast';

interface DocumentAttachmentZoneProps {
  sectionKey: string;
  category: string;
  title: string;
  subtitle?: string;
  accept?: string;
  documents: ProfileDocument[];
  onRefresh: () => Promise<void>;
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes < 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const DocumentAttachmentZone: React.FC<DocumentAttachmentZoneProps> = ({
  sectionKey,
  category,
  title,
  subtitle,
  accept = '.pdf,.doc,.docx,.txt,.md,.png,.jpg,.jpeg',
  documents,
  onRefresh,
}) => {
  const toast = useToast();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [label, setLabel] = useState('');
  const [isPrimary, setIsPrimary] = useState(documents.length === 0);
  const [uploading, setUploading] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [previewDocId, setPreviewDocId] = useState<number | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const sectionDocs = documents.filter((d) => d.section_key === sectionKey);

  const handleUploadFile = async (file: File) => {
    setUploading(true);
    try {
      const effectiveLabel = label.trim() || file.name.replace(/\.[^.]+$/, '');
      const uploaded = await api.uploadDocument({
        file,
        category,
        section_key: sectionKey,
        label: effectiveLabel,
        is_primary: isPrimary || sectionDocs.length === 0,
      });
      setLabel('');
      setIsPrimary(false);
      await onRefresh();
      toast.success(
        `Attached "${uploaded.label || uploaded.filename}"`,
        uploaded.extracted_text
          ? `Extracted ${uploaded.extracted_text.length.toLocaleString()} characters for Local AI tailoring.`
          : 'Stored in your Document Vault.'
      );
    } catch (err) {
      toast.error('Upload failed', err instanceof Error ? err.message : 'Unable to upload document');
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  };

  const handleDelete = async (doc: ProfileDocument) => {
    setDeletingId(doc.id);
    try {
      await api.deleteDocument(doc.id);
      if (previewDocId === doc.id) setPreviewDocId(null);
      await onRefresh();
      toast.info(`Removed "${doc.label || doc.filename}" from Vault`);
    } catch (err) {
      toast.error('Delete failed', err instanceof Error ? err.message : 'Unable to delete document');
    } finally {
      setDeletingId(null);
    }
  };

  const handleSetPrimaryViaReupload = async (doc: ProfileDocument) => {
    try {
      const downloadRes = await fetch(doc.download_url || api.getDocumentDownloadUrl(doc.id));
      if (!downloadRes.ok) throw new Error('Could not read file to promote as primary');
      const blob = await downloadRes.blob();
      const file = new File([blob], doc.filename, { type: doc.mime_type || 'application/octet-stream' });
      await api.uploadDocument({
        file,
        category: doc.category,
        section_key: doc.section_key,
        label: doc.label || doc.filename,
        is_primary: true,
      });
      await api.deleteDocument(doc.id);
      await onRefresh();
      toast.success(`Set "${doc.label || doc.filename}" as primary`);
    } catch (err) {
      toast.error('Could not update primary file', err instanceof Error ? err.message : 'Unknown error');
    }
  };

  return (
    <div className="mt-4 rounded-xl border border-slate-200/90 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-100 dark:bg-indigo-950/70 text-indigo-600 dark:text-indigo-400">
            <Paperclip className="h-3.5 w-3.5" />
          </div>
          <div>
            <h4 className="text-xs font-semibold text-slate-800 dark:text-slate-100 flex items-center gap-2">
              {title}
              <span className="rounded-full bg-slate-200/80 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-mono text-slate-600 dark:text-slate-400">
                {sectionKey}
              </span>
            </h4>
            {subtitle && (
              <p className="text-[11px] text-slate-500 dark:text-slate-400">{subtitle}</p>
            )}
          </div>
        </div>
        <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
          {sectionDocs.length} {sectionDocs.length === 1 ? 'file' : 'files'} attached
        </span>
      </div>

      {/* Upload Bar + Dropzone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragging(false);
          const dropped = e.dataTransfer.files?.[0];
          if (dropped) void handleUploadFile(dropped);
        }}
        className={`rounded-lg border border-dashed p-3 transition ${
          isDragging
            ? 'border-indigo-500 bg-indigo-50/60 dark:bg-indigo-950/30'
            : 'border-slate-300 dark:border-slate-700 bg-white/80 dark:bg-slate-900/60'
        }`}
      >
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
          <input
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Optional label (e.g., Master CV 2026, Official Transcript)"
            className="input-field sm:flex-1 text-xs py-1.5"
          />
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none whitespace-nowrap">
            <input
              type="checkbox"
              checked={isPrimary}
              onChange={(e) => setIsPrimary(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
            Primary
          </label>
          <input
            ref={inputRef}
            type="file"
            accept={accept}
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleUploadFile(f);
            }}
          />
          <button
            type="button"
            disabled={uploading}
            onClick={() => inputRef.current?.click()}
            className="btn-secondary text-xs py-1.5 px-3 whitespace-nowrap"
          >
            {uploading ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Uploading...
              </>
            ) : (
              <>
                <UploadCloud className="h-3.5 w-3.5 text-indigo-500" />
                Upload or Drop File
              </>
            )}
          </button>
        </div>
      </div>

      {/* Attached Documents List */}
      {sectionDocs.length > 0 && (
        <div className="mt-3 space-y-2">
          {sectionDocs.map((doc) => {
            const hasText = Boolean(doc.extracted_text && doc.extracted_text.trim().length > 0);
            const isPreviewOpen = previewDocId === doc.id;
            return (
              <div
                key={doc.id}
                className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-2.5 transition"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5 min-w-0 flex-1">
                    <FileText className="h-4 w-4 text-indigo-500 shrink-0" />
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="text-xs font-semibold text-slate-900 dark:text-slate-100 truncate">
                          {doc.label || doc.filename}
                        </span>
                        {doc.is_primary && (
                          <span className="badge bg-amber-100 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200/80 dark:border-amber-800/60 text-[10px]">
                            <Star className="h-2.5 w-2.5 fill-current" /> Primary
                          </span>
                        )}
                        {hasText ? (
                          <span className="badge bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 text-[10px]">
                            <CheckCircle2 className="h-2.5 w-2.5" />
                            Text Extracted ({doc.extracted_text!.length.toLocaleString()} chars)
                          </span>
                        ) : (
                          <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 text-[10px]">
                            Stored Attachment
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
                        {doc.filename} · {formatBytes(doc.file_size)} · {doc.category}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-1 shrink-0">
                    {!doc.is_primary && (
                      <button
                        type="button"
                        onClick={() => void handleSetPrimaryViaReupload(doc)}
                        className="btn-ghost text-xs px-2 py-1"
                        title="Promote as primary attachment for this section"
                      >
                        <Star className="h-3.5 w-3.5" />
                        <span className="hidden md:inline">Primary</span>
                      </button>
                    )}
                    {hasText && (
                      <button
                        type="button"
                        onClick={() => setPreviewDocId(isPreviewOpen ? null : doc.id)}
                        className="btn-ghost text-xs px-2 py-1"
                        title="Preview extracted text"
                      >
                        {isPreviewOpen ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                        <span className="hidden md:inline">{isPreviewOpen ? 'Hide' : 'Preview'}</span>
                      </button>
                    )}
                    <a
                      href={doc.download_url || api.getDocumentDownloadUrl(doc.id)}
                      target="_blank"
                      rel="noreferrer"
                      download={doc.filename}
                      className="btn-ghost text-xs px-2 py-1"
                      title="Download document"
                    >
                      <Download className="h-3.5 w-3.5" />
                    </a>
                    <button
                      type="button"
                      disabled={deletingId === doc.id}
                      onClick={() => void handleDelete(doc)}
                      className="btn-ghost text-xs px-2 py-1 text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40"
                      title="Delete document"
                    >
                      {deletingId === doc.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Trash2 className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>
                </div>

                {isPreviewOpen && doc.extracted_text && (
                  <div className="mt-2.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3 max-h-48 overflow-y-auto">
                    <pre className="whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-slate-700 dark:text-slate-300">
                      {doc.extracted_text.slice(0, 4000)}
                      {doc.extracted_text.length > 4000 ? '\n\n... [truncated preview]' : ''}
                    </pre>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
