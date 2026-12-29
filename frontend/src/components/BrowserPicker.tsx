import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  Bot,
  Check,
  ExternalLink,
  Globe,
  Loader2,
  Shield,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import type {
  BrowserConfigUpdate,
  BrowsersResponse,
  DetectedBrowser,
  OpenExternalUrlResponse,
  PortalSessionActionResponse,
} from '../types/api';
import { useToast } from './Toast';

interface OpenLinkOptions {
  title?: string;
  portalId?: string | null;
  forceAsk?: boolean;
}

interface PendingPrompt {
  url: string;
  title: string;
  portalId?: string | null;
  isPortalSignIn: boolean;
  resolve: (choice: { browserId: string; remember: boolean } | { currentTab: true } | null) => void;
}

interface BrowserPickerContextValue {
  browserConfig: BrowsersResponse | null;
  loadingBrowsers: boolean;
  refreshBrowsers: () => Promise<BrowsersResponse | null>;
  updateBrowserConfig: (patch: BrowserConfigUpdate) => Promise<BrowsersResponse | null>;
  openExternalUrl: (
    url: string,
    options?: OpenLinkOptions
  ) => Promise<OpenExternalUrlResponse | null>;
  openPortalWithBrowser: (params: {
    portalId?: string | null;
    url?: string | null;
    title?: string;
    forceAsk?: boolean;
  }) => Promise<PortalSessionActionResponse | null>;
}

const BrowserPickerContext = createContext<BrowserPickerContextValue | null>(null);

