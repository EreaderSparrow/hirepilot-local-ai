import React from 'react';
import {
  CheckCircle2,
  Chrome,
  ClipboardCopy,
  FileUp,
  FolderOpen,
  MousePointerClick,
  Puzzle,
  ShieldCheck,
  Sparkles,
  Zap,
} from 'lucide-react';
import { useToast } from '../components/Toast';
import type { AiStatus, HealthStatus } from '../types/api';

interface ExtensionGuideViewProps {
  health: HealthStatus | null;
  aiStatus: AiStatus | null;
  readyApplicationsCount: number;
  onGoToStudio: () => void;
}

const EXTENSION_PATH = '/Users/tarik/Documents/GeminiProjects/ai job posting/extension';

export const ExtensionGuideView: React.FC<ExtensionGuideViewProps> = ({
  health,
  aiStatus,
  readyApplicationsCount,
  onGoToStudio,
}) => {
  const toast = useToast();

  const copyValue = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(`Copied ${label}`);
    } catch {
      toast.warning('Copy manually', text);
    }
  };

  return (
    <div className="space-y-5 pb-10">
      {/* Hero Banner */}
      <div className="card p-6 bg-gradient-to-br from-indigo-50/80 via-white to-emerald-50/50 dark:from-indigo-950/35 dark:via-slate-900 dark:to-emerald-950/20">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex items-start gap-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600 text-white shadow-glow shrink-0">
              <Puzzle className="h-6 w-6" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <span className="badge bg-indigo-100 dark:bg-indigo-950/80 text-indigo-700 dark:text-indigo-300">
                  Manifest V3
                </span>
                <span className="badge bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300">
                  Chrome · Edge · Brave
                </span>
                <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                  Human-in-the-Loop Copilot
                </span>
              </div>
              <h1 className="mt-2 text-xl sm:text-2xl font-bold text-slate-900 dark:text-slate-100">
                HirePilot Browser Extension Copilot
              </h1>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-400 max-w-2xl">
                Clip any job directly while browsing LinkedIn, Indeed, Greenhouse, Lever, Ashby, or Workday — then autofill ATS application forms and attach your tailored CV & Letter of Introduction PDFs in 1 click.
              </p>
            </div>
          </div>

          <button type="button" onClick={onGoToStudio} className="btn-primary shrink-0">
            <Sparkles className="h-4 w-4" />
            View {readyApplicationsCount} Ready Applications
          </button>
        </div>
      </div>

      {/* Live Local Connectivity Checklist */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="card p-4 flex items-center gap-3">
          <CheckCircle2
            className={`h-5 w-5 shrink-0 ${
              health?.status === 'ok' ? 'text-emerald-500' : 'text-rose-500'
            }`}
          />
          <div>
            <p className="text-xs font-semibold text-slate-900 dark:text-slate-100">
              Local Backend API (`127.0.0.1:8000`)
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {health?.status === 'ok'
                ? 'Online & ready for extension requests'
                : 'Start FastAPI backend via ./start.sh'}
            </p>
          </div>
        </div>
        <div className="card p-4 flex items-center gap-3">
          <CheckCircle2
            className={`h-5 w-5 shrink-0 ${
              aiStatus?.connected ? 'text-emerald-500' : 'text-amber-500'
            }`}
          />
          <div>
            <p className="text-xs font-semibold text-slate-900 dark:text-slate-100">
              Local AI Tailoring Engine
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {aiStatus?.connected
                ? `Connected (${aiStatus.active_model})`
                : 'Offline Fallback Mode active (still ready)'}
            </p>
          </div>
        </div>
        <div className="card p-4 flex items-center gap-3">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-indigo-500" />
          <div>
            <p className="text-xs font-semibold text-slate-900 dark:text-slate-100">
              Tailored Applications Ready
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {readyApplicationsCount} application{readyApplicationsCount === 1 ? '' : 's'} queued for 1-click autofill
            </p>
          </div>
        </div>
      </div>

      {/* Installation Steps */}
      <div className="card p-5 space-y-5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-100 dark:bg-indigo-950/70 text-indigo-600 dark:text-indigo-400">
            <Chrome className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              4-Step Local Installation (Takes 30 Seconds)
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Works identically in Google Chrome, Microsoft Edge (`edge://extensions`), and Brave (`brave://extensions`).
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="badge bg-indigo-600 text-white font-bold">Step 1</span>
              <button
                type="button"
                onClick={() => void copyValue('chrome://extensions', 'chrome://extensions')}
                className="btn-ghost text-xs py-1 px-2"
              >
                <ClipboardCopy className="h-3.5 w-3.5" /> Copy URL
              </button>
            </div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Open Your Browser Extensions Page
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
              Paste <code className="rounded bg-slate-200/80 dark:bg-slate-800 px-1.5 py-0.5 font-mono text-indigo-700 dark:text-indigo-300">chrome://extensions</code> into your address bar and press Enter.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-4 space-y-2.5">
            <span className="badge bg-indigo-600 text-white font-bold">Step 2</span>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Enable Developer Mode
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
              Toggle the <strong>Developer mode</strong> switch in the top-right corner of the Extensions page.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-4 space-y-2.5 md:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="badge bg-indigo-600 text-white font-bold">Step 3</span>
              <button
                type="button"
                onClick={() => void copyValue(EXTENSION_PATH, 'extension folder path')}
                className="btn-secondary text-xs py-1 px-2.5"
              >
                <ClipboardCopy className="h-3.5 w-3.5" /> Copy Extension Folder Path
              </button>
            </div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-1.5">
              <FolderOpen className="h-4 w-4 text-indigo-500" />
              Click &ldquo;Load unpacked&rdquo; &amp; Select the Extension Folder
            </h3>
            <div className="rounded-lg bg-slate-900 text-emerald-300 font-mono text-xs px-3.5 py-2.5 overflow-x-auto">
              {EXTENSION_PATH}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-4 space-y-2.5 md:col-span-2">
            <span className="badge bg-emerald-600 text-white font-bold">Step 4</span>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Pin HirePilot Local AI Copilot to Your Toolbar
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
              Click the puzzle icon in Chrome&rsquo;s toolbar and pin <strong>HirePilot Local AI Copilot</strong>. Make sure the backend URL inside the popup points to{' '}
              <code className="font-mono text-indigo-600 dark:text-indigo-400">http://127.0.0.1:8000</code>.
            </p>
          </div>
        </div>
      </div>

      {/* How It Works Workflow */}
      <div className="card p-5 space-y-4">
        <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
          Daily Copilot Workflow (Fast & Compliant)
        </h2>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-4 space-y-2">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-100 dark:bg-indigo-950/70 text-indigo-600 dark:text-indigo-400">
              <Zap className="h-4.5 w-4.5" />
            </div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              1. Clip &amp; Tailor From Any Tab
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
              While viewing a posting on LinkedIn, Indeed, Greenhouse, Lever, Ashby, or Workday, click{' '}
              <strong>Clip + Tailor CV &amp; Intro Letter</strong> to import the visible description and generate PDFs locally.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-4 space-y-2">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-violet-100 dark:bg-violet-950/70 text-violet-600 dark:text-violet-400">
              <FileUp className="h-4.5 w-4.5" />
            </div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              2. 1-Click Autofill &amp; File Attachment
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
              On the ATS form, pick your tailored application from the popup dropdown and click{' '}
              <strong>Autofill Current Application Page</strong> to populate inputs, screening answers, and upload your Tailored CV PDF, Letter of Introduction PDF, and Vault attachments.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-4 space-y-2">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-100 dark:bg-emerald-950/70 text-emerald-600 dark:text-emerald-400">
              <MousePointerClick className="h-4.5 w-4.5" />
            </div>
            <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              3. Human Verification &amp; Submit
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
              Review all pre-filled fields, complete any human verification or CAPTCHA check yourself, click the highlighted Submit button, and hit <strong>Mark as Applied</strong> in the popup!
            </p>
          </div>
        </div>

        <div className="rounded-xl border border-emerald-200 dark:border-emerald-800/80 bg-emerald-50/70 dark:bg-emerald-950/30 p-4 flex items-start gap-3">
          <ShieldCheck className="h-5 w-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
          <p className="text-xs text-emerald-900 dark:text-emerald-200 leading-relaxed">
            <strong>Strict Compliance Design:</strong> HirePilot Extension only runs when you explicitly click an action on your active tab. It never scrapes in the background, never bypasses CAPTCHAs or anti-bot checks, and never auto-clicks Submit without your review.
          </p>
        </div>
      </div>
    </div>
  );
};
