import type {
  AiConfigUpdate,
  AiStatus,
  ApplicationPatchRequest,
  ApplicationRecord,
  AuditResponse,
  AutoApplyResponse,
  AutofillPackage,
  AutopilotConfig,
  AutopilotConfigUpdate,
  AutopilotRunRequest,
  AutopilotRunResponse,
  BatchAutoApplyRequest,
  BatchAutoApplyResponse,
  BatchTailorResponse,
  BrowserConfigUpdate,
  BrowsersResponse,
  ExternalKeysConfig,
  ExternalKeysConfigUpdate,
  HealthStatus,
  InboxConfig,
  InboxConfigUpdate,
  InboxSyncResponse,
  JobClipRequest,
  JobDiscoverRequest,
  JobDiscoverResponse,
  JobFilterParams,
  JobListResponse,
  JobPosting,
  LaunchSessionResponse,
  LocationAutocompleteResponse,
  OpenExternalUrlResponse,
  ParseCvResponse,
  PortalSessionActionResponse,
  PortalSessionStatus,
  ProfileDocument,
  PullModelResponse,
  TailorResponse,
  UserProfile,
} from '../types/api';

class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail || `Request failed with status ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      if (typeof data?.detail === 'string') {
        detail = data.detail;
      } else if (Array.isArray(data?.detail)) {
        detail = data.detail.map((d: { msg?: string }) => d.msg || JSON.stringify(d)).join('; ');
      } else if (data?.message) {
        detail = String(data.message);
      }
    } catch {
      const text = await res.text().catch(() => '');
      if (text) detail = text.slice(0, 300);
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

function jsonInit(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  };
}

export const api = {
  // Health
  getHealth: () => request<HealthStatus>('/api/health'),

  // Candidate Profile
  getProfile: () => request<UserProfile>('/api/profile'),
  updateProfile: (profile: UserProfile) =>
    request<UserProfile>('/api/profile', jsonInit('PUT', profile)),
  parseCv: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<ParseCvResponse>('/api/profile/parse-cv', {
      method: 'POST',
      body: form,
    });
  },

  // Profile Documents Vault
  listDocuments: (params?: { category?: string; section_key?: string }) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set('category', params.category);
    if (params?.section_key) qs.set('section_key', params.section_key);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<ProfileDocument[]>(`/api/documents${suffix}`);
  },
  uploadDocument: (payload: {
    file: File;
    category: string;
    section_key: string;
    label: string;
    is_primary?: boolean;
  }) => {
    const form = new FormData();
    form.append('file', payload.file);
    form.append('category', payload.category);
    form.append('section_key', payload.section_key);
    form.append('label', payload.label);
    form.append('is_primary', String(Boolean(payload.is_primary)));
    return request<ProfileDocument>('/api/documents', {
      method: 'POST',
      body: form,
    });
  },
  deleteDocument: (docId: number) =>
    request<{ deleted?: boolean } | void>(`/api/documents/${docId}`, {
      method: 'DELETE',
    }),
  getDocumentDownloadUrl: (docId: number) => `/api/documents/${docId}/download`,

  // Jobs Discovery & Listing
  discoverJobs: (payload: JobDiscoverRequest) =>
    request<JobDiscoverResponse>('/api/jobs/discover', jsonInit('POST', payload)),
  listJobs: (params?: JobFilterParams) => {
    const qs = new URLSearchParams();
    if (params) {
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== '') {
          qs.set(k, String(v));
        }
      });
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return request<JobListResponse>(`/api/jobs${suffix}`);
  },
  getJob: (jobId: number) => request<JobPosting>(`/api/jobs/${jobId}`),
  deleteJob: (jobId: number) =>
    request<void>(`/api/jobs/${jobId}`, { method: 'DELETE' }),
  clipJob: (payload: JobClipRequest) =>
    request<JobPosting>('/api/jobs/clip', jsonInit('POST', payload)),

  // Applications Pipeline
  listApplications: () => request<ApplicationRecord[]>('/api/applications'),
  getApplication: (appId: number) => request<ApplicationRecord>(`/api/applications/${appId}`),
  batchQueueApplications: (jobIds: number[]) =>
    request<ApplicationRecord[] | { applications?: ApplicationRecord[]; queued_count?: number }>(
      '/api/applications/batch-queue',
      jsonInit('POST', { job_ids: jobIds })
    ),
  updateApplication: (appId: number, patch: ApplicationPatchRequest) =>
    request<ApplicationRecord>(`/api/applications/${appId}`, jsonInit('PATCH', patch)),

  // Local AI Engine & Quality Self-Auditor
  getAiStatus: () => request<AiStatus>('/api/ai/status'),
  updateAiConfig: (config: AiConfigUpdate) =>
    request<AiStatus>('/api/ai/config', jsonInit('PUT', config)),
  pullAiModel: (model: string) =>
    request<PullModelResponse>('/api/ai/pull-model', jsonInit('POST', { model })),
  tailorJob: (jobId: number) =>
    request<TailorResponse>(`/api/ai/tailor/${jobId}`, { method: 'POST' }),
  batchTailorJobs: (jobIds: number[]) =>
    request<BatchTailorResponse>('/api/ai/batch-tailor', jsonInit('POST', { job_ids: jobIds })),
  auditApplication: (appId: number) =>
    request<AuditResponse>(`/api/ai/audit/${appId}`, { method: 'POST' }),

  // Compliant Assisted Apply & Autonomous Autopilot
  prepareAutofill: (appId: number) =>
    request<AutofillPackage>(`/api/assist/prepare-autofill/${appId}`, { method: 'POST' }),
  launchAssistedSession: (appId: number) =>
    request<LaunchSessionResponse>(`/api/assist/launch-session/${appId}`, { method: 'POST' }),
  getAutopilotConfig: () => request<AutopilotConfig>('/api/assist/autopilot-config'),
  updateAutopilotConfig: (config: AutopilotConfigUpdate) =>
    request<AutopilotConfig>('/api/assist/autopilot-config', jsonInit('PUT', config)),
  autoApply: (appId: number, payload?: { dry_run?: boolean | null }) =>
    request<AutoApplyResponse>(`/api/assist/auto-apply/${appId}`, jsonInit('POST', payload ?? {})),
  batchAutoApply: (payload: BatchAutoApplyRequest) =>
    request<BatchAutoApplyResponse>('/api/assist/batch-auto-apply', jsonInit('POST', payload)),
  runAutopilot: (payload: AutopilotRunRequest) =>
    request<AutopilotRunResponse>('/api/assist/autopilot-run', jsonInit('POST', payload)),

  // Persistent Portal Sessions & Browser Picker
  getPortalSessionStatus: () =>
    request<PortalSessionStatus>('/api/assist/portal-session/status'),
  openPortalSession: (payload: {
    url?: string | null;
    portal_id?: string | null;
    browser_id?: string | null;
  }) =>
    request<PortalSessionActionResponse>(
      '/api/assist/portal-session/open',
      jsonInit('POST', payload)
    ),
  closePortalSession: () =>
    request<PortalSessionActionResponse>('/api/assist/portal-session/close', {
      method: 'POST',
    }),
  disconnectPortalSession: (portalId: string) =>
    request<PortalSessionStatus>(
      '/api/assist/portal-session/disconnect',
      jsonInit('POST', { portal_id: portalId })
    ),
  getBrowsers: () => request<BrowsersResponse>('/api/assist/browsers'),
  updateBrowserConfig: (payload: BrowserConfigUpdate) =>
    request<BrowsersResponse>('/api/assist/browsers/config', jsonInit('PUT', payload)),
  openExternalUrl: (payload: {
    url: string;
    browser_id?: string | null;
    portal_id?: string | null;
  }) =>
    request<OpenExternalUrlResponse>(
      '/api/assist/open-url',
      jsonInit('POST', payload)
    ),

  // Read-Only Email Application Tracker
  getInboxConfig: () => request<InboxConfig>('/api/inbox/config'),
  updateInboxConfig: (config: InboxConfigUpdate) =>
    request<InboxConfig>('/api/inbox/config', jsonInit('PUT', config)),
  syncInbox: () => request<InboxSyncResponse>('/api/inbox/sync', { method: 'POST' }),

  // Structured Locations, Google Maps Places & External Aggregator Keys
  getLocationsConfig: () => request<ExternalKeysConfig>('/api/locations/config'),
  updateLocationsConfig: (payload: ExternalKeysConfigUpdate) =>
    request<ExternalKeysConfig>('/api/locations/config', jsonInit('PUT', payload)),
  autocompleteLocations: (params: { q: string; country?: string; limit?: number }) => {
    const qs = new URLSearchParams({ q: params.q });
    if (params.country) qs.set('country', params.country);
    if (params.limit) qs.set('limit', String(params.limit));
    return request<LocationAutocompleteResponse>(`/api/locations/autocomplete?${qs.toString()}`);
  },
};
