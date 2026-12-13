import React, { useEffect, useRef, useState } from 'react';
import {
  Award,
  Briefcase,
  CheckCircle2,
  Code2,
  FileBadge2,
  FileSignature,
  FileUp,
  FolderArchive,
  GraduationCap,
  HelpCircle,
  Loader2,
  Plus,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  User,
} from 'lucide-react';
import { api } from '../api/client';
import { DocumentAttachmentZone } from '../components/DocumentAttachmentZone';
import { TagInput } from '../components/TagInput';
import { useToast } from '../components/Toast';
import type {
  CertificationItem,
  CustomQAItem,
  EducationItem,
  ExperienceItem,
  LanguageItem,
  ProfileDocument,
  ProjectItem,
  UserProfile,
} from '../types/api';

interface ProfileVaultViewProps {
  profile: UserProfile | null;
  documents: ProfileDocument[];
  onProfileSaved: (updated: UserProfile) => void;
  onRefreshDocuments: () => Promise<void>;
}

const EMPTY_PROFILE: UserProfile = {
  full_name: '',
  email: '',
  phone: '',
  location: '',
  headline: '',
  summary: '',
  linkedin_url: '',
  github_url: '',
  portfolio_url: '',
  website_url: '',
  target_titles: [],
  target_fields: [],
  target_locations: [],
  work_modes: ['remote', 'hybrid'],
  min_salary: null,
  currency: 'USD',
  experience_json: [],
  education_json: [],
  skills_json: [],
  projects_json: [],
  certifications_json: [],
  languages_json: [],
  screening_answers_json: {
    work_authorization: '',
    requires_sponsorship: 'No',
    open_to_relocation: 'Open to discussion',
    notice_period: '2 weeks',
    salary_expectations: '',
    years_of_experience: '',
    eeo_note: '',
    custom_qa: [],
  },
  default_intro_letter_template:
    'Dear Hiring Team at {{company}},\n\nI am excited to apply for the {{role}} position. With my background in {{skills}}, I focus on delivering measurable impact and clean engineering outcomes.\n\nBest regards,\n{{full_name}}',
};

function normalizeProfile(p: UserProfile | null): UserProfile {
  if (!p) return EMPTY_PROFILE;
  const rawScreening = (p.screening_answers_json || {}) as Record<string, unknown>;
  const customQa: CustomQAItem[] = Array.isArray(rawScreening.custom_qa)
    ? (rawScreening.custom_qa as CustomQAItem[])
    : [];

  return {
    ...EMPTY_PROFILE,
    ...p,
    full_name: p.full_name || '',
    email: p.email || '',
    phone: p.phone || '',
    location: p.location || '',
    headline: p.headline || '',
    summary: p.summary || '',
    linkedin_url: p.linkedin_url || '',
    github_url: p.github_url || '',
    portfolio_url: p.portfolio_url || '',
    website_url: p.website_url || '',
    currency: p.currency || 'USD',
    target_titles: Array.isArray(p.target_titles) ? p.target_titles : [],
    target_fields: Array.isArray(p.target_fields) ? p.target_fields : [],
    target_locations: Array.isArray(p.target_locations) ? p.target_locations : [],
    work_modes: Array.isArray(p.work_modes) ? p.work_modes : [],
    experience_json: Array.isArray(p.experience_json)
      ? p.experience_json.map((e) => ({
          ...e,
          bullets: Array.isArray(e.bullets) ? e.bullets : [],
        }))
      : [],
    education_json: Array.isArray(p.education_json) ? p.education_json : [],
    skills_json: Array.isArray(p.skills_json) ? p.skills_json : [],
    projects_json: Array.isArray(p.projects_json) ? p.projects_json : [],
    certifications_json: Array.isArray(p.certifications_json) ? p.certifications_json : [],
    languages_json: Array.isArray(p.languages_json) ? p.languages_json : [],
    screening_answers_json: {
      ...EMPTY_PROFILE.screening_answers_json,
      ...rawScreening,
      custom_qa: customQa,
    },
    default_intro_letter_template:
      p.default_intro_letter_template || EMPTY_PROFILE.default_intro_letter_template,
  };
}

const SECTION_LINKS = [
  { id: 'sec-personal', label: 'Personal & Prefs' },
  { id: 'sec-cv', label: 'Master CV' },
  { id: 'sec-intro', label: 'Intro Letter' },
  { id: 'sec-experience', label: 'Experience' },
  { id: 'sec-education', label: 'Education' },
  { id: 'sec-portfolio', label: 'Skills & Portfolio' },
  { id: 'sec-certs', label: 'Certifications' },
  { id: 'sec-auth', label: 'Work Auth & Q&A' },
];

