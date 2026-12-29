import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Bot,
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
  Rocket,
  Save,
  ShieldCheck,
  Sparkles,
  Wand2,
  XCircle,
} from 'lucide-react';
import { api } from '../api/client';
import { useBrowserPicker } from '../components/BrowserPicker';
import { ScoreGauge } from '../components/ScoreGauge';
import { useToast } from '../components/Toast';
import type {
  ApplicationRecord,
  AutoApplyResponse,
  AutofillPackage,
  BatchAutoApplyResponse,
  LaunchSessionResponse,
  ProfileDocument,
} from '../types/api';

interface TailoringStudioViewProps {
  applications: ApplicationRecord[];
  documents: ProfileDocument[];
  initialSelectedAppId?: number | null;
  initialPipelineTab?: string | null;
  onRefreshApplications: () => Promise<void>;
  onNavigateToDiscover: () => void;
}

const PIPELINE_TABS = [
  { id: 'all', label: 'All' },
  { id: 'ready_to_apply', label: 'Ready to Apply' },
  { id: 'awaiting_human_verification', label: 'Needs Your Input (Exception Queue)' },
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
    label: 'Needs Your Input',
    badge: 'bg-amber-100 dark:bg-amber-950/70 text-amber-800 dark:text-amber-300',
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

const SUBMISSION_MODE_LABELS: Record<string, { label: string; style: string }> = {
  auto_submitted: {
    label: 'Auto-Submitted',
    style: 'bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300',
  },
  paused_gate: {
    label: 'Paused at Gate',
    style: 'bg-amber-100 dark:bg-amber-950/70 text-amber-800 dark:text-amber-300',
  },
  assisted_manual: {
    label: 'Assisted Review',
    style: 'bg-sky-100 dark:bg-sky-950/70 text-sky-700 dark:text-sky-300',
  },
  dry_run: {
    label: 'Dry-Run Verified',
    style: 'bg-violet-100 dark:bg-violet-950/70 text-violet-700 dark:text-violet-300',
  },
};

const QUALITY_CHECK_ITEMS: Array<{ key: string; label: string }> = [
  { key: 'grounding', label: 'Grounding' },
  { key: 'no_placeholders', label: 'No Placeholders' },
  { key: 'ats_keywords', label: 'ATS Keywords' },
  { key: 'pdfs_valid', label: 'Valid PDFs' },
  { key: 'attachments_ready', label: 'Attachments Ready' },
];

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
  initialPipelineTab,
  onRefreshApplications,
  onNavigateToDiscover,
}) => {
  const toast = useToast();
  const { openExternalUrl } = useBrowserPicker();
  const [pipelineTab, setPipelineTab] = useState<string>(initialPipelineTab || 'all');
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
  const [auditing, setAuditing] = useState(false);
  const [autoApplying, setAutoApplying] = useState<false | 'live' | 'dry'>(false);
  const [batchAutoApplying, setBatchAutoApplying] = useState(false);
  const [launchingBrowser, setLaunchingBrowser] = useState(false);
  const [preparingCopilot, setPreparingCopilot] = useState(false);
  const [updatingStatus, setUpdatingStatus] = useState(false);

  // Feedback panels
  const [sessionResult, setSessionResult] = useState<LaunchSessionResponse | null>(null);
  const [autoApplyResult, setAutoApplyResult] = useState<AutoApplyResponse | null>(null);
  const [batchAutoResult, setBatchAutoResult] = useState<BatchAutoApplyResponse | null>(null);
  const [copilotPayload, setCopilotPayload] = useState<AutofillPackage | null>(null);

  useEffect(() => {
    if (initialPipelineTab) {
      setPipelineTab(initialPipelineTab);
    }
  }, [initialPipelineTab]);

  useEffect(() => {
    if (initialSelectedAppId) {
      setSelectedAppId(initialSelectedAppId);
      if (!initialPipelineTab) setPipelineTab('all');
    }
  }, [initialSelectedAppId, initialPipelineTab]);

  const filteredApps = useMemo(() => {
    if (pipelineTab === 'all') return applications;
    return applications.filter((a) => a.status === pipelineTab);
  }, [applications, pipelineTab]);

  const readyQueueApps = useMemo(
    () => applications.filter((a) => a.status === 'ready_to_apply' || a.status === 'queued'),
    [applications]
  );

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
    setAutoApplyResult(null);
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
        'Re-tailored CV, Intro Letter & Quality Audit',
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

  const handleRunQualityAudit = async () => {
    if (!selectedApp) return;
    setAuditing(true);
    try {
      const res = await api.auditApplication(selectedApp.id);
      await onRefreshApplications();
      const score = Math.round(res.audit?.score ?? res.application.quality_score ?? 0);
      if (res.audit?.passed ?? res.application.quality_passed) {
        toast.success(
          `AI Quality Audit Passed (${score}%)`,
          res.audit?.fixes_applied?.length
            ? `Auto-fixed: ${res.audit.fixes_applied.join('; ')}`
            : 'Grounded, placeholder-free, and valid ATS PDFs verified.'
        );
      } else {
        toast.warning(
          `AI Quality Audit Needs Review (${score}%)`,
          res.audit?.issues?.[0] || 'Check highlighted items in the AI Quality Audit card.'
        );
      }
    } catch (err) {
      toast.error('Quality audit failed', err instanceof Error ? err.message : 'Error');
    } finally {
      setAuditing(false);
    }
  };

  const handleAutoApplySingle = async (isDryRun = false) => {
    if (!selectedApp) return;
    setAutoApplying(isDryRun ? 'dry' : 'live');
    setAutoApplyResult(null);
    setSessionResult(null);
    try {
      const res = await api.autoApply(selectedApp.id, { dry_run: isDryRun });
      setAutoApplyResult(res);
      await onRefreshApplications();
      if (res.auto_submitted) {
        toast.success('Application Auto-Submitted!', res.message);
      } else if (res.paused_for_human) {
        toast.warning(
          'Paused in Exception Queue',
          res.pause_reason || res.message
        );
      } else {
        toast.info('Auto-Apply Run Complete', res.message);
      }
    } catch (err) {
      toast.error('Auto-Apply failed', err instanceof Error ? err.message : 'Error');
    } finally {
      setAutoApplying(false);
    }
  };

  const handleBatchAutoApplyReadyQueue = async () => {
    if (readyQueueApps.length === 0) {
      toast.info('Ready queue is empty', 'Tailor or queue jobs from Job Discovery first.');
      return;
    }
    setBatchAutoApplying(true);
    setBatchAutoResult(null);
    try {
      const res = await api.batchAutoApply({
        application_ids: readyQueueApps.map((a) => a.id),
      });
      setBatchAutoResult(res);
      await onRefreshApplications();
      toast.success(
        `Batch Auto-Apply Complete (${res.processed} processed)`,
        `${res.auto_submitted} auto-submitted · ${res.paused_for_human} paused in Exception Queue · ${res.skipped_low_match_or_quality} skipped by guardrails.`
      );
    } catch (err) {
      toast.error('Batch Auto-Apply failed', err instanceof Error ? err.message : 'Error');
    } finally {
      setBatchAutoApplying(false);
    }
  };

  const handleLaunchAssistedApply = async () => {
    if (!selectedApp) return;
    setLaunchingBrowser(true);
    setSessionResult(null);
    setAutoApplyResult(null);
    try {
      const res = await api.launchAssistedSession(selectedApp.id);
      setSessionResult(res);
      await onRefreshApplications();
      toast.success(
        'Assisted Review session launched',
        res.message || 'Review pre-filled fields in the visible browser window and click Submit yourself.'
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

  const audit = selectedApp?.quality_audit_json || null;
  const qualityScore = selectedApp?.quality_score ?? audit?.score ?? null;
  const qualityPassed = Boolean(selectedApp?.quality_passed ?? audit?.passed ?? false);
  const hasQualityData = qualityScore !== null || Boolean(audit?.checks);

  return (
    <div className="space-y-4">
      {/* Top Pipeline Filter Tabs + Batch Auto-Apply Ready Queue */}
      <div className="card p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {PIPELINE_TABS.map((tab) => {
            const active = pipelineTab === tab.id;
            const count = tabCounts[tab.id] || 0;
            const isExceptionTab = tab.id === 'awaiting_human_verification';
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setPipelineTab(tab.id)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  active
                    ? isExceptionTab
                      ? 'bg-amber-600 text-white shadow-sm'
                      : 'bg-indigo-600 text-white shadow-sm'
                    : isExceptionTab && count > 0
                      ? 'bg-amber-100/90 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300 border border-amber-300/80 dark:border-amber-800 hover:bg-amber-200/80'
                      : 'bg-slate-100/80 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 hover:bg-slate-200/80 dark:hover:bg-slate-800'
                }`}
              >
                {isExceptionTab && count > 0 && <AlertTriangle className="h-3.5 w-3.5" />}
                {tab.label}
                <span
                  className={`rounded-full px-1.5 py-0.2 text-[10px] ${
                    active
                      ? 'bg-white/20 text-white'
                      : isExceptionTab && count > 0
                        ? 'bg-amber-600 text-white'
                        : 'bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200'
                  }`}
                >
                  {count}
                </span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={batchAutoApplying || readyQueueApps.length === 0}
            onClick={() => void handleBatchAutoApplyReadyQueue()}
            className="btn-primary text-xs py-1.5 px-3 shadow-glow"
          >
            {batchAutoApplying ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Auto-Applying Ready Queue...
              </>
            ) : (
              <>
                <Rocket className="h-3.5 w-3.5" />
                Batch Auto-Apply Ready Queue ({readyQueueApps.length})
              </>
            )}
          </button>

          <button
            type="button"
            onClick={() => void onRefreshApplications()}
            className="btn-secondary text-xs py-1.5 px-2.5"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {/* Batch Auto-Apply Results Summary */}
      {batchAutoResult && (
        <div className="card p-4 border-indigo-200 dark:border-indigo-800 bg-indigo-50/40 dark:bg-indigo-950/25 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-bold text-slate-900 dark:text-slate-100 flex items-center gap-1.5">
              <Bot className="h-4 w-4 text-indigo-500" />
              Batch Auto-Apply Summary {batchAutoResult.dry_run ? '(Dry-Run Mode)' : ''}
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="badge bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300">
                Auto-Submitted: {batchAutoResult.auto_submitted}
              </span>
              <span className="badge bg-amber-100 dark:bg-amber-950/70 text-amber-800 dark:text-amber-300">
                Paused in Exception Queue: {batchAutoResult.paused_for_human}
              </span>
              <span className="badge bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                Skipped Guardrail: {batchAutoResult.skipped_low_match_or_quality}
              </span>
              {batchAutoResult.skipped_daily_limit > 0 && (
                <span className="badge bg-rose-100 dark:bg-rose-950/70 text-rose-700 dark:text-rose-300">
                  Daily Cap Reached: {batchAutoResult.skipped_daily_limit}
                </span>
              )}
              {batchAutoResult.paused_for_human > 0 && (
                <button
                  type="button"
                  onClick={() => setPipelineTab('awaiting_human_verification')}
                  className="btn-secondary text-[11px] py-0.5 px-2"
                >
                  Review Exceptions
                </button>
              )}
            </div>
          </div>
        </div>
      )}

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
            Discover jobs, run Full Autopilot, or clip a posting — then inspect AI Quality Audits, PDFs, and Exception Queue items here.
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
                const subMode = app.submission_mode
                  ? SUBMISSION_MODE_LABELS[app.submission_mode]
                  : null;
                const appQScore = app.quality_score ?? app.quality_audit_json?.score ?? null;
                const appQPassed = Boolean(app.quality_passed ?? app.quality_audit_json?.passed);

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

                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                      <span className={`badge text-[10px] ${meta.badge}`}>{meta.label}</span>
                      {subMode && (
                        <span className={`badge text-[10px] ${subMode.style}`}>
                          {subMode.label}
                        </span>
                      )}
                      {appQScore !== null && (
                        <span
                          className={`badge text-[10px] ${
                            appQPassed
                              ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300'
                              : 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300'
                          }`}
                        >
                          QA {Math.round(appQScore)}%
                        </span>
                      )}
                    </div>

                    {app.status === 'awaiting_human_verification' && app.compliance_note && (
                      <p className="mt-2 text-[11px] text-amber-800 dark:text-amber-300 bg-amber-50/90 dark:bg-amber-950/40 border border-amber-200/70 dark:border-amber-800/50 rounded-md px-2 py-1 line-clamp-2">
                        {app.compliance_note}
                      </p>
                    )}
                  </button>
                );
              })
            )}
          </div>

          {/* Right Detailed Tailoring, Quality Audit & Auto-Apply Workspace */}
          <div className="lg:col-span-8 space-y-4">
            {selectedApp && (
              <>
                {/* Exception Queue Alert Card (Shown prominently when paused for human verification) */}
                {(selectedApp.status === 'awaiting_human_verification' ||
                  selectedApp.submission_mode === 'paused_gate') && (
                  <div className="card p-4 border-amber-300 dark:border-amber-700 bg-amber-50/85 dark:bg-amber-950/40 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-sm font-bold text-amber-900 dark:text-amber-200">
                        <AlertTriangle className="h-4.5 w-4.5 text-amber-600 dark:text-amber-400 shrink-0" />
                        Needs Your Input — Exception Queue Pause
                      </div>
                      <div className="flex items-center gap-2">
                        {(selectedApp.job?.apply_url || selectedApp.job?.url) && (
                          <button
                            type="button"
                            onClick={() =>
                              void openExternalUrl(
                                selectedApp.job?.apply_url || selectedApp.job?.url || '',
                                {
                                  title: `Open Portal — ${selectedApp.job?.company || 'Application'}`,
                                }
                              )
                            }
                            className="btn-secondary text-xs py-1 px-2.5"
                          >
                            <ExternalLink className="h-3.5 w-3.5" />
                            Open Portal
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleStatusChange('applied')}
                          className="btn-primary text-xs py-1 px-2.5 bg-emerald-600 hover:bg-emerald-700"
                        >
                          <Check className="h-3.5 w-3.5" />
                          Mark Applied
                        </button>
                      </div>
                    </div>
                    <p className="text-xs leading-relaxed text-amber-900/95 dark:text-amber-200/95">
                      {selectedApp.compliance_note ||
                        'Autopilot paused cleanly at a CAPTCHA, login wall, 2FA/email code prompt, or custom required field. Complete that step in the browser and mark this application Applied.'}
                    </p>
                  </div>
                )}

                {/* Header & Auto-Apply Actions */}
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
                        {selectedApp.submission_mode &&
                          SUBMISSION_MODE_LABELS[selectedApp.submission_mode] && (
                            <span
                              className={`badge ${
                                SUBMISSION_MODE_LABELS[selectedApp.submission_mode].style
                              }`}
                            >
                              {SUBMISSION_MODE_LABELS[selectedApp.submission_mode].label}
                            </span>
                          )}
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
                        <option value="awaiting_human_verification">
                          Needs Your Input (Exception)
                        </option>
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
                        title="Re-generate Tailored CV, Intro Letter, PDFs & Quality Audit using Local AI"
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

                  {/* Primary Auto-Apply & Assisted Action Bar */}
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={Boolean(autoApplying)}
                      onClick={() => void handleAutoApplySingle(false)}
                      className="btn-primary shadow-glow"
                    >
                      {autoApplying === 'live' ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin" />
                          Running Auto-Apply...
                        </>
                      ) : (
                        <>
                          <Rocket className="h-4 w-4" />
                          Auto-Apply Now (Auto-Submit if Un-Gated)
                        </>
                      )}
                    </button>

                    <button
                      type="button"
                      disabled={Boolean(autoApplying)}
                      onClick={() => void handleAutoApplySingle(true)}
                      className="btn-secondary text-xs"
                      title="Fill form & verify gates without clicking Submit"
                    >
                      {autoApplying === 'dry' ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Bot className="h-3.5 w-3.5 text-violet-500" />
                      )}
                      Dry-Run
                    </button>

                    <button
                      type="button"
                      disabled={launchingBrowser}
                      onClick={() => void handleLaunchAssistedApply()}
                      className="btn-secondary text-xs"
                    >
                      {launchingBrowser ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <MonitorPlay className="h-3.5 w-3.5 text-indigo-500" />
                      )}
                      Assisted Review Mode (Visible Browser)
                    </button>

                    <button
                      type="button"
                      disabled={preparingCopilot}
                      onClick={() => void handlePrepareCopilot()}
                      className="btn-secondary text-xs"
                    >
                      {preparingCopilot ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Puzzle className="h-3.5 w-3.5 text-indigo-500" />
                      )}
                      Copy / Send to Browser Copilot
                    </button>

                    {(selectedApp.job?.apply_url || selectedApp.job?.url) && (
                      <button
                        type="button"
                        onClick={() =>
                          void openExternalUrl(
                            selectedApp.job?.apply_url || selectedApp.job?.url || '',
                            {
                              title: `Apply — ${selectedApp.job?.company || selectedApp.job?.title || 'Job'}`,
                            }
                          )
                        }
                        className="btn-secondary text-xs"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        Open Job Apply URL
                      </button>
                    )}
                  </div>

                  {/* Compliant Autonomous / Exception Workflow Note */}
                  <div className="rounded-xl border border-emerald-200 dark:border-emerald-800/80 bg-emerald-50/60 dark:bg-emerald-950/25 p-3 flex items-start gap-2.5 text-xs text-emerald-900 dark:text-emerald-200">
                    <ShieldCheck className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                    <p className="leading-relaxed">
                      <strong>Un-Gated Auto-Submit + Smart Exception Queue:</strong> Auto-Apply submits automatically ONLY when AI Quality Audit passes and zero CAPTCHA, 2FA/OTP code, login wall, or empty required fields appear. Any security gate immediately pauses into{' '}
                      <strong>Needs Your Input (Exception Queue)</strong> without ever bypassing checks.
                    </p>
                  </div>

                  {/* Auto-Apply Live Result Banner */}
                  {autoApplyResult && (
                    <div
                      className={`rounded-xl border p-3.5 text-xs space-y-1.5 ${
                        autoApplyResult.auto_submitted
                          ? 'border-emerald-300 dark:border-emerald-800 bg-emerald-50/80 dark:bg-emerald-950/35 text-emerald-900 dark:text-emerald-200'
                          : autoApplyResult.paused_for_human
                            ? 'border-amber-300 dark:border-amber-800 bg-amber-50/80 dark:bg-amber-950/35 text-amber-900 dark:text-amber-200'
                            : 'border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/35 text-indigo-900 dark:text-indigo-200'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                        <span className="flex items-center gap-1.5">
                          {autoApplyResult.auto_submitted ? (
                            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                          ) : (
                            <AlertCircle className="h-4 w-4 text-amber-600" />
                          )}
                          {autoApplyResult.auto_submitted
                            ? 'Auto-Submitted Successfully'
                            : autoApplyResult.paused_for_human
                              ? 'Paused in Exception Queue for Human Verification'
                              : `Result: ${autoApplyResult.submission_mode || autoApplyResult.status}`}
                        </span>
                        {autoApplyResult.quality_score !== null && (
                          <span className="badge bg-white/80 dark:bg-slate-900 text-slate-700 dark:text-slate-200">
                            Quality Score: {Math.round(autoApplyResult.quality_score)}%
                          </span>
                        )}
                      </div>
                      <p>{autoApplyResult.message}</p>
                      {autoApplyResult.pause_reason && (
                        <p className="font-semibold">Pause Reason: {autoApplyResult.pause_reason}</p>
                      )}
                      <div className="flex flex-wrap gap-3 pt-1 text-[11px] opacity-90">
                        <span>
                          Filled fields ({autoApplyResult.filled_fields?.length || 0}):{' '}
                          {autoApplyResult.filled_fields?.join(', ') || 'None'}
                        </span>
                        <span>
                          Attached files ({autoApplyResult.attached_files?.length || 0}):{' '}
                          {autoApplyResult.attached_files?.join(', ') || 'None'}
                        </span>
                      </div>
                    </div>
                  )}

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

                {/* AI QUALITY SELF-AUDITOR CARD + MATCH SCORE ROW */}
                <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
                  {/* AI Quality Self-Auditor Card */}
                  <div className="xl:col-span-7 card p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <ShieldCheck
                          className={`h-5 w-5 ${
                            hasQualityData
                              ? qualityPassed
                                ? 'text-emerald-500'
                                : 'text-amber-500'
                              : 'text-slate-400'
                          }`}
                        />
                        <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                          AI Quality Self-Auditor
                        </h3>
                        {hasQualityData && (
                          <span
                            className={`badge font-semibold ${
                              qualityPassed
                                ? 'bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300'
                                : 'bg-amber-100 dark:bg-amber-950/70 text-amber-800 dark:text-amber-300'
                            }`}
                          >
                            {qualityScore !== null ? `${Math.round(qualityScore)}% · ` : ''}
                            {qualityPassed ? 'Passed' : 'Action Needed'}
                          </span>
                        )}
                      </div>

                      <button
                        type="button"
                        disabled={auditing}
                        onClick={() => void handleRunQualityAudit()}
                        className="btn-secondary text-xs py-1 px-2.5"
                      >
                        {auditing ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <RefreshCw className="h-3.5 w-3.5 text-indigo-500" />
                        )}
                        Re-Run Quality Audit
                      </button>
                    </div>

                    {/* 5 Check Indicators */}
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                      {QUALITY_CHECK_ITEMS.map((item) => {
                        const val = audit?.checks?.[item.key];
                        const isKnown = typeof val === 'boolean';
                        return (
                          <div
                            key={item.key}
                            className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium ${
                              !isKnown
                                ? 'border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 bg-slate-50/50 dark:bg-slate-950/40'
                                : val
                                  ? 'border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/60 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300'
                                  : 'border-rose-200 dark:border-rose-800/70 bg-rose-50/60 dark:bg-rose-950/30 text-rose-800 dark:text-rose-300'
                            }`}
                          >
                            {!isKnown ? (
                              <AlertCircle className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                            ) : val ? (
                              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                            ) : (
                              <XCircle className="h-3.5 w-3.5 text-rose-500 shrink-0" />
                            )}
                            <span className="truncate">{item.label}</span>
                          </div>
                        );
                      })}
                    </div>

                    {/* Auto-Fixes Applied */}
                    {audit?.fixes_applied && audit.fixes_applied.length > 0 && (
                      <div className="rounded-lg bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200/70 dark:border-emerald-800/60 p-2.5 text-[11px] text-emerald-800 dark:text-emerald-300 space-y-1">
                        <div className="font-semibold">Auto-Fixes Applied by Auditor:</div>
                        <ul className="list-disc pl-4 space-y-0.5">
                          {audit.fixes_applied.map((fix, idx) => (
                            <li key={idx}>{fix}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Issues Found */}
                    {audit?.issues && audit.issues.length > 0 && (
                      <div className="rounded-lg bg-amber-50/80 dark:bg-amber-950/35 border border-amber-200/80 dark:border-amber-800/60 p-2.5 text-[11px] text-amber-900 dark:text-amber-200 space-y-1">
                        <div className="font-semibold">Audit Notes / Issues:</div>
                        <ul className="list-disc pl-4 space-y-0.5">
                          {audit.issues.map((issue, idx) => (
                            <li key={idx}>{issue}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {!hasQualityData && (
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        Not audited yet. Click <strong>Re-Run Quality Audit</strong> to verify grounding, placeholders, ATS keywords, and PDF integrity.
                      </p>
                    )}
                  </div>

                  {/* Match Score & Missing Keywords Analysis */}
                  <div className="xl:col-span-5 card p-4 flex flex-col justify-between gap-3">
                    <div className="flex items-center gap-3.5">
                      <ScoreGauge
                        score={selectedApp.match_score ?? selectedApp.job?.match_score}
                        size="md"
                        showLabel
                      />
                    </div>
                    <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                      {selectedApp.match_reasoning ||
                        'Click Re-Tailor to generate a full match analysis, ATS keywords audit, and tailored PDFs.'}
                    </p>
                    {selectedApp.missing_keywords_json &&
                      selectedApp.missing_keywords_json.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1">
                          <span className="text-[11px] font-semibold text-amber-700 dark:text-amber-400 mr-1">
                            Keywords to watch:
                          </span>
                          {selectedApp.missing_keywords_json.slice(0, 8).map((kw, i) => (
                            <span
                              key={i}
                              className="badge bg-amber-50 dark:bg-amber-950/50 border border-amber-200/70 dark:border-amber-800/60 text-amber-800 dark:text-amber-300 text-[10px]"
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
