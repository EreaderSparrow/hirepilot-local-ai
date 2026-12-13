import React, { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ClipboardCopy,
  Cpu,
  DownloadCloud,
  HardDrive,
  Laptop,
  Loader2,
  Monitor,
  RefreshCw,
  Save,
  Server,
  Sliders,
  Terminal,
  Wifi,
  WifiOff,
  Zap,
} from 'lucide-react';
import { api } from '../api/client';
import { useToast } from '../components/Toast';
import type { AiStatus, PullModelResponse, RecommendedModel } from '../types/api';

interface LocalAiControlViewProps {
  aiStatus: AiStatus | null;
  onRefreshAiStatus: () => Promise<void>;
}

const FALLBACK_WINDOWS_MODELS: RecommendedModel[] = [
  {
    model: 'qwen2.5:14b-instruct-q4_K_M',
    target_hardware: 'windows_16gb_gpu',
    vram_gb: '~9.0 GB VRAM',
    num_ctx: 8192,
    tier: 'Primary Recommended',
    notes: 'Best JSON accuracy & ATS resume/letter writing on RTX 4060 Ti / 4070 Ti Super / 4080 16GB.',
  },
  {
    model: 'llama3.1:8b-instruct-q8_0',
    target_hardware: 'windows_16gb_gpu',
    vram_gb: '~8.5 GB VRAM',
    num_ctx: 8192,
    tier: 'Fast High-Precision',
    notes: 'Ultra-fast Q8 quantization with natural English cover letter tone.',
  },
  {
    model: 'gemma2:9b-instruct-q6_K',
    target_hardware: 'windows_16gb_gpu',
    vram_gb: '~7.6 GB VRAM',
    num_ctx: 8192,
    tier: 'Balanced',
    notes: 'Crisp instruction following with generous VRAM headroom for browser + IDE.',
  },
];

const FALLBACK_MACOS_MODELS: RecommendedModel[] = [
  {
    model: 'qwen2.5:14b-instruct-q4_K_M',
    target_hardware: 'macos_18gb_ram',
    ram_gb: '~9.0 GB Metal',
    num_ctx: 8192,
    tier: 'Best Quality (M3 Pro 18GB)',
    notes: 'Sweet spot on 18GB Unified RAM with num_ctx=8192 — high fidelity without macOS swap pressure.',
  },
  {
    model: 'llama3.1:8b-instruct-q6_K',
    target_hardware: 'macos_18gb_ram',
    ram_gb: '~6.6 GB Metal',
    num_ctx: 8192,
    tier: 'Multitasking Speed',
    notes: 'Keeps Chrome, Slack, and IDE buttery smooth while batch-tailoring CVs.',
  },
  {
    model: 'qwen2.5:7b-instruct-q8_0',
    target_hardware: 'macos_18gb_ram',
    ram_gb: '~8.1 GB Metal',
    num_ctx: 8192,
    tier: 'Compact Precision',
    notes: 'Strong structured JSON extraction for CV parsing & screening Q&A.',
  },
];

function getModelId(m: RecommendedModel): string {
  return String(m.model || m.tag || m.id || m.name || 'qwen2.5:14b-instruct-q4_K_M');
}

function getModelMemory(m: RecommendedModel): string {
  const raw = m.memory_gb ?? m.vram_gb ?? m.ram_gb;
  if (raw === undefined || raw === null || raw === '') return '';
  return typeof raw === 'number' ? `~${raw} GB` : String(raw);
}