export const ProfileVaultView: React.FC<ProfileVaultViewProps> = ({
  profile,
  documents,
  onProfileSaved,
  onRefreshDocuments,
}) => {
  const toast = useToast();
  const cvImportInputRef = useRef<HTMLInputElement | null>(null);
  const [form, setForm] = useState<UserProfile>(() => normalizeProfile(profile));
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [parsingCv, setParsingCv] = useState(false);
  const [alsoSaveToVault, setAlsoSaveToVault] = useState(true);
  const [lastParsedInfo, setLastParsedInfo] = useState<{
    filename: string;
    chars: number;
    fieldsUpdated: string[];
  } | null>(null);

  useEffect(() => {
    if (profile && !dirty) {
      setForm(normalizeProfile(profile));
    }
  }, [profile, dirty]);

  const updateField = <K extends keyof UserProfile>(key: K, value: UserProfile[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    setDirty(true);
  };

  const updateScreening = (key: string, value: unknown) => {
    setForm((prev) => ({
      ...prev,
      screening_answers_json: {
        ...prev.screening_answers_json,
        [key]: value,
      },
    }));
    setDirty(true);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const saved = await api.updateProfile(form);
      setForm(normalizeProfile(saved));
      setDirty(false);
      onProfileSaved(saved);
      toast.success('Candidate Profile saved', 'All Local AI tailoring & job scoring will use your updated profile.');
    } catch (err) {
      toast.error('Failed to save profile', err instanceof Error ? err.message : 'Save error');
    } finally {
      setSaving(false);
    }
  };

  const handleImportMasterCv = async (file: File) => {
    setParsingCv(true);
    try {
      const res = await api.parseCv(file);
      const parsed = (res.parsed_profile || {}) as Record<string, unknown>;
      const fieldsUpdated: string[] = [];

      setForm((prev) => {
        const next = { ...prev };
        const strFields: Array<keyof UserProfile> = [
          'full_name',
          'email',
          'phone',
          'location',
          'headline',
          'summary',
          'linkedin_url',
          'github_url',
          'portfolio_url',
          'website_url',
        ];
        for (const f of strFields) {
          const val = parsed[f];
          if (typeof val === 'string' && val.trim()) {
            (next as Record<string, unknown>)[f] = val.trim();
            fieldsUpdated.push(f);
          }
        }
        if (Array.isArray(parsed.skills_json) && parsed.skills_json.length > 0) {
          const merged = Array.from(
            new Set([...prev.skills_json, ...(parsed.skills_json as string[])])
          );
          next.skills_json = merged;
          fieldsUpdated.push('skills');
        } else if (Array.isArray(parsed.skills) && parsed.skills.length > 0) {
          const merged = Array.from(
            new Set([...prev.skills_json, ...(parsed.skills as string[])])
          );
          next.skills_json = merged;
          fieldsUpdated.push('skills');
        }
        if (Array.isArray(parsed.experience_json) && parsed.experience_json.length > 0) {
          next.experience_json = parsed.experience_json as ExperienceItem[];
          fieldsUpdated.push('experience');
        }
        if (Array.isArray(parsed.education_json) && parsed.education_json.length > 0) {
          next.education_json = parsed.education_json as EducationItem[];
          fieldsUpdated.push('education');
        }
        if (Array.isArray(parsed.projects_json) && parsed.projects_json.length > 0) {
          next.projects_json = parsed.projects_json as ProjectItem[];
          fieldsUpdated.push('projects');
        }
        if (Array.isArray(parsed.certifications_json) && parsed.certifications_json.length > 0) {
          next.certifications_json = parsed.certifications_json as CertificationItem[];
          fieldsUpdated.push('certifications');
        }
        if (Array.isArray(parsed.target_titles) && parsed.target_titles.length > 0) {
          next.target_titles = parsed.target_titles as string[];
          fieldsUpdated.push('target_titles');
        }
        return next;
      });
      setDirty(true);

      if (alsoSaveToVault) {
        await api.uploadDocument({
          file,
          category: 'cv',
          section_key: 'cv',
          label: `Master CV (${file.name.replace(/\.[^.]+$/, '')})`,
          is_primary: true,
        });
        await onRefreshDocuments();
      }

      setLastParsedInfo({
        filename: res.filename || file.name,
        chars: (res.extracted_text || '').length,
        fieldsUpdated,
      });

      toast.success(
        `Parsed "${file.name}"`,
        fieldsUpdated.length > 0
          ? `Populated: ${fieldsUpdated.join(', ')}. Review and click Save Profile.`
          : `Extracted ${(res.extracted_text || '').length.toLocaleString()} characters.`
      );
    } catch (err) {
      toast.error('CV parsing failed', err instanceof Error ? err.message : 'Could not parse CV');
    } finally {
      setParsingCv(false);
      if (cvImportInputRef.current) cvImportInputRef.current.value = '';
    }
  };

  // Dynamic list mutators
  const addExperience = () => {
    updateField('experience_json', [
      ...form.experience_json,
      { company: '', role: '', location: '', start_date: '', end_date: '', current: false, bullets: [''] },
    ]);
  };

  const updateExperience = (idx: number, patch: Partial<ExperienceItem>) => {
    const next = form.experience_json.map((item, i) => (i === idx ? { ...item, ...patch } : item));
    updateField('experience_json', next);
  };

  const removeExperience = (idx: number) => {
    updateField(
      'experience_json',
      form.experience_json.filter((_, i) => i !== idx)
    );
  };

  const addEducation = () => {
    updateField('education_json', [
      ...form.education_json,
      { institution: '', degree: '', field_of_study: '', start_date: '', end_date: '', gpa: '', highlights: '' },
    ]);
  };

  const updateEducation = (idx: number, patch: Partial<EducationItem>) => {
    updateField(
      'education_json',
      form.education_json.map((item, i) => (i === idx ? { ...item, ...patch } : item))
    );
  };

  const removeEducation = (idx: number) => {
    updateField(
      'education_json',
      form.education_json.filter((_, i) => i !== idx)
    );
  };

  const addProject = () => {
    updateField('projects_json', [
      ...form.projects_json,
      { name: '', url: '', tech_stack: '', description: '' },
    ]);
  };

  const updateProject = (idx: number, patch: Partial<ProjectItem>) => {
    updateField(
      'projects_json',
      form.projects_json.map((item, i) => (i === idx ? { ...item, ...patch } : item))
    );
  };

  const removeProject = (idx: number) => {
    updateField(
      'projects_json',
      form.projects_json.filter((_, i) => i !== idx)
    );
  };

  const addCertification = () => {
    updateField('certifications_json', [
      ...form.certifications_json,
      { name: '', issuer: '', date: '', credential_id: '', url: '' },
    ]);
  };

  const updateCertification = (idx: number, patch: Partial<CertificationItem>) => {
    updateField(
      'certifications_json',
      form.certifications_json.map((item, i) => (i === idx ? { ...item, ...patch } : item))
    );
  };

  const removeCertification = (idx: number) => {
    updateField(
      'certifications_json',
      form.certifications_json.filter((_, i) => i !== idx)
    );
  };

  const addLanguage = () => {
    updateField('languages_json', [
      ...form.languages_json,
      { language: '', proficiency: 'Fluent' },
    ]);
  };

  const updateLanguage = (idx: number, patch: Partial<LanguageItem>) => {
    updateField(
      'languages_json',
      form.languages_json.map((item, i) => (i === idx ? { ...item, ...patch } : item))
    );
  };

  const removeLanguage = (idx: number) => {
    updateField(
      'languages_json',
      form.languages_json.filter((_, i) => i !== idx)
    );
  };

  const customQa: CustomQAItem[] = Array.isArray(form.screening_answers_json.custom_qa)
    ? form.screening_answers_json.custom_qa
    : [];

  const addCustomQa = () => {
    updateScreening('custom_qa', [...customQa, { question: '', answer: '' }]);
  };

  const updateCustomQa = (idx: number, patch: Partial<CustomQAItem>) => {
    updateScreening(
      'custom_qa',
      customQa.map((item, i) => (i === idx ? { ...item, ...patch } : item))
    );
  };

  const removeCustomQa = (idx: number) => {
    updateScreening(
      'custom_qa',
      customQa.filter((_, i) => i !== idx)
    );
  };

  const toggleWorkMode = (mode: string) => {
    const exists = form.work_modes.includes(mode);
    updateField(
      'work_modes',
      exists ? form.work_modes.filter((m) => m !== mode) : [...form.work_modes, mode]
    );
  };

  return (
    <div className="space-y-5 pb-12">
      {/* Sticky Header + Save Bar */}
      <div className="sticky top-0 z-20 -mx-1 px-1 pt-1 pb-2 bg-slate-50/90 dark:bg-slate-950/90 backdrop-blur-md">
        <div className="card p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg sm:text-xl font-bold text-slate-900 dark:text-slate-100">
                Candidate Profile & Document Attachment Vault
              </h1>
              <span className="badge bg-indigo-100 dark:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300">
                <FolderArchive className="h-3 w-3" />
                {documents.length} Vault {documents.length === 1 ? 'File' : 'Files'}
              </span>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {SECTION_LINKS.map((s) => (
                <a
                  key={s.id}
                  href={`#${s.id}`}
                  className="rounded-md bg-slate-100 dark:bg-slate-800 hover:bg-indigo-100 dark:hover:bg-indigo-950/70 hover:text-indigo-700 dark:hover:text-indigo-300 px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:text-slate-300 transition"
                >
                  {s.label}
                </a>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {dirty && (
              <span className="badge bg-amber-100 dark:bg-amber-950/70 text-amber-700 dark:text-amber-300">
                Unsaved changes
              </span>
            )}
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSave()}
              className="btn-primary shadow-glow"
            >
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
              Save Profile Changes
            </button>
          </div>
        </div>
      </div>

      {/* (a) Quick Import Banner */}
      <div className="card p-5 border-indigo-200 dark:border-indigo-800/80 bg-gradient-to-r from-indigo-50/80 via-white to-violet-50/60 dark:from-indigo-950/40 dark:via-slate-900 dark:to-violet-950/30">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm shrink-0">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Quick Import: Auto-Parse Existing Master CV
              </h2>
              <p className="mt-0.5 text-xs sm:text-sm text-slate-600 dark:text-slate-400">
                Upload your existing PDF, DOCX, or TXT resume to automatically extract contact info, skills, experience, and education locally.
              </p>
              <label className="mt-2 inline-flex items-center gap-1.5 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={alsoSaveToVault}
                  onChange={(e) => setAlsoSaveToVault(e.target.checked)}
                  className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                Also store uploaded file in Master CV Vault as primary
              </label>
            </div>
          </div>

          <div className="shrink-0">
            <input
              ref={cvImportInputRef}
              type="file"
              accept=".pdf,.docx,.doc,.txt,.md"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void handleImportMasterCv(file);
              }}
            />
            <button
              type="button"
              disabled={parsingCv}
              onClick={() => cvImportInputRef.current?.click()}
              className="btn-primary w-full md:w-auto"
            >
              {parsingCv ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Parsing CV Locally...
                </>
              ) : (
                <>
                  <FileUp className="h-4 w-4" />
                  Import & Parse CV (PDF / DOCX)
                </>
              )}
            </button>
          </div>
        </div>

        {lastParsedInfo && (
          <div className="mt-3 pt-3 border-t border-indigo-200/70 dark:border-indigo-800/60 flex flex-wrap items-center gap-2 text-xs text-indigo-900 dark:text-indigo-200">
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            <span>
              Parsed <strong>{lastParsedInfo.filename}</strong> ({lastParsedInfo.chars.toLocaleString()} chars extracted).
            </span>
            {lastParsedInfo.fieldsUpdated.length > 0 && (
              <span className="text-indigo-700 dark:text-indigo-300">
                Updated: {lastParsedInfo.fieldsUpdated.join(', ')} — remember to click <strong>Save Profile Changes</strong>.
              </span>
            )}
          </div>
        )}
      </div>

      {/* (b) Personal & Identity / Contact Details */}
      <section id="sec-personal" className="card p-5 scroll-mt-28">
        <div className="flex items-center gap-2.5 mb-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-100 dark:bg-indigo-950/70 text-indigo-600 dark:text-indigo-400">
            <User className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              Personal, Contact & Target Job Preferences
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Used for ATS autofill, CV headers, and automatic job match scoring.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Full Name
            </label>
            <input
              type="text"
              value={form.full_name}
              onChange={(e) => updateField('full_name', e.target.value)}
              placeholder="Alex Morgan"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Email Address
            </label>
            <input
              type="email"
              value={form.email}
              onChange={(e) => updateField('email', e.target.value)}
              placeholder="alex@example.com"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Phone Number
            </label>
            <input
              type="tel"
              value={form.phone}
              onChange={(e) => updateField('phone', e.target.value)}
              placeholder="+1 (415) 555-0192"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Current Location
            </label>
            <input
              type="text"
              value={form.location}
              onChange={(e) => updateField('location', e.target.value)}
              placeholder="San Francisco, CA"
              className="input-field"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Professional Headline
            </label>
            <input
              type="text"
              value={form.headline}
              onChange={(e) => updateField('headline', e.target.value)}
              placeholder="Senior Full-Stack & AI Systems Engineer"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              LinkedIn URL
            </label>
            <input
              type="url"
              value={form.linkedin_url}
              onChange={(e) => updateField('linkedin_url', e.target.value)}
              placeholder="https://linkedin.com/in/..."
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              GitHub URL
            </label>
            <input
              type="url"
              value={form.github_url}
              onChange={(e) => updateField('github_url', e.target.value)}
              placeholder="https://github.com/..."
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Portfolio / Personal Website
            </label>
            <div className="grid grid-cols-2 gap-2">
              <input
                type="url"
                value={form.portfolio_url}
                onChange={(e) => updateField('portfolio_url', e.target.value)}
                placeholder="Portfolio URL"
                className="input-field"
              />
              <input
                type="url"
                value={form.website_url}
                onChange={(e) => updateField('website_url', e.target.value)}
                placeholder="Website URL"
                className="input-field"
              />
            </div>
          </div>
        </div>

        <div className="mt-4">
          <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
            Professional Summary
          </label>
          <textarea
            rows={3}
            value={form.summary}
            onChange={(e) => updateField('summary', e.target.value)}
            placeholder="Concise 3–4 sentence bio highlighting core domains, years of experience, and impact..."
            className="input-field"
          />
        </div>

        <div className="mt-5 pt-4 border-t border-slate-200 dark:border-slate-800 grid grid-cols-1 md:grid-cols-2 gap-4">
          <TagInput
            label="Target Job Titles"
            tags={form.target_titles}
            onChange={(v) => updateField('target_titles', v)}
            placeholder="Add target roles..."
            suggestions={['Software Engineer', 'AI Engineer', 'Full Stack Engineer', 'Staff Engineer']}
            compact
          />
          <TagInput
            label="Target Fields / Industries"
            tags={form.target_fields}
            onChange={(v) => updateField('target_fields', v)}
            placeholder="Add target industries..."
            suggestions={['Software Engineering', 'AI & ML', 'Developer Tools', 'FinTech']}
            compact
          />
          <TagInput
            label="Target Locations"
            tags={form.target_locations}
            onChange={(v) => updateField('target_locations', v)}
            placeholder="Add preferred locations..."
            suggestions={['Remote', 'United States', 'Europe', 'Canada']}
            compact
          />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Preferred Work Modes
              </label>
              <div className="flex flex-wrap gap-1.5">
                {['remote', 'hybrid', 'onsite'].map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => toggleWorkMode(m)}
                    className={`rounded-lg px-2.5 py-1.5 text-xs font-medium capitalize border transition ${
                      form.work_modes.includes(m)
                        ? 'bg-indigo-600 border-indigo-600 text-white'
                        : 'bg-white dark:bg-slate-950 border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    {m === 'onsite' ? 'On-site' : m}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-1.5">
                Min Salary & Currency
              </label>
              <div className="flex gap-1.5">
                <input
                  type="number"
                  value={form.min_salary ?? ''}
                  onChange={(e) =>
                    updateField('min_salary', e.target.value ? Number(e.target.value) : null)
                  }
                  placeholder="140000"
                  className="input-field py-1.5 text-xs flex-1"
                />
                <select
                  value={form.currency}
                  onChange={(e) => updateField('currency', e.target.value)}
                  className="input-field py-1.5 text-xs w-20"
                >
                  <option value="USD">USD</option>
                  <option value="EUR">EUR</option>
                  <option value="GBP">GBP</option>
                  <option value="CAD">CAD</option>
                </select>
              </div>
            </div>
          </div>
        </div>

        <DocumentAttachmentZone
          sectionKey="personal"
          category="identity"
          title="Personal & Identity Attachments"
          subtitle="Optional headshot, bio sheet, or personal identity supporting documents."
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>

      {/* (c) Master CV / Resume Files */}
      <section id="sec-cv" className="card p-5 scroll-mt-28">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-100 dark:bg-emerald-950/70 text-emerald-600 dark:text-emerald-400">
            <FileBadge2 className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              Master CV / Resume Files
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Store your primary and specialty master resumes. Local AI reads their extracted text as ground truth when tailoring.
            </p>
          </div>
        </div>

        <DocumentAttachmentZone
          sectionKey="cv"
          category="cv"
          title="Master CV / Resume Vault"
          subtitle="PDF, DOCX, TXT, or Markdown resumes — mark your main version as Primary."
          accept=".pdf,.doc,.docx,.txt,.md"
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>

      {/* (d) Letter of Introduction & Cover Letter Templates */}
      <section id="sec-intro" className="card p-5 scroll-mt-28">
        <div className="flex items-center gap-2.5 mb-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-100 dark:bg-violet-950/70 text-violet-600 dark:text-violet-400">
            <FileSignature className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              Letter of Introduction & Cover Letter Templates
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Customize your default voice & tone template, plus attach existing introduction letters or motivation letters.
            </p>
          </div>
        </div>

        <div>
          <div className="flex items-center justify-between mb-1.5">
            <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
              Default Letter of Introduction Template
            </label>
            <span className="text-[11px] font-mono text-slate-500 dark:text-slate-400">
              Variables: {'{{company}}'}, {'{{role}}'}, {'{{skills}}'}, {'{{full_name}}'}
            </span>
          </div>
          <textarea
            rows={6}
            value={form.default_intro_letter_template}
            onChange={(e) => updateField('default_intro_letter_template', e.target.value)}
            className="input-field font-sans text-sm leading-relaxed"
          />
        </div>

        <DocumentAttachmentZone
          sectionKey="intro_letter"
          category="intro_letter"
          title="Uploaded Letters of Introduction & Cover Letters"
          subtitle="Attach reference letters of introduction or reusable cover letter PDFs/DOCXs."
          accept=".pdf,.doc,.docx,.txt,.md"
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>

      {/* (e) Work Experience & Reference Letters */}
      <section id="sec-experience" className="card p-5 scroll-mt-28">
        <div className="flex items-center justify-between gap-2 mb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-100 dark:bg-sky-950/70 text-sky-600 dark:text-sky-400">
              <Briefcase className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Work Experience & Reference Letters
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Real experience entries and impact bullets (Local AI re-orders and emphasizes without inventing employers).
              </p>
            </div>
          </div>
          <button type="button" onClick={addExperience} className="btn-secondary text-xs">
            <Plus className="h-3.5 w-3.5" />
            Add Role
          </button>
        </div>

        <div className="space-y-4">
          {form.experience_json.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-6 text-center text-xs text-slate-500 dark:text-slate-400">
              No work experience entries yet. Import your CV above or click <strong>Add Role</strong>.
            </div>
          ) : (
            form.experience_json.map((exp, idx) => (
              <div
                key={idx}
                className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-4 space-y-3"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-indigo-600 dark:text-indigo-400">
                    Experience #{idx + 1}
                  </span>
                  <button
                    type="button"
                    onClick={() => removeExperience(idx)}
                    className="btn-ghost text-xs text-rose-600 dark:text-rose-400 px-2 py-1"
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Remove
                  </button>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
                  <input
                    type="text"
                    value={exp.role}
                    onChange={(e) => updateExperience(idx, { role: e.target.value })}
                    placeholder="Role / Job Title"
                    className="input-field text-xs"
                  />
                  <input
                    type="text"
                    value={exp.company}
                    onChange={(e) => updateExperience(idx, { company: e.target.value })}
                    placeholder="Company"
                    className="input-field text-xs"
                  />
                  <input
                    type="text"
                    value={exp.location || ''}
                    onChange={(e) => updateExperience(idx, { location: e.target.value })}
                    placeholder="Location (e.g. Remote)"
                    className="input-field text-xs"
                  />
                  <div className="grid grid-cols-2 gap-1.5">
                    <input
                      type="text"
                      value={exp.start_date || ''}
                      onChange={(e) => updateExperience(idx, { start_date: e.target.value })}
                      placeholder="Start (2022)"
                      className="input-field text-xs"
                    />
                    <input
                      type="text"
                      value={exp.end_date || ''}
                      onChange={(e) => updateExperience(idx, { end_date: e.target.value })}
                      placeholder="End (Present)"
                      className="input-field text-xs"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 dark:text-slate-400 mb-1">
                    Achievement Bullets (one bullet per line)
                  </label>
                  <textarea
                    rows={3}
                    value={(exp.bullets || []).join('\n')}
                    onChange={(e) =>
                      updateExperience(idx, {
                        bullets: e.target.value.split('\n'),
                      })
                    }
                    placeholder="Led migration to FastAPI + React cutting p95 latency by 42%..."
                    className="input-field text-xs leading-relaxed"
                  />
                </div>
              </div>
            ))
          )}
        </div>

        <DocumentAttachmentZone
          sectionKey="experience"
          category="reference"
          title="Reference Letters & Employment Proof Attachments"
          subtitle="Upload recommendation letters, manager references, or employment verification PDFs."
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>

      {/* (f) Education & Official Transcripts / Diplomas */}
      <section id="sec-education" className="card p-5 scroll-mt-28">
        <div className="flex items-center justify-between gap-2 mb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-100 dark:bg-amber-950/70 text-amber-600 dark:text-amber-400">
              <GraduationCap className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Education & Official Transcripts / Diplomas
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Academic degrees, GPAs, and transcript attachments automatically bundled when roles request them.
              </p>
            </div>
          </div>
          <button type="button" onClick={addEducation} className="btn-secondary text-xs">
            <Plus className="h-3.5 w-3.5" />
            Add Education
          </button>
        </div>

        <div className="space-y-3">
          {form.education_json.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-5 text-center text-xs text-slate-500 dark:text-slate-400">
              No education entries added yet.
            </div>
          ) : (
            form.education_json.map((edu, idx) => (
              <div
                key={idx}
                className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-4 space-y-3"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-amber-600 dark:text-amber-400">
                    Education #{idx + 1}
                  </span>
                  <button
                    type="button"
                    onClick={() => removeEducation(idx)}
                    className="btn-ghost text-xs text-rose-600 dark:text-rose-400 px-2 py-1"
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Remove
                  </button>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <input
                    type="text"
                    value={edu.institution}
                    onChange={(e) => updateEducation(idx, { institution: e.target.value })}
                    placeholder="University / Institution"
                    className="input-field text-xs"
                  />
                  <input
                    type="text"
                    value={edu.degree}
                    onChange={(e) => updateEducation(idx, { degree: e.target.value })}
                    placeholder="Degree (e.g. M.S., B.Sc.)"
                    className="input-field text-xs"
                  />
                  <input
                    type="text"
                    value={edu.field_of_study || ''}
                    onChange={(e) => updateEducation(idx, { field_of_study: e.target.value })}
                    placeholder="Field of Study (e.g. Computer Science)"
                    className="input-field text-xs"
                  />
                  <input
                    type="text"
                    value={edu.start_date || ''}
                    onChange={(e) => updateEducation(idx, { start_date: e.target.value })}
                    placeholder="Start Year"
                    className="input-field text-xs"
                  />
                  <input
                    type="text"
                    value={edu.end_date || ''}
                    onChange={(e) => updateEducation(idx, { end_date: e.target.value })}
                    placeholder="Graduation Year"
                    className="input-field text-xs"
                  />
                  <input
                    type="text"
                    value={edu.gpa || ''}
                    onChange={(e) => updateEducation(idx, { gpa: e.target.value })}
                    placeholder="GPA / Honors (optional)"
                    className="input-field text-xs"
                  />
                </div>
              </div>
            ))
          )}
        </div>

        <DocumentAttachmentZone
          sectionKey="education"
          category="transcript"
          title="Official Transcripts & Diploma Attachments"
          subtitle="Upload academic transcripts, degree certificates, or thesis abstracts."
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>

      {/* (g) Skills, Projects, Languages & Portfolio Attachments */}
      <section id="sec-portfolio" className="card p-5 scroll-mt-28">
        <div className="flex items-center gap-2.5 mb-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-fuchsia-100 dark:bg-fuchsia-950/70 text-fuchsia-600 dark:text-fuchsia-400">
            <Code2 className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              Skills, Projects, Languages & Portfolio Attachments
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Technical stack, standout projects, spoken languages, and downloadable portfolio PDFs/work samples.
            </p>
          </div>
        </div>

        <TagInput
          label="Core Skills & Technologies"
          tags={form.skills_json}
          onChange={(v) => updateField('skills_json', v)}
          placeholder="Add skills (Enter or comma)..."
          suggestions={['Python', 'TypeScript', 'React', 'FastAPI', 'PostgreSQL', 'PyTorch', 'Docker', 'AWS']}
        />

        {/* Projects */}
        <div className="mt-5">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Featured Projects
            </h3>
            <button type="button" onClick={addProject} className="btn-secondary text-xs py-1 px-2.5">
              <Plus className="h-3.5 w-3.5" /> Add Project
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {form.projects_json.map((proj, idx) => (
              <div
                key={idx}
                className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-3.5 space-y-2.5"
              >
                <div className="flex items-center justify-between">
                  <input
                    type="text"
                    value={proj.name}
                    onChange={(e) => updateProject(idx, { name: e.target.value })}
                    placeholder="Project Name"
                    className="input-field text-xs font-semibold py-1.5 mr-2"
                  />
                  <button
                    type="button"
                    onClick={() => removeProject(idx)}
                    className="btn-ghost text-rose-500 p-1"
                    aria-label="Remove project"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={proj.tech_stack || ''}
                    onChange={(e) => updateProject(idx, { tech_stack: e.target.value })}
                    placeholder="Tech stack"
                    className="input-field text-xs py-1.5"
                  />
                  <input
                    type="url"
                    value={proj.url || ''}
                    onChange={(e) => updateProject(idx, { url: e.target.value })}
                    placeholder="Repo / Live URL"
                    className="input-field text-xs py-1.5"
                  />
                </div>
                <textarea
                  rows={2}
                  value={proj.description}
                  onChange={(e) => updateProject(idx, { description: e.target.value })}
                  placeholder="Brief description & measurable outcomes..."
                  className="input-field text-xs"
                />
              </div>
            ))}
          </div>
        </div>

        {/* Languages */}
        <div className="mt-5">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Spoken Languages
            </h3>
            <button type="button" onClick={addLanguage} className="btn-secondary text-xs py-1 px-2.5">
              <Plus className="h-3.5 w-3.5" /> Add Language
            </button>
          </div>
          {form.languages_json.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5">
              {form.languages_json.map((lang, idx) => (
                <div key={idx} className="flex items-center gap-1.5">
                  <input
                    type="text"
                    value={lang.language}
                    onChange={(e) => updateLanguage(idx, { language: e.target.value })}
                    placeholder="Language (e.g. English)"
                    className="input-field text-xs py-1.5"
                  />
                  <select
                    value={lang.proficiency}
                    onChange={(e) => updateLanguage(idx, { proficiency: e.target.value })}
                    className="input-field text-xs py-1.5 w-32"
                  >
                    <option value="Native">Native</option>
                    <option value="Fluent">Fluent</option>
                    <option value="Professional">Professional</option>
                    <option value="Conversational">Conversational</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => removeLanguage(idx)}
                    className="btn-ghost p-1 text-rose-500"
                    aria-label="Remove language"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <DocumentAttachmentZone
          sectionKey="portfolio"
          category="portfolio"
          title="Portfolio PDFs, Case Studies & Work Samples"
          subtitle="Attach design/engineering portfolio decks, architecture samples, or writing samples."
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>

      {/* (h) Certifications & Licenses */}
      <section id="sec-certs" className="card p-5 scroll-mt-28">
        <div className="flex items-center justify-between gap-2 mb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-100 dark:bg-teal-950/70 text-teal-600 dark:text-teal-400">
              <Award className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
                Certifications & Licenses
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Cloud, security, engineering, or professional credentials plus certificate PDFs.
              </p>
            </div>
          </div>
          <button type="button" onClick={addCertification} className="btn-secondary text-xs">
            <Plus className="h-3.5 w-3.5" /> Add Certification
          </button>
        </div>

        <div className="space-y-2.5">
          {form.certifications_json.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 p-5 text-center text-xs text-slate-500 dark:text-slate-400">
              No certifications listed yet.
            </div>
          ) : (
            form.certifications_json.map((cert, idx) => (
              <div
                key={idx}
                className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-3"
              >
                <input
                  type="text"
                  value={cert.name}
                  onChange={(e) => updateCertification(idx, { name: e.target.value })}
                  placeholder="Certification Name"
                  className="input-field text-xs py-1.5 md:col-span-4"
                />
                <input
                  type="text"
                  value={cert.issuer}
                  onChange={(e) => updateCertification(idx, { issuer: e.target.value })}
                  placeholder="Issuing Organization"
                  className="input-field text-xs py-1.5 md:col-span-3"
                />
                <input
                  type="text"
                  value={cert.date || ''}
                  onChange={(e) => updateCertification(idx, { date: e.target.value })}
                  placeholder="Date (2025)"
                  className="input-field text-xs py-1.5 md:col-span-2"
                />
                <input
                  type="text"
                  value={cert.credential_id || ''}
                  onChange={(e) => updateCertification(idx, { credential_id: e.target.value })}
                  placeholder="Credential ID"
                  className="input-field text-xs py-1.5 md:col-span-2"
                />
                <div className="md:col-span-1 flex justify-end">
                  <button
                    type="button"
                    onClick={() => removeCertification(idx)}
                    className="btn-ghost p-1 text-rose-500"
                    aria-label="Remove certification"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <DocumentAttachmentZone
          sectionKey="certifications"
          category="certification"
          title="Certification & License Files"
          subtitle="Upload verified certificate PDFs, badges, or professional licenses."
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>

      {/* (i) Work Authorization & Standard Screening Q&A Bank */}
      <section id="sec-auth" className="card p-5 scroll-mt-28">
        <div className="flex items-center gap-2.5 mb-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-rose-100 dark:bg-rose-950/70 text-rose-600 dark:text-rose-400">
            <ShieldCheck className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">
              Work Authorization & Standard Screening Q&A Bank
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Pre-answered screening questions used by Local AI & Browser Copilot to autofill ATS questionnaires accurately.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Work Authorization Status
            </label>
            <input
              type="text"
              value={String(form.screening_answers_json.work_authorization || '')}
              onChange={(e) => updateScreening('work_authorization', e.target.value)}
              placeholder="e.g., Authorized to work in US / EU"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Requires Visa Sponsorship?
            </label>
            <select
              value={String(form.screening_answers_json.requires_sponsorship || 'No')}
              onChange={(e) => updateScreening('requires_sponsorship', e.target.value)}
              className="input-field"
            >
              <option value="No">No</option>
              <option value="Yes">Yes</option>
              <option value="Future sponsorship required">Future sponsorship required</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Open to Relocation?
            </label>
            <input
              type="text"
              value={String(form.screening_answers_json.open_to_relocation || '')}
              onChange={(e) => updateScreening('open_to_relocation', e.target.value)}
              placeholder="e.g., Yes / Remote preferred"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Notice Period / Earliest Start
            </label>
            <input
              type="text"
              value={String(form.screening_answers_json.notice_period || '')}
              onChange={(e) => updateScreening('notice_period', e.target.value)}
              placeholder="e.g., 2 weeks / Immediate"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Salary Expectations
            </label>
            <input
              type="text"
              value={String(form.screening_answers_json.salary_expectations || '')}
              onChange={(e) => updateScreening('salary_expectations', e.target.value)}
              placeholder="e.g., $150,000 - $180,000 base"
              className="input-field"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Years of Professional Experience
            </label>
            <input
              type="text"
              value={String(form.screening_answers_json.years_of_experience || '')}
              onChange={(e) => updateScreening('years_of_experience', e.target.value)}
              placeholder="e.g., 6+ years"
              className="input-field"
            />
          </div>
        </div>

        <div className="mt-4">
          <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
            Voluntary EEO / Demographic Preference Note (optional)
          </label>
          <input
            type="text"
            value={String(form.screening_answers_json.eeo_note || '')}
            onChange={(e) => updateScreening('eeo_note', e.target.value)}
            placeholder="e.g., Prefer not to answer / Self-identify as..."
            className="input-field"
          />
        </div>

        {/* Custom Q&A Bank */}
        <div className="mt-5">
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
              <HelpCircle className="h-3.5 w-3.5" />
              Custom Screening Q&A Pairs
            </h3>
            <button type="button" onClick={addCustomQa} className="btn-secondary text-xs py-1 px-2.5">
              <Plus className="h-3.5 w-3.5" /> Add Q&A Pair
            </button>
          </div>
          <div className="space-y-2.5">
            {customQa.map((qa, idx) => (
              <div
                key={idx}
                className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40 p-3 space-y-2"
              >
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={qa.question}
                    onChange={(e) => updateCustomQa(idx, { question: e.target.value })}
                    placeholder="Question (e.g., Describe a challenging system you scaled)"
                    className="input-field text-xs py-1.5 flex-1 font-medium"
                  />
                  <button
                    type="button"
                    onClick={() => removeCustomQa(idx)}
                    className="btn-ghost p-1 text-rose-500"
                    aria-label="Delete Q&A"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
                <textarea
                  rows={2}
                  value={qa.answer}
                  onChange={(e) => updateCustomQa(idx, { answer: e.target.value })}
                  placeholder="Your reusable answer..."
                  className="input-field text-xs"
                />
              </div>
            ))}
          </div>
        </div>

        <DocumentAttachmentZone
          sectionKey="work_authorization"
          category="work_authorization"
          title="Work Permit, Visa & Authorization Attachments"
          subtitle="Attach work permit documentation, EAD, or authorization letters stored strictly locally."
          documents={documents}
          onRefresh={onRefreshDocuments}
        />
      </section>
    </div>
  );
};
