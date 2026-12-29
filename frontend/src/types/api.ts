export interface HealthStatus {
  status: string;
  ai_router_loaded: boolean;
}

export interface ExperienceItem {
  company: string;
  role: string;
  location?: string;
  start_date?: string;
  end_date?: string;
  current?: boolean;
  bullets: string[];
}

export interface EducationItem {
  institution: string;
  degree: string;
  field_of_study?: string;
  start_date?: string;
  end_date?: string;
  gpa?: string;
  highlights?: string;
}

export interface ProjectItem {
  name: string;
  url?: string;
  tech_stack?: string;
  description: string;
  highlights?: string[];
}

export interface CertificationItem {
  name: string;
  issuer: string;
  date?: string;
  credential_id?: string;
  url?: string;
}

export interface LanguageItem {
  language: string;
  proficiency: string;
}

export interface CustomQAItem {
  question: string;
  answer: string;
}

export interface ScreeningAnswers {
  work_authorization?: string;
  requires_sponsorship?: string;
  open_to_relocation?: string;
  notice_period?: string;
  salary_expectations?: string;
  years_of_experience?: string;
  eeo_note?: string;
  custom_qa?: CustomQAItem[];
  [key: string]: unknown;
}

export interface UserProfile {
  id?: number;
  full_name: string;
  email: string;
  phone: string;
  location: string;
  headline: string;
  summary: string;
  linkedin_url: string;
  github_url: string;
  portfolio_url: string;
  website_url: string;
  target_titles: string[];
  target_fields: string[];
  target_locations: string[];
  work_modes: string[];
  min_salary: number | null;
  currency: string;
  experience_json: ExperienceItem[];
  education_json: EducationItem[];
  skills_json: string[];
  projects_json: ProjectItem[];
  certifications_json: CertificationItem[];
  languages_json: LanguageItem[];
  screening_answers_json: ScreeningAnswers;
  default_intro_letter_template: string;
  updated_at?: string | null;
}

export interface ParseCvResponse {
  filename: string;
  extracted_text: string;
  parsed_profile: Partial<UserProfile> & Record<string, unknown>;
}

export interface ProfileDocument {
  id: number;
  category: string;
  section_key: string;
  label: string;
  filename: string;
  mime_type: string;
  file_size: number;
  extracted_text: string | null;
  is_primary: boolean;
  created_at: string;
  download_url: string;
}

export interface JobPosting {
  id: number;
  external_id: string | null;
  source: string;
  title: string;
  company: string;
  location: string | null;
  work_mode: string | null;
  employment_type: string | null;
  experience_level: string | null;
  field_category: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  description_text: string | null;
  description_html: string | null;
  requirements_json: string[];
  url: string | null;
  apply_url: string | null;
  ats_type: string | null;
  posted_at: string | null;
  fetched_at: string | null;
  match_score: number | null;
}

export interface StructuredLocationFilter {
  street_address?: string;
  city: string;
  province_state: string;
  province_code: string;
  country: string;
  country_code: string;
  postal_code: string;
  radius_km: number;
  latitude?: number | null;
  longitude?: number | null;
  label?: string;
}

export interface LocationSuggestion {
  place_id: string;
  label: string;
  street_address: string;
  city: string;
  province_state: string;
  province_code: string;
  country: string;
  country_code: string;
  postal_code: string;
  latitude: number | null;
  longitude: number | null;
  provider: string;
}

export interface LocationAutocompleteResponse {
  provider: string;
  google_maps_connected: boolean;
  suggestions: LocationSuggestion[];
}

export interface ExternalKeysConfig {
  has_google_maps_key: boolean;
  google_maps_key_source: string;
  active_geocoder: string;
  has_jsearch_key: boolean;
  has_adzuna_keys: boolean;
}

export interface ExternalKeysConfigUpdate {
  google_maps_api_key?: string | null;
  jsearch_api_key?: string | null;
  adzuna_app_id?: string | null;
  adzuna_app_key?: string | null;
}

export interface JobDiscoverRequest {
  titles: string[];
  fields: string[];
  locations: string[];
  structured_locations?: StructuredLocationFilter[];
  include_country_remote?: boolean;
  target_volume?: number;
  work_modes: string[];
  employment_types: string[];
  experience_levels: string[];
  min_salary: number | null;
  keywords: string[];
  posted_within_days: number | null;
  sources: string[];
  company_boards: {
    greenhouse: string[];
    lever: string[];
    ashby: string[];
    smartrecruiters?: string[];
    workable?: string[];
  };
}

