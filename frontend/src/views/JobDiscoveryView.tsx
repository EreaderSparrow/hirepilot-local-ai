import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Briefcase,
  Building2,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  ClipboardPaste,
  Clock,
  DollarSign,
  ExternalLink,
  Filter,
  Globe,
  Layers,
  Loader2,
  MapPin,
  Radar,
  RefreshCw,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  Wand2,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { ClipJobModal } from '../components/ClipJobModal';
import { ScoreGauge } from '../components/ScoreGauge';
import { TagInput } from '../components/TagInput';
import { useToast } from '../components/Toast';
import type {
  JobDiscoverResponse,
  JobFilterParams,
  JobPosting,
  UserProfile,
} from '../types/api';

interface JobDiscoveryViewProps {
  profile: UserProfile | null;
  onJobsChanged: () => void;
  onApplicationsChanged: () => void;
  onOpenApplicationInStudio: (appId?: number) => void;
}

const WORK_MODES = [
  { id: 'remote', label: 'Remote' },
  { id: 'hybrid', label: 'Hybrid' },
  { id: 'onsite', label: 'On-site' },
];

const EMPLOYMENT_TYPES = [
  { id: 'full-time', label: 'Full-time' },
  { id: 'part-time', label: 'Part-time' },
  { id: 'contract', label: 'Contract' },
  { id: 'internship', label: 'Internship' },
];

const EXPERIENCE_LEVELS = [
  { id: 'entry', label: 'Entry' },
  { id: 'mid', label: 'Mid' },
  { id: 'senior', label: 'Senior' },
  { id: 'lead', label: 'Lead' },
];

const POSTED_WITHIN_OPTIONS: Array<{ label: string; value: number | null }> = [
  { label: '24h', value: 1 },
  { label: '3d', value: 3 },
  { label: '7d', value: 7 },
  { label: '14d', value: 14 },
  { label: '30d', value: 30 },
  { label: 'Any', value: null },
];

const DATA_SOURCES = [
  { id: 'remotive', label: 'Remotive' },
  { id: 'arbeitnow', label: 'Arbeitnow' },
  { id: 'themuse', label: 'The Muse' },
  { id: 'greenhouse', label: 'Greenhouse Boards' },
  { id: 'lever', label: 'Lever Boards' },
  { id: 'ashby', label: 'Ashby Boards' },
];

const DEFAULT_GREENHOUSE_SLUGS = ['anthropic', 'stripe', 'cloudflare', 'figma', 'vercel', 'databricks'];
const DEFAULT_LEVER_SLUGS = ['mistral', 'plaid', 'netflix'];
const DEFAULT_ASHBY_SLUGS = ['linear', 'notion', 'perplexity', 'ramp'];

function formatSalary(job: JobPosting): string | null {
  const cur = job.salary_currency || 'USD';
  const sym = cur === 'EUR' ? '€' : cur === 'GBP' ? '£' : '$';
  if (job.salary_min && job.salary_max) {
    return `${sym}${Math.round(job.salary_min / 1000)}k – ${sym}${Math.round(job.salary_max / 1000)}k`;
  }
  if (job.salary_min) return `${sym}${Math.round(job.salary_min / 1000)}k+`;
  if (job.salary_max) return `Up to ${sym}${Math.round(job.salary_max / 1000)}k`;
  return null;
}

function formatRelativeDate(iso: string | null): string {
  if (!iso) return 'Recent';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return 'Recent';
  const diffDays = Math.floor((Date.now() - d.getTime()) / (1000 * 60 * 60 * 24));
  if (diffDays <= 0) return 'Today';
  if (diffDays === 1) return '1d ago';
  if (diffDays < 30) return `${diffDays}d ago`;
  return d.toLocaleDateString();
}

