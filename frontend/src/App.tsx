import React, { useCallback, useEffect, useState } from 'react';
import {
  Bot,
  Compass,
  Cpu,
  FileSpreadsheet,
  FolderHeart,
  Menu,
  Moon,
  Puzzle,
  RefreshCw,
  Shield,
  Sparkles,
  Sun,
  X,
} from 'lucide-react';
import { api } from './api/client';
import { BrowserPickerProvider } from './components/BrowserPicker';
import { ToastProvider } from './components/Toast';
import type {
  ActiveTab,
  AiStatus,
  ApplicationRecord,
  AutopilotConfig,
  HealthStatus,
  ProfileDocument,
  UserProfile,
} from './types/api';
import { AutopilotAccountsView } from './views/AutopilotAccountsView';
import { ExtensionGuideView } from './views/ExtensionGuideView';
import { JobDiscoveryView } from './views/JobDiscoveryView';
import { LocalAiControlView } from './views/LocalAiControlView';
import { ProfileVaultView } from './views/ProfileVaultView';
import { TailoringStudioView } from './views/TailoringStudioView';

const AppShell: React.FC = () => {
  const [activeTab, setActiveTab] = useState<ActiveTab>('discover');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [darkMode, setDarkMode] = useState<boolean>(() => {
    const saved = window.localStorage.getItem('hirepilot-theme');
    if (saved) return saved === 'dark';
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? true;
  });

  // Shared live backend state
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);
  const [autopilotConfig, setAutopilotConfig] = useState<AutopilotConfig | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [documents, setDocuments] = useState<ProfileDocument[]>([]);
  const [applications, setApplications] = useState<ApplicationRecord[]>([]);
  const [jobCount, setJobCount] = useState<number>(0);
  const [studioSelectedAppId, setStudioSelectedAppId] = useState<number | null>(null);
  const [studioInitialTab, setStudioInitialTab] = useState<string | null>(null);

  useEffect(() => {
    const root = document.documentElement;
    if (darkMode) root.classList.add('dark');
    else root.classList.remove('dark');
    window.localStorage.setItem('hirepilot-theme', darkMode ? 'dark' : 'light');
  }, [darkMode]);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await api.getHealth();
      setHealth(h);
    } catch {
      setHealth({ status: 'offline', ai_router_loaded: false });
    }
  }, []);

  const refreshAiStatus = useCallback(async () => {
    try {
      const status = await api.getAiStatus();
      setAiStatus(status);
    } catch {
      setAiStatus(null);
    }
  }, []);

  const refreshAutopilotConfig = useCallback(async () => {
    try {
      const cfg = await api.getAutopilotConfig();
      setAutopilotConfig(cfg);
    } catch {
      setAutopilotConfig(null);
    }
  }, []);

  const refreshProfile = useCallback(async () => {
    try {
      const p = await api.getProfile();
      setProfile(p);
    } catch {
      // Handled gracefully when backend is starting
    }
  }, []);

  const refreshDocuments = useCallback(async () => {
    try {
      const docs = await api.listDocuments();
      setDocuments(Array.isArray(docs) ? docs : []);
    } catch {
      setDocuments([]);
    }
  }, []);

  const refreshApplications = useCallback(async () => {
    try {
      const apps = await api.listApplications();
      setApplications(Array.isArray(apps) ? apps : []);
    } catch {
      setApplications([]);
    }
  }, []);

  const refreshJobCount = useCallback(async () => {
    try {
      const res = await api.listJobs({ limit: 1, offset: 0 });
      setJobCount(res.total ?? 0);
    } catch {
      // ignore
    }
  }, []);

  const refreshAll = useCallback(async () => {
    await Promise.all([
      refreshHealth(),
      refreshAiStatus(),
      refreshAutopilotConfig(),
      refreshProfile(),
      refreshDocuments(),
      refreshApplications(),
      refreshJobCount(),
    ]);
  }, [
    refreshHealth,
    refreshAiStatus,
    refreshAutopilotConfig,
    refreshProfile,
    refreshDocuments,
    refreshApplications,
    refreshJobCount,
  ]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const handleOpenApplicationInStudio = useCallback((appId?: number, pipelineTab?: string) => {
    if (appId) setStudioSelectedAppId(appId);
    setStudioInitialTab(pipelineTab ?? null);
    setActiveTab('studio');
  }, []);

  const readyAppsCount = applications.filter(
    (a) => a.status === 'ready_to_apply' || a.status === 'awaiting_human_verification'
  ).length;
  const exceptionCount = applications.filter(
    (a) => a.status === 'awaiting_human_verification'
  ).length;

  const navItems: Array<{
    id: ActiveTab;
    label: string;
    subtitle: string;
    icon: React.ReactNode;
    badge?: string | number;
    badgeAmber?: boolean;
    dot?: 'green' | 'amber';
  }> = [
    {
      id: 'discover',
      label: 'Job Discovery',
      subtitle: 'Search, ATS & Autopilot',
      icon: <Compass className="h-4.5 w-4.5" />,
      badge: jobCount > 0 ? jobCount : undefined,
    },
    {
      id: 'profile',
      label: 'Profile & Vault',
      subtitle: 'CV & Section Files',
      icon: <FolderHeart className="h-4.5 w-4.5" />,
      badge: documents.length > 0 ? documents.length : undefined,
    },
    {
      id: 'studio',
      label: 'Tailoring Studio',
      subtitle: exceptionCount > 0 ? `${exceptionCount} Needs Input` : 'QA Audit & Pipeline',
      icon: <FileSpreadsheet className="h-4.5 w-4.5" />,
      badge: exceptionCount > 0 ? `${exceptionCount}!` : applications.length > 0 ? applications.length : undefined,
      badgeAmber: exceptionCount > 0,
    },
    {
      id: 'autopilot',
      label: 'Autopilot & Accounts',
      subtitle: 'Guardrails, Portals, Mail',
      icon: <Bot className="h-4.5 w-4.5" />,
      badge: autopilotConfig
        ? `${autopilotConfig.applied_today_count}/${autopilotConfig.daily_apply_limit}`
        : undefined,
    },
    {
      id: 'ai',
      label: 'Local AI Engine',
      subtitle: '16GB GPU / 18GB Mac',
      icon: <Cpu className="h-4.5 w-4.5" />,
      dot: aiStatus?.connected ? 'green' : 'amber',
    },
    {
      id: 'extension',
      label: 'Browser Copilot',
      subtitle: 'Chrome / Edge / Brave',
      icon: <Puzzle className="h-4.5 w-4.5" />,
    },
  ];

  const renderSidebarContent = () => (
    <div className="flex h-full flex-col justify-between p-4">
      <div className="space-y-6">
        {/* Brand */}
        <div className="flex items-center justify-between px-1">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white shadow-glow">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-slate-900 dark:text-slate-100 leading-tight">
                HirePilot
              </div>
              <div className="text-[11px] font-medium text-indigo-600 dark:text-indigo-400">
                Local AI Suite
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setDarkMode((v) => !v)}
            className="btn-ghost p-2 rounded-lg"
            title={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
            aria-label="Toggle theme"
          >
            {darkMode ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4 text-slate-600" />}
          </button>
        </div>

        {/* Navigation Links */}
        <nav className="space-y-1">
          {navItems.map((item) => {
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setActiveTab(item.id);
                  setMobileMenuOpen(false);
                }}
                className={`w-full flex items-center justify-between gap-2.5 rounded-xl px-3 py-2.5 text-left transition ${
                  active
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800/70'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className={active ? 'text-white' : 'text-slate-400 dark:text-slate-500'}>
                    {item.icon}
                  </span>
                  <div className="min-w-0">
                    <div className="text-sm font-semibold leading-tight truncate">{item.label}</div>
                    <div
                      className={`text-[11px] truncate ${
                        active ? 'text-indigo-100' : 'text-slate-500 dark:text-slate-400'
                      }`}
                    >
                      {item.subtitle}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  {item.dot && (
                    <span
                      className={`h-2 w-2 rounded-full ${
                        item.dot === 'green'
                          ? 'bg-emerald-400 ring-2 ring-emerald-400/30'
                          : 'bg-amber-400 ring-2 ring-amber-400/30'
                      }`}
                    />
                  )}
                  {item.badge !== undefined && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        active
                          ? 'bg-white/20 text-white'
                          : item.badgeAmber
                            ? 'bg-amber-100 dark:bg-amber-950/70 text-amber-800 dark:text-amber-300'
                            : 'bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300'
                      }`}
                    >
                      {item.badge}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </nav>
      </div>

      {/* Bottom Live Engine Status Card */}
      <div className="space-y-3">
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/90 dark:bg-slate-950/70 p-3 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              System Status
            </span>
            <button
              type="button"
              onClick={() => void refreshAll()}
              className="text-slate-400 hover:text-indigo-500 p-0.5"
              title="Refresh system health"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="space-y-1.5 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-slate-600 dark:text-slate-400">FastAPI Backend</span>
              <span className="inline-flex items-center gap-1.5 font-medium">
                <span
                  className={`h-2 w-2 rounded-full ${
                    health?.status === 'ok' ? 'bg-emerald-500' : 'bg-rose-500'
                  }`}
                />
                <span
                  className={
                    health?.status === 'ok'
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : 'text-rose-600 dark:text-rose-400'
                  }
                >
                  {health?.status === 'ok' ? 'Online' : 'Offline'}
                </span>
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600 dark:text-slate-400">Local AI Engine</span>
              <span className="inline-flex items-center gap-1.5 font-medium">
                <span
                  className={`h-2 w-2 rounded-full ${
                    aiStatus?.connected ? 'bg-emerald-500' : 'bg-amber-500'
                  }`}
                />
                <span
                  className={
                    aiStatus?.connected
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : 'text-amber-600 dark:text-amber-400'
                  }
                >
                  {aiStatus?.connected ? 'Connected' : 'Fallback'}
                </span>
              </span>
            </div>
          </div>
          {aiStatus?.active_model && (
            <div className="pt-1.5 border-t border-slate-200/70 dark:border-slate-800 text-[10px] font-mono text-slate-500 dark:text-slate-400 truncate">
              {aiStatus.active_model}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2 px-1 text-[11px] text-slate-500 dark:text-slate-400">
          <Shield className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
          <span>100% Local · Autonomous + Compliant</span>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
      {/* Desktop Left Sidebar */}
      <aside className="hidden lg:block w-64 shrink-0 border-r border-slate-200 dark:border-slate-800/90 bg-white dark:bg-slate-900 sticky top-0 h-screen">
        {renderSidebarContent()}
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-50 lg:hidden bg-slate-950/60 backdrop-blur-xs flex"
          onClick={() => setMobileMenuOpen(false)}
        >
          <div
            className="w-72 bg-white dark:bg-slate-900 h-full shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex justify-end px-4 pt-3">
              <button
                type="button"
                onClick={() => setMobileMenuOpen(false)}
                className="btn-ghost p-1"
                aria-label="Close navigation"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="h-[calc(100%-3rem)]">{renderSidebarContent()}</div>
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Mobile Header */}
        <header className="lg:hidden sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 dark:border-slate-800 bg-white/90 dark:bg-slate-900/90 backdrop-blur-md px-4 py-3">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="btn-ghost p-1.5"
              aria-label="Open menu"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-600 text-white">
                <Sparkles className="h-4 w-4" />
              </div>
              <span className="text-sm font-bold">HirePilot Local AI</span>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setDarkMode((v) => !v)}
            className="btn-ghost p-1.5"
            aria-label="Toggle theme"
          >
            {darkMode ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
          </button>
        </header>

        <main className="flex-1 w-full max-w-[1440px] mx-auto px-4 sm:px-6 lg:px-8 py-6">
          {activeTab === 'discover' && (
            <JobDiscoveryView
              profile={profile}
              autopilotConfig={autopilotConfig}
              onJobsChanged={() => void refreshJobCount()}
              onApplicationsChanged={() => {
                void refreshApplications();
                void refreshAutopilotConfig();
              }}
              onOpenApplicationInStudio={handleOpenApplicationInStudio}
              onNavigateToAutopilotSettings={() => setActiveTab('autopilot')}
            />
          )}

          {activeTab === 'profile' && (
            <ProfileVaultView
              profile={profile}
              documents={documents}
              onProfileSaved={(updated) => setProfile(updated)}
              onRefreshDocuments={refreshDocuments}
            />
          )}

          {activeTab === 'studio' && (
            <TailoringStudioView
              applications={applications}
              documents={documents}
              initialSelectedAppId={studioSelectedAppId}
              initialPipelineTab={studioInitialTab}
              onRefreshApplications={async () => {
                await Promise.all([refreshApplications(), refreshAutopilotConfig()]);
              }}
              onNavigateToDiscover={() => setActiveTab('discover')}
            />
          )}

          {activeTab === 'autopilot' && (
            <AutopilotAccountsView
              autopilotConfig={autopilotConfig}
              onAutopilotConfigUpdated={(cfg) => setAutopilotConfig(cfg)}
              onApplicationsChanged={refreshApplications}
            />
          )}

          {activeTab === 'ai' && (
            <LocalAiControlView
              aiStatus={aiStatus}
              onRefreshAiStatus={refreshAiStatus}
            />
          )}

          {activeTab === 'extension' && (
            <ExtensionGuideView
              health={health}
              aiStatus={aiStatus}
              readyApplicationsCount={readyAppsCount}
              onGoToStudio={() => setActiveTab('studio')}
            />
          )}
        </main>
      </div>
    </div>
  );
};

export const App: React.FC = () => (
  <ToastProvider>
    <BrowserPickerProvider>
      <AppShell />
    </BrowserPickerProvider>
  </ToastProvider>
);

export default App;