export const LocalAiControlView: React.FC<LocalAiControlViewProps> = ({
  aiStatus,
  onRefreshAiStatus,
}) => {
  const toast = useToast();
  const [provider, setProvider] = useState(aiStatus?.provider || 'ollama');
  const [baseUrl, setBaseUrl] = useState(aiStatus?.base_url || 'http://127.0.0.1:11434');
  const [activeModel, setActiveModel] = useState(
    aiStatus?.active_model || 'qwen2.5:14b-instruct-q4_K_M'
  );
  const [numCtx, setNumCtx] = useState<number>(aiStatus?.num_ctx || 8192);
  const [temperature, setTemperature] = useState<number>(aiStatus?.temperature ?? 0.2);

  const [pullModelName, setPullModelName] = useState(
    aiStatus?.active_model || 'qwen2.5:14b-instruct-q4_K_M'
  );
  const [saving, setSaving] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [pulling, setPulling] = useState(false);
  const [pullResult, setPullResult] = useState<PullModelResponse | null>(null);

  useEffect(() => {
    if (!aiStatus) return;
    setProvider(aiStatus.provider || 'ollama');
    setBaseUrl(aiStatus.base_url || 'http://127.0.0.1:11434');
    setActiveModel(aiStatus.active_model || 'qwen2.5:14b-instruct-q4_K_M');
    setNumCtx(aiStatus.num_ctx || 8192);
    setTemperature(typeof aiStatus.temperature === 'number' ? aiStatus.temperature : 0.2);
    setPullModelName(aiStatus.active_model || 'qwen2.5:14b-instruct-q4_K_M');
  }, [aiStatus]);

  const handleProviderSwitch = (nextProvider: string) => {
    setProvider(nextProvider);
    if (nextProvider === 'ollama' && (!baseUrl || baseUrl.includes('1234') || baseUrl.includes('/v1'))) {
      setBaseUrl('http://127.0.0.1:11434');
    } else if (nextProvider !== 'ollama' && (!baseUrl || baseUrl.includes('11434'))) {
      setBaseUrl('http://127.0.0.1:1234/v1');
    }
  };

  const handleSaveConfig = async (overrideModel?: string) => {
    const modelToUse = overrideModel || activeModel;
    setSaving(true);
    try {
      const updated = await api.updateAiConfig({
        provider,
        base_url: baseUrl.trim(),
        active_model: modelToUse.trim(),
        temperature,
        num_ctx: numCtx,
      });
      if (overrideModel) {
        setActiveModel(overrideModel);
        setPullModelName(overrideModel);
      }
      await onRefreshAiStatus();
      toast.success(
        'Local AI configuration saved',
        updated.connected
          ? `Connected to ${updated.provider} (${updated.active_model})`
          : 'Config saved. Engine is currently in Offline Fallback Mode until local server starts.'
      );
    } catch (err) {
      toast.error('Failed to update AI config', err instanceof Error ? err.message : 'Error');
    } finally {
      setSaving(false);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefreshAiStatus();
      toast.info('Local AI engine status refreshed');
    } finally {
      setRefreshing(false);
    }
  };

  const handlePullModel = async (targetModel?: string) => {
    const model = (targetModel || pullModelName).trim();
    if (!model) {
      toast.warning('Enter a model tag', 'e.g. qwen2.5:14b-instruct-q4_K_M');
      return;
    }
    setPullModelName(model);
    setPulling(true);
    setPullResult(null);
    try {
      const res = await api.pullAiModel(model);
      setPullResult(res);
      await onRefreshAiStatus();
      toast.success(
        `Ollama pull response for "${model}"`,
        res.message || 'Check status details below.'
      );
    } catch (err) {
      toast.error('Model pull failed', err instanceof Error ? err.message : 'Unable to pull model');
    } finally {
      setPulling(false);
    }
  };

  const { windowsModels, macModels } = useMemo(() => {
    const raw = aiStatus?.recommended_models || [];
    if (raw.length === 0) {
      return {
        windowsModels: FALLBACK_WINDOWS_MODELS,
        macModels: FALLBACK_MACOS_MODELS,
      };
    }

    const win: RecommendedModel[] = [];
    const mac: RecommendedModel[] = [];
    for (const m of raw) {
      if (m.hardware_profile === 'windows_16gb_gpu') {
        win.push(m);
        continue;
      }
      if (m.hardware_profile === 'macos_18gb_ram') {
        mac.push(m);
        continue;
      }
      const text = `${m.target_hardware || ''} ${m.hardware_profile || ''} ${m.platform || ''} ${m.best_for || ''} ${m.notes || ''}`.toLowerCase();
      const isWin = text.includes('win') || text.includes('vram') || text.includes('16gb') || text.includes('gpu') || text.includes('nvidia') || text.includes('cuda');
      const isMac = text.includes('mac') || text.includes('apple') || text.includes('unified') || text.includes('18gb') || text.includes('metal') || text.includes('mlx');

      if (isWin && !isMac) win.push(m);
      else if (isMac && !isWin) mac.push(m);
      else {
        win.push(m);
        mac.push(m);
      }
    }

    return {
      windowsModels: win.length > 0 ? win : FALLBACK_WINDOWS_MODELS,
      macModels: mac.length > 0 ? mac : FALLBACK_MACOS_MODELS,
    };
  }, [aiStatus?.recommended_models]);

  const allModelSuggestions = useMemo(() => {
    const set = new Set<string>(aiStatus?.available_models || []);
    [...windowsModels, ...macModels].forEach((m) => set.add(getModelId(m)));
    if (activeModel) set.add(activeModel);
    return Array.from(set);
  }, [aiStatus?.available_models, windowsModels, macModels, activeModel]);

  const copyCommand = async (cmd: string) => {
    try {
      await navigator.clipboard.writeText(cmd);
      toast.info('Command copied to clipboard');
    } catch {
      toast.warning('Copy manually', cmd);
    }
  };

  const hostHw = aiStatus?.host_hardware || {};

  return (
    <div className="space-y-5 pb-10">
      {/* Live Engine Status Banner */}
      <div
        className={`card p-5 border-l-4 ${
          aiStatus?.connected
            ? 'border-l-emerald-500 bg-gradient-to-r from-emerald-50/60 via-white to-white dark:from-emerald-950/25 dark:via-slate-900 dark:to-slate-900'
            : 'border-l-amber-500 bg-gradient-to-r from-amber-50/70 via-white to-white dark:from-amber-950/25 dark:via-slate-900 dark:to-slate-900'
        }`}
      >
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div
              className={`flex h-11 w-11 items-center justify-center rounded-xl shrink-0 ${
                aiStatus?.connected
                  ? 'bg-emerald-100 dark:bg-emerald-950/80 text-emerald-600 dark:text-emerald-400'
                  : 'bg-amber-100 dark:bg-amber-950/80 text-amber-600 dark:text-amber-400'
              }`}
            >
              {aiStatus?.connected ? <Wifi className="h-5 w-5" /> : <WifiOff className="h-5 w-5" />}
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h1 className="text-lg sm:text-xl font-bold text-slate-900 dark:text-slate-100">
                  Local AI Engine Control Center
                </h1>
                <span
                  className={`badge ${
                    aiStatus?.connected
                      ? 'bg-emerald-100 dark:bg-emerald-950/80 text-emerald-700 dark:text-emerald-300'
                      : 'bg-amber-100 dark:bg-amber-950/80 text-amber-800 dark:text-amber-300'
                  }`}
                >
                  {aiStatus?.connected ? 'Connected (100% Local)' : 'Offline Fallback Mode'}
                </span>
              </div>
              <p className="mt-1 text-xs sm:text-sm text-slate-600 dark:text-slate-400">
                {aiStatus?.connected
                  ? `Active model "${aiStatus.active_model}" ready via ${aiStatus.provider} (${aiStatus.base_url}). Zero candidate data leaves your machine.`
                  : 'Local LLM server not reachable right now. CV & Letter tailoring still works smoothly via the deterministic offline keyword engine — start Ollama or LM Studio anytime to unlock full local LLM generation.'}
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={refreshing}
            onClick={() => void handleRefresh()}
            className="btn-secondary shrink-0"
          >
            <RefreshCw className={`h-4 w-4 ${refreshing ? 'animate-spin' : ''}`} />
            Check Connection
          </button>
        </div>

        {/* Detected Host Hardware Strip */}
        {Object.keys(hostHw).length > 0 && (
          <div className="mt-4 pt-3.5 border-t border-slate-200/70 dark:border-slate-800 flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold text-slate-600 dark:text-slate-400 flex items-center gap-1.5 mr-1">
              <Cpu className="h-3.5 w-3.5 text-indigo-500" />
              Detected Host Hardware:
            </span>
            {[
              ['Profile', hostHw.profile_label],
              ['OS', hostHw.os],
              ['Arch', hostHw.architecture],
              ['CPU', hostHw.cpu_brand],
              ['Cores', hostHw.cpu_cores],
              ['RAM', hostHw.total_ram_gb ? `${hostHw.total_ram_gb} GB` : null],
              ['GPU', hostHw.gpu_name],
              ['VRAM', hostHw.gpu_vram_gb ? `${hostHw.gpu_vram_gb} GB` : null],
              [
                'Metal Budget',
                hostHw.metal_working_set_budget_gb
                  ? `~${hostHw.metal_working_set_budget_gb} GB`
                  : null,
              ],
            ]
              .filter(([, val]) => val !== null && val !== undefined && val !== '')
              .map(([label, val]) => (
                <span
                  key={String(label)}
                  className="badge bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300"
                >
                  <span className="text-slate-500 dark:text-slate-400">{String(label)}:</span>{' '}
                  <strong>{String(val)}</strong>
                </span>
              ))}
          </div>
        )}
      </div>

      {/* Config + Pull Model Row */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Provider & Runtime Configuration */}
        <div className="lg:col-span-7 card p-5 space-y-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-100 dark:bg-indigo-950/70 text-indigo-600 dark:text-indigo-400">
              <Sliders className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Provider & Inference Configuration
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Switch seamlessly between native Ollama and OpenAI-compatible local servers (LM Studio / llama.cpp / MLX).
              </p>
            </div>
          </div>

          {/* Provider Switcher */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <button
              type="button"
              onClick={() => handleProviderSwitch('ollama')}
              className={`rounded-xl border p-3.5 text-left transition ${
                provider === 'ollama'
                  ? 'border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/40 ring-2 ring-indigo-500/20'
                  : 'border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
                  <Server className="h-4 w-4 text-indigo-500" />
                  Ollama (Local Native)
                </span>
                {provider === 'ollama' && <CheckCircle2 className="h-4 w-4 text-indigo-600" />}
              </div>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Default `http://127.0.0.1:11434` · Supports 1-click model pull & strict JSON mode.
              </p>
            </button>

            <button
              type="button"
              onClick={() => handleProviderSwitch('openai_compatible')}
              className={`rounded-xl border p-3.5 text-left transition ${
                provider !== 'ollama'
                  ? 'border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/40 ring-2 ring-indigo-500/20'
                  : 'border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
                  <Zap className="h-4 w-4 text-violet-500" />
                  LM Studio / MLX / OpenAI-Compat
                </span>
                {provider !== 'ollama' && <CheckCircle2 className="h-4 w-4 text-indigo-600" />}
              </div>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Default `http://127.0.0.1:1234/v1` · Works with LM Studio, llama.cpp, `mlx_lm.server`.
              </p>
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Base URL
              </label>
              <input
                type="url"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="http://127.0.0.1:11434"
                className="input-field font-mono text-xs"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Active Model Tag
              </label>
              <input
                type="text"
                list="hirepilot-model-options"
                value={activeModel}
                onChange={(e) => setActiveModel(e.target.value)}
                placeholder="qwen2.5:14b-instruct-q4_K_M"
                className="input-field font-mono text-xs"
              />
              <datalist id="hirepilot-model-options">
                {allModelSuggestions.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </div>
          </div>

          {/* Installed Models Quick Picker */}
          {aiStatus?.available_models && aiStatus.available_models.length > 0 && (
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1.5">
                Detected Local Models ({aiStatus.available_models.length})
              </label>
              <div className="flex flex-wrap gap-1.5">
                {aiStatus.available_models.map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setActiveModel(m)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-mono border transition ${
                      activeModel === m
                        ? 'bg-indigo-600 border-indigo-600 text-white'
                        : 'bg-slate-50 dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:border-indigo-400'
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Context Window & Temperature */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
                  Context Window (`num_ctx`)
                </label>
                <span className="text-xs font-mono font-semibold text-indigo-600 dark:text-indigo-400">
                  {numCtx.toLocaleString()} tokens
                </span>
              </div>
              <div className="flex gap-1.5 mb-2">
                {[4096, 8192, 16384].map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setNumCtx(preset)}
                    className={`flex-1 rounded-md py-1 text-xs font-mono border transition ${
                      numCtx === preset
                        ? 'bg-indigo-600 border-indigo-600 text-white'
                        : 'bg-white dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    {preset}
                  </button>
                ))}
              </div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                8192 is the memory sweet spot for 16GB GPU VRAM and 18GB Unified RAM.
              </p>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
                  Temperature
                </label>
                <span className="text-xs font-mono font-semibold text-indigo-600 dark:text-indigo-400">
                  {temperature.toFixed(2)}
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={temperature}
                onChange={(e) => setTemperature(parseFloat(e.target.value))}
                className="w-full accent-indigo-600 mt-1.5"
              />
              <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
                Keep low (`0.15 - 0.25`) to prevent hallucinating fake experience on tailored CVs.
              </p>
            </div>
          </div>

          <div className="pt-2 flex justify-end">
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSaveConfig()}
              className="btn-primary shadow-glow"
            >
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
              Save Local AI Configuration
            </button>
          </div>
        </div>

        {/* Pull Model via Ollama */}
        <div className="lg:col-span-5 card p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-4">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-100 dark:bg-emerald-950/70 text-emerald-600 dark:text-emerald-400">
                <DownloadCloud className="h-4 w-4" />
              </div>
              <div>
                <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  Pull Model via Ollama
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Download quantized local weights directly into your local Ollama daemon.
                </p>
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Ollama Model Tag
              </label>
              <input
                type="text"
                value={pullModelName}
                onChange={(e) => setPullModelName(e.target.value)}
                placeholder="qwen2.5:14b-instruct-q4_K_M"
                className="input-field font-mono text-xs"
              />
            </div>

            <div className="flex flex-wrap gap-1.5">
              {[
                'qwen2.5:14b-instruct-q4_K_M',
                'llama3.1:8b-instruct-q8_0',
                'llama3.1:8b-instruct-q6_K',
                'gemma2:9b-instruct-q6_K',
              ].map((tag) => (
                <button
                  key={tag}
                  type="button"
                  onClick={() => setPullModelName(tag)}
                  className="rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 hover:border-indigo-400 px-2 py-1 text-[11px] font-mono text-slate-700 dark:text-slate-300 transition"
                >
                  {tag}
                </button>
              ))}
            </div>

            <button
              type="button"
              disabled={pulling}
              onClick={() => void handlePullModel()}
              className="btn-primary w-full"
            >
              {pulling ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Requesting Pull via Ollama...
                </>
              ) : (
                <>
                  <DownloadCloud className="h-4 w-4" />
                  Pull Model via Ollama
                </>
              )}
            </button>

            {pullResult && (
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-3 text-xs space-y-2">
                <p className="font-semibold text-slate-800 dark:text-slate-200">
                  {pullResult.status ? `Status: ${pullResult.status}` : 'Pull Result'}
                </p>
                {pullResult.message && (
                  <p className="text-slate-600 dark:text-slate-400">{pullResult.message}</p>
                )}
                {(pullResult.command || pullResult.terminal_command) && (
                  <div className="flex items-center justify-between gap-2 rounded-lg bg-slate-900 text-slate-100 px-3 py-2 font-mono text-[11px]">
                    <span className="truncate">
                      {pullResult.command || pullResult.terminal_command}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        void copyCommand(
                          String(pullResult.command || pullResult.terminal_command)
                        )
                      }
                      className="text-indigo-300 hover:text-white shrink-0"
                    >
                      <ClipboardCopy className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-900 text-slate-100 p-3.5 space-y-1.5">
            <div className="flex items-center justify-between text-[11px] text-slate-400">
              <span className="flex items-center gap-1.5 font-semibold text-slate-200">
                <Terminal className="h-3.5 w-3.5 text-emerald-400" />
                Manual Terminal Quick-Start
              </span>
              <button
                type="button"
                onClick={() => void copyCommand(`ollama pull ${pullModelName}`)}
                className="text-indigo-300 hover:text-white flex items-center gap-1"
              >
                <ClipboardCopy className="h-3 w-3" /> Copy
              </button>
            </div>
            <code className="block font-mono text-xs text-emerald-300 break-all">
              ollama pull {pullModelName || 'qwen2.5:14b-instruct-q4_K_M'}
            </code>
          </div>
        </div>
      </div>

      {/* Hardware Advisor Cards: 16GB Windows GPU vs 18GB macOS Unified RAM */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {/* Windows 16GB GPU Card */}
        <div className="card p-5 space-y-4 border-t-4 border-t-sky-500">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-sky-100 dark:bg-sky-950/70 text-sky-600 dark:text-sky-400">
                <Monitor className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  16GB GPU on Windows (VRAM Advisor)
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  RTX 4060 Ti 16GB / RTX 4070 Ti Super / RTX 4080 / RX 7800 XT — CUDA / ROCm
                </p>
              </div>
            </div>
            <span className="badge bg-sky-100 dark:bg-sky-950/70 text-sky-700 dark:text-sky-300">
              16GB VRAM
            </span>
          </div>

          <div className="space-y-2.5">
            {windowsModels.map((m, idx) => {
              const id = getModelId(m);
              const isSelected = activeModel === id;
              return (
                <div
                  key={`win-${id}-${idx}`}
                  className={`rounded-xl border p-3.5 transition ${
                    isSelected
                      ? 'border-indigo-400 dark:border-indigo-600 bg-indigo-50/40 dark:bg-indigo-950/25'
                      : 'border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-mono text-xs font-bold text-slate-900 dark:text-slate-100">
                        {id}
                      </span>
                      {getModelMemory(m) && (
                        <span className="badge bg-sky-100 dark:bg-sky-950/60 text-sky-700 dark:text-sky-300 text-[10px]">
                          <HardDrive className="h-2.5 w-2.5" />
                          {getModelMemory(m)}
                        </span>
                      )}
                      {m.tier && (
                        <span className="badge bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-[10px]">
                          {String(m.tier)}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleSaveConfig(id)}
                        className="btn-secondary text-[11px] py-1 px-2"
                      >
                        {isSelected ? 'Active' : 'Use Model'}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handlePullModel(id)}
                        className="btn-ghost text-[11px] py-1 px-2 text-indigo-600 dark:text-indigo-400"
                      >
                        Pull
                      </button>
                    </div>
                  </div>
                  {(m.notes || m.description || m.best_for) && (
                    <p className="mt-1.5 text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                      {String(m.notes || m.description || m.best_for)}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* macOS 18GB Unified RAM Card */}
        <div className="card p-5 space-y-4 border-t-4 border-t-violet-500">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-100 dark:bg-violet-950/70 text-violet-600 dark:text-violet-400">
                <Laptop className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                  18GB Unified RAM on macOS (Apple Silicon Advisor)
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  M3 Pro 18GB / Apple Silicon Metal & MLX — leaves ~6–8GB free for macOS + browser
                </p>
              </div>
            </div>
            <span className="badge bg-violet-100 dark:bg-violet-950/70 text-violet-700 dark:text-violet-300">
              18GB Unified
            </span>
          </div>

          <div className="space-y-2.5">
            {macModels.map((m, idx) => {
              const id = getModelId(m);
              const isSelected = activeModel === id;
              return (
                <div
                  key={`mac-${id}-${idx}`}
                  className={`rounded-xl border p-3.5 transition ${
                    isSelected
                      ? 'border-indigo-400 dark:border-indigo-600 bg-indigo-50/40 dark:bg-indigo-950/25'
                      : 'border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-mono text-xs font-bold text-slate-900 dark:text-slate-100">
                        {id}
                      </span>
                      {getModelMemory(m) && (
                        <span className="badge bg-violet-100 dark:bg-violet-950/60 text-violet-700 dark:text-violet-300 text-[10px]">
                          <Cpu className="h-2.5 w-2.5" />
                          {getModelMemory(m)}
                        </span>
                      )}
                      {m.tier && (
                        <span className="badge bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-[10px]">
                          {String(m.tier)}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleSaveConfig(id)}
                        className="btn-secondary text-[11px] py-1 px-2"
                      >
                        {isSelected ? 'Active' : 'Use Model'}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handlePullModel(id)}
                        className="btn-ghost text-[11px] py-1 px-2 text-indigo-600 dark:text-indigo-400"
                      >
                        Pull
                      </button>
                    </div>
                  </div>
                  {(m.notes || m.description || m.best_for) && (
                    <p className="mt-1.5 text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                      {String(m.notes || m.description || m.best_for)}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};