export const JobDiscoveryView: React.FC<JobDiscoveryViewProps> = ({
  profile,
  onJobsChanged,
  onApplicationsChanged,
  onOpenApplicationInStudio,
}) => {
  const toast = useToast();

  // Discovery & multi-filter state
  const [titles, setTitles] = useState<string[]>([]);
  const [fields, setFields] = useState<string[]>([]);
  const [locations, setLocations] = useState<string[]>([]);
  const [keywords, setKeywords] = useState<string[]>([]);
  const [workModes, setWorkModes] = useState<string[]>([]);
  const [employmentTypes, setEmploymentTypes] = useState<string[]>([]);
  const [experienceLevels, setExperienceLevels] = useState<string[]>([]);
  const [minSalary, setMinSalary] = useState<string>('');
  const [minMatchScore, setMinMatchScore] = useState<string>('');
  const [postedWithinDays, setPostedWithinDays] = useState<number | null>(null);
  const [sources, setSources] = useState<string[]>(['remotive', 'arbeitnow', 'themuse', 'greenhouse', 'lever', 'ashby']);
  const [greenhouseSlugs, setGreenhouseSlugs] = useState<string[]>(DEFAULT_GREENHOUSE_SLUGS);
  const [leverSlugs, setLeverSlugs] = useState<string[]>(DEFAULT_LEVER_SLUGS);
  const [ashbySlugs, setAshbySlugs] = useState<string[]>(DEFAULT_ASHBY_SLUGS);
  const [showBoardsEditor, setShowBoardsEditor] = useState(false);
  const [showFiltersMobile, setShowFiltersMobile] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');

  // Results & UI state
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [totalJobs, setTotalJobs] = useState(0);
  const [loadingJobs, setLoadingJobs] = useState(true);
  const [discovering, setDiscovering] = useState(false);
  const [lastDiscoverStats, setLastDiscoverStats] = useState<JobDiscoverResponse | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [activeJob, setActiveJob] = useState<JobPosting | null>(null);
  const [clipModalOpen, setClipModalOpen] = useState(false);
  const [tailoringJobId, setTailoringJobId] = useState<number | null>(null);
  const [batchProgress, setBatchProgress] = useState<{
    running: boolean;
    completed: number;
    total: number;
    currentLabel: string;
  } | null>(null);
  const [syncedProfileOnce, setSyncedProfileOnce] = useState(false);

  // Sync defaults from profile once loaded
  useEffect(() => {
    if (profile && !syncedProfileOnce) {
      if (profile.target_titles?.length) setTitles(profile.target_titles);
      if (profile.target_fields?.length) setFields(profile.target_fields);
      if (profile.target_locations?.length) setLocations(profile.target_locations);
      if (profile.work_modes?.length) setWorkModes(profile.work_modes);
      if (profile.min_salary) setMinSalary(String(profile.min_salary));
      setSyncedProfileOnce(true);
    }
  }, [profile, syncedProfileOnce]);

  const fetchStoredJobs = useCallback(async () => {
    setLoadingJobs(true);
    try {
      const params: JobFilterParams = {
        limit: 100,
        offset: 0,
      };
      if (searchQuery.trim()) params.search = searchQuery.trim();
      if (workModes.length === 1) params.work_mode = workModes[0];
      if (employmentTypes.length === 1) params.employment_type = employmentTypes[0];
      if (experienceLevels.length === 1) params.experience_level = experienceLevels[0];
      if (locations.length === 1) params.location = locations[0];
      if (fields.length === 1) params.field_category = fields[0];
      if (minSalary && !Number.isNaN(Number(minSalary))) params.min_salary = Number(minSalary);
      if (minMatchScore && !Number.isNaN(Number(minMatchScore))) {
        params.min_match_score = Number(minMatchScore);
      }
      if (postedWithinDays !== null) params.posted_within_days = postedWithinDays;
      if (sourceFilter) params.source = sourceFilter;

      const data = await api.listJobs(params);
      setJobs(data.jobs || []);
      setTotalJobs(data.total ?? data.jobs?.length ?? 0);
    } catch (err) {
      toast.error('Failed to load jobs', err instanceof Error ? err.message : 'Backend unreachable');
    } finally {
      setLoadingJobs(false);
    }
  }, [
    searchQuery,
    workModes,
    employmentTypes,
    experienceLevels,
    locations,
    fields,
    minSalary,
    minMatchScore,
    postedWithinDays,
    sourceFilter,
    toast,
  ]);

  useEffect(() => {
    void fetchStoredJobs();
  }, [fetchStoredJobs]);

  // Client-side multi-value refinement when >1 workMode / employmentType / experienceLevel selected
  const filteredJobs = useMemo(() => {
    return jobs.filter((job) => {
      if (workModes.length > 1 && job.work_mode) {
        if (!workModes.includes(job.work_mode.toLowerCase())) return false;
      }
      if (employmentTypes.length > 1 && job.employment_type) {
        if (!employmentTypes.includes(job.employment_type.toLowerCase())) return false;
      }
      if (experienceLevels.length > 1 && job.experience_level) {
        if (!experienceLevels.includes(job.experience_level.toLowerCase())) return false;
      }
      return true;
    });
  }, [jobs, workModes, employmentTypes, experienceLevels]);

  const toggleMulti = (
    list: string[],
    setter: React.Dispatch<React.SetStateAction<string[]>>,
    val: string
  ) => {
    setter(list.includes(val) ? list.filter((item) => item !== val) : [...list, val]);
  };

  const handleDiscoverOnline = async () => {
    if (sources.length === 0) {
      toast.warning('Select at least one job source', 'Enable Remotive, Arbeitnow, The Muse, or an ATS board.');
      return;
    }
    setDiscovering(true);
    try {
      const result = await api.discoverJobs({
        titles,
        fields,
        locations,
        work_modes: workModes,
        employment_types: employmentTypes,
        experience_levels: experienceLevels,
        min_salary: minSalary ? Number(minSalary) : null,
        keywords: searchQuery.trim() ? [...keywords, searchQuery.trim()] : keywords,
        posted_within_days: postedWithinDays,
        sources,
        company_boards: {
          greenhouse: greenhouseSlugs,
          lever: leverSlugs,
          ashby: ashbySlugs,
        },
      });
      setLastDiscoverStats(result);
      setJobs(result.jobs || []);
      setTotalJobs(result.total_matching ?? result.jobs?.length ?? 0);
      setSelectedIds(new Set());
      onJobsChanged();
      toast.success(
        `Discovered ${result.total_matching} matching jobs`,
        `Fetched ${result.fetched_count} live postings (${result.new_count} new saved to local DB).`
      );
    } catch (err) {
      toast.error('Online discovery failed', err instanceof Error ? err.message : 'Request failed');
    } finally {
      setDiscovering(false);
    }
  };

  const handleResetFilters = () => {
    setTitles([]);
    setFields([]);
    setLocations([]);
    setKeywords([]);
    setWorkModes([]);
    setEmploymentTypes([]);
    setExperienceLevels([]);
    setMinSalary('');
    setMinMatchScore('');
    setPostedWithinDays(null);
    setSearchQuery('');
    setSourceFilter('');
    setSources(['remotive', 'arbeitnow', 'themuse', 'greenhouse', 'lever', 'ashby']);
  };

  const allMatchingSelected =
    filteredJobs.length > 0 && filteredJobs.every((j) => selectedIds.has(j.id));

  const handleToggleSelectAll = () => {
    if (allMatchingSelected) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(filteredJobs.map((j) => j.id)));
    }
  };

  const handleToggleSelectJob = (id: number) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleTailorSingle = async (job: JobPosting) => {
    setTailoringJobId(job.id);
    try {
      const res = await api.tailorJob(job.id);
      onApplicationsChanged();
      toast.success(
        `Tailored CV & Letter for ${job.company}`,
        res.ai_used
          ? `Generated with ${res.model_used} (${Math.round(res.application.match_score ?? 0)}% match)`
          : 'Generated with offline smart template engine'
      );
      onOpenApplicationInStudio(res.application.id);
    } catch (err) {
      toast.error('Tailoring failed', err instanceof Error ? err.message : 'Unable to tailor job');
    } finally {
      setTailoringJobId(null);
    }
  };

  const handleBatchQueueOnly = async () => {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    try {
      await api.batchQueueApplications(ids);
      onApplicationsChanged();
      toast.success(`Queued ${ids.length} applications`, 'Open Tailoring Studio to customize and apply.');
      setSelectedIds(new Set());
    } catch (err) {
      toast.error('Batch queue failed', err instanceof Error ? err.message : 'Unable to queue jobs');
    }
  };

  const handleBatchTailorAndQueue = async () => {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    setBatchProgress({
      running: true,
      completed: 0,
      total: ids.length,
      currentLabel: 'Queuing selected applications...',
    });

    try {
      await api.batchQueueApplications(ids);
      let completed = 0;
      let lastAppId: number | undefined;

      // Process sequentially through /api/ai/batch-tailor so Local AI (16GB GPU / 18GB Mac) never OOMs
      // and the user sees true real-time progress per job.
      for (const jobId of ids) {
        const job = jobs.find((j) => j.id === jobId);
        setBatchProgress({
          running: true,
          completed,
          total: ids.length,
          currentLabel: job ? `Tailoring ${job.title} @ ${job.company}...` : `Tailoring job #${jobId}...`,
        });

        const res = await api.batchTailorJobs([jobId]);
        const firstResult = res.results?.[0]?.application || res.applications?.[0];
        if (firstResult?.id) lastAppId = firstResult.id;
        completed += 1;
        setBatchProgress({
          running: true,
          completed,
          total: ids.length,
          currentLabel:
            completed === ids.length
              ? 'All CVs & Letters of Introduction tailored!'
              : `Completed ${completed} of ${ids.length}...`,
        });
      }

      onApplicationsChanged();
      setSelectedIds(new Set());
      toast.success(
        `Batch tailored ${completed} applications`,
        'Tailored CVs, Letters of Introduction, and PDFs are ready in Tailoring Studio.'
      );
      window.setTimeout(() => {
        setBatchProgress(null);
        onOpenApplicationInStudio(lastAppId);
      }, 650);
    } catch (err) {
      toast.error(
        'Batch tailoring interrupted',
        err instanceof Error ? err.message : 'An error occurred during batch tailoring'
      );
      setBatchProgress(null);
    }
  };

  const handleDeleteJob = async (job: JobPosting) => {
    try {
      await api.deleteJob(job.id);
      setJobs((prev) => prev.filter((j) => j.id !== job.id));
      setTotalJobs((prev) => Math.max(0, prev - 1));
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.delete(job.id);
        return next;
      });
      if (activeJob?.id === job.id) setActiveJob(null);
      onJobsChanged();
      toast.info(`Removed "${job.title}"`);
    } catch (err) {
      toast.error('Failed to delete job', err instanceof Error ? err.message : 'Delete error');
    }
  };

  return (
    <div className="space-y-5">
      {/* Top Hero / Action Header */}
      <div className="card p-5 bg-gradient-to-br from-white via-white to-indigo-50/50 dark:from-slate-900 dark:via-slate-900 dark:to-indigo-950/25">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <span className="badge bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300">
                <Radar className="h-3 w-3" /> Live Multi-Board Aggregator
              </span>
              <span className="badge bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300">
                Public APIs + ATS Boards
              </span>
            </div>
            <h1 className="mt-2 text-xl sm:text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
              Job Discovery & Multi-Filter Search Hub
            </h1>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              Pull matching roles concurrently from Remotive, Arbeitnow, The Muse, Greenhouse, Lever & Ashby — or clip any LinkedIn/Indeed listing.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <button
              type="button"
              onClick={() => setClipModalOpen(true)}
              className="btn-secondary"
            >
              <ClipboardPaste className="h-4 w-4 text-indigo-500" />
              Clip / Paste Job Listing
            </button>
            <button
              type="button"
              disabled={discovering}
              onClick={() => void handleDiscoverOnline()}
              className="btn-primary shadow-glow"
            >
              {discovering ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Scanning Boards Online...
                </>
              ) : (
                <>
                  <Radar className="h-4 w-4" />
                  Discover All Matching Jobs Online
                </>
              )}
            </button>
          </div>
        </div>

        {/* Source Breakdown Summary Banner */}
        {lastDiscoverStats && (
          <div className="mt-4 pt-4 border-t border-slate-200/80 dark:border-slate-800 flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-slate-700 dark:text-slate-300 mr-1">
              Last Discovery Run:
            </span>
            <span className="badge bg-indigo-600 text-white">
              {lastDiscoverStats.total_matching} matching
            </span>
            <span className="badge bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300">
              +{lastDiscoverStats.new_count} new saved
            </span>
            <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
              {lastDiscoverStats.fetched_count} total fetched
            </span>
            {Object.entries(lastDiscoverStats.source_breakdown || {}).map(([src, val]) => {
              const display =
                typeof val === 'number'
                  ? `${val}`
                  : typeof val === 'object' && val !== null
                    ? String((val as Record<string, unknown>).fetched ?? (val as Record<string, unknown>).count ?? JSON.stringify(val))
                    : String(val);
              return (
                <span
                  key={src}
                  className="badge bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300"
                >
                  <span className="capitalize">{src}</span>: <strong className="ml-0.5">{display}</strong>
                </span>
              );
            })}
          </div>
        )}
      </div>

      {/* Main Two-Column Layout: Filter Panel + Job List */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
        {/* Left Filter Sidebar */}
        <aside className="xl:col-span-4 card p-4 space-y-4">
          <div className="flex items-center justify-between">
            <button
              type="button"
              onClick={() => setShowFiltersMobile((v) => !v)}
              className="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-slate-100"
            >
              <SlidersHorizontal className="h-4 w-4 text-indigo-500" />
              Search & Discovery Filters
              <span className="xl:hidden">
                {showFiltersMobile ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
              </span>
            </button>
            <button
              type="button"
              onClick={handleResetFilters}
              className="btn-ghost text-xs px-2 py-1"
              title="Reset all filters"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset
            </button>
          </div>

          <div className={`${showFiltersMobile ? 'block' : 'hidden xl:block'} space-y-4`}>
            {/* Job Titles */}
            <TagInput
              label="Job Titles"
              tags={titles}
              onChange={setTitles}
              placeholder="e.g. Software Engineer, ML Engineer"
              suggestions={['Software Engineer', 'Full Stack Engineer', 'AI Engineer', 'Backend Engineer', 'Product Manager']}
              compact
            />

            {/* Fields / Industries */}
            <TagInput
              label="Fields / Industries"
              tags={fields}
              onChange={setFields}
              placeholder="e.g. Software, AI/ML, FinTech"
              suggestions={['Software Engineering', 'AI & ML', 'Data Science', 'DevOps', 'FinTech', 'Security']}
              compact
            />

            {/* Locations */}
            <TagInput
              label="Locations"
              tags={locations}
              onChange={setLocations}
              placeholder="e.g. Remote, San Francisco, Europe"
              suggestions={['Remote', 'United States', 'Europe', 'New York', 'San Francisco', 'London']}
              compact
            />

            {/* Work Mode */}
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Work Mode
              </label>
              <div className="flex flex-wrap gap-1.5">
                {WORK_MODES.map((m) => {
                  const active = workModes.includes(m.id);
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => toggleMulti(workModes, setWorkModes, m.id)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-medium border transition ${
                        active
                          ? 'bg-indigo-600 border-indigo-600 text-white shadow-sm'
                          : 'bg-white dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:border-indigo-400'
                      }`}
                    >
                      {m.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Employment Type */}
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Employment Type
              </label>
              <div className="flex flex-wrap gap-1.5">
                {EMPLOYMENT_TYPES.map((t) => {
                  const active = employmentTypes.includes(t.id);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => toggleMulti(employmentTypes, setEmploymentTypes, t.id)}
                      className={`rounded-lg px-2.5 py-1.5 text-xs font-medium border transition ${
                        active
                          ? 'bg-indigo-600 border-indigo-600 text-white shadow-sm'
                          : 'bg-white dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:border-indigo-400'
                      }`}
                    >
                      {t.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Experience Level */}
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Experience Level
              </label>
              <div className="flex flex-wrap gap-1.5">
                {EXPERIENCE_LEVELS.map((lvl) => {
                  const active = experienceLevels.includes(lvl.id);
                  return (
                    <button
                      key={lvl.id}
                      type="button"
                      onClick={() => toggleMulti(experienceLevels, setExperienceLevels, lvl.id)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-medium border transition ${
                        active
                          ? 'bg-indigo-600 border-indigo-600 text-white shadow-sm'
                          : 'bg-white dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:border-indigo-400'
                      }`}
                    >
                      {lvl.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Salary & Match Score */}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                  Min Salary
                </label>
                <div className="relative">
                  <DollarSign className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                  <input
                    type="number"
                    min={0}
                    step={5000}
                    value={minSalary}
                    onChange={(e) => setMinSalary(e.target.value)}
                    placeholder="120000"
                    className="input-field pl-7 text-xs py-1.5"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                  Min Match %
                </label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={minMatchScore}
                  onChange={(e) => setMinMatchScore(e.target.value)}
                  placeholder="0 - 100"
                  className="input-field text-xs py-1.5"
                />
              </div>
            </div>

            {/* Posted Within */}
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Posted Within
              </label>
              <div className="grid grid-cols-6 gap-1">
                {POSTED_WITHIN_OPTIONS.map((opt) => {
                  const active = postedWithinDays === opt.value;
                  return (
                    <button
                      key={opt.label}
                      type="button"
                      onClick={() => setPostedWithinDays(opt.value)}
                      className={`rounded-md py-1.5 text-xs font-medium border transition ${
                        active
                          ? 'bg-indigo-600 border-indigo-600 text-white'
                          : 'bg-white dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-indigo-400'
                      }`}
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Extra Keywords */}
            <TagInput
              label="Keywords / Tech Stack"
              tags={keywords}
              onChange={setKeywords}
              placeholder="e.g. Python, React, TypeScript"
              compact
            />

            {/* Data Sources */}
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Live Data Sources
              </label>
              <div className="grid grid-cols-2 gap-1.5">
                {DATA_SOURCES.map((s) => {
                  const checked = sources.includes(s.id);
                  return (
                    <label
                      key={s.id}
                      className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs cursor-pointer transition ${
                        checked
                          ? 'border-indigo-300 dark:border-indigo-700 bg-indigo-50/70 dark:bg-indigo-950/40 text-indigo-900 dark:text-indigo-200 font-medium'
                          : 'border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800/40'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleMulti(sources, setSources, s.id)}
                        className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                      />
                      <span className="truncate">{s.label}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            {/* Customizable Company ATS Slugs Editor */}
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3">
              <button
                type="button"
                onClick={() => setShowBoardsEditor((v) => !v)}
                className="flex w-full items-center justify-between text-xs font-semibold text-slate-700 dark:text-slate-200"
              >
                <span className="flex items-center gap-1.5">
                  <Building2 className="h-3.5 w-3.5 text-indigo-500" />
                  Custom Company ATS Slugs ({greenhouseSlugs.length + leverSlugs.length + ashbySlugs.length})
                </span>
                {showBoardsEditor ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
              {showBoardsEditor && (
                <div className="mt-3 space-y-3">
                  <TagInput
                    label="Greenhouse Slugs"
                    tags={greenhouseSlugs}
                    onChange={setGreenhouseSlugs}
                    placeholder="e.g. stripe, scaleai, discord"
                    compact
                  />
                  <TagInput
                    label="Lever Slugs"
                    tags={leverSlugs}
                    onChange={setLeverSlugs}
                    placeholder="e.g. mistral, plaid"
                    compact
                  />
                  <TagInput
                    label="Ashby Slugs"
                    tags={ashbySlugs}
                    onChange={setAshbySlugs}
                    placeholder="e.g. linear, notion, cursor"
                    compact
                  />
                </div>
              )}
            </div>

            <button
              type="button"
              disabled={discovering}
              onClick={() => void handleDiscoverOnline()}
              className="btn-primary w-full"
            >
              {discovering ? <Loader2 className="h-4 w-4 animate-spin" /> : <Radar className="h-4 w-4" />}
              Run Live Discovery with Filters
            </button>
          </div>
        </aside>

        {/* Right Column: Search Bar, Batch Bar, Job Results */}
        <section className="xl:col-span-8 space-y-3.5">
          {/* Quick Filter & Selection Bar */}
          <div className="card p-3.5 flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
            <div className="relative flex-1">
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search saved jobs by title, company, stack..."
                className="input-field pl-9 py-1.5 text-sm"
              />
            </div>
            <div className="flex items-center gap-2">
              <select
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value)}
                className="input-field py-1.5 text-xs w-36"
                aria-label="Filter by source"
              >
                <option value="">All Sources</option>
                {DATA_SOURCES.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
                <option value="linkedin">Clipped: LinkedIn</option>
                <option value="indeed">Clipped: Indeed</option>
                <option value="manual">Clipped: Manual</option>
              </select>
              <button
                type="button"
                onClick={() => void fetchStoredJobs()}
                className="btn-secondary py-1.5 px-2.5 text-xs"
                title="Refresh stored jobs"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingJobs ? 'animate-spin' : ''}`} />
              </button>
            </div>
          </div>

          {/* Select All + Batch Action Bar */}
          <div className="card px-4 py-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={handleToggleSelectAll}
                disabled={filteredJobs.length === 0}
                className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:text-indigo-600 dark:hover:text-indigo-400 disabled:opacity-40"
              >
                {allMatchingSelected ? (
                  <CheckSquare className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
                ) : (
                  <Square className="h-4 w-4 text-slate-400" />
                )}
                Select All Matching ({filteredJobs.length})
              </button>
              <span className="text-xs text-slate-500 dark:text-slate-400">
                Total in DB: <strong className="text-slate-700 dark:text-slate-200">{totalJobs}</strong>
              </span>
            </div>

            {selectedIds.size > 0 && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="badge bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300 font-semibold">
                  {selectedIds.size} selected
                </span>
                <button
                  type="button"
                  disabled={Boolean(batchProgress?.running)}
                  onClick={() => void handleBatchQueueOnly()}
                  className="btn-secondary text-xs py-1.5 px-3"
                >
                  <Layers className="h-3.5 w-3.5" />
                  Queue Selected
                </button>
                <button
                  type="button"
                  disabled={Boolean(batchProgress?.running)}
                  onClick={() => void handleBatchTailorAndQueue()}
                  className="btn-primary text-xs py-1.5 px-3.5"
                >
                  {batchProgress?.running ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  Batch Tailor CVs & Queue Applications
                </button>
              </div>
            )}
          </div>

          {/* Real-Time Batch Tailoring Progress Bar */}
          {batchProgress && (
            <div className="card p-4 border-indigo-300 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/30">
              <div className="flex items-center justify-between text-xs font-semibold text-indigo-900 dark:text-indigo-200 mb-2">
                <span className="flex items-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin text-indigo-600 dark:text-indigo-400" />
                  {batchProgress.currentLabel}
                </span>
                <span>
                  {batchProgress.completed} / {batchProgress.total} (
                  {Math.round((batchProgress.completed / Math.max(1, batchProgress.total)) * 100)}%)
                </span>
              </div>
              <div className="h-2 w-full rounded-full bg-indigo-200/70 dark:bg-indigo-900/60 overflow-hidden">
                <div
                  className="h-full bg-indigo-600 dark:bg-indigo-400 transition-all duration-300 rounded-full"
                  style={{
                    width: `${Math.max(6, (batchProgress.completed / Math.max(1, batchProgress.total)) * 100)}%`,
                  }}
                />
              </div>
              <p className="mt-1.5 text-[11px] text-indigo-700/90 dark:text-indigo-300/80">
                Processing sequentially so your local GPU/RAM stays fast and never OOMs.
              </p>
            </div>
          )}

          {/* Job List */}
          {loadingJobs ? (
            <div className="card p-12 flex flex-col items-center justify-center text-slate-500 dark:text-slate-400">
              <Loader2 className="h-7 w-7 animate-spin text-indigo-500 mb-3" />
              <p className="text-sm font-medium">Loading jobs from your local database...</p>
            </div>
          ) : filteredJobs.length === 0 ? (
            <div className="card p-12 text-center">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400 mb-3">
                <Filter className="h-6 w-6" />
              </div>
              <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                No matching jobs yet
              </h3>
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400 max-w-md mx-auto">
                Click <strong>Discover All Matching Jobs Online</strong> to pull live listings from Remotive, Arbeitnow, The Muse, Greenhouse, Lever & Ashby — or paste a LinkedIn/Indeed job.
              </p>
              <div className="mt-4 flex flex-wrap justify-center gap-2.5">
                <button
                  type="button"
                  onClick={() => void handleDiscoverOnline()}
                  disabled={discovering}
                  className="btn-primary"
                >
                  <Radar className="h-4 w-4" />
                  Discover Jobs Online
                </button>
                <button
                  type="button"
                  onClick={() => setClipModalOpen(true)}
                  className="btn-secondary"
                >
                  <ClipboardPaste className="h-4 w-4" />
                  Clip / Paste a Job
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2.5">
              {filteredJobs.map((job) => {
                const isSelected = selectedIds.has(job.id);
                const salaryText = formatSalary(job);
                const isTailoring = tailoringJobId === job.id;

                return (
                  <div
                    key={job.id}
                    className={`card p-4 transition hover:border-indigo-300 dark:hover:border-indigo-700/80 ${
                      isSelected
                        ? 'ring-2 ring-indigo-500/40 border-indigo-400 dark:border-indigo-600 bg-indigo-50/20 dark:bg-indigo-950/15'
                        : ''
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      <button
                        type="button"
                        onClick={() => handleToggleSelectJob(job.id)}
                        className="mt-1 text-slate-400 hover:text-indigo-600 dark:hover:text-indigo-400 shrink-0"
                        aria-label={`Select ${job.title}`}
                      >
                        {isSelected ? (
                          <CheckSquare className="h-4.5 w-4.5 text-indigo-600 dark:text-indigo-400" />
                        ) : (
                          <Square className="h-4.5 w-4.5" />
                        )}
                      </button>

                      <div
                        className="flex-1 min-w-0 cursor-pointer"
                        onClick={() => setActiveJob(job)}
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0">
                            <h3 className="text-sm sm:text-base font-semibold text-slate-900 dark:text-slate-100 hover:text-indigo-600 dark:hover:text-indigo-400 transition truncate">
                              {job.title}
                            </h3>
                            <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600 dark:text-slate-400">
                              <span className="inline-flex items-center gap-1 font-medium text-slate-800 dark:text-slate-200">
                                <Building2 className="h-3.5 w-3.5 text-slate-400" />
                                {job.company}
                              </span>
                              {job.location && (
                                <span className="inline-flex items-center gap-1">
                                  <MapPin className="h-3.5 w-3.5 text-slate-400" />
                                  {job.location}
                                </span>
                              )}
                              <span className="inline-flex items-center gap-1">
                                <Clock className="h-3.5 w-3.5 text-slate-400" />
                                {formatRelativeDate(job.posted_at || job.fetched_at)}
                              </span>
                              {salaryText && (
                                <span className="inline-flex items-center gap-1 font-medium text-emerald-700 dark:text-emerald-400">
                                  <DollarSign className="h-3.5 w-3.5" />
                                  {salaryText}
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-2 shrink-0">
                            <ScoreGauge score={job.match_score} size="sm" />
                          </div>
                        </div>

                        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                          <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 capitalize">
                            <Globe className="h-2.5 w-2.5" />
                            {job.source}
                          </span>
                          {job.ats_type && (
                            <span className="badge bg-violet-50 dark:bg-violet-950/50 text-violet-700 dark:text-violet-300 uppercase text-[10px] tracking-wide">
                              ATS: {job.ats_type}
                            </span>
                          )}
                          {job.work_mode && (
                            <span className="badge bg-sky-50 dark:bg-sky-950/50 text-sky-700 dark:text-sky-300 capitalize">
                              {job.work_mode}
                            </span>
                          )}
                          {job.employment_type && (
                            <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 capitalize">
                              {job.employment_type}
                            </span>
                          )}
                          {job.experience_level && (
                            <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 capitalize">
                              {job.experience_level}
                            </span>
                          )}
                          {job.requirements_json?.slice(0, 4).map((req, i) => (
                            <span
                              key={i}
                              className="badge bg-indigo-50/70 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-300"
                            >
                              {req}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="flex flex-col sm:flex-row items-end sm:items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          disabled={isTailoring}
                          onClick={() => void handleTailorSingle(job)}
                          className="btn-primary text-xs px-3 py-1.5"
                          title="Tailor CV & Letter of Introduction with Local AI"
                        >
                          {isTailoring ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Wand2 className="h-3.5 w-3.5" />
                          )}
                          <span className="hidden sm:inline">Tailor</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setActiveJob(job)}
                          className="btn-secondary text-xs px-2.5 py-1.5"
                        >
                          Details
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* Job Detail Drawer */}
      {activeJob && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-xs"
          onClick={() => setActiveJob(null)}
        >
          <div
            className="w-full max-w-2xl bg-white dark:bg-slate-900 border-l border-slate-200 dark:border-slate-800 h-full flex flex-col shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-4 border-b border-slate-200 dark:border-slate-800 p-5">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 mb-1.5">
                  <span className="badge bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 capitalize">
                    {activeJob.source}
                  </span>
                  {activeJob.ats_type && (
                    <span className="badge bg-violet-100 dark:bg-violet-950/70 text-violet-700 dark:text-violet-300 uppercase">
                      ATS: {activeJob.ats_type}
                    </span>
                  )}
                  {activeJob.work_mode && (
                    <span className="badge bg-sky-100 dark:bg-sky-950/70 text-sky-700 dark:text-sky-300 capitalize">
                      {activeJob.work_mode}
                    </span>
                  )}
                </div>
                <h2 className="text-lg font-bold text-slate-900 dark:text-slate-100">
                  {activeJob.title}
                </h2>
                <p className="text-sm text-slate-600 dark:text-slate-400 flex flex-wrap items-center gap-x-3 gap-y-1 mt-1">
                  <span className="font-semibold text-slate-800 dark:text-slate-200">
                    {activeJob.company}
                  </span>
                  {activeJob.location && <span>{activeJob.location}</span>}
                  {formatSalary(activeJob) && (
                    <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
                      {formatSalary(activeJob)}
                    </span>
                  )}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setActiveJob(null)}
                className="btn-ghost p-1.5"
                aria-label="Close drawer"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-5">
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-4 flex flex-wrap items-center justify-between gap-4">
                <ScoreGauge score={activeJob.match_score} size="lg" showLabel />
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={tailoringJobId === activeJob.id}
                    onClick={() => void handleTailorSingle(activeJob)}
                    className="btn-primary shadow-glow"
                  >
                    {tailoringJobId === activeJob.id ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Tailoring with Local AI...
                      </>
                    ) : (
                      <>
                        <Sparkles className="h-4 w-4" />
                        Tailor CV & Intro Letter
                      </>
                    )}
                  </button>
                  {(activeJob.apply_url || activeJob.url) && (
                    <a
                      href={activeJob.apply_url || activeJob.url || '#'}
                      target="_blank"
                      rel="noreferrer"
                      className="btn-secondary"
                    >
                      <ExternalLink className="h-4 w-4" />
                      Open Posting
                    </a>
                  )}
                </div>
              </div>

              {activeJob.requirements_json && activeJob.requirements_json.length > 0 && (
                <div>
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-2">
                    Extracted Key Requirements & Skills
                  </h4>
                  <div className="flex flex-wrap gap-1.5">
                    {activeJob.requirements_json.map((req, idx) => (
                      <span
                        key={idx}
                        className="badge bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300 border border-indigo-200/60 dark:border-indigo-800/60"
                      >
                        {req}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-2">
                  Role Description
                </h4>
                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 p-4 text-sm leading-relaxed text-slate-700 dark:text-slate-300 whitespace-pre-wrap">
                  {activeJob.description_text || 'No description text available for this posting.'}
                </div>
              </div>
            </div>

            <div className="border-t border-slate-200 dark:border-slate-800 px-5 py-3.5 bg-slate-50/70 dark:bg-slate-900/70 flex items-center justify-between">
              <button
                type="button"
                onClick={() => void handleDeleteJob(activeJob)}
                className="btn-ghost text-xs text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Remove from Saved Jobs
              </button>
              <button
                type="button"
                onClick={async () => {
                  try {
                    await api.batchQueueApplications([activeJob.id]);
                    onApplicationsChanged();
                    toast.success(`Queued "${activeJob.title}" in Pipeline`);
                    onOpenApplicationInStudio();
                  } catch (err) {
                    toast.error('Queue failed', err instanceof Error ? err.message : 'Error');
                  }
                }}
                className="btn-secondary text-xs"
              >
                <Briefcase className="h-3.5 w-3.5" />
                Queue Application Only
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Clip Job Modal */}
      <ClipJobModal
        open={clipModalOpen}
        onClose={() => setClipModalOpen(false)}
        onClipped={(_job, appId) => {
          void fetchStoredJobs();
          onJobsChanged();
          if (appId) {
            onApplicationsChanged();
            onOpenApplicationInStudio(appId);
          }
        }}
      />
    </div>
  );
};