export interface JobDiscoverResponse {
  fetched_count: number;
  new_count: number;
  total_matching: number;
  source_breakdown: Record<string, unknown>;
  source_notes?: Record<string, string>;
  jobs: JobPosting[];
}

export interface JobListResponse {
  total: number;
  jobs: JobPosting[];
}

export interface JobFilterParams {
  search?: string;
  titles?: string;
  work_mode?: string;
  employment_type?: string;
  experience_level?: string;
  location?: string;
  field_category?: string;
  min_salary?: number | null;
  source?: string;
  ats_type?: string;
  min_match_score?: number | null;
  posted_within_days?: number | null;
  limit?: number;
  offset?: number;
}

export interface JobClipRequest {
  title: string;
  company: string;
  location: string;
  url: string;
  apply_url: string;
  description_text: string;
  source: string;
  work_mode: string;
  employment_type: string;
}

export type ApplicationStatus =
  | 'queued'
  | 'ready_to_apply'
  | 'awaiting_human_verification'
  | 'applied'
  | 'interview'
  | 'offer'
  | 'rejected';

export interface QualityAuditResult {
  score?: number;
  passed?: boolean;
  checks?: Record<string, boolean>;
  issues?: string[];
  fixes_applied?: string[];
  audited_at?: string;
}

export interface ApplicationRecord {
  id: number;
  job_id: number;
  status: string;
  match_score: number | null;
  match_reasoning: string | null;
  missing_keywords_json: string[];
  tailored_cv_markdown: string | null;
  tailored_intro_letter_text: string | null;
  screening_answers_generated_json: Record<string, string> | CustomQAItem[] | null;
  attached_document_ids_json: number[];
  compliance_note: string | null;
  quality_score?: number | null;
  quality_passed?: boolean;
  quality_audit_json?: QualityAuditResult | null;
  submission_mode?: string;
  applied_at: string | null;
  created_at: string;
  updated_at: string;
  job?: JobPosting | null;
  download_urls?: {
    cv_pdf: string | null;
    intro_letter_pdf: string | null;
  };
}

export interface ApplicationPatchRequest {
  status?: string;
  submission_mode?: string;
  tailored_cv_markdown?: string;
  tailored_intro_letter_text?: string;
  attached_document_ids_json?: number[];
  screening_answers_generated_json?: Record<string, string> | CustomQAItem[];
}

export interface AuditResponse {
  application: ApplicationRecord;
  audit: QualityAuditResult;
}

export interface RecommendedModel {
  id?: string;
  model?: string;
  name?: string;
  tag?: string;
  target_hardware?: string;
  hardware_profile?: string;
  platform?: string;
  vram_gb?: number | string;
  ram_gb?: number | string;
  memory_gb?: number | string;
  quantization?: string;
  context_window?: number;
  num_ctx?: number;
  tier?: string;
  notes?: string;
  description?: string;
  best_for?: string;
  pull_command?: string;
  [key: string]: unknown;
}

export interface AiStatus {
  connected: boolean;
  provider: string;
  base_url: string;
  active_model: string;
  available_models: string[];
  temperature: number;
  num_ctx: number;
  host_hardware: Record<string, unknown>;
  recommended_models: RecommendedModel[];
}

export interface AiConfigUpdate {
  provider: string;
  base_url: string;
  active_model: string;
  temperature: number;
  num_ctx: number;
}

export interface PullModelResponse {
  status?: string;
  ok?: boolean;
  success?: boolean;
  model?: string;
  message?: string;
  command?: string;
  terminal_command?: string;
  [key: string]: unknown;
}

export interface TailorResponse {
  application: ApplicationRecord;
  ai_used: boolean;
  model_used: string;
}

export interface BatchTailorResponse {
  results?: TailorResponse[];
  applications?: ApplicationRecord[];
  tailored_count?: number;
  errors?: unknown[];
  [key: string]: unknown;
}

export interface AutofillPackage {
  application_id?: number;
  fields: Record<string, string>;
  screening_answers: Record<string, string> | CustomQAItem[];
  files: Array<{
    filename: string;
    mime_type: string;
    role?: string;
    document_id?: number;
    content_base64?: string;
    data_base64?: string;
    size_bytes?: number;
  }>;
  compliance_rules?: Record<string, unknown>;
  apply_url?: string;
  [key: string]: unknown;
}

export interface LaunchSessionResponse {
  application_id: number;
  status: string;
  filled_fields: string[];
  attached_files: string[];
  paused_for_human: boolean;
  pause_reason: string | null;
  message: string;
}

