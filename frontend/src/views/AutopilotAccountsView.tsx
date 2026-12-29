import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  ExternalLink,
  Globe,
  KeyRound,
  Loader2,
  Lock,
  Mail,
  MailCheck,
  Power,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
  Sliders,
} from 'lucide-react';
import { api } from '../api/client';
import { useBrowserPicker } from '../components/BrowserPicker';
import { useToast } from '../components/Toast';
import type {
  AutopilotConfig,
  InboxConfig,
  InboxSyncResponse,
  PortalSessionStatus,
  SupportedPortal,
} from '../types/api';

interface AutopilotAccountsViewProps {
  autopilotConfig: AutopilotConfig | null;
  onAutopilotConfigUpdated: (cfg: AutopilotConfig) => void;
  onApplicationsChanged: () => Promise<void>;
}

const DEFAULT_PORTALS: SupportedPortal[] = [
  { id: 'linkedin', name: 'LinkedIn', login_url: 'https://www.linkedin.com/login' },
  { id: 'indeed', name: 'Indeed', login_url: 'https://secure.indeed.com/auth' },
  { id: 'workday', name: 'Workday', login_url: 'https://www.myworkday.com' },
  { id: 'greenhouse', name: 'Greenhouse', login_url: 'https://my.greenhouse.io/users/sign_in' },
  { id: 'lever', name: 'Lever', login_url: 'https://hire.lever.co' },
  { id: 'ashby', name: 'Ashby', login_url: 'https://app.ashbyhq.com' },
];

const IMAP_PRESETS = [
  { label: 'Gmail', host: 'imap.gmail.com', port: 993, hint: 'Requires a Google App Password (16 chars)' },
  { label: 'Outlook / 365', host: 'outlook.office365.com', port: 993, hint: 'IMAP4 SSL on port 993' },
  { label: 'iCloud', host: 'imap.mail.me.com', port: 993, hint: 'Requires an Apple App-Specific Password' },
  { label: 'Custom IMAP', host: '', port: 993, hint: 'Enter your mail server hostname' },
];