export const BrowserPickerProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const toast = useToast();
  const [browserConfig, setBrowserConfig] = useState<BrowsersResponse | null>(null);
  const [loadingBrowsers, setLoadingBrowsers] = useState(true);
  const [pendingPrompt, setPendingPrompt] = useState<PendingPrompt | null>(null);
  const [rememberChoice, setRememberChoice] = useState(false);
  const configRef = useRef<BrowsersResponse | null>(null);

  const refreshBrowsers = useCallback(async () => {
    setLoadingBrowsers(true);
    try {
      const data = await api.getBrowsers();
      setBrowserConfig(data);
      configRef.current = data;
      return data;
    } catch {
      return null;
    } finally {
      setLoadingBrowsers(false);
    }
  }, []);

  useEffect(() => {
    void refreshBrowsers();
  }, [refreshBrowsers]);

  const updateBrowserConfig = useCallback(
    async (patch: BrowserConfigUpdate) => {
      try {
        const updated = await api.updateBrowserConfig(patch);
        setBrowserConfig(updated);
        configRef.current = updated;
        return updated;
      } catch (err) {
        toast.error(
          'Could not save browser preference',
          err instanceof Error ? err.message : 'Request failed'
        );
        return null;
      }
    },
    [toast]
  );

  const promptForBrowser = useCallback(
    async (
      url: string,
      title: string,
      isPortalSignIn: boolean,
      portalId?: string | null,
      forceAsk = false
    ): Promise<{ browserId: string } | { currentTab: true } | null> => {
      let cfg = configRef.current;
      if (!cfg) {
        cfg = await refreshBrowsers();
      }
      if (!cfg || cfg.browsers.length === 0) {
        return { currentTab: true };
      }

      if (!forceAsk && !cfg.ask_every_time && cfg.default_browser) {
        return { browserId: cfg.default_browser };
      }

      setRememberChoice(false);
      const choice = await new Promise<
        { browserId: string; remember: boolean } | { currentTab: true } | null
      >((resolve) => {
        setPendingPrompt({
          url,
          title,
          portalId,
          isPortalSignIn,
          resolve,
        });
      });

      if (!choice) return null;
      if ('currentTab' in choice) return choice;

      if (choice.remember) {
        await updateBrowserConfig({
          ask_every_time: false,
          default_browser: choice.browserId,
        });
      }
      return { browserId: choice.browserId };
    },
    [refreshBrowsers, updateBrowserConfig]
  );

  const openExternalUrl = useCallback(
    async (
      url: string,
      options?: OpenLinkOptions
    ): Promise<OpenExternalUrlResponse | null> => {
      const cleaned = (url || '').trim();
      if (!cleaned || cleaned === '#') return null;

      const picked = await promptForBrowser(
        cleaned,
        options?.title || 'Open Link in Browser',
        false,
        options?.portalId,
        Boolean(options?.forceAsk)
      );
      if (!picked) return null;

      if ('currentTab' in picked) {
        window.open(cleaned, '_blank', 'noopener,noreferrer');
        return null;
      }

      try {
        const res = await api.openExternalUrl({
          url: cleaned,
          browser_id: picked.browserId,
          portal_id: options?.portalId || null,
        });
        toast.success(`Opened in ${res.browser_name}`, res.message);
        return res;
      } catch (err) {
        toast.error(
          'Could not launch browser',
          err instanceof Error ? err.message : 'Request failed'
        );
        return null;
      }
    },
    [promptForBrowser, toast]
  );

  const openPortalWithBrowser = useCallback(
    async (params: {
      portalId?: string | null;
      url?: string | null;
      title?: string;
      forceAsk?: boolean;
    }): Promise<PortalSessionActionResponse | null> => {
      const displayUrl = (params.url || '').trim() || (params.portalId ? `${params.portalId} login` : 'Portal login');
      const picked = await promptForBrowser(
        displayUrl,
        params.title || (params.portalId ? `Sign In to ${params.portalId}` : 'Open Portal Sign-In'),
        true,
        params.portalId,
        Boolean(params.forceAsk)
      );
      if (!picked) return null;

      if ('currentTab' in picked) {
        if (params.url && /^https?:\/\//i.test(params.url)) {
          window.open(params.url, '_blank', 'noopener,noreferrer');
        }
        return null;
      }

      return api.openPortalSession({
        portal_id: params.portalId || null,
        url: params.url || null,
        browser_id: picked.browserId,
      });
    },
    [promptForBrowser]
  );

  useEffect(() => {
    if (!pendingPrompt) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        pendingPrompt.resolve(null);
        setPendingPrompt(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [pendingPrompt]);

  const handleSelectBrowser = (browser: DetectedBrowser) => {
    if (!pendingPrompt) return;
    const resolver = pendingPrompt.resolve;
    setPendingPrompt(null);
    resolver({ browserId: browser.id, remember: rememberChoice });
  };

  const handleCancel = () => {
    if (!pendingPrompt) return;
    const resolver = pendingPrompt.resolve;
    setPendingPrompt(null);
    resolver(null);
  };

  const handleCurrentTab = () => {
    if (!pendingPrompt) return;
    const resolver = pendingPrompt.resolve;
    setPendingPrompt(null);
    resolver({ currentTab: true });
  };

  return (
    <BrowserPickerContext.Provider
      value={{
        browserConfig,
        loadingBrowsers,
        refreshBrowsers,
        updateBrowserConfig,
        openExternalUrl,
        openPortalWithBrowser,
      }}
    >
      {children}

      {pendingPrompt && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 backdrop-blur-sm p-4"
          onClick={handleCancel}
        >
          <div
            className="w-full max-w-lg rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Header */}
            <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50">
              <div className="min-w-0">
                <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
                  <Globe className="h-4 w-4 text-indigo-500 shrink-0" />
                  <span className="truncate">{pendingPrompt.title}</span>
                </div>
                <p
                  className="mt-1 text-xs font-mono text-slate-500 dark:text-slate-400 truncate"
                  title={pendingPrompt.url}
                >
                  {pendingPrompt.url}
                </p>
              </div>
              <button
                type="button"
                onClick={handleCancel}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-200/70 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200 transition"
                aria-label="Close browser picker"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Browser Options */}
            <div className="p-4 space-y-2 max-h-[60vh] overflow-y-auto">
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-2">
                Choose which browser should open this link:
              </p>

              {loadingBrowsers && !browserConfig ? (
                <div className="flex items-center justify-center py-6 text-xs text-slate-500 gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Detecting installed browsers...
                </div>
              ) : (
                (browserConfig?.browsers || []).map((browser) => {
                  const isDefault = browserConfig?.default_browser === browser.id;
                  const isBraveRegular = browser.id === 'brave';
                  return (
                    <button
                      key={browser.id}
                      type="button"
                      onClick={() => handleSelectBrowser(browser)}
                      className={`w-full rounded-xl border p-3 text-left transition flex items-start justify-between gap-3 group ${
                        isBraveRegular
                          ? 'border-indigo-300 dark:border-indigo-700 bg-indigo-50/50 dark:bg-indigo-950/30 hover:border-indigo-500 hover:bg-indigo-50 dark:hover:bg-indigo-950/50'
                          : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/40 hover:border-indigo-400 dark:hover:border-indigo-600 hover:bg-slate-50 dark:hover:bg-slate-900'
                      }`}
                    >
                      <div className="flex items-start gap-2.5 min-w-0">
                        <div
                          className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                            browser.supports_autopilot_sync
                              ? 'bg-violet-100 dark:bg-violet-950/70 text-violet-600 dark:text-violet-400'
                              : isBraveRegular
                                ? 'bg-orange-100 dark:bg-orange-950/60 text-orange-600 dark:text-orange-400'
                                : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                          }`}
                        >
                          {browser.supports_autopilot_sync ? (
                            <Bot className="h-4 w-4" />
                          ) : isBraveRegular ? (
                            <Shield className="h-4 w-4" />
                          ) : (
                            <Globe className="h-4 w-4" />
                          )}
                        </div>
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                              {browser.name}
                            </span>
                            {isDefault && (
                              <span className="rounded-full bg-indigo-100 dark:bg-indigo-950/80 px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:text-indigo-300">
                                Default
                              </span>
                            )}
                            {browser.supports_autopilot_sync ? (
                              <span className="rounded-full bg-violet-100 dark:bg-violet-950/80 px-2 py-0.5 text-[10px] font-semibold text-violet-700 dark:text-violet-300">
                                Autopilot Sync
                              </span>
                            ) : (
                              <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-medium text-slate-600 dark:text-slate-300">
                                Regular Profile
                              </span>
                            )}
                          </div>
                          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 leading-snug">
                            {browser.subtitle}
                          </p>
                        </div>
                      </div>

                      <ExternalLink className="h-4 w-4 text-slate-400 group-hover:text-indigo-500 shrink-0 mt-1 transition" />
                    </button>
                  );
                })
              )}
            </div>

            {/* Footer */}
            <div className="px-5 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={rememberChoice}
                  onChange={(e) => setRememberChoice(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                <span>Remember my choice (change anytime in Autopilot &amp; Accounts)</span>
              </label>

              <div className="flex items-center gap-2 self-end sm:self-auto">
                {/^https?:\/\//i.test(pendingPrompt.url) && (
                  <button
                    type="button"
                    onClick={handleCurrentTab}
                    className="btn-ghost text-xs py-1 px-2 text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
                  >
                    Current Tab
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleCancel}
                  className="btn-secondary text-xs py-1 px-2.5"
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </BrowserPickerContext.Provider>
  );
};

export function useBrowserPicker(): BrowserPickerContextValue {
  const ctx = useContext(BrowserPickerContext);
  if (!ctx) {
    throw new Error('useBrowserPicker must be used inside a BrowserPickerProvider');
  }
  return ctx;
}

export { Check };
