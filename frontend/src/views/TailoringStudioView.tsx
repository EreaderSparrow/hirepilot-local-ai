import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ClipboardCopy,
  Download,
  ExternalLink,
  FileCheck2,
  FileSignature,
  FileText,
  FolderOpen,
  HelpCircle,
  Loader2,
  MonitorPlay,
  Paperclip,
  Puzzle,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  Wand2,
} from 'lucide-react';
import { api } from '../api/client';
import { ScoreGauge } from '../components/ScoreGauge';
import { useToast } from '../components/Toast';
import type {
  ApplicationRecord,
  AutofillPackage,
  LaunchSessionResponse,
  ProfileDocument,
} from '../types/api';

interface TailoringStudioViewProps {
  applications: ApplicationRecord[];
  documents: ProfileDocument[];
  initialSelectedAppId?: number | null;
  onRefreshApplications: () => Promise<void>;
  onNavigateToDiscover: () => void;
}

const PIPELINE_TABS = [
  { id: 'all', label: 'All' },
  { id: 'ready_to_apply', label: 'Ready to Apply' },
  { id: 'awaiting_human_verification', label: 'Awaiting Human Verification' },
  { id: 'applied', label: 'Applied' },
  { id: 'interview', label: 'Interview' },
  { id: 'offer', label: 'Offer' },
];

const STATUS_META: Record<string, { label: string; badge: string }> = {
  queued: {
    label: 'Queued',
    badge: 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300',
  },
  ready_to_apply: {
    label: 'Ready to Apply',
    badge: 'bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300',
  },
  awaiting_human_verification: {
    label: 'Awaiting Human Verification',
    badge: 'bg-amber-100 dark:bg-amber-950/70 text-amber-700 dark:text-amber-300',
  },
  applied: {
    label: 'Applied',
    badge: 'bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300',
  },
  interview: {
    label: 'Interview',
    badge: 'bg-sky-100 dark:bg-sky-950/70 text-sky-700 dark:text-sky-300',
  },
  offer: {
    label: 'Offer',
    badge: 'bg-teal-100 dark:bg-teal-950/70 text-teal-700 dark:text-teal-300',
  },
  rejected: {
    label: 'Archived / Rejected',
    badge: 'bg-rose-100 dark:bg-rose-950/70 text-rose-700 dark:text-rose-300',
  },
};

function normalizeScreeningEntries(
  raw: ApplicationRecord['screening_answers_generated_json']
): Array<{ key: string; question: string; answer: string }> {
  if (!raw) return [];
  if (Array.isArray(raw)) {
    return raw.map((item, idx) => ({
      key: String(idx),
      question: item.question || `Question ${idx + 1}`,
      answer: item.answer || '',
    }));
  }
  return Object.entries(raw).map(([k, v]) => ({
    key: k,
    question: k.replace(/_/g, ' '),
    answer: typeof v === 'string' ? v : JSON.stringify(v),
  }));
}

