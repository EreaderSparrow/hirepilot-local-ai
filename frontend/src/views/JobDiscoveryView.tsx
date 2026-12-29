import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Briefcase,
  Building2,
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  ClipboardPaste,
  Clock,
  DollarSign,
  ExternalLink,
  Filter,
  Globe,
  KeyRound,
  Layers,
  Loader2,
  MapPin,
  Radar,
  RefreshCw,
  Rocket,
  RotateCcw,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  Wand2,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { useBrowserPicker } from '../components/BrowserPicker';
import { ClipJobModal } from '../components/ClipJobModal';
import { ScoreGauge } from '../components/ScoreGauge';
import {
  formatStructuredLocationLabel,
  StructuredLocationPicker,
} from '../components/StructuredLocationPicker';
import { TagInput } from '../components/TagInput';
import { useToast } from '../components/Toast';
import type {
  AutopilotConfig,
  AutopilotRunResponse,
  BatchAutoApplyResponse,
  ExternalKeysConfig,
  JobDiscoverRequest,
  JobDiscoverResponse,
  JobFilterParams,
  JobPosting,
  PortalSessionStatus,
  StructuredLocationFilter,
  UserProfile,
} from '../types/api';

interface JobDiscoveryViewProps {
  profile: UserProfile | null;
  autopilotConfig: AutopilotConfig | null;
  onJobsChanged: () => void;
  onApplicationsChanged: () => void;
  onOpenApplicationInStudio: (appId?: number, pipelineTab?: string) => void;
  onNavigateToAutopilotSettings: () => void;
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

const CANADA_QUEBEC_SOURCES = [
  { id: 'jobbank', label: 'Job Bank Canada / Emploi-Québec / Jobillico' },
  { id: 'workday', label: 'Workday Québec & Canada (Desjardins, CAE, TD, CDPQ...)' },
  { id: 'smartrecruiters', label: 'SmartRecruiters Canada (Ubisoft MTL, SGS, AbbVie...)' },
  { id: 'workable', label: 'Workable Montréal / Canada (Tecsys...)' },
  { id: 'jobicy', label: 'Jobicy Canada Remote' },
];

const PORTAL_AND_API_SOURCES = [
  {
    id: 'linkedin',
    label: 'LinkedIn Jobs',
    portalId: 'linkedin',
    loginUrl: 'https://www.linkedin.com/login',
    autoBrowserReady: false,
  },
  {
    id: 'indeed',
    label: 'Indeed Canada (ca.indeed.com)',
    portalId: 'indeed',
    loginUrl: 'https://ca.indeed.com/account/login',
    autoBrowserReady: false,
  },
  {
    id: 'jsearch',
    label: 'Google-for-Jobs & Jobillico',
    portalId: 'jsearch',
    loginUrl: 'https://accounts.google.com/ServiceLogin',
    autoBrowserReady: true,
  },
  {
    id: 'adzuna',
    label: 'Adzuna Canada (adzuna.ca)',
    portalId: 'adzuna',
    loginUrl: 'https://www.adzuna.ca/search?w=Montr%C3%A9al&from=hirepilot_login',
    autoBrowserReady: true,
  },
];

function getPortalDisplayName(portalId: string): string {
  if (portalId === 'linkedin') return 'LinkedIn';
  if (portalId === 'indeed') return 'Indeed Canada';
  if (portalId === 'jsearch') return 'Google-for-Jobs & Jobillico';
  if (portalId === 'adzuna') return 'Adzuna Canada';
  return portalId;
}

const GLOBAL_ATS_SOURCES = [
  { id: 'greenhouse', label: 'Greenhouse (50+ CA/MTL & Tech)' },
  { id: 'ashby', label: 'Ashby (Cohere, Hopper, Wealthsimple...)' },
  { id: 'lever', label: 'Lever (Cirque du Soleil, Kabam...)' },
  { id: 'themuse', label: 'The Muse (Montréal & Remote)' },
  { id: 'himalayas', label: 'Himalayas Remote' },
  { id: 'remotive', label: 'Remotive' },
  { id: 'arbeitnow', label: 'Arbeitnow' },
];

const DATA_SOURCES = [
  ...CANADA_QUEBEC_SOURCES,
  ...PORTAL_AND_API_SOURCES,
  ...GLOBAL_ATS_SOURCES,
];

const DEFAULT_ENABLED_SOURCES = [
  'jobbank',
  'workday',
  'smartrecruiters',
  'workable',
  'jobicy',
  'jsearch',
  'adzuna',
  'greenhouse',
  'ashby',
  'lever',
  'themuse',
  'himalayas',
  'remotive',
];

const DEFAULT_GREENHOUSE_SLUGS = [
  'appdirect',
  'lawzero',
  'alayacare',
  'vooban',
  'workleap',
  'sharegate',
  'poka',
  'shakepay',
  'coveo',
  'dialogue',
  'lightspeedhq',
  'lyft',
  'epicgames',
  'airbnb',
  'stripe',
  'cloudflare',
  'databricks',
  'anthropic',
];
const DEFAULT_LEVER_SLUGS = ['cirquedusoleil', 'kabam', 'dulcedo', 'gomaterials', 'cologix', 'mistral', 'plaid'];
const DEFAULT_ASHBY_SLUGS = ['cohere', 'hopper', 'wealthsimple', '1password', 'mayahtt', 'tetrix', 'vasco', 'h55', 'linear', 'notion'];
const DEFAULT_SMARTRECRUITERS_SLUGS = ['Ubisoft2', 'SGS', 'AbbVie', 'Eurofins', 'Lemay', 'Astucemedia'];

const DEFAULT_MONTREAL_LOCATION: StructuredLocationFilter = {
  street_address: '',
  city: 'Montréal',
  province_state: 'Québec',
  province_code: 'QC',
  country: 'Canada',
  country_code: 'CA',
  postal_code: '',
  radius_km: 25,
};

function formatSalary(job: JobPosting): string | null {
  const cur = (job.salary_currency || 'USD').toUpperCase();
  const sym = cur === 'EUR' ? '€' : cur === 'GBP' ? '£' : cur === 'CAD' ? 'CA$' : '$';
  if (job.salary_min && job.salary_max) {
    if (job.salary_min === job.salary_max) {
      return `${sym}${Math.round(job.salary_min / 1000)}k`;
    }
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
  autopilotConfig,
  onJobsChanged,
  onApplicationsChanged,
  onOpenApplicationInStudio,
  onNavigateToAutopilotSettings,
}) => {
  const toast = useToast();
  const { openExternalUrl, openPortalWithBrowser } = useBrowserPicker();

  // Discovery & multi-filter state
  const [titles, setTitles] = useState<string[]>([]);
  const [fields, setFields] = useState<string[]>([]);
  const [draftLocation, setDraftLocation] = useState<StructuredLocationFilter>(DEFAULT_MONTREAL_LOCATION);
  const [pinnedLocations, setPinnedLocations] = useState<StructuredLocationFilter[]>([]);
  const [includeCountryRemote, setIncludeCountryRemote] = useState<boolean>(true);
  const [targetVolume, setTargetVolume] = useState<number>(1200);
  const [keywords, setKeywords] = useState<string[]>([]);
  const [workModes, setWorkModes] = useState<string[]>([]);
  const [employmentTypes, setEmploymentTypes] = useState<string[]>([]);
  const [experienceLevels, setExperienceLevels] = useState<string[]>([]);
  const [minSalary, setMinSalary] = useState<string>('');
  const [minMatchScore, setMinMatchScore] = useState<string>('');
  const [postedWithinDays, setPostedWithinDays] = useState<number | null>(null);
  const [sources, setSources] = useState<string[]>(DEFAULT_ENABLED_SOURCES);
  const [greenhouseSlugs, setGreenhouseSlugs] = useState<string[]>(DEFAULT_GREENHOUSE_SLUGS);
  const [leverSlugs, setLeverSlugs] = useState<string[]>(DEFAULT_LEVER_SLUGS);
  const [ashbySlugs, setAshbySlugs] = useState<string[]>(DEFAULT_ASHBY_SLUGS);
  const [smartrecruitersSlugs, setSmartrecruitersSlugs] = useState<string[]>(DEFAULT_SMARTRECRUITERS_SLUGS);
  const [showBoardsEditor, setShowBoardsEditor] = useState(false);
  const [showApiKeysEditor, setShowApiKeysEditor] = useState(false);
  const [keysConfig, setKeysConfig] = useState<ExternalKeysConfig | null>(null);
  const [jsearchKeyInput, setJsearchKeyInput] = useState('');
  const [adzunaIdInput, setAdzunaIdInput] = useState('');
  const [adzunaKeyInput, setAdzunaKeyInput] = useState('');
  const [savingApiKeys, setSavingApiKeys] = useState(false);
  const [portalSessionStatus, setPortalSessionStatus] = useState<PortalSessionStatus | null>(null);
  const [openingPortalLogin, setOpeningPortalLogin] = useState<string | null>(null);
  const [syncingPortalId, setSyncingPortalId] = useState<string | null>(null);
  const [disconnectingPortalId, setDisconnectingPortalId] = useState<string | null>(null);
  const [watchingPortals, setWatchingPortals] = useState<string[]>([]);
  const [loginPromptPortalIds, setLoginPromptPortalIds] = useState<string[]>([]);
  const prevAuthedPortalsRef = useRef<Set<string> | null>(null);
  const syncSinglePortalRef = useRef<((portalId: string) => Promise<void>) | null>(null);
  const [showFiltersMobile, setShowFiltersMobile] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [visibleLimit, setVisibleLimit] = useState<number>(80);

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

  // Phase 2: Full Autopilot Modal & Batch Auto-Apply State
  const [autopilotModalOpen, setAutopilotModalOpen] = useState(false);
  const [autopilotMaxApps, setAutopilotMaxApps] = useState(10);
  const [autopilotIncludeDiscover, setAutopilotIncludeDiscover] = useState(true);
  const [autopilotDryRun, setAutopilotDryRun] = useState<boolean>(
    Boolean(autopilotConfig?.dry_run ?? false)
  );
  const [runningAutopilot, setRunningAutopilot] = useState(false);
  const [runningBatchAutoApply, setRunningBatchAutoApply] = useState(false);
  const [autoApplySummary, setAutoApplySummary] = useState<
    | ({ mode: 'autopilot' } & AutopilotRunResponse)
    | ({ mode: 'batch' } & BatchAutoApplyResponse)
    | null
  >(null);

  useEffect(() => {
    if (autopilotConfig) {
      setAutopilotDryRun(Boolean(autopilotConfig.dry_run));
    }
  }, [autopilotConfig]);

  const applyPortalStatusUpdate = useCallback(
    (st: PortalSessionStatus, isInitialLoad = false) => {
      setPortalSessionStatus(st);
      const authedList = st.authenticated_portals || [];
      const currentSet = new Set(authedList);
      const managedIds = new Set(['linkedin', 'indeed', 'jsearch', 'adzuna']);

      // Auto-enable any connected portal source in the filter list
      const newlyCheckable = authedList.filter((pid) => managedIds.has(pid));
      if (newlyCheckable.length > 0) {
        setSources((prev) => {
          const next = [...prev];
          let changed = false;
          for (const pid of newlyCheckable) {
            if (!next.includes(pid)) {
              next.push(pid);
              changed = true;
            }
          }
          return changed ? next : prev;
        });
      }

      if (isInitialLoad || prevAuthedPortalsRef.current === null) {
        prevAuthedPortalsRef.current = currentSet;
        return;
      }

      const prevSet = prevAuthedPortalsRef.current;
      const newlyConnected: string[] = [];
      for (const pid of currentSet) {
        if (!prevSet.has(pid) && managedIds.has(pid)) {
          newlyConnected.push(pid);
        }
      }
      prevAuthedPortalsRef.current = currentSet;

      if (newlyConnected.length > 0) {
        void api
          .getLocationsConfig()
          .then((cfg) => setKeysConfig(cfg))
          .catch(() => null);

        for (const pid of newlyConnected) {
          const label = getPortalDisplayName(pid);
          toast.success(
            `${label} Connected — Auto-Syncing Jobs…`,
            `Login detected! Automatically pulling matching ${label} listings for you now.`
          );
          setWatchingPortals((w) => w.filter((x) => x !== pid));
          setLoginPromptPortalIds((p) => p.filter((x) => x !== pid));
        }

        // Automatically trigger background job sync for the newly signed-in portal
        const firstNew = newlyConnected[0];
        if (firstNew) {
          window.setTimeout(() => {
            void syncSinglePortalRef.current?.(firstNew);
          }, 250);
        }
      }
    },
    [toast]
  );

  useEffect(() => {
    void api
      .getLocationsConfig()
      .then((cfg) => setKeysConfig(cfg))
      .catch(() => null);
    void api
      .getPortalSessionStatus()
      .then((st) => applyPortalStatusUpdate(st, true))
      .catch(() => null);
  }, [applyPortalStatusUpdate]);

  const shouldPollPortalAuth = useMemo(() => {
    if (watchingPortals.length > 0) return true;
    if (portalSessionStatus?.session_open) return true;
    const authMap = portalSessionStatus?.portal_auth || {};
    return Object.values(authMap).some((info) => info?.state === 'signing_in');
  }, [portalSessionStatus, watchingPortals]);

  useEffect(() => {
    if (!shouldPollPortalAuth) return;
    const timer = window.setInterval(() => {
      void api
        .getPortalSessionStatus()
        .then((st) => {
          applyPortalStatusUpdate(st, false);
          if (!st.session_open) {
            setWatchingPortals([]);
          }
        })
        .catch(() => null);
    }, 2200);
    return () => window.clearInterval(timer);
  }, [shouldPollPortalAuth, applyPortalStatusUpdate]);

  // Sync defaults from profile once loaded
  useEffect(() => {
    if (profile && !syncedProfileOnce) {
      if (profile.target_titles?.length) setTitles(profile.target_titles);
      if (profile.target_fields?.length) setFields(profile.target_fields);
      if (profile.target_locations?.length) {
        const first = profile.target_locations[0];
        if (first && first.toLowerCase() !== 'remote') {
          const parts = first.split(',').map((s) => s.trim()).filter(Boolean);
          if (parts.length >= 1) {
            const low = first.toLowerCase();
            const isCA =
              low.includes('canada') ||
              low.includes('montreal') ||
              low.includes('montréal') ||
              low.includes('quebec') ||
              low.includes('québec') ||
              low.includes('qc') ||
              low.includes('toronto') ||
              low.includes('vancouver');
            setDraftLocation({
              street_address: '',
              city: parts[0],
              province_state: isCA && (low.includes('qc') || low.includes('quebec') || low.includes('québec') || low.includes('montr')) ? 'Québec' : (parts[1] || ''),
              province_code: isCA && (low.includes('qc') || low.includes('quebec') || low.includes('québec') || low.includes('montr')) ? 'QC' : (parts[1]?.length === 2 ? parts[1].toUpperCase() : ''),
              country: isCA ? 'Canada' : (parts[2] || ''),
              country_code: isCA ? 'CA' : '',
              postal_code: '',
              radius_km: 25,
            });
          }
        }
      }
      if (profile.work_modes?.length) setWorkModes(profile.work_modes);
      if (profile.min_salary) setMinSalary(String(profile.min_salary));
      setSyncedProfileOnce(true);
    }
  }, [profile, syncedProfileOnce]);

  const effectiveStructuredLocations = useMemo((): StructuredLocationFilter[] => {
    const list: StructuredLocationFilter[] = [...pinnedLocations];
    const draftLbl = formatStructuredLocationLabel(draftLocation);
    if (
      draftLbl &&
      !list.some((p) => formatStructuredLocationLabel(p).toLowerCase() === draftLbl.toLowerCase())
    ) {
      list.unshift({ ...draftLocation, label: draftLbl });
    }
    return list;
  }, [draftLocation, pinnedLocations]);

  const effectiveLocationStrings = useMemo((): string[] => {
    return effectiveStructuredLocations
      .map((loc) => loc.label || formatStructuredLocationLabel(loc))
      .filter(Boolean);
  }, [effectiveStructuredLocations]);

  const buildDiscoverPayload = useCallback((): JobDiscoverRequest => {
    return {
      titles,
      fields,
      locations: effectiveLocationStrings,
      structured_locations: effectiveStructuredLocations,
      include_country_remote: includeCountryRemote,
      target_volume: targetVolume,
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
        smartrecruiters: smartrecruitersSlugs,
      },
    };
  }, [
    titles,
    fields,
    effectiveLocationStrings,
    effectiveStructuredLocations,
    includeCountryRemote,
    targetVolume,
    workModes,
    employmentTypes,
    experienceLevels,
    minSalary,
    searchQuery,
    keywords,
    postedWithinDays,
    sources,
    greenhouseSlugs,
    leverSlugs,
    ashbySlugs,
    smartrecruitersSlugs,
  ]);