// Phase 2: Autopilot, Portal Sessions & Read-Only Email Status Tracker
export interface AutopilotConfig {
  auto_submit_enabled: boolean;
  min_match_score: number;
  min_quality_score: number;
  daily_apply_limit: number;
  dry_run: boolean;
  auto_tailor_unprepared: boolean;
  applied_today_count: number;
}

export interface AutopilotConfigUpdate {
  auto_submit_enabled: boolean;
  min_match_score: number;
  min_quality_score: number;
  daily_apply_limit: number;
  dry_run: boolean;
  auto_tailor_unprepared: boolean;
}

export interface AutoApplyResponse {
  application_id: number;
  status: string;
  submission_mode: string;
  auto_submitted: boolean;
  paused_for_human: boolean;
  pause_reason: string | null;
  quality_score: number | null;
  filled_fields: string[];
  attached_files: string[];
  message: string;
  application?: ApplicationRecord;
  company?: string;
  title?: string;
  skipped_reason?: string;
}

export interface BatchAutoApplyRequest {
  application_ids?: number[];
  job_ids?: number[];
  dry_run?: boolean | null;
}

export interface BatchAutoApplyResponse {
  processed: number;
  auto_submitted: number;
  paused_for_human: number;
  skipped_low_match_or_quality: number;
  skipped_daily_limit: number;
  dry_run: boolean;
  results: AutoApplyResponse[];
}

export interface AutopilotRunRequest {
  discover_filters?: Partial<JobDiscoverRequest> | null;
  max_applications?: number;
  dry_run?: boolean | null;
}

export interface AutopilotRunResponse {
  discovered_new: number;
  processed: number;
  auto_submitted: number;
  paused_for_human: number;
  skipped_low_match_or_quality: number;
  skipped_daily_limit?: number;
  dry_run: boolean;
  results: AutoApplyResponse[];
}

export interface SupportedPortal {
  id: string;
  name: string;
  login_url: string;
}

export interface PortalAuthInfo {
  authenticated: boolean;
  state: 'connected' | 'signing_in' | 'disconnected';
}

export interface PortalSessionStatus {
  profile_dir: string;
  profile_initialized: boolean;
  session_open: boolean;
  active_urls: string[];
  supported_portals: SupportedPortal[];
  portal_auth?: Record<string, PortalAuthInfo>;
  authenticated_portals?: string[];
  message?: string;
}

export interface PortalSessionActionResponse {
  status?: string;
  opened?: boolean;
  session_open?: boolean;
  active_urls?: string[];
  profile_dir?: string;
  profile_initialized?: boolean;
  portal_auth?: Record<string, PortalAuthInfo>;
  authenticated_portals?: string[];
  browser_id?: string;
  browser_name?: string;
  url?: string;
  target_url?: string;
  message?: string;
}

export interface DetectedBrowser {
  id: string;
  name: string;
  subtitle: string;
  kind: 'external' | 'cdp' | 'playwright' | string;
  supports_autopilot_sync: boolean;
  executable: string | null;
  available: boolean;
}

export interface BrowsersResponse {
  browsers: DetectedBrowser[];
  ask_every_time: boolean;
  default_browser: string;
}

export interface BrowserConfigUpdate {
  ask_every_time?: boolean;
  default_browser?: string;
}

export interface OpenExternalUrlResponse {
  status: string;
  opened: boolean;
  browser_id: string;
  browser_name: string;
  url: string;
  target_url: string;
  message: string;
}

export interface InboxMatchedUpdate {
  application_id: number;
  company: string;
  title: string;
  old_status: string;
  new_status: string;
  subject: string;
  received_at: string;
}

export interface InboxSyncResponse {
  synced: boolean;
  scanned_count: number;
  skipped_security_emails: number;
  matched_updates: InboxMatchedUpdate[];
  message: string;
}

export interface InboxConfig {
  enabled: boolean;
  imap_host: string;
  imap_port: number;
  email_address: string;
  folder: string;
  has_password: boolean;
  lookback_days: number;
  last_sync_at: string | null;
  last_sync_summary: Record<string, unknown> | null;
}

export interface InboxConfigUpdate {
  enabled: boolean;
  imap_host: string;
  imap_port: number;
  email_address: string;
  app_password?: string | null;
  folder: string;
  lookback_days: number;
}

export type ActiveTab = 'discover' | 'profile' | 'studio' | 'autopilot' | 'ai' | 'extension';
