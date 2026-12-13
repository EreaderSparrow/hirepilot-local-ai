import React, { useState } from 'react';
import { ClipboardPaste, Loader2, Sparkles, X } from 'lucide-react';
import { api } from '../api/client';
import type { JobPosting } from '../types/api';
import { useToast } from './Toast';

interface ClipJobModalProps {
  open: boolean;
  onClose: () => void;
  onClipped: (job: JobPosting, openStudioAppId?: number) => void;
}

export const ClipJobModal: React.FC<ClipJobModalProps> = ({ open, onClose, onClipped }) => {
  const toast = useToast();
  const [title, setTitle] = useState('');
  const [company, setCompany] = useState('');
  const [location, setLocation] = useState('');
  const [url, setUrl] = useState('');
  const [applyUrl, setApplyUrl] = useState('');
  const [source, setSource] = useState('linkedin');
  const [workMode, setWorkMode] = useState('remote');
  const [employmentType, setEmploymentType] = useState('full-time');
  const [descriptionText, setDescriptionText] = useState('');
  const [submitting, setSubmitting] = useState<'clip' | 'tailor' | null>(null);

  if (!open) return null;

  const resetForm = () => {
    setTitle('');
    setCompany('');
    setLocation('');
    setUrl('');
    setApplyUrl('');
    setDescriptionText('');
    setSource('linkedin');
    setWorkMode('remote');
    setEmploymentType('full-time');
  };

  const handleSubmit = async (alsoTailor: boolean) => {
    if (!title.trim() || !company.trim()) {
      toast.warning('Missing required fields', 'Please provide at least the Job Title and Company.');
      return;
    }

    setSubmitting(alsoTailor ? 'tailor' : 'clip');
    try {
      const clipped = await api.clipJob({
        title: title.trim(),
        company: company.trim(),
        location: location.trim() || 'Remote',
        url: url.trim() || applyUrl.trim(),
        apply_url: applyUrl.trim() || url.trim(),
        description_text: descriptionText.trim(),
        source,
        work_mode: workMode,
        employment_type: employmentType,
      });

      if (alsoTailor) {
        const tailored = await api.tailorJob(clipped.id);
        toast.success(
          `Clipped & tailored for ${clipped.company}`,
          tailored.ai_used
            ? `Tailored with ${tailored.model_used}`
            : 'Tailored with offline smart template engine'
        );
        resetForm();
        onClipped(clipped, tailored.application.id);
      } else {
        toast.success(`Clipped "${clipped.title}" at ${clipped.company}`);
        resetForm();
        onClipped(clipped);
      }
      onClose();
    } catch (err) {
      toast.error('Clip failed', err instanceof Error ? err.message : 'Unable to clip job');
    } finally {
      setSubmitting(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4">
      <div className="card w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-100 dark:bg-indigo-950/80 text-indigo-600 dark:text-indigo-400">
              <ClipboardPaste className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                Clip / Paste Job Listing
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Import any posting from LinkedIn, Indeed, Workday, or a company careers page.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="btn-ghost p-1.5"
            aria-label="Close modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="overflow-y-auto p-5 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Job Title *
              </label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g., Senior Full-Stack Engineer"
                className="input-field"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Company *
              </label>
              <input
                type="text"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                placeholder="e.g., Anthropic"
                className="input-field"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Location
              </label>
              <input
                type="text"
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="e.g., San Francisco, CA or Remote"
                className="input-field"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Source Platform
              </label>
              <select
                value={source}
                onChange={(e) => setSource(e.target.value)}
                className="input-field"
              >
                <option value="linkedin">LinkedIn</option>
                <option value="indeed">Indeed</option>
                <option value="greenhouse">Greenhouse</option>
                <option value="lever">Lever</option>
                <option value="ashby">Ashby</option>
                <option value="workday">Workday</option>
                <option value="company_site">Company Career Page</option>
                <option value="manual">Manual Paste</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Work Mode
              </label>
              <select
                value={workMode}
                onChange={(e) => setWorkMode(e.target.value)}
                className="input-field"
              >
                <option value="remote">Remote</option>
                <option value="hybrid">Hybrid</option>
                <option value="onsite">On-site</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Employment Type
              </label>
              <select
                value={employmentType}
                onChange={(e) => setEmploymentType(e.target.value)}
                className="input-field"
              >
                <option value="full-time">Full-time</option>
                <option value="part-time">Part-time</option>
                <option value="contract">Contract</option>
                <option value="internship">Internship</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Job Listing URL
              </label>
              <input
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://www.linkedin.com/jobs/view/..."
                className="input-field"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
                Direct Apply URL (optional)
              </label>
              <input
                type="url"
                value={applyUrl}
                onChange={(e) => setApplyUrl(e.target.value)}
                placeholder="https://boards.greenhouse.io/..."
                className="input-field"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 dark:text-slate-300 mb-1">
              Full Job Description & Requirements
            </label>
            <textarea
              rows={7}
              value={descriptionText}
              onChange={(e) => setDescriptionText(e.target.value)}
              placeholder="Paste the full job description, responsibilities, qualifications, and any required attachments (e.g. cover letter, transcript, portfolio)..."
              className="input-field font-sans text-xs leading-relaxed"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2.5 border-t border-slate-200 dark:border-slate-800 px-5 py-3.5 bg-slate-50/70 dark:bg-slate-900/60">
          <button type="button" onClick={onClose} className="btn-secondary" disabled={Boolean(submitting)}>
            Cancel
          </button>
          <button
            type="button"
            disabled={Boolean(submitting)}
            onClick={() => void handleSubmit(false)}
            className="btn-secondary"
          >
            {submitting === 'clip' ? <Loader2 className="h-4 w-4 animate-spin" /> : <ClipboardPaste className="h-4 w-4" />}
            Save Job Only
          </button>
          <button
            type="button"
            disabled={Boolean(submitting)}
            onClick={() => void handleSubmit(true)}
            className="btn-primary"
          >
            {submitting === 'tailor' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            Clip & Tailor CV + Intro Letter
          </button>
        </div>
      </div>
    </div>
  );
};