export const TailoringStudioView: React.FC<TailoringStudioViewProps> = ({
  applications,
  documents,
  initialSelectedAppId,
  onRefreshApplications,
  onNavigateToDiscover,
}) => {
  const toast = useToast();
  const [pipelineTab, setPipelineTab] = useState<string>('all');
  const [selectedAppId, setSelectedAppId] = useState<number | null>(initialSelectedAppId ?? null);
  const [editorTab, setEditorTab] = useState<'cv' | 'intro' | 'docs' | 'screening'>('cv');

  // Editable draft buffers for active application
  const [cvDraft, setCvDraft] = useState('');
  const [introDraft, setIntroDraft] = useState('');
  const [attachedIds, setAttachedIds] = useState<number[]>([]);
  const [screeningDraft, setScreeningDraft] = useState<
    Array<{ key: string; question: string; answer: string }>
  >([]);
  const [hasEdits, setHasEdits] = useState(false);

  // Action states
  const [savingEdits, setSavingEdits] = useState(false);
  const [retailoring, setRetailoring] = useState(false);
  const [launchingBrowser, setLaunchingBrowser] = useState(false);
  const [preparingCopilot, setPreparingCopilot] = useState(false);
  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [sessionResult, setSessionResult] = useState<LaunchSessionResponse | null>(null);
  const [copilotPayload, setCopilotPayload] = useState<AutofillPackage | null>(null);

  useEffect(() => {
    if (initialSelectedAppId) {
      setSelectedAppId(initialSelectedAppId);
      setPipelineTab('all');
    }
  }, [initialSelectedAppId]);

  const filteredApps = useMemo(() => {
    if (pipelineTab === 'all') return applications;
    return applications.filter((a) => a.status === pipelineTab);
  }, [applications, pipelineTab]);

  const selectedApp = useMemo(() => {
    if (selectedAppId !== null) {
      const exact = applications.find((a) => a.id === selectedAppId);
      if (exact) return exact;
    }
    return filteredApps[0] || applications[0] || null;
  }, [applications, filteredApps, selectedAppId]);

  // Sync draft state whenever active application changes
  useEffect(() => {
    if (!selectedApp) return;
    setCvDraft(selectedApp.tailored_cv_markdown || '');
    setIntroDraft(selectedApp.tailored_intro_letter_text || '');
    setAttachedIds(
      Array.isArray(selectedApp.attached_document_ids_json)
        ? selectedApp.attached_document_ids_json
        : []
    );
    setScreeningDraft(normalizeScreeningEntries(selectedApp.screening_answers_generated_json));
    setHasEdits(false);
    setSessionResult(null);
    setCopilotPayload(null);
  }, [selectedApp?.id, selectedApp?.updated_at]);

  const tabCounts = useMemo(() => {
    const counts: Record<string, number> = { all: applications.length };
    for (const app of applications) {
      counts[app.status] = (counts[app.status] || 0) + 1;
    }
    return counts;
  }, [applications]);

  const handleSaveEdits = async () => {
    if (!selectedApp) return;
    setSavingEdits(true);
    try {
      const screeningObj: Record<string, string> = {};
      for (const entry of screeningDraft) {
        screeningObj[entry.question] = entry.answer;
      }
      await api.updateApplication(selectedApp.id, {
        tailored_cv_markdown: cvDraft,
        tailored_intro_letter_text: introDraft,
        attached_document_ids_json: attachedIds,
        screening_answers_generated_json: screeningObj,
      });
      setHasEdits(false);
      await onRefreshApplications();
      toast.success('Application changes saved');
    } catch (err) {
      toast.error('Failed to save changes', err instanceof Error ? err.message : 'Save error');
    } finally {
      setSavingEdits(false);
    }
  };

  const handleStatusChange = async (newStatus: string) => {
    if (!selectedApp) return;
    setUpdatingStatus(true);
    try {
      await api.updateApplication(selectedApp.id, { status: newStatus });
      await onRefreshApplications();
      toast.success(
        `Status updated to "${STATUS_META[newStatus]?.label || newStatus}"`
      );
    } catch (err) {
      toast.error('Status update failed', err instanceof Error ? err.message : 'Error');
    } finally {
      setUpdatingStatus(false);
    }
  };

  const handleRetailor = async () => {
    if (!selectedApp) return;
    setRetailoring(true);
    try {
      const res = await api.tailorJob(selectedApp.job_id);
      await onRefreshApplications();
      setSelectedAppId(res.application.id);
      toast.success(
        'Re-tailored CV & Letter of Introduction',
        res.ai_used
          ? `Refreshed with ${res.model_used} + regenerated PDFs.`
          : 'Refreshed using offline smart template engine + regenerated PDFs.'
      );
    } catch (err) {
      toast.error('Re-tailoring failed', err instanceof Error ? err.message : 'Error');
    } finally {
      setRetailoring(false);
    }
  };

  const handleLaunchAssistedApply = async () => {
    if (!selectedApp) return;
    setLaunchingBrowser(true);
    setSessionResult(null);
    try {
      const res = await api.launchAssistedSession(selectedApp.id);
      setSessionResult(res);
      await onRefreshApplications();
      toast.success(
        'Assisted Apply session launched',
        res.message || 'Review pre-filled fields in the visible browser window and complete Submit yourself.'
      );
    } catch (err) {
      toast.error(
        'Assisted Apply launch notice',
        err instanceof Error ? err.message : 'Unable to launch visible browser session'
      );
    } finally {
      setLaunchingBrowser(false);
    }
  };

  const handlePrepareCopilot = async () => {
    if (!selectedApp) return;
    setPreparingCopilot(true);
    try {
      const pkg = await api.prepareAutofill(selectedApp.id);
      setCopilotPayload(pkg);
      const copySummary = JSON.stringify(
        {
          application_id: selectedApp.id,
          company: selectedApp.job?.company,
          role: selectedApp.job?.title,
          fields: pkg.fields,
          screening_answers: pkg.screening_answers,
          files_ready: (pkg.files || []).map((f) => ({
            filename: f.filename,
            role: f.role,
            mime_type: f.mime_type,
          })),
        },
        null,
        2
      );
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(copySummary).catch(() => undefined);
      }
      toast.success(
        'Autofill package ready for Browser Copilot',
        `${Object.keys(pkg.fields || {}).length} fields & ${(pkg.files || []).length} attachments bundled (summary copied to clipboard).`
      );
    } catch (err) {
      toast.error(
        'Failed to prepare autofill package',
        err instanceof Error ? err.message : 'Error'
      );
    } finally {
      setPreparingCopilot(false);
    }
  };

  const toggleVaultAttachment = (docId: number) => {
    setAttachedIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId]
    );
    setHasEdits(true);
  };

  const copyText = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.info(`Copied ${label} to clipboard`);
    } catch {
      toast.warning('Clipboard unavailable', 'Please select and copy the text manually.');
    }
  };

  const cvPdfUrl =
    selectedApp?.download_urls?.cv_pdf ||
    (selectedApp ? `/api/applications/${selectedApp.id}/download/cv_pdf` : null);
  const introPdfUrl =
    selectedApp?.download_urls?.intro_letter_pdf ||
    (selectedApp ? `/api/applications/${selectedApp.id}/download/intro_letter_pdf` : null);

  return (
    <div className="space-y-4">
      {/* Top Pipeline Filter Tabs */}
      <div className="card p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {PIPELINE_TABS.map((tab) => {
            const active = pipelineTab === tab.id;
            const count = tabCounts[tab.id] || 0;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setPipelineTab(tab.id)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  active
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'bg-slate-100/80 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 hover:bg-slate-200/80 dark:hover:bg-slate-800'
                }`}
              >
                {tab.label}
                <span
                  className={`rounded-full px-1.5 py-0.2 text-[10px] ${
                    active
                      ? 'bg-white/20 text-white'
                      : 'bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200'
                  }`}
                >
                  {count}
                </span>
              </button>
            );
          })}
        </div>

        <button
          type="button"
          onClick={() => void onRefreshApplications()}
          className="btn-secondary text-xs py-1.5 px-2.5"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh Pipeline
        </button>
      </div>

      {/* Empty State */}
      {applications.length === 0 ? (
        <div className="card p-12 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400 mb-3">
            <Sparkles className="h-6 w-6" />
          </div>
          <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
            Your Tailoring Studio is Ready
          </h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400 max-w-md mx-auto">
            Discover jobs or clip a posting, then click <strong>Tailor CV & Intro Letter</strong> to generate ATS-friendly PDFs, screening answers, and matched vault attachments.
          </p>
          <button
            type="button"
            onClick={onNavigateToDiscover}
            className="btn-primary mt-4"
          >
            Go to Job Discovery Hub
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          {/* Left Pipeline List */}
          <div className="lg:col-span-4 space-y-2 max-h-[calc(100vh-13rem)] overflow-y-auto pr-0.5">
            {filteredApps.length === 0 ? (
              <div className="card p-6 text-center text-xs text-slate-500 dark:text-slate-400">
                No applications in this pipeline stage.
              </div>
            ) : (
              filteredApps.map((app) => {
                const isSelected = selectedApp?.id === app.id;
                const meta = STATUS_META[app.status] || {
                  label: app.status,
                  badge: 'bg-slate-100 text-slate-700',
                };
                return (
                  <button
                    key={app.id}
                    type="button"
                    onClick={() => setSelectedAppId(app.id)}
                    className={`w-full text-left card p-3.5 transition ${
                      isSelected
                        ? 'ring-2 ring-indigo-500 border-indigo-400 dark:border-indigo-600 bg-indigo-50/30 dark:bg-indigo-950/25'
                        : 'hover:border-slate-300 dark:hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-slate-900 dark:text-slate-100 truncate">
                          {app.job?.title || `Job #${app.job_id}`}
                        </p>
                        <p className="text-xs text-slate-500 dark:text-slate-400 truncate mt-0.5">
                          {app.job?.company || 'Company'} · {app.job?.location || 'Remote'}
                        </p>
                      </div>
                      <ScoreGauge score={app.match_score ?? app.job?.match_score} size="sm" />
                    </div>
                    <div className="mt-2.5 flex items-center justify-between gap-2">
                      <span className={`badge text-[10px] ${meta.badge}`}>{meta.label}</span>
                      <span className="text-[11px] text-slate-400">
                        {app.attached_document_ids_json?.length || 0} vault docs
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>

          {/* Right Detailed Tailoring & Assisted Apply Workspace */}
          <div className="lg:col-span-8 space-y-4">
            {selectedApp && (
              <>
                {/* Header & Status Actions */}
                <div className="card p-5 space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2 mb-1">
                        <span
                          className={`badge ${
                            STATUS_META[selectedApp.status]?.badge || 'bg-slate-100 text-slate-700'
                          }`}
                        >
                          {STATUS_META[selectedApp.status]?.label || selectedApp.status}
                        </span>
                        {selectedApp.job?.ats_type && (
                          <span className="badge bg-violet-100 dark:bg-violet-950/70 text-violet-700 dark:text-violet-300 uppercase text-[10px]">
                            ATS: {selectedApp.job.ats_type}
                          </span>
                        )}
                      </div>
                      <h2 className="text-lg font-bold text-slate-900 dark:text-slate-100">
                        {selectedApp.job?.title || `Application #${selectedApp.id}`}
                      </h2>
                      <p className="text-sm text-slate-600 dark:text-slate-400">
                        <strong className="text-slate-800 dark:text-slate-200">
                          {selectedApp.job?.company}
                        </strong>{' '}
                        {selectedApp.job?.location ? `· ${selectedApp.job.location}` : ''}
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <select
                        value={selectedApp.status}
                        disabled={updatingStatus}
                        onChange={(e) => void handleStatusChange(e.target.value)}
                        className="input-field py-1.5 text-xs w-44"
                        aria-label="Application status"
                      >
                        <option value="queued">Queued</option>
                        <option value="ready_to_apply">Ready to Apply</option>
                        <option value="awaiting_human_verification">Awaiting Human Verification</option>
                        <option value="applied">Applied</option>
                        <option value="interview">Interview</option>
                        <option value="offer">Offer</option>
                        <option value="rejected">Archived / Rejected</option>
                      </select>

                      {selectedApp.status !== 'applied' && (
                        <button
                          type="button"
                          disabled={updatingStatus}
                          onClick={() => void handleStatusChange('applied')}
                          className="btn-secondary text-xs py-1.5 px-3 border-emerald-300 dark:border-emerald-700 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/40"
                        >
                          <Check className="h-3.5 w-3.5" />
                          Mark Applied
                        </button>
                      )}

                      <button
                        type="button"
                        disabled={retailoring}
                        onClick={() => void handleRetailor()}
                        className="btn-secondary text-xs py-1.5 px-3"
                        title="Re-generate Tailored CV, Intro Letter & PDFs using Local AI"
                      >
                        {retailoring ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Wand2 className="h-3.5 w-3.5 text-indigo-500" />
                        )}
                        Re-Tailor
                      </button>
                    </div>
                  </div>

                  {/* Compliant Human-in-the-Loop Banner */}
                  <div className="rounded-xl border border-emerald-200 dark:border-emerald-800/80 bg-emerald-50/70 dark:bg-emerald-950/30 p-3.5 flex items-start gap-3">
                    <ShieldCheck className="h-5 w-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                    <div className="text-xs leading-relaxed text-emerald-900 dark:text-emerald-200">
                      <p className="font-semibold">
                        Compliant Human-in-the-Loop Assisted Apply
                      </p>
                      <p className="mt-0.5 text-emerald-800/90 dark:text-emerald-300/90">
                        HirePilot pre-fills standard ATS form fields and attaches your tailored PDFs + selected Vault documents in a visible browser window — and{' '}
                        <strong>always pauses cleanly at any login wall, CAPTCHA/human verification check, or final Submit button</strong>{' '}
                        so you review and submit every application yourself.
                      </p>
                      {selectedApp.compliance_note && (
                        <p className="mt-1.5 font-medium text-emerald-950 dark:text-emerald-100">
                          Session Note: {selectedApp.compliance_note}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Assisted Apply Action Bar */}
                  <div className="flex flex-wrap items-center gap-2.5">
                    <button
                      type="button"
                      disabled={launchingBrowser}
                      onClick={() => void handleLaunchAssistedApply()}
                      className="btn-primary shadow-glow"
                    >
                      {launchingBrowser ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin" />
                          Opening Visible Browser...
                        </>
                      ) : (
                        <>
                          <MonitorPlay className="h-4 w-4" />
                          Launch Assisted Apply (Visible Browser)
                        </>
                      )}
                    </button>

                    <button
                      type="button"
                      disabled={preparingCopilot}
                      onClick={() => void handlePrepareCopilot()}
                      className="btn-secondary"
                    >
                      {preparingCopilot ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Puzzle className="h-4 w-4 text-indigo-500" />
                      )}
                      Copy / Send to Browser Copilot
                    </button>

                    {(selectedApp.job?.apply_url || selectedApp.job?.url) && (
                      <a
                        href={selectedApp.job.apply_url || selectedApp.job.url || '#'}
                        target="_blank"
                        rel="noreferrer"
                        className="btn-secondary"
                      >
                        <ExternalLink className="h-4 w-4" />
                        Open Job Apply URL
                      </a>
                    )}
                  </div>

                  {/* Visible Browser Session Feedback Banner */}
                  {sessionResult && (
                    <div className="rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50/80 dark:bg-amber-950/35 p-3.5 text-xs space-y-1.5">
                      <div className="flex items-center gap-2 font-semibold text-amber-900 dark:text-amber-200">
                        <AlertCircle className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                        Assisted Session Status: {sessionResult.status}
                        {sessionResult.paused_for_human && ' (Paused for Human Verification)'}
                      </div>
                      <p className="text-amber-800 dark:text-amber-300">{sessionResult.message}</p>
                      {sessionResult.pause_reason && (
                        <p className="text-amber-900 dark:text-amber-200 font-medium">
                          Pause Reason: {sessionResult.pause_reason}
                        </p>
                      )}
                      <div className="flex flex-wrap gap-3 pt-1 text-[11px] text-amber-900/90 dark:text-amber-200/90">
                        <span>
                          Filled fields ({sessionResult.filled_fields?.length || 0}):{' '}
                          {sessionResult.filled_fields?.join(', ') || 'None detected automatically'}
                        </span>
                        <span>
                          Attached files ({sessionResult.attached_files?.length || 0}):{' '}
                          {sessionResult.attached_files?.join(', ') || 'None'}
                        </span>
                      </div>
                    </div>
                  )}

                  {/* Browser Copilot Payload Ready Banner */}
                  {copilotPayload && (
                    <div className="rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/35 p-3.5 text-xs space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-indigo-900 dark:text-indigo-200 flex items-center gap-1.5">
                          <CheckCircle2 className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
                          Browser Copilot Autofill Package Prepared
                        </span>
                        <span className="badge bg-indigo-100 dark:bg-indigo-900 text-indigo-700 dark:text-indigo-300">
                          {Object.keys(copilotPayload.fields || {}).length} fields ·{' '}
                          {copilotPayload.files?.length || 0} files
                        </span>
                      </div>
                      <p className="text-indigo-800/90 dark:text-indigo-300/90">
                        Open the job application page in Chrome/Edge/Brave, click the{' '}
                        <strong>HirePilot Extension Copilot</strong> icon, select{' '}
                        <strong>
                          {selectedApp.job?.title} @ {selectedApp.job?.company}
                        </strong>
                        , and click <strong>Autofill Current Application Page</strong>.
                      </p>
                      {copilotPayload.files && copilotPayload.files.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {copilotPayload.files.map((f, idx) => (
                            <span
                              key={idx}
                              className="badge bg-white dark:bg-slate-900 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300"
                            >
                              <Paperclip className="h-2.5 w-2.5" />
                              {f.filename} {f.role ? `(${f.role})` : ''}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Match Score & Missing Keywords Analysis */}
                <div className="card p-4 flex flex-col md:flex-row md:items-center gap-4">
                  <ScoreGauge
                    score={selectedApp.match_score ?? selectedApp.job?.match_score}
                    size="lg"
                    showLabel
                  />
                  <div className="flex-1 min-w-0 space-y-2">
                    <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                      {selectedApp.match_reasoning ||
                        'Click Re-Tailor to generate a full match analysis, ATS keywords audit, and tailored PDFs.'}
                    </p>
                    {selectedApp.missing_keywords_json &&
                      selectedApp.missing_keywords_json.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[11px] font-semibold text-amber-700 dark:text-amber-400">
                            Keywords to watch:
                          </span>
                          {selectedApp.missing_keywords_json.map((kw, i) => (
                            <span
                              key={i}
                              className="badge bg-amber-50 dark:bg-amber-950/50 border border-amber-200/70 dark:border-amber-800/60 text-amber-800 dark:text-amber-300 text-[11px]"
                            >
                              {kw}
                            </span>
                          ))}
                        </div>
                      )}
                  </div>
                </div>

                {/* Tailoring Editor Tabs Card */}
                <div className="card overflow-hidden">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800 px-4 py-2.5 bg-slate-50/70 dark:bg-slate-950/40">
                    <div className="flex flex-wrap items-center gap-1">
                      <button
                        type="button"
                        onClick={() => setEditorTab('cv')}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                          editorTab === 'cv'
                            ? 'bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-xs border border-slate-200 dark:border-slate-700'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                        }`}
                      >
                        <FileText className="h-3.5 w-3.5" />
                        Tailored CV
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditorTab('intro')}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                          editorTab === 'intro'
                            ? 'bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-xs border border-slate-200 dark:border-slate-700'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                        }`}
                      >
                        <FileSignature className="h-3.5 w-3.5" />
                        Letter of Introduction
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditorTab('docs')}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                          editorTab === 'docs'
                            ? 'bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-xs border border-slate-200 dark:border-slate-700'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                        }`}
                      >
                        <FolderOpen className="h-3.5 w-3.5" />
                        Required Docs ({attachedIds.length})
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditorTab('screening')}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                          editorTab === 'screening'
                            ? 'bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-xs border border-slate-200 dark:border-slate-700'
                            : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                        }`}
                      >
                        <HelpCircle className="h-3.5 w-3.5" />
                        Screening Q&A ({screeningDraft.length})
                      </button>
                    </div>

                    <div className="flex items-center gap-2">
                      {hasEdits && (
                        <button
                          type="button"
                          disabled={savingEdits}
                          onClick={() => void handleSaveEdits()}
                          className="btn-primary text-xs py-1.5 px-3"
                        >
                          {savingEdits ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Save className="h-3.5 w-3.5" />
                          )}
                          Save Edits
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Tab 1: Tailored CV */}
                  {editorTab === 'cv' && (
                    <div className="p-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                          ATS-optimized Markdown resume tailored specifically to{' '}
                          <strong>{selectedApp.job?.company}</strong>.
                        </p>
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void copyText(cvDraft, 'Tailored CV Markdown')}
                            className="btn-secondary text-xs py-1.5 px-2.5"
                          >
                            <ClipboardCopy className="h-3.5 w-3.5" />
                            Copy Markdown
                          </button>
                          {cvPdfUrl && (
                            <a
                              href={cvPdfUrl}
                              target="_blank"
                              rel="noreferrer"
                              download
                              className="btn-primary text-xs py-1.5 px-3"
                            >
                              <Download className="h-3.5 w-3.5" />
                              Download Tailored CV (PDF)
                            </a>
                          )}
                        </div>
                      </div>
                      <textarea
                        rows={18}
                        value={cvDraft}
                        onChange={(e) => {
                          setCvDraft(e.target.value);
                          setHasEdits(true);
                        }}
                        placeholder="Click 'Re-Tailor' to generate your tailored CV Markdown & PDF..."
                        className="input-field font-mono text-xs leading-relaxed"
                      />
                    </div>
                  )}

                  {/* Tab 2: Tailored Letter of Introduction */}
                  {editorTab === 'intro' && (
                    <div className="p-4 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                          Personalized Letter of Introduction / Cover Letter referencing role requirements.
                        </p>
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void copyText(introDraft, 'Letter of Introduction')}
                            className="btn-secondary text-xs py-1.5 px-2.5"
                          >
                            <ClipboardCopy className="h-3.5 w-3.5" />
                            Copy Letter
                          </button>
                          {introPdfUrl && (
                            <a
                              href={introPdfUrl}
                              target="_blank"
                              rel="noreferrer"
                              download
                              className="btn-primary text-xs py-1.5 px-3"
                            >
                              <Download className="h-3.5 w-3.5" />
                              Download Letter of Introduction (PDF)
                            </a>
                          )}
                        </div>
                      </div>
                      <textarea
                        rows={16}
                        value={introDraft}
                        onChange={(e) => {
                          setIntroDraft(e.target.value);
                          setHasEdits(true);
                        }}
                        placeholder="Click 'Re-Tailor' to generate your tailored Letter of Introduction & PDF..."
                        className="input-field font-sans text-sm leading-relaxed"
                      />
                    </div>
                  )}

                  {/* Tab 3: Required Documents Checklist */}
                  {editorTab === 'docs' && (
                    <div className="p-4 space-y-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                            Application Bundle & Required Vault Documents
                          </h3>
                          <p className="text-xs text-slate-500 dark:text-slate-400">
                            Toggle which files from your Profile Vault should be attached alongside your Tailored CV & Intro Letter PDFs.
                          </p>
                        </div>
                        <div className="flex gap-2">
                          {cvPdfUrl && (
                            <a
                              href={cvPdfUrl}
                              target="_blank"
                              rel="noreferrer"
                              className="btn-secondary text-xs py-1 px-2.5"
                            >
                              <Download className="h-3 w-3" /> CV PDF
                            </a>
                          )}
                          {introPdfUrl && (
                            <a
                              href={introPdfUrl}
                              target="_blank"
                              rel="noreferrer"
                              className="btn-secondary text-xs py-1 px-2.5"
                            >
                              <Download className="h-3 w-3" /> Intro Letter PDF
                            </a>
                          )}
                        </div>
                      </div>

                      {/* Always-included generated PDFs */}
                      <div className="rounded-xl border border-indigo-200 dark:border-indigo-800/70 bg-indigo-50/40 dark:bg-indigo-950/20 p-3 space-y-2">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
                          Generated Tailored PDFs (Always Bundled)
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          <div className="flex items-center justify-between rounded-lg bg-white dark:bg-slate-900 border border-indigo-200/70 dark:border-indigo-800/50 px-3 py-2">
                            <span className="text-xs font-medium text-slate-800 dark:text-slate-200 flex items-center gap-1.5">
                              <FileCheck2 className="h-4 w-4 text-emerald-500" />
                              Tailored CV PDF
                            </span>
                            {cvPdfUrl && (
                              <a
                                href={cvPdfUrl}
                                target="_blank"
                                rel="noreferrer"
                                className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
                              >
                                Download
                              </a>
                            )}
                          </div>
                          <div className="flex items-center justify-between rounded-lg bg-white dark:bg-slate-900 border border-indigo-200/70 dark:border-indigo-800/50 px-3 py-2">
                            <span className="text-xs font-medium text-slate-800 dark:text-slate-200 flex items-center gap-1.5">
                              <FileCheck2 className="h-4 w-4 text-emerald-500" />
                              Tailored Letter of Introduction PDF
                            </span>
                            {introPdfUrl && (
                              <a
                                href={introPdfUrl}
                                target="_blank"
                                rel="noreferrer"
                                className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
                              >
                                Download
                              </a>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* Vault attachments checklist */}
                      {documents.length === 0 ? (
                        <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-6 text-center text-xs text-slate-500 dark:text-slate-400">
                          No supporting files uploaded in your Candidate Profile Vault yet (transcripts, certifications, portfolio, references, work permit).
                        </div>
                      ) : (
                        <div className="space-y-2">
                          {documents.map((doc) => {
                            const checked = attachedIds.includes(doc.id);
                            return (
                              <label
                                key={doc.id}
                                className={`flex items-center justify-between gap-3 rounded-xl border p-3 cursor-pointer transition ${
                                  checked
                                    ? 'border-indigo-300 dark:border-indigo-700 bg-indigo-50/50 dark:bg-indigo-950/30'
                                    : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-900'
                                }`}
                              >
                                <div className="flex items-center gap-3 min-w-0">
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => toggleVaultAttachment(doc.id)}
                                    className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                                  />
                                  <div className="min-w-0">
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="text-xs font-semibold text-slate-900 dark:text-slate-100 truncate">
                                        {doc.label || doc.filename}
                                      </span>
                                      <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-[10px]">
                                        {doc.section_key}
                                      </span>
                                      <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 text-[10px]">
                                        {doc.category}
                                      </span>
                                    </div>
                                    <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
                                      {doc.filename}
                                    </p>
                                  </div>
                                </div>
                                <a
                                  href={doc.download_url || api.getDocumentDownloadUrl(doc.id)}
                                  target="_blank"
                                  rel="noreferrer"
                                  onClick={(e) => e.stopPropagation()}
                                  className="btn-ghost text-xs px-2 py-1 shrink-0"
                                >
                                  <Download className="h-3.5 w-3.5" />
                                </a>
                              </label>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Tab 4: Generated Screening Answers */}
                  {editorTab === 'screening' && (
                    <div className="p-4 space-y-3">
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        Role-specific screening answers merged with your Profile Q&A Bank. Click any answer to edit before autofilling.
                      </p>
                      {screeningDraft.length === 0 ? (
                        <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-6 text-center text-xs text-slate-500 dark:text-slate-400">
                          No screening answers generated yet. Click <strong>Re-Tailor</strong> to generate tailored responses.
                        </div>
                      ) : (
                        <div className="space-y-3">
                          {screeningDraft.map((item, idx) => (
                            <div
                              key={item.key}
                              className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-3 space-y-2"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-xs font-semibold text-slate-800 dark:text-slate-200 capitalize">
                                  {item.question}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => void copyText(item.answer, 'answer')}
                                  className="btn-ghost text-[11px] py-0.5 px-2"
                                >
                                  <ClipboardCopy className="h-3 w-3" />
                                  Copy
                                </button>
                              </div>
                              <textarea
                                rows={2}
                                value={item.answer}
                                onChange={(e) => {
                                  const next = screeningDraft.map((entry, i) =>
                                    i === idx ? { ...entry, answer: e.target.value } : entry
                                  );
                                  setScreeningDraft(next);
                                  setHasEdits(true);
                                }}
                                className="input-field text-xs"
                              />
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