  const fetchStoredJobs = useCallback(async () => {
    setLoadingJobs(true);
    try {
      const params: JobFilterParams = {
        limit: 1500,
        offset: 0,
      };
      if (searchQuery.trim()) params.search = searchQuery.trim();
      if (titles.length > 0) params.titles = titles.join(',');
      if (workModes.length === 1) params.work_mode = workModes[0];
      if (employmentTypes.length === 1) params.employment_type = employmentTypes[0];
      if (experienceLevels.length === 1) params.experience_level = experienceLevels[0];
      if (effectiveLocationStrings.length === 1) params.location = effectiveLocationStrings[0];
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
      setVisibleLimit(80);
    } catch (err) {
      toast.error('Failed to load jobs', err instanceof Error ? err.message : 'Backend unreachable');
    } finally {
      setLoadingJobs(false);
    }
  }, [
    searchQuery,
    titles,
    workModes,
    employmentTypes,
    experienceLevels,
    effectiveLocationStrings,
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
      toast.warning('Select at least one job source', 'Enable Job Bank Canada, LinkedIn, Indeed, Workday, or an ATS board.');
      return;
    }
    setDiscovering(true);
    try {
      const result = await api.discoverJobs(buildDiscoverPayload());
      setLastDiscoverStats(result);
      setJobs(result.jobs || []);
      setTotalJobs(result.total_matching ?? result.jobs?.length ?? 0);
      setVisibleLimit(80);
      setSelectedIds(new Set());
      onJobsChanged();

      // Detect if any enabled portal requires a 1-time user login and prompt automatically
      const needsLogin = Object.entries(result.source_notes || {})
        .filter(
          ([src, note]) =>
            ['linkedin', 'indeed', 'jsearch', 'adzuna'].includes(src) &&
            /not signed in yet|requires account sign-in/i.test(note)
        )
        .map(([src]) => src);
      if (needsLogin.length > 0) {
        setLoginPromptPortalIds(needsLogin);
      }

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

  const handleOpenPortalSignIn = async (portalId: string, loginUrl: string) => {
    const label = getPortalDisplayName(portalId);
    setOpeningPortalLogin(portalId);
    try {
      const res = await openPortalWithBrowser({
        portalId,
        url: loginUrl,
        title: `Sign In to ${label}`,
      });
      if (!res) return;
      setWatchingPortals((prev) => (prev.includes(portalId) ? prev : [...prev, portalId]));
      const refreshed = await api.getPortalSessionStatus().catch(() => null);
      if (refreshed) applyPortalStatusUpdate(refreshed, false);
      if (!sources.includes(portalId)) {
        setSources((prev) => [...prev, portalId]);
      }
      toast.success(
        `Opened ${label} in ${res.browser_name || 'browser'}`,
        res.message || `Sign in once to access ${label}.`
      );
    } catch (err) {
      toast.error('Could not open portal sign-in', err instanceof Error ? err.message : 'Error');
    } finally {
      setOpeningPortalLogin(null);
    }
  };

  const handleSyncSinglePortal = async (portalId: string) => {
    const label = getPortalDisplayName(portalId);
    setSyncingPortalId(portalId);
    if (!sources.includes(portalId)) {
      setSources((prev) => [...prev, portalId]);
    }
    try {
      const payload = {
        ...buildDiscoverPayload(),
        sources: [portalId],
      };
      const result = await api.discoverJobs(payload);
      setLastDiscoverStats(result);
      setJobs(result.jobs || []);
      setTotalJobs(result.total_matching ?? result.jobs?.length ?? 0);
      setVisibleLimit(80);
      onJobsChanged();
      const portalNote = result.source_notes?.[portalId];
      if (portalNote && /not signed in yet|requires account sign-in/i.test(portalNote)) {
        setLoginPromptPortalIds((prev) => (prev.includes(portalId) ? prev : [...prev, portalId]));
      }
      if (result.fetched_count > 0) {
        toast.success(
          `Pulled ${result.fetched_count} ${label} listings`,
          portalNote || `${result.new_count} new postings saved (${result.total_matching} total matching jobs).`
        );
      } else {
        toast.warning(
          `No new ${label} listings pulled`,
          portalNote || `Check the visible Google Chrome window or broaden your title/location filters.`
        );
      }
    } catch (err) {
      toast.error(`${label} sync failed`, err instanceof Error ? err.message : 'Request failed');
    } finally {
      setSyncingPortalId(null);
    }
  };
  syncSinglePortalRef.current = handleSyncSinglePortal;

  const handleDisconnectPortal = async (portalId: string) => {
    const label = getPortalDisplayName(portalId);
    setDisconnectingPortalId(portalId);
    try {
      const st = await api.disconnectPortalSession(portalId);
      setPortalSessionStatus(st);
      if (prevAuthedPortalsRef.current) {
        prevAuthedPortalsRef.current.delete(portalId);
      }
      setWatchingPortals((w) => w.filter((x) => x !== portalId));
      toast.info(`${label} disconnected`, 'Cleared saved portal session so you can sign in with a different account.');
    } catch (err) {
      toast.error(`Could not disconnect ${label}`, err instanceof Error ? err.message : 'Error');
    } finally {
      setDisconnectingPortalId(null);
    }
  };

  const handleSaveAggregatorApiKeys = async () => {
    setSavingApiKeys(true);
    try {
      const payload: Record<string, string> = {};
      if (jsearchKeyInput.trim()) payload.jsearch_api_key = jsearchKeyInput.trim();
      if (adzunaIdInput.trim()) payload.adzuna_app_id = adzunaIdInput.trim();
      if (adzunaKeyInput.trim()) payload.adzuna_app_key = adzunaKeyInput.trim();
      const updated = await api.updateLocationsConfig(payload);
      setKeysConfig(updated);
      setJsearchKeyInput('');
      setAdzunaIdInput('');
      setAdzunaKeyInput('');
      setShowApiKeysEditor(false);
      if (updated.has_jsearch_key && !sources.includes('jsearch')) {
        setSources((prev) => [...prev, 'jsearch']);
      }
      if (updated.has_adzuna_keys && !sources.includes('adzuna')) {
        setSources((prev) => [...prev, 'adzuna']);
      }
      toast.success('Aggregator API keys saved locally', 'Stored off-Git in your local data vault.');
    } catch (err) {
      toast.error('Failed to save API keys', err instanceof Error ? err.message : 'Error');
    } finally {
      setSavingApiKeys(false);
    }
  };

  const handleRunFullAutopilot = async () => {
    setRunningAutopilot(true);
    try {
      const res = await api.runAutopilot({
        discover_filters: autopilotIncludeDiscover ? buildDiscoverPayload() : null,
        max_applications: Math.max(1, autopilotMaxApps),
        dry_run: autopilotDryRun,
      });
      setAutoApplySummary({ mode: 'autopilot', ...res });
      setAutopilotModalOpen(false);
      await fetchStoredJobs();
      onJobsChanged();
      onApplicationsChanged();
      toast.success(
        `Full Autopilot Finished (${res.processed} processed)`,
        `${res.auto_submitted} auto-submitted · ${res.paused_for_human} paused in Exception Queue · ${res.skipped_low_match_or_quality} skipped by guardrails.`
      );
    } catch (err) {
      toast.error('Full Autopilot failed', err instanceof Error ? err.message : 'Error');
    } finally {
      setRunningAutopilot(false);
    }
  };

  const handleBatchAutoApplySelected = async () => {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    setRunningBatchAutoApply(true);
    try {
      const res = await api.batchAutoApply({
        job_ids: ids,
      });
      setAutoApplySummary({ mode: 'batch', ...res });
      setSelectedIds(new Set());
      onApplicationsChanged();
      toast.success(
        `Batch Auto-Apply Completed (${res.processed} processed)`,
        `${res.auto_submitted} auto-submitted · ${res.paused_for_human} paused in Exception Queue · ${res.skipped_low_match_or_quality} skipped by guardrails.`
      );
    } catch (err) {
      toast.error('Batch Auto-Apply failed', err instanceof Error ? err.message : 'Error');
    } finally {
      setRunningBatchAutoApply(false);
    }
  };

  const handleResetFilters = () => {
    setTitles([]);
    setFields([]);
    setDraftLocation(DEFAULT_MONTREAL_LOCATION);
    setPinnedLocations([]);
    setIncludeCountryRemote(true);
    setTargetVolume(1200);
    setKeywords([]);
    setWorkModes([]);
    setEmploymentTypes([]);
    setExperienceLevels([]);
    setMinSalary('');
    setMinMatchScore('');
    setPostedWithinDays(null);
    setSearchQuery('');
    setSourceFilter('');
    setSources(DEFAULT_ENABLED_SOURCES);
    setVisibleLimit(80);
  };

  const visibleJobs = useMemo(
    () => filteredJobs.slice(0, visibleLimit),
    [filteredJobs, visibleLimit]
  );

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
              ? 'All CVs, Letters & AI Quality Audits completed!'
              : `Completed ${completed} of ${ids.length}...`,
        });
      }

      onApplicationsChanged();
      setSelectedIds(new Set());
      toast.success(
        `Batch tailored ${completed} applications`,
        'Tailored CVs, Letters of Introduction, PDFs & Quality Audits are ready in Tailoring Studio.'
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
            <div className="flex items-center gap-2 flex-wrap">
              <span className="badge bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300">
                <Radar className="h-3 w-3" /> Live Multi-Board Aggregator
              </span>
              <span className="badge bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300">
                Public APIs + Autonomous Autopilot
              </span>
            </div>
            <h1 className="mt-2 text-xl sm:text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
              Job Discovery & Multi-Filter Search Hub
            </h1>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              Discover live roles concurrently, run 1-click Full Autopilot (Discover → Tailor → AI Quality Audit → Auto-Submit un-gated), or clip any LinkedIn/Indeed listing.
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
              className="btn-secondary"
            >
              {discovering ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Scanning Boards...
                </>
              ) : (
                <>
                  <Radar className="h-4 w-4 text-indigo-500" />
                  Discover All Matching Jobs Online
                </>
              )}
            </button>
            <button
              type="button"
              disabled={runningAutopilot}
              onClick={() => setAutopilotModalOpen(true)}
              className="btn-primary shadow-glow bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-700 hover:to-violet-700"
            >
              {runningAutopilot ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Autopilot Running...
                </>
              ) : (
                <>
                  <Rocket className="h-4 w-4" />
                  Run Full Autopilot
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

        {loginPromptPortalIds.length > 0 && (
          <div className="mt-3 rounded-xl border border-indigo-300 dark:border-indigo-700 bg-indigo-50/80 dark:bg-indigo-950/40 p-3 flex flex-wrap items-center justify-between gap-2.5 text-xs">
            <div className="flex items-center gap-2 text-indigo-950 dark:text-indigo-100">
              <KeyRound className="h-4 w-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
              <span>
                <strong>Sign In Once & Auto-Sync:</strong> Sign in to{' '}
                {loginPromptPortalIds.map(getPortalDisplayName).join(' / ')} in Chrome — HirePilot will detect login and pull listings automatically.
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {loginPromptPortalIds.map((pid) => {
                const def = PORTAL_AND_API_SOURCES.find((x) => x.portalId === pid);
                if (!def) return null;
                return (
                  <button
                    key={pid}
                    type="button"
                    disabled={openingPortalLogin === pid}
                    onClick={() => void handleOpenPortalSignIn(pid, def.loginUrl)}
                    className="btn-primary text-xs py-1 px-2.5"
                  >
                    {openingPortalLogin === pid ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <ExternalLink className="h-3 w-3" />
                    )}
                    Sign In to {getPortalDisplayName(pid)}
                  </button>
                );
              })}
              <button
                type="button"
                onClick={() => setLoginPromptPortalIds([])}
                className="btn-ghost p-1"
                title="Dismiss"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}

        {lastDiscoverStats?.source_notes && Object.keys(lastDiscoverStats.source_notes).length > 0 && (
          <div className="mt-2.5 space-y-1.5">
            {Object.entries(lastDiscoverStats.source_notes).map(([src, note]) => {
              const isSuccessNote = /^pulled\s+\d+/i.test(note.trim());
              const portalDef = PORTAL_AND_API_SOURCES.find((p) => p.id === src);
              const isPortal = Boolean(portalDef);
              const isPortalAuthed = Boolean(portalSessionStatus?.portal_auth?.[src]?.authenticated);
              return (
                <div
                  key={src}
                  className={`rounded-lg border px-3 py-2 text-xs flex flex-wrap items-center justify-between gap-2 ${
                    isSuccessNote
                      ? 'border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 text-emerald-900 dark:text-emerald-200'
                      : 'border-amber-200 dark:border-amber-800/70 bg-amber-50/70 dark:bg-amber-950/30 text-amber-900 dark:text-amber-200'
                  }`}
                >
                  <span>
                    <strong className="uppercase">{src}:</strong> {note}
                  </span>
                  {isPortal && portalDef && !isSuccessNote && !isPortalAuthed && (
                    <button
                      type="button"
                      onClick={() => void handleOpenPortalSignIn(src, portalDef.loginUrl)}
                      className="btn-secondary text-[11px] py-1 px-2"
                    >
                      <ExternalLink className="h-3 w-3" />
                      Sign In & Auto-Sync {getPortalDisplayName(src)}
                    </button>
                  )}
                  {isPortal && !isSuccessNote && isPortalAuthed && (
                    <button
                      type="button"
                      disabled={syncingPortalId === src || discovering}
                      onClick={() => void handleSyncSinglePortal(src)}
                      className="btn-secondary text-[11px] py-1 px-2"
                    >
                      {syncingPortalId === src ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <RefreshCw className="h-3 w-3" />
                      )}
                      Retry {getPortalDisplayName(src)} Sync
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Live Full Autopilot / Batch Auto-Apply Results Summary */}
      {autoApplySummary && (
        <div className="card p-4 border-indigo-300 dark:border-indigo-700 bg-gradient-to-r from-indigo-50/70 via-white to-emerald-50/40 dark:from-indigo-950/35 dark:via-slate-900 dark:to-emerald-950/20 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Bot className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-sm font-bold text-slate-900 dark:text-slate-100">
                {autoApplySummary.mode === 'autopilot'
                  ? 'Full Autopilot Run Results'
                  : 'Batch Auto-Apply Results'}
              </h2>
              {autoApplySummary.dry_run && (
                <span className="badge bg-violet-100 dark:bg-violet-950/70 text-violet-700 dark:text-violet-300">
                  Dry-Run Preview
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {autoApplySummary.paused_for_human > 0 && (
                <button
                  type="button"
                  onClick={() =>
                    onOpenApplicationInStudio(undefined, 'awaiting_human_verification')
                  }
                  className="btn-secondary text-xs py-1 px-2.5 border-amber-300 dark:border-amber-700 text-amber-800 dark:text-amber-300"
                >
                  <AlertTriangle className="h-3.5 w-3.5" />
                  Open Exception Queue ({autoApplySummary.paused_for_human})
                </button>
              )}
              <button
                type="button"
                onClick={() => onOpenApplicationInStudio()}
                className="btn-secondary text-xs py-1 px-2.5"
              >
                Open Tailoring Studio
              </button>
              <button
                type="button"
                onClick={() => setAutoApplySummary(null)}
                className="btn-ghost p-1"
                aria-label="Dismiss results"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            {autoApplySummary.mode === 'autopilot' && (
              <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/70 p-2.5">
                <div className="text-[11px] text-slate-500 dark:text-slate-400">
                  Discovered New
                </div>
                <div className="text-lg font-bold text-indigo-600 dark:text-indigo-400">
                  {autoApplySummary.discovered_new}
                </div>
              </div>
            )}
            <div className="rounded-lg border border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 p-2.5">
              <div className="text-[11px] text-emerald-700 dark:text-emerald-300">
                Auto-Submitted
              </div>
              <div className="text-lg font-bold text-emerald-700 dark:text-emerald-300">
                {autoApplySummary.auto_submitted}
              </div>
            </div>
            <div className="rounded-lg border border-amber-200 dark:border-amber-800/70 bg-amber-50/70 dark:bg-amber-950/30 p-2.5">
              <div className="text-[11px] text-amber-800 dark:text-amber-300">
                Paused in Exception Queue
              </div>
              <div className="text-lg font-bold text-amber-800 dark:text-amber-300">
                {autoApplySummary.paused_for_human}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/70 p-2.5">
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                Skipped by Match/Quality Guardrail
              </div>
              <div className="text-lg font-bold text-slate-700 dark:text-slate-200">
                {autoApplySummary.skipped_low_match_or_quality}
              </div>
            </div>
          </div>

          {autoApplySummary.results && autoApplySummary.results.length > 0 && (
            <div className="max-h-40 overflow-y-auto space-y-1.5 pt-1">
              {autoApplySummary.results.map((item, idx) => (
                <div
                  key={`${item.application_id}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200/80 dark:border-slate-800 bg-white/90 dark:bg-slate-900/90 px-3 py-2 text-xs"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    {item.auto_submitted ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                    ) : item.paused_for_human ? (
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-500 shrink-0" />
                    ) : (
                      <ShieldCheck className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                    )}
                    <span className="font-medium text-slate-800 dark:text-slate-200 truncate">
                      {item.application?.job?.title || item.title || `Application #${item.application_id}`}{' '}
                      {item.application?.job?.company || item.company
                        ? `@ ${item.application?.job?.company || item.company}`
                        : ''}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-slate-500 dark:text-slate-400 max-w-xs truncate">
                      {item.pause_reason || item.skipped_reason || item.message}
                    </span>
                    {item.application_id > 0 && (
                      <button
                        type="button"
                        onClick={() => onOpenApplicationInStudio(item.application_id)}
                        className="text-[11px] font-semibold text-indigo-600 dark:text-indigo-400 hover:underline shrink-0"
                      >
                        Inspect
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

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
            <TagInput
              label="Job Titles"
              tags={titles}
              onChange={setTitles}
              placeholder="e.g. Software Engineer, ML Engineer"
              suggestions={['Software Engineer', 'Full Stack Engineer', 'AI Engineer', 'Backend Engineer', 'Product Manager']}
              compact
            />

            <TagInput
              label="Fields / Industries"
              tags={fields}
              onChange={setFields}
              placeholder="e.g. Software, AI/ML, FinTech"
              suggestions={['Software Engineering', 'AI & ML', 'Data Science', 'DevOps', 'FinTech', 'Security']}
              compact
            />

            <StructuredLocationPicker
              draftLocation={draftLocation}
              onDraftChange={setDraftLocation}
              pinnedLocations={pinnedLocations}
              onPinnedChange={setPinnedLocations}
              includeCountryRemote={includeCountryRemote}
              onIncludeCountryRemoteChange={setIncludeCountryRemote}
              keysConfig={keysConfig}
              onKeysConfigUpdated={setKeysConfig}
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

            <TagInput
              label="Keywords / Tech Stack"
              tags={keywords}
              onChange={setKeywords}
              placeholder="e.g. Python, React, TypeScript"
              compact
            />

            {/* Target Discovery Volume */}
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Target Listing Volume
              </label>
              <div className="grid grid-cols-3 gap-1.5">
                {[
                  { label: '500+', value: 500 },
                  { label: '1,200+ (QC/CA)', value: 1200 },
                  { label: '2,000+ Max', value: 2000 },
                ].map((opt) => {
                  const active = targetVolume === opt.value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setTargetVolume(opt.value)}
                      className={`rounded-lg py-1.5 px-2 text-xs font-medium border transition ${
                        active
                          ? 'bg-indigo-600 border-indigo-600 text-white shadow-sm'
                          : 'bg-white dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-indigo-400'
                      }`}
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Grouped Data Sources: Canada/Quebec, LinkedIn/Indeed Account & APIs, Global ATS */}
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Live Data Sources ({sources.length} active)
                </label>
                <button
                  type="button"
                  onClick={() => setShowApiKeysEditor((v) => !v)}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
                >
                  <KeyRound className="h-3 w-3" />
                  API Keys
                </button>
              </div>

              {showApiKeysEditor && (
                <div className="rounded-xl border border-indigo-200 dark:border-indigo-800 bg-indigo-50/40 dark:bg-slate-950 p-3 space-y-2 text-xs">
                  <div className="font-semibold text-slate-800 dark:text-slate-200">
                    Optional Job Aggregator API Keys (Stored Locally Off-Git)
                  </div>
                  <div>
                    <label className="block text-[11px] text-slate-600 dark:text-slate-400 mb-0.5">
                      JSearch RapidAPI Key (LinkedIn, Indeed CA, Jobillico, Glassdoor){' '}
                      {keysConfig?.has_jsearch_key && (
                        <span className="text-emerald-600 font-semibold">· Connected</span>
                      )}
                    </label>
                    <input
                      type="password"
                      value={jsearchKeyInput}
                      onChange={(e) => setJsearchKeyInput(e.target.value)}
                      placeholder={keysConfig?.has_jsearch_key ? '•••••••• (saved)' : 'RapidAPI x-rapidapi-key'}
                      className="input-field py-1 text-xs font-mono"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <div>
                      <label className="block text-[11px] text-slate-600 dark:text-slate-400 mb-0.5">
                        Adzuna Canada App ID
                      </label>
                      <input
                        type="text"
                        value={adzunaIdInput}
                        onChange={(e) => setAdzunaIdInput(e.target.value)}
                        placeholder={keysConfig?.has_adzuna_keys ? 'Saved' : 'App ID'}
                        className="input-field py-1 text-xs font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] text-slate-600 dark:text-slate-400 mb-0.5">
                        Adzuna Canada App Key
                      </label>
                      <input
                        type="password"
                        value={adzunaKeyInput}
                        onChange={(e) => setAdzunaKeyInput(e.target.value)}
                        placeholder={keysConfig?.has_adzuna_keys ? '••••••••' : 'App Key'}
                        className="input-field py-1 text-xs font-mono"
                      />
                    </div>
                  </div>
                  <div className="flex justify-end gap-1.5 pt-1">
                    <button
                      type="button"
                      onClick={() => setShowApiKeysEditor(false)}
                      className="btn-ghost text-xs py-1 px-2"
                    >
                      Close
                    </button>
                    <button
                      type="button"
                      disabled={savingApiKeys}
                      onClick={() => void handleSaveAggregatorApiKeys()}
                      className="btn-primary text-xs py-1 px-2.5"
                    >
                      {savingApiKeys ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Save Keys'}
                    </button>
                  </div>
                </div>
              )}

              {/* Group 1: Canada & Québec Priority */}
              <div className="rounded-xl border border-emerald-200/80 dark:border-emerald-900/60 bg-emerald-50/30 dark:bg-emerald-950/15 p-2.5 space-y-1.5">
                <div className="text-[11px] font-bold text-emerald-800 dark:text-emerald-300 flex items-center justify-between">
                  <span>Canada & Québec Priority Feeds</span>
                  <span className="text-[10px] font-normal opacity-80">1,000+ MTL/QC</span>
                </div>
                <div className="space-y-1">
                  {CANADA_QUEBEC_SOURCES.map((s) => {
                    const checked = sources.includes(s.id);
                    return (
                      <label
                        key={s.id}
                        className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs cursor-pointer transition ${
                          checked
                            ? 'border-emerald-300 dark:border-emerald-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 font-medium'
                            : 'border-transparent text-slate-600 dark:text-slate-400 hover:bg-white/60 dark:hover:bg-slate-900/40'
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleMulti(sources, setSources, s.id)}
                          className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                        />
                        <span className="truncate">{s.label}</span>
                      </label>
                    );
                  })}
                </div>
              </div>

              {/* Group 2: LinkedIn, Indeed, Google-for-Jobs & Adzuna (Auto Browser Session & Sign-In) */}
              <div className="rounded-xl border border-sky-200/80 dark:border-sky-900/60 bg-sky-50/30 dark:bg-sky-950/15 p-2.5 space-y-1.5">
                <div className="text-[11px] font-bold text-sky-800 dark:text-sky-300 flex items-center justify-between">
                  <span>Portals & Aggregators (Auto-Sync)</span>
                  <span className="text-[10px] font-normal opacity-90">
                    {(() => {
                      const authedCount = ['linkedin', 'indeed', 'jsearch', 'adzuna'].filter(
                        (pid) => portalSessionStatus?.portal_auth?.[pid]?.authenticated
                      ).length;
                      if (shouldPollPortalAuth) return 'Waiting for Sign-In…';
                      if (authedCount > 0) return `${authedCount} Signed In · Auto ✓`;
                      return 'Sign In & Auto-Sync';
                    })()}
                  </span>
                </div>
                <div className="space-y-1">
                  {PORTAL_AND_API_SOURCES.map((s) => {
                    const checked = sources.includes(s.id);
                    const pId = s.portalId;
                    const pAuth = portalSessionStatus?.portal_auth?.[pId];
                    const isConnected = Boolean(pAuth?.authenticated);
                    const isSigningIn =
                      !isConnected &&
                      Boolean(
                        pAuth?.state === 'signing_in' ||
                          (watchingPortals.includes(pId) && portalSessionStatus?.session_open)
                      );
                    return (
                      <div
                        key={s.id}
                        className={`flex items-center justify-between gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs transition ${
                          isConnected || s.autoBrowserReady
                            ? 'border-emerald-300 dark:border-emerald-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 font-medium'
                            : checked
                            ? 'border-sky-300 dark:border-sky-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 font-medium'
                            : 'border-transparent text-slate-600 dark:text-slate-400 hover:bg-white/60 dark:hover:bg-slate-900/40'
                        }`}
                      >
                        <label className="flex items-center gap-2 cursor-pointer min-w-0 flex-1">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleMulti(sources, setSources, s.id)}
                            className="rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                          />
                          <span className="truncate">{s.label}</span>
                        </label>
                        <div className="flex items-center gap-1 shrink-0">
                          {isConnected ? (
                            <>
                              <span
                                className="inline-flex items-center gap-0.5 rounded-md border border-emerald-300 dark:border-emerald-700 bg-emerald-50 dark:bg-emerald-950/70 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300"
                                title="Signed in & unlocked in HirePilot"
                              >
                                <CheckCircle2 className="h-2.5 w-2.5" />
                                Unlocked
                              </span>
                              <button
                                type="button"
                                disabled={syncingPortalId === pId || discovering}
                                onClick={() => void handleSyncSinglePortal(pId)}
                                className="inline-flex items-center gap-1 rounded-md border border-indigo-300 dark:border-indigo-700 bg-indigo-600 px-1.5 py-0.5 text-[10px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                                title="Pull live job listings now"
                              >
                                {syncingPortalId === pId ? (
                                  <Loader2 className="h-2.5 w-2.5 animate-spin" />
                                ) : (
                                  <RefreshCw className="h-2.5 w-2.5" />
                                )}
                                Sync
                              </button>
                              <button
                                type="button"
                                disabled={disconnectingPortalId === pId}
                                onClick={() => void handleDisconnectPortal(pId)}
                                className="inline-flex items-center rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-0.5 text-[10px] text-slate-400 hover:text-rose-600 dark:hover:text-rose-400"
                                title="Sign out / switch account"
                              >
                                {disconnectingPortalId === pId ? (
                                  <Loader2 className="h-2.5 w-2.5 animate-spin" />
                                ) : (
                                  <X className="h-2.5 w-2.5" />
                                )}
                              </button>
                            </>
                          ) : isSigningIn ? (
                            <button
                              type="button"
                              disabled={openingPortalLogin === pId}
                              onClick={() => void handleOpenPortalSignIn(pId, s.loginUrl)}
                              className="inline-flex items-center gap-1 rounded-md border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-300 hover:bg-amber-100 shrink-0 animate-pulse"
                              title="Waiting for login in Chrome — HirePilot will auto-sync as soon as you finish!"
                            >
                              <Loader2 className="h-2.5 w-2.5 animate-spin" />
                              Signing in…
                            </button>
                          ) : s.autoBrowserReady ? (
                            <>
                              <button
                                type="button"
                                disabled={syncingPortalId === pId || discovering}
                                onClick={() => void handleSyncSinglePortal(pId)}
                                className="inline-flex items-center gap-1 rounded-md border border-emerald-300 dark:border-emerald-700 bg-emerald-600 px-1.5 py-0.5 text-[10px] font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                                title="Automatically pull listings now via Chrome (no API key needed)"
                              >
                                {syncingPortalId === pId ? (
                                  <Loader2 className="h-2.5 w-2.5 animate-spin" />
                                ) : (
                                  <RefreshCw className="h-2.5 w-2.5" />
                                )}
                                Auto-Sync
                              </button>
                              <button
                                type="button"
                                disabled={openingPortalLogin === pId}
                                onClick={() => void handleOpenPortalSignIn(pId, s.loginUrl)}
                                className="inline-flex items-center gap-1 rounded-md border border-sky-300 dark:border-sky-700 bg-sky-50 dark:bg-sky-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700 dark:text-sky-300 hover:bg-sky-100 shrink-0"
                                title="Optional: Sign into your account in Chrome and HirePilot will auto-sync"
                              >
                                {openingPortalLogin === pId ? (
                                  <Loader2 className="h-2.5 w-2.5 animate-spin" />
                                ) : (
                                  <ExternalLink className="h-2.5 w-2.5" />
                                )}
                                Sign In
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              disabled={openingPortalLogin === pId}
                              onClick={() => void handleOpenPortalSignIn(pId, s.loginUrl)}
                              className="inline-flex items-center gap-1 rounded-md border border-sky-300 dark:border-sky-700 bg-sky-50 dark:bg-sky-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700 dark:text-sky-300 hover:bg-sky-100 shrink-0"
                              title="Open Chrome to sign in — HirePilot unlocks & syncs jobs automatically once you finish"
                            >
                              {openingPortalLogin === pId ? (
                                <Loader2 className="h-2.5 w-2.5 animate-spin" />
                              ) : (
                                <ExternalLink className="h-2.5 w-2.5" />
                              )}
                              Sign In
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Group 3: Tech & Global ATS Boards */}
              <div>
                <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
                  Tech & Global ATS Boards
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  {GLOBAL_ATS_SOURCES.map((s) => {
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
                  Custom Company ATS Slugs ({greenhouseSlugs.length + leverSlugs.length + ashbySlugs.length + smartrecruitersSlugs.length})
                </span>
                {showBoardsEditor ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
              {showBoardsEditor && (
                <div className="mt-3 space-y-3">
                  <TagInput
                    label="Greenhouse Slugs (CA/MTL & Global)"
                    tags={greenhouseSlugs}
                    onChange={setGreenhouseSlugs}
                    placeholder="e.g. coveo, dialogue, appdirect, stripe"
                    compact
                  />
                  <TagInput
                    label="SmartRecruiters Slugs (CA/MTL)"
                    tags={smartrecruitersSlugs}
                    onChange={setSmartrecruitersSlugs}
                    placeholder="e.g. Ubisoft2, SGS, AbbVie, Lemay"
                    compact
                  />
                  <TagInput
                    label="Lever Slugs"
                    tags={leverSlugs}
                    onChange={setLeverSlugs}
                    placeholder="e.g. cirquedusoleil, kabam, gomaterials"
                    compact
                  />
                  <TagInput
                    label="Ashby Slugs"
                    tags={ashbySlugs}
                    onChange={setAshbySlugs}
                    placeholder="e.g. cohere, hopper, wealthsimple, 1password"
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
                <option value="jobillico">Jobillico</option>
                <option value="linkedin_clip">Clipped: LinkedIn</option>
                <option value="indeed_clip">Clipped: Indeed</option>
                <option value="manual_clip">Clipped: Manual</option>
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
                  disabled={Boolean(batchProgress?.running) || runningBatchAutoApply}
                  onClick={() => void handleBatchQueueOnly()}
                  className="btn-secondary text-xs py-1.5 px-2.5"
                >
                  <Layers className="h-3.5 w-3.5" />
                  Queue
                </button>
                <button
                  type="button"
                  disabled={Boolean(batchProgress?.running) || runningBatchAutoApply}
                  onClick={() => void handleBatchTailorAndQueue()}
                  className="btn-secondary text-xs py-1.5 px-3 border-indigo-300 dark:border-indigo-700 text-indigo-700 dark:text-indigo-300"
                >
                  {batchProgress?.running ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  Batch Tailor CVs & Queue
                </button>
                <button
                  type="button"
                  disabled={Boolean(batchProgress?.running) || runningBatchAutoApply}
                  onClick={() => void handleBatchAutoApplySelected()}
                  className="btn-primary text-xs py-1.5 px-3.5 shadow-glow"
                >
                  {runningBatchAutoApply ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Rocket className="h-3.5 w-3.5" />
                  )}
                  Batch Auto-Apply Selected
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
                Click <strong>Discover All Matching Jobs Online</strong> or <strong>Run Full Autopilot</strong> to pull live listings — or paste a LinkedIn/Indeed job.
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
              {visibleJobs.map((job) => {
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

              {filteredJobs.length > visibleLimit && (
                <div className="card p-3.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="text-slate-600 dark:text-slate-300">
                    Showing <strong>{visibleJobs.length}</strong> of{' '}
                    <strong>{filteredJobs.length}</strong> matching listings
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setVisibleLimit((prev) => prev + 150)}
                      className="btn-secondary text-xs py-1.5 px-3"
                    >
                      Show 150 More
                    </button>
                    <button
                      type="button"
                      onClick={() => setVisibleLimit(filteredJobs.length)}
                      className="btn-ghost text-xs py-1.5 px-2.5"
                    >
                      Show All ({filteredJobs.length})
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      </div>

      {/* Run Full Autopilot Modal */}
      {autopilotModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4"
          onClick={() => !runningAutopilot && setAutopilotModalOpen(false)}
        >
          <div
            className="card w-full max-w-lg overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 px-5 py-4">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white">
                  <Rocket className="h-4.5 w-4.5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                    Run Full Autonomous Autopilot
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Discover → Tailor CV & Letter → AI Quality Audit → Auto-Submit Un-Gated
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={runningAutopilot}
                onClick={() => setAutopilotModalOpen(false)}
                className="btn-ghost p-1.5"
                aria-label="Close modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              {/* Active Guardrails Preview */}
              <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/60 p-3.5 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-700 dark:text-slate-200">
                    Active Autopilot Guardrails
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setAutopilotModalOpen(false);
                      onNavigateToAutopilotSettings();
                    }}
                    className="text-indigo-600 dark:text-indigo-400 font-semibold hover:underline"
                  >
                    Edit Guardrails
                  </button>
                </div>
                <div className="flex flex-wrap gap-1.5 text-[11px]">
                  <span className="badge bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300">
                    Min Match: {autopilotConfig?.min_match_score ?? 60}%
                  </span>
                  <span className="badge bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300">
                    Min Quality Audit: {autopilotConfig?.min_quality_score ?? 75}%
                  </span>
                  <span className="badge bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300">
                    Applied Today: {autopilotConfig?.applied_today_count ?? 0} /{' '}
                    {autopilotConfig?.daily_apply_limit ?? 25}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                    Max Applications This Run
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={autopilotMaxApps}
                    onChange={(e) =>
                      setAutopilotMaxApps(Math.max(1, Number(e.target.value) || 1))
                    }
                    className="input-field font-mono text-sm"
                  />
                </div>
                <div className="flex items-end">
                  <label className="flex items-center gap-2 rounded-lg border border-slate-200 dark:border-slate-800 px-3 py-2 text-xs font-medium text-slate-700 dark:text-slate-300 cursor-pointer w-full">
                    <input
                      type="checkbox"
                      checked={autopilotDryRun}
                      onChange={(e) => setAutopilotDryRun(e.target.checked)}
                      className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                    />
                    Dry-Run Preview (no submit click)
                  </label>
                </div>
              </div>

              <label className="flex items-start gap-2.5 rounded-xl border border-slate-200 dark:border-slate-800 p-3 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={autopilotIncludeDiscover}
                  onChange={(e) => setAutopilotIncludeDiscover(e.target.checked)}
                  className="mt-0.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                <span>
                  <strong className="text-slate-800 dark:text-slate-200">
                    Run fresh online job discovery first
                  </strong>
                  <span className="block text-slate-500 dark:text-slate-400 mt-0.5">
                    Uses your current left-sidebar filters & ATS boards before ranking and auto-applying.
                  </span>
                </span>
              </label>

              <div className="rounded-xl border border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/70 dark:bg-emerald-950/30 p-3 flex items-start gap-2.5 text-xs text-emerald-900 dark:text-emerald-200">
                <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
                <span>
                  Any job with a CAPTCHA, 2FA/OTP code prompt, login wall, or missing required field is cleanly routed to{' '}
                  <strong>Needs Your Input (Exception Queue)</strong> while Autopilot continues to the next role.
                </span>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2.5 border-t border-slate-200 dark:border-slate-800 px-5 py-3.5 bg-slate-50/70 dark:bg-slate-900/60">
              <button
                type="button"
                disabled={runningAutopilot}
                onClick={() => setAutopilotModalOpen(false)}
                className="btn-secondary"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={runningAutopilot}
                onClick={() => void handleRunFullAutopilot()}
                className="btn-primary shadow-glow"
              >
                {runningAutopilot ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Running Autopilot Pipeline...
                  </>
                ) : (
                  <>
                    <Rocket className="h-4 w-4" />
                    {autopilotDryRun ? 'Run Autopilot (Dry-Run)' : 'Launch Full Autopilot'}
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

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
                    <button
                      type="button"
                      onClick={() =>
                        void openExternalUrl(activeJob.apply_url || activeJob.url || '', {
                          title: `Open Posting — ${activeJob.company || activeJob.title}`,
                        })
                      }
                      className="btn-secondary"
                    >
                      <ExternalLink className="h-4 w-4" />
                      Open Posting
                    </button>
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