export const AutopilotAccountsView: React.FC<AutopilotAccountsViewProps> = ({
  autopilotConfig,
  onAutopilotConfigUpdated,
  onApplicationsChanged,
}) => {
  const toast = useToast();
  const { browserConfig, updateBrowserConfig, openPortalWithBrowser } = useBrowserPicker();

  // Section A: Autopilot Guardrails
  const [autoSubmitEnabled, setAutoSubmitEnabled] = useState(true);
  const [dryRun, setDryRun] = useState(false);
  const [autoTailorUnprepared, setAutoTailorUnprepared] = useState(true);
  const [minMatchScore, setMinMatchScore] = useState(60);
  const [minQualityScore, setMinQualityScore] = useState(75);
  const [dailyApplyLimit, setDailyApplyLimit] = useState(25);
  const [appliedTodayCount, setAppliedTodayCount] = useState(0);
  const [savingAutopilot, setSavingAutopilot] = useState(false);

  // Section B: Persistent Portal Sessions
  const [portalStatus, setPortalStatus] = useState<PortalSessionStatus | null>(null);
  const [loadingPortals, setLoadingPortals] = useState(true);
  const [openingPortalId, setOpeningPortalId] = useState<string | null>(null);
  const [disconnectingPortalId, setDisconnectingPortalId] = useState<string | null>(null);
  const [closingBrowser, setClosingBrowser] = useState(false);
  const [customPortalUrl, setCustomPortalUrl] = useState('');
  const [lastPortalMessage, setLastPortalMessage] = useState<string | null>(null);
  const prevAuthedRef = useRef<Set<string> | null>(null);
  const onAutopilotConfigUpdatedRef = useRef(onAutopilotConfigUpdated);
  onAutopilotConfigUpdatedRef.current = onAutopilotConfigUpdated;

  // Section C: Read-Only Email Status Tracker
  const [inboxConfig, setInboxConfig] = useState<InboxConfig | null>(null);
  const [inboxEnabled, setInboxEnabled] = useState(false);
  const [imapHost, setImapHost] = useState('imap.gmail.com');
  const [imapPort, setImapPort] = useState(993);
  const [emailAddress, setEmailAddress] = useState('');
  const [appPassword, setAppPassword] = useState('');
  const [folder, setFolder] = useState('INBOX');
  const [lookbackDays, setLookbackDays] = useState(14);
  const [savingInbox, setSavingInbox] = useState(false);
  const [syncingInbox, setSyncingInbox] = useState(false);
  const [lastSyncResult, setLastSyncResult] = useState<InboxSyncResponse | null>(null);

  const syncAutopilotForm = useCallback((cfg: AutopilotConfig) => {
    setAutoSubmitEnabled(Boolean(cfg.auto_submit_enabled));
    setDryRun(Boolean(cfg.dry_run));
    setAutoTailorUnprepared(Boolean(cfg.auto_tailor_unprepared));
    setMinMatchScore(Number(cfg.min_match_score ?? 60));
    setMinQualityScore(Number(cfg.min_quality_score ?? 75));
    setDailyApplyLimit(Number(cfg.daily_apply_limit ?? 25));
    setAppliedTodayCount(Number(cfg.applied_today_count ?? 0));
  }, []);

  useEffect(() => {
    if (autopilotConfig) {
      syncAutopilotForm(autopilotConfig);
    }
  }, [autopilotConfig, syncAutopilotForm]);

  const applyPortalStatus = useCallback(
    (st: PortalSessionStatus, isInit = false) => {
      setPortalStatus(st);
      const curr = new Set(st.authenticated_portals || []);
      if (isInit || prevAuthedRef.current === null) {
        prevAuthedRef.current = curr;
        return;
      }
      for (const pid of curr) {
        if (!prevAuthedRef.current.has(pid)) {
          const match = (st.supported_portals || DEFAULT_PORTALS).find((p) => p.id === pid);
          const name = match?.name || pid;
          toast.success(
            `${name} Connected & Unlocked!`,
            `Your ${name} session is active across Job Discovery and Autopilot.`
          );
        }
      }
      prevAuthedRef.current = curr;
    },
    [toast]
  );

  const loadAll = useCallback(async () => {
    setLoadingPortals(true);
    try {
      const [cfgRes, portalRes, inboxRes] = await Promise.allSettled([
        api.getAutopilotConfig(),
        api.getPortalSessionStatus(),
        api.getInboxConfig(),
      ]);

      if (cfgRes.status === 'fulfilled') {
        syncAutopilotForm(cfgRes.value);
        onAutopilotConfigUpdatedRef.current(cfgRes.value);
      }
      if (portalRes.status === 'fulfilled') {
        applyPortalStatus(portalRes.value, true);
      }
      if (inboxRes.status === 'fulfilled') {
        const ic = inboxRes.value;
        setInboxConfig(ic);
        setInboxEnabled(Boolean(ic.enabled));
        setImapHost(ic.imap_host || 'imap.gmail.com');
        setImapPort(Number(ic.imap_port || 993));
        setEmailAddress(ic.email_address || '');
        setFolder(ic.folder || 'INBOX');
        setLookbackDays(Number(ic.lookback_days || 14));
      }
    } finally {
      setLoadingPortals(false);
    }
  }, [applyPortalStatus, syncAutopilotForm]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (!portalStatus?.session_open) return;
    const timer = window.setInterval(() => {
      void api
        .getPortalSessionStatus()
        .then((st) => applyPortalStatus(st, false))
        .catch(() => null);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [portalStatus?.session_open, applyPortalStatus]);

  const handleSaveAutopilot = async () => {
    setSavingAutopilot(true);
    try {
      const updated = await api.updateAutopilotConfig({
        auto_submit_enabled: autoSubmitEnabled,
        dry_run: dryRun,
        auto_tailor_unprepared: autoTailorUnprepared,
        min_match_score: minMatchScore,
        min_quality_score: minQualityScore,
        daily_apply_limit: dailyApplyLimit,
      });
      syncAutopilotForm(updated);
      onAutopilotConfigUpdated(updated);
      toast.success(
        'Autopilot guardrails saved',
        `Match >= ${updated.min_match_score}%, Quality >= ${updated.min_quality_score}%, Daily limit: ${updated.daily_apply_limit}.`
      );
    } catch (err) {
      toast.error('Failed to save Autopilot config', err instanceof Error ? err.message : 'Error');
    } finally {
      setSavingAutopilot(false);
    }
  };

  const refreshPortalStatus = async () => {
    setLoadingPortals(true);
    try {
      const status = await api.getPortalSessionStatus();
      applyPortalStatus(status, false);
    } catch (err) {
      toast.error('Could not check portal session', err instanceof Error ? err.message : 'Error');
    } finally {
      setLoadingPortals(false);
    }
  };

  const handleDisconnectPortal = async (portalId: string, portalName: string) => {
    setDisconnectingPortalId(portalId);
    try {
      const st = await api.disconnectPortalSession(portalId);
      setPortalStatus(st);
      if (prevAuthedRef.current) {
        prevAuthedRef.current.delete(portalId);
      }
      toast.info(`${portalName} disconnected`, 'Session cleared so you can sign in with another account.');
    } catch (err) {
      toast.error(`Could not disconnect ${portalName}`, err instanceof Error ? err.message : 'Error');
    } finally {
      setDisconnectingPortalId(null);
    }
  };

  const handleOpenPortal = async (portalId?: string, url?: string) => {
    const key = portalId || url || 'custom';
    setOpeningPortalId(key);
    setLastPortalMessage(null);
    try {
      const matched = (portalStatus?.supported_portals || DEFAULT_PORTALS).find((p) => p.id === portalId);
      const res = await openPortalWithBrowser({
        portalId: portalId || null,
        url: url || null,
        title: matched ? `Sign In to ${matched.name}` : 'Open Custom Portal',
      });
      if (!res) return;
      setLastPortalMessage(res.message || 'Browser tab opened for sign-in.');
      await refreshPortalStatus();
      toast.success(
        res.browser_name ? `Opened in ${res.browser_name}` : 'Browser opened',
        res.message || 'Sign in normally; cookies stay local.'
      );
    } catch (err) {
      toast.error('Could not open portal browser', err instanceof Error ? err.message : 'Error');
    } finally {
      setOpeningPortalId(null);
    }
  };

  const handleCloseBrowser = async () => {
    setClosingBrowser(true);
    try {
      const res = await api.closePortalSession();
      setLastPortalMessage(res.message || 'Browser window closed. Signed-in cookies are preserved on disk.');
      await refreshPortalStatus();
      toast.info('Browser closed', 'Your saved portal cookies remain preserved locally.');
    } catch (err) {
      toast.error('Could not close browser', err instanceof Error ? err.message : 'Error');
    } finally {
      setClosingBrowser(false);
    }
  };

  const handleSaveInbox = async () => {
    setSavingInbox(true);
    try {
      const updated = await api.updateInboxConfig({
        enabled: inboxEnabled,
        imap_host: imapHost.trim(),
        imap_port: Number(imapPort) || 993,
        email_address: emailAddress.trim(),
        app_password: appPassword.trim() ? appPassword.trim() : null,
        folder: folder.trim() || 'INBOX',
        lookback_days: Number(lookbackDays) || 14,
      });
      setInboxConfig(updated);
      setAppPassword('');
      toast.success(
        'Email tracker settings saved',
        updated.has_password
          ? 'IMAP credentials stored locally (strictly read-only).'
          : 'Settings saved. Add an App Password to enable IMAP sync.'
      );
    } catch (err) {
      toast.error('Failed to save inbox config', err instanceof Error ? err.message : 'Error');
    } finally {
      setSavingInbox(false);
    }
  };

  const handleSyncInbox = async () => {
    setSyncingInbox(true);
    setLastSyncResult(null);
    try {
      const result = await api.syncInbox();
      setLastSyncResult(result);
      await onApplicationsChanged();
      const refreshedConfig = await api.getInboxConfig().catch(() => null);
      if (refreshedConfig) setInboxConfig(refreshedConfig);

      if (result.synced) {
        toast.success(
          `Synced ${result.matched_updates.length} application update${result.matched_updates.length === 1 ? '' : 's'}`,
          `Scanned ${result.scanned_count} messages (${result.skipped_security_emails} OTP/security emails strictly skipped).`
        );
      } else {
        toast.warning('Inbox sync notice', result.message);
      }
    } catch (err) {
      toast.error('Inbox sync failed', err instanceof Error ? err.message : 'Unable to sync IMAP mailbox');
    } finally {
      setSyncingInbox(false);
    }
  };

  const portals = portalStatus?.supported_portals?.length
    ? portalStatus.supported_portals
    : DEFAULT_PORTALS;
  const quotaPct = Math.min(100, Math.round((appliedTodayCount / Math.max(1, dailyApplyLimit)) * 100));

  return (
    <div className="space-y-6 pb-12">
      {/* Header Banner */}
      <div className="card p-5 bg-gradient-to-br from-indigo-50/80 via-white to-violet-50/50 dark:from-indigo-950/35 dark:via-slate-900 dark:to-violet-950/20">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white shadow-glow shrink-0">
              <Bot className="h-5.5 w-5.5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="badge bg-indigo-100 dark:bg-indigo-950/80 text-indigo-700 dark:text-indigo-300">
                  Phase 2 Autonomous Suite
                </span>
                <span className="badge bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300">
                  100% Local & Compliant
                </span>
              </div>
              <h1 className="mt-1.5 text-xl sm:text-2xl font-bold text-slate-900 dark:text-slate-100">
                Autopilot Guardrails, Portal Logins & Email Tracker
              </h1>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                Configure quality & match thresholds, stay signed in to job portals across runs, and auto-track application receipts & interview invites via read-only IMAP.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => void loadAll()}
            className="btn-secondary shrink-0"
          >
            <RefreshCw className={`h-4 w-4 ${loadingPortals ? 'animate-spin' : ''}`} />
            Refresh Status
          </button>
        </div>
      </div>

      {/* SECTION A — Autopilot Guardrails */}
      <section className="card p-5 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-100 dark:bg-indigo-950/70 text-indigo-600 dark:text-indigo-400">
              <Sliders className="h-4.5 w-4.5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Section A — Autopilot Guardrails
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Autonomous mode auto-submits only un-gated applications passing both Match Score and AI Quality Audit thresholds.
              </p>
            </div>
          </div>

          {/* Daily Applied Counter Pill */}
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 px-3.5 py-2 min-w-[200px]">
            <div className="flex items-center justify-between text-xs font-semibold">
              <span className="text-slate-500 dark:text-slate-400">Applied Today</span>
              <span className="text-indigo-600 dark:text-indigo-400 font-mono">
                {appliedTodayCount} / {dailyApplyLimit}
              </span>
            </div>
            <div className="mt-1.5 h-1.5 w-full rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
              <div
                className="h-full bg-indigo-600 dark:bg-indigo-400 rounded-full transition-all"
                style={{ width: `${quotaPct}%` }}
              />
            </div>
          </div>
        </div>

        {/* Toggle Switches */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
          <label className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/50 p-3.5 cursor-pointer">
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                Auto-Submit Un-Gated Forms
              </div>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Automatically click Submit when zero CAPTCHA, 2FA/OTP, login wall, or empty required fields exist.
              </p>
            </div>
            <input
              type="checkbox"
              checked={autoSubmitEnabled}
              onChange={(e) => setAutoSubmitEnabled(e.target.checked)}
              className="mt-1 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
          </label>

          <label className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/50 p-3.5 cursor-pointer">
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                Dry-Run Safety Mode
              </div>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Pre-fills forms, attaches PDFs, and verifies gates — but stops right before clicking Submit.
              </p>
            </div>
            <input
              type="checkbox"
              checked={dryRun}
              onChange={(e) => setDryRun(e.target.checked)}
              className="mt-1 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
          </label>

          <label className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-950/50 p-3.5 cursor-pointer">
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                Auto-Tailor Unprepared Jobs
              </div>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Automatically generate Tailored CV, Intro Letter & AI Quality Audit before auto-applying queued roles.
              </p>
            </div>
            <input
              type="checkbox"
              checked={autoTailorUnprepared}
              onChange={(e) => setAutoTailorUnprepared(e.target.checked)}
              className="mt-1 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
          </label>
        </div>

        {/* Numeric Guardrails */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5">
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                Min Job Match Score
              </label>
              <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                {minMatchScore}%
              </span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              step={1}
              value={minMatchScore}
              onChange={(e) => setMinMatchScore(Number(e.target.value))}
              className="w-full accent-indigo-600"
            />
            <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              Jobs below this match threshold are skipped by Autopilot.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5">
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                Min AI Quality Audit Score
              </label>
              <span className="font-mono text-xs font-bold text-emerald-600 dark:text-emerald-400">
                {minQualityScore}%
              </span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              step={1}
              value={minQualityScore}
              onChange={(e) => setMinQualityScore(Number(e.target.value))}
              className="w-full accent-emerald-600"
            />
            <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              Requires grounded facts, zero placeholders, and valid PDFs.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5">
            <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
              Daily Auto-Apply Cap
            </label>
            <input
              type="number"
              min={1}
              max={200}
              value={dailyApplyLimit}
              onChange={(e) => setDailyApplyLimit(Math.max(1, Number(e.target.value) || 1))}
              className="input-field py-1.5 text-sm font-mono"
            />
            <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
              Maximum automated submissions per calendar day.
            </p>
          </div>
        </div>

        <div className="flex justify-end">
          <button
            type="button"
            disabled={savingAutopilot}
            onClick={() => void handleSaveAutopilot()}
            className="btn-primary shadow-glow"
          >
            {savingAutopilot ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            Save Autopilot Guardrails
          </button>
        </div>
      </section>

      {/* SECTION B — Persistent Portal Sessions ("Sign In Once, Stay Logged In") */}
      <section className="card p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-100 dark:bg-sky-950/70 text-sky-600 dark:text-sky-400">
              <KeyRound className="h-4.5 w-4.5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Section B — Persistent Portal Sessions (&ldquo;Sign In Once, Stay Logged In&rdquo;)
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Sign in normally once inside HirePilot&rsquo;s dedicated local Chromium profile so cookies persist across Autopilot runs.
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={closingBrowser}
            onClick={() => void handleCloseBrowser()}
            className="btn-secondary text-xs shrink-0"
          >
            {closingBrowser ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Power className="h-3.5 w-3.5 text-rose-500" />}
            Close Browser Window (Keep Saved Cookies)
          </button>
        </div>

        {/* Browser Picker Preference Strip */}
        {browserConfig && (
          <div className="rounded-xl border border-indigo-200/80 dark:border-indigo-800/70 bg-indigo-50/50 dark:bg-indigo-950/25 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
            <div className="space-y-1">
              <div className="font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-1.5">
                <Globe className="h-3.5 w-3.5 text-indigo-500" />
                Browser Choice for Portal Sign-Ins &amp; Job Links
              </div>
              <label className="flex items-center gap-2 text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={browserConfig.ask_every_time}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    void updateBrowserConfig({ ask_every_time: checked }).then((updated) => {
                      if (updated) {
                        toast.info(
                          checked ? 'Browser prompt enabled' : 'Using default browser automatically',
                          checked
                            ? 'HirePilot will ask which browser to open on every sign-in and job link.'
                            : `Links will open directly in ${
                                updated.browsers.find((b) => b.id === updated.default_browser)?.name ||
                                updated.default_browser
                              }.`
                        );
                      }
                    });
                  }}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                <span>Ask me which browser to use every time</span>
              </label>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <span className="text-slate-500 dark:text-slate-400">Default:</span>
              <select
                value={browserConfig.default_browser}
                onChange={(e) => {
                  const nextId = e.target.value;
                  void updateBrowserConfig({ default_browser: nextId }).then((updated) => {
                    if (updated) {
                      const label =
                        updated.browsers.find((b) => b.id === nextId)?.name || nextId;
                      toast.success('Default browser updated', `Default set to ${label}.`);
                    }
                  });
                }}
                className="input-field py-1 text-xs w-52"
                aria-label="Default browser for links and sign-ins"
              >
                {browserConfig.browsers.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}

        {/* Profile Status Strip */}
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3.5 flex flex-wrap items-center gap-2.5 text-xs">
          <span
            className={`badge ${
              portalStatus?.session_open
                ? 'bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300'
                : 'bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300'
            }`}
          >
            Browser Window: {portalStatus?.session_open ? 'Open' : 'Closed'}
          </span>
          <span
            className={`badge ${
              portalStatus?.profile_initialized
                ? 'bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300'
                : 'bg-amber-100 dark:bg-amber-950/70 text-amber-700 dark:text-amber-300'
            }`}
          >
            Persistent Profile: {portalStatus?.profile_initialized ? 'Initialized (Cookies Saved)' : 'Not Yet Initialized'}
          </span>
          {portalStatus?.profile_dir && (
            <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400 truncate max-w-full">
              {portalStatus.profile_dir}
            </span>
          )}
        </div>

        {lastPortalMessage && (
          <div className="rounded-xl border border-sky-200 dark:border-sky-800 bg-sky-50/70 dark:bg-sky-950/30 p-3 text-xs text-sky-900 dark:text-sky-200">
            {lastPortalMessage}
          </div>
        )}

        {/* 6 Portal Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {portals.map((portal) => {
            const isOpening = openingPortalId === portal.id;
            const authInfo = portalStatus?.portal_auth?.[portal.id];
            const isConnected = Boolean(authInfo?.authenticated);
            const isSigningIn = !isConnected && authInfo?.state === 'signing_in';
            return (
              <div
                key={portal.id}
                className={`rounded-xl border p-3.5 flex items-center justify-between gap-3 transition ${
                  isConnected
                    ? 'border-emerald-300 dark:border-emerald-700 bg-emerald-50/40 dark:bg-emerald-950/20'
                    : isSigningIn
                    ? 'border-amber-300 dark:border-amber-700 bg-amber-50/40 dark:bg-amber-950/20'
                    : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/40 hover:border-indigo-300 dark:hover:border-indigo-700'
                }`}
              >
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-1.5 flex-wrap">
                    {isConnected ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                    ) : (
                      <Globe className="h-3.5 w-3.5 text-indigo-500 shrink-0" />
                    )}
                    <span>{portal.name}</span>
                    {isConnected && (
                      <span className="rounded-full bg-emerald-100 dark:bg-emerald-950/80 px-2 py-0.5 text-[10px] font-bold text-emerald-700 dark:text-emerald-300">
                        Connected ✓
                      </span>
                    )}
                    {isSigningIn && (
                      <span className="rounded-full bg-amber-100 dark:bg-amber-950/80 px-2 py-0.5 text-[10px] font-bold text-amber-700 dark:text-amber-300 animate-pulse">
                        Signing in…
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] font-mono text-slate-500 dark:text-slate-400 truncate mt-0.5">
                    {portal.login_url.replace(/^https?:\/\//, '')}
                  </p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    disabled={Boolean(openingPortalId)}
                    onClick={() => void handleOpenPortal(portal.id, portal.login_url)}
                    className="btn-secondary text-xs py-1.5 px-2.5 shrink-0"
                  >
                    {isOpening ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <ExternalLink className="h-3.5 w-3.5 text-indigo-500" />
                    )}
                    {isConnected ? 'Open' : isSigningIn ? 'Focus Tab' : 'Open & Sign In'}
                  </button>
                  {isConnected && (
                    <button
                      type="button"
                      disabled={disconnectingPortalId === portal.id}
                      onClick={() => void handleDisconnectPortal(portal.id, portal.name)}
                      className="btn-ghost text-xs py-1.5 px-2 text-slate-500 hover:text-rose-600 dark:hover:text-rose-400"
                      title={`Sign out of ${portal.name}`}
                    >
                      {disconnectingPortalId === portal.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        'Sign Out'
                      )}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Custom Portal URL */}
        <div className="flex flex-col sm:flex-row gap-2.5 pt-1">
          <input
            type="url"
            value={customPortalUrl}
            onChange={(e) => setCustomPortalUrl(e.target.value)}
            placeholder="Custom company career portal login URL (e.g., https://careers.company.com/login)"
            className="input-field flex-1 text-xs"
          />
          <button
            type="button"
            disabled={!customPortalUrl.trim() || Boolean(openingPortalId)}
            onClick={() => void handleOpenPortal(undefined, customPortalUrl.trim())}
            className="btn-secondary text-xs whitespace-nowrap"
          >
            {openingPortalId === customPortalUrl.trim() ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ExternalLink className="h-3.5 w-3.5" />
            )}
            Open Custom Portal
          </button>
        </div>

        {portalStatus?.active_urls && portalStatus.active_urls.length > 0 && (
          <div className="text-xs text-slate-500 dark:text-slate-400 flex flex-wrap items-center gap-1.5">
            <span className="font-semibold text-slate-700 dark:text-slate-300">Open Tabs:</span>
            {portalStatus.active_urls.map((u, idx) => (
              <span
                key={idx}
                className="badge bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-mono text-[10px] max-w-xs truncate"
              >
                {u}
              </span>
            ))}
          </div>
        )}
      </section>

      {/* SECTION C — Read-Only Email Application Tracker */}
      <section className="card p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-100 dark:bg-emerald-950/70 text-emerald-600 dark:text-emerald-400">
              <Mail className="h-4.5 w-4.5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Section C — Read-Only Email Application Tracker (IMAP)
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Automatically detects application receipts, interview invites, offers, and rejections to keep your pipeline up to date.
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={syncingInbox}
            onClick={() => void handleSyncInbox()}
            className="btn-primary shadow-glow shrink-0"
          >
            {syncingInbox ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Scanning Inbox (Read-Only)...
              </>
            ) : (
              <>
                <MailCheck className="h-4 w-4" />
                Sync Confirmations & Interview Invites Now
              </>
            )}
          </button>
        </div>

        {/* Strict Read-Only & Zero-OTP Compliance Callout */}
        <div className="rounded-xl border border-emerald-200 dark:border-emerald-800/80 bg-emerald-50/70 dark:bg-emerald-950/30 p-3.5 flex items-start gap-3">
          <ShieldCheck className="h-5 w-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
          <div className="text-xs leading-relaxed text-emerald-900 dark:text-emerald-200">
            <p className="font-semibold">
              Strict Read-Only Mode · Hard OTP / 2FA Exclusion
            </p>
            <p className="mt-0.5 text-emerald-800/90 dark:text-emerald-300/90">
              Connects over TLS (`IMAP4_SSL`) with <code className="font-mono">readonly=True</code> so emails are never modified or marked read.{' '}
              <strong>OTP, 2FA, verification code, and security-code emails are strictly skipped and never read, parsed, or extracted</strong> — only job application confirmations, interviews, offers, and rejections are matched.
            </p>
          </div>
        </div>

        {/* Quick IMAP Provider Presets */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-slate-600 dark:text-slate-400">
            Quick Preset:
          </span>
          {IMAP_PRESETS.map((preset) => (
            <button
              key={preset.label}
              type="button"
              onClick={() => {
                if (preset.host) setImapHost(preset.host);
                setImapPort(preset.port);
              }}
              className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                imapHost === preset.host && preset.host
                  ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300'
                  : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-indigo-400'
              }`}
              title={preset.hint}
            >
              {preset.label}
            </button>
          ))}
        </div>

        {/* IMAP Form */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              IMAP Server Host
            </label>
            <input
              type="text"
              value={imapHost}
              onChange={(e) => setImapHost(e.target.value)}
              placeholder="imap.gmail.com"
              className="input-field font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              IMAP SSL Port
            </label>
            <input
              type="number"
              value={imapPort}
              onChange={(e) => setImapPort(Number(e.target.value) || 993)}
              className="input-field font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Email Address
            </label>
            <input
              type="email"
              value={emailAddress}
              onChange={(e) => setEmailAddress(e.target.value)}
              placeholder="you@gmail.com"
              className="input-field text-xs"
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-1">
              <label className="text-xs font-medium text-slate-700 dark:text-slate-300 flex items-center gap-1">
                <Lock className="h-3 w-3 text-slate-400" />
                App Password
              </label>
              {inboxConfig?.has_password && (
                <span className="badge bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300 text-[10px]">
                  Saved Locally
                </span>
              )}
            </div>
            <input
              type="password"
              value={appPassword}
              onChange={(e) => setAppPassword(e.target.value)}
              placeholder={
                inboxConfig?.has_password
                  ? '•••••••••••• (leave blank to keep saved)'
                  : 'Enter IMAP App Password'
              }
              className="input-field text-xs"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Mailbox Folder
            </label>
            <input
              type="text"
              value={folder}
              onChange={(e) => setFolder(e.target.value)}
              placeholder="INBOX"
              className="input-field font-mono text-xs"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Lookback Window (Days)
            </label>
            <input
              type="number"
              min={1}
              max={90}
              value={lookbackDays}
              onChange={(e) => setLookbackDays(Math.max(1, Number(e.target.value) || 14))}
              className="input-field font-mono text-xs"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={inboxEnabled}
              onChange={(e) => setInboxEnabled(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
            Enable Read-Only Email Status Sync
          </label>

          <div className="flex items-center gap-2.5">
            {inboxConfig?.last_sync_at && (
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                Last sync: {new Date(inboxConfig.last_sync_at).toLocaleString()}
              </span>
            )}
            <button
              type="button"
              disabled={savingInbox}
              onClick={() => void handleSaveInbox()}
              className="btn-secondary"
            >
              {savingInbox ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
              Save Email Settings
            </button>
          </div>
        </div>

        {/* Live Sync Results */}
        {lastSyncResult && (
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/60 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-900 dark:text-slate-100">
                {lastSyncResult.synced ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                ) : (
                  <ShieldAlert className="h-4 w-4 text-amber-500" />
                )}
                {lastSyncResult.message}
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="badge bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                  Scanned: {lastSyncResult.scanned_count}
                </span>
                <span className="badge bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300">
                  OTP/2FA Skipped: {lastSyncResult.skipped_security_emails}
                </span>
                <span className="badge bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300">
                  Matched Updates: {lastSyncResult.matched_updates.length}
                </span>
              </div>
            </div>

            {lastSyncResult.matched_updates.length > 0 && (
              <div className="space-y-2">
                {lastSyncResult.matched_updates.map((upd, idx) => (
                  <div
                    key={`${upd.application_id}-${idx}`}
                    className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                  >
                    <div className="min-w-0">
                      <p className="font-semibold text-slate-900 dark:text-slate-100 truncate">
                        {upd.company} — {upd.title}
                      </p>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate mt-0.5">
                        Subject: {upd.subject}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 capitalize">
                        {upd.old_status}
                      </span>
                      <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                      <span className="badge bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300 capitalize font-semibold">
                        {upd.new_status}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};
