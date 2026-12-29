import React, { useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  KeyRound,
  Loader2,
  MapPin,
  Navigation,
  Plus,
  Search,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { useToast } from './Toast';
import type {
  ExternalKeysConfig,
  LocationSuggestion,
  StructuredLocationFilter,
} from '../types/api';

interface StructuredLocationPickerProps {
  draftLocation: StructuredLocationFilter;
  onDraftChange: (next: StructuredLocationFilter) => void;
  pinnedLocations: StructuredLocationFilter[];
  onPinnedChange: (next: StructuredLocationFilter[]) => void;
  includeCountryRemote: boolean;
  onIncludeCountryRemoteChange: (val: boolean) => void;
  keysConfig: ExternalKeysConfig | null;
  onKeysConfigUpdated: (cfg: ExternalKeysConfig) => void;
}

const COUNTRIES = [
  { code: 'CA', name: 'Canada' },
  { code: 'US', name: 'United States' },
  { code: 'FR', name: 'France' },
  { code: 'GB', name: 'United Kingdom' },
  { code: 'DE', name: 'Germany' },
  { code: 'AU', name: 'Australia' },
  { code: 'CH', name: 'Switzerland' },
  { code: '', name: 'Anywhere / Worldwide' },
];

const CANADIAN_PROVINCES = [
  { code: 'QC', name: 'Québec' },
  { code: 'ON', name: 'Ontario' },
  { code: 'BC', name: 'British Columbia' },
  { code: 'AB', name: 'Alberta' },
  { code: 'MB', name: 'Manitoba' },
  { code: 'SK', name: 'Saskatchewan' },
  { code: 'NS', name: 'Nova Scotia' },
  { code: 'NB', name: 'New Brunswick' },
  { code: 'NL', name: 'Newfoundland and Labrador' },
  { code: 'PE', name: 'Prince Edward Island' },
  { code: 'NT', name: 'Northwest Territories' },
  { code: 'YT', name: 'Yukon' },
  { code: 'NU', name: 'Nunavut' },
];

const US_STATES = [
  { code: 'NY', name: 'New York' },
  { code: 'CA', name: 'California' },
  { code: 'WA', name: 'Washington' },
  { code: 'MA', name: 'Massachusetts' },
  { code: 'TX', name: 'Texas' },
  { code: 'IL', name: 'Illinois' },
  { code: 'FL', name: 'Florida' },
  { code: 'CO', name: 'Colorado' },
  { code: 'GA', name: 'Georgia' },
  { code: 'VA', name: 'Virginia' },
  { code: 'PA', name: 'Pennsylvania' },
  { code: 'NJ', name: 'New Jersey' },
  { code: 'NC', name: 'North Carolina' },
  { code: 'MI', name: 'Michigan' },
  { code: 'DC', name: 'District of Columbia' },
];

const QUICK_CITIES_BY_PROVINCE: Record<string, string[]> = {
  QC: ['Montréal', 'Laval', 'Longueuil', 'Brossard', 'Québec', 'Gatineau', 'Sherbrooke', 'Saint-Laurent'],
  ON: ['Toronto', 'Ottawa', 'Waterloo', 'Mississauga', 'Markham'],
  BC: ['Vancouver', 'Victoria', 'Burnaby', 'Richmond'],
  AB: ['Calgary', 'Edmonton'],
};

const CANADIAN_FSA_QUICK_MAP: Record<string, { city: string; province_code: string; province_state: string }> = {
  H1: { city: 'Montréal', province_code: 'QC', province_state: 'Québec' },
  H2: { city: 'Montréal', province_code: 'QC', province_state: 'Québec' },
  H3: { city: 'Montréal', province_code: 'QC', province_state: 'Québec' },
  H4: { city: 'Montréal', province_code: 'QC', province_state: 'Québec' },
  H5: { city: 'Montréal', province_code: 'QC', province_state: 'Québec' },
  H7: { city: 'Laval', province_code: 'QC', province_state: 'Québec' },
  H8: { city: 'Montréal', province_code: 'QC', province_state: 'Québec' },
  H9: { city: 'Montréal', province_code: 'QC', province_state: 'Québec' },
  J4: { city: 'Longueuil', province_code: 'QC', province_state: 'Québec' },
  G1: { city: 'Québec', province_code: 'QC', province_state: 'Québec' },
  G2: { city: 'Québec', province_code: 'QC', province_state: 'Québec' },
  J8: { city: 'Gatineau', province_code: 'QC', province_state: 'Québec' },
  J1: { city: 'Sherbrooke', province_code: 'QC', province_state: 'Québec' },
  M4: { city: 'Toronto', province_code: 'ON', province_state: 'Ontario' },
  M5: { city: 'Toronto', province_code: 'ON', province_state: 'Ontario' },
  K1: { city: 'Ottawa', province_code: 'ON', province_state: 'Ontario' },
  V5: { city: 'Vancouver', province_code: 'BC', province_state: 'British Columbia' },
  V6: { city: 'Vancouver', province_code: 'BC', province_state: 'British Columbia' },
};

const RADIUS_OPTIONS = [
  { value: 0, label: 'Exact city' },
  { value: 15, label: '+15 km' },
  { value: 25, label: '+25 km (Greater Metro)' },
  { value: 50, label: '+50 km' },
  { value: 100, label: '+100 km' },
];

export function formatStructuredLocationLabel(loc: StructuredLocationFilter): string {
  const parts: string[] = [];
  if (loc.city?.trim()) parts.push(loc.city.trim());
  const prov = loc.province_code?.trim() || loc.province_state?.trim();
  if (prov) parts.push(prov);
  if (loc.postal_code?.trim()) parts.push(loc.postal_code.trim().toUpperCase());
  if (loc.country?.trim()) parts.push(loc.country.trim());
  return parts.join(', ');
}

export const StructuredLocationPicker: React.FC<StructuredLocationPickerProps> = ({
  draftLocation,
  onDraftChange,
  pinnedLocations,
  onPinnedChange,
  includeCountryRemote,
  onIncludeCountryRemoteChange,
  keysConfig,
  onKeysConfigUpdated,
}) => {
  const toast = useToast();
  const [autocompleteQuery, setAutocompleteQuery] = useState('');
  const [suggestions, setSuggestions] = useState<LocationSuggestion[]>([]);
  const [loadingSuggestions, setLoadingSuggestions] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [showGoogleKeyPanel, setShowGoogleKeyPanel] = useState(false);
  const [googleMapsKeyInput, setGoogleMapsKeyInput] = useState('');
  const [savingKey, setSavingKey] = useState(false);

  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const handleOutsideClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, []);

  useEffect(() => {
    const q = autocompleteQuery.trim();
    if (q.length < 2) {
      setSuggestions([]);
      setDropdownOpen(false);
      return;
    }

    const timer = window.setTimeout(async () => {
      setLoadingSuggestions(true);
      try {
        const res = await api.autocompleteLocations({
          q,
          country: draftLocation.country_code || undefined,
          limit: 7,
        });
        setSuggestions(res.suggestions || []);
        setDropdownOpen((res.suggestions || []).length > 0);
        setActiveIndex(-1);
      } catch {
        setSuggestions([]);
      } finally {
        setLoadingSuggestions(false);
      }
    }, 220);

    return () => window.clearTimeout(timer);
  }, [autocompleteQuery, draftLocation.country_code]);

  const applySuggestion = (s: LocationSuggestion) => {
    const nextLoc: StructuredLocationFilter = {
      street_address: s.street_address || '',
      city: s.city || draftLocation.city,
      province_state: s.province_state || '',
      province_code: s.province_code || '',
      country: s.country || (s.country_code === 'CA' ? 'Canada' : draftLocation.country),
      country_code: s.country_code || draftLocation.country_code,
      postal_code: s.postal_code || '',
      radius_km: draftLocation.radius_km ?? 25,
      latitude: s.latitude,
      longitude: s.longitude,
      label: s.label,
    };
    onDraftChange(nextLoc);
    setAutocompleteQuery(s.label);
    setDropdownOpen(false);
  };

  const handleCountryChange = (code: string) => {
    const found = COUNTRIES.find((c) => c.code === code);
    const countryName = found ? (code === '' ? '' : found.name) : code;
    const defaultProv = code === 'CA' ? { province_code: 'QC', province_state: 'Québec' } : { province_code: '', province_state: '' };
    onDraftChange({
      ...draftLocation,
      country_code: code,
      country: countryName,
      ...defaultProv,
      city: code === 'CA' && !draftLocation.city ? 'Montréal' : '',
      postal_code: '',
    });
  };

  const handleProvinceChange = (provCodeOrName: string) => {
    if (draftLocation.country_code === 'CA') {
      const p = CANADIAN_PROVINCES.find((x) => x.code === provCodeOrName);
      onDraftChange({
        ...draftLocation,
        province_code: p ? p.code : '',
        province_state: p ? p.name : provCodeOrName,
      });
    } else if (draftLocation.country_code === 'US') {
      const s = US_STATES.find((x) => x.code === provCodeOrName);
      onDraftChange({
        ...draftLocation,
        province_code: s ? s.code : '',
        province_state: s ? s.name : provCodeOrName,
      });
    } else {
      onDraftChange({
        ...draftLocation,
        province_code: '',
        province_state: provCodeOrName,
      });
    }
  };

  const handlePostalChange = (rawVal: string) => {
    let formatted = rawVal.toUpperCase();
    const compact = formatted.replace(/[^A-Z0-9]/g, '');
    if (compact.length === 6 && /^[A-Z]\d[A-Z]\d[A-Z]\d$/.test(compact)) {
      formatted = `${compact.slice(0, 3)} ${compact.slice(3)}`;
    }
    let nextDraft: StructuredLocationFilter = {
      ...draftLocation,
      postal_code: formatted,
    };

    // Instant Canadian FSA auto-fill for City & Province
    if (compact.length >= 2 && /^[A-Z]\d/.test(compact)) {
      const hint = CANADIAN_FSA_QUICK_MAP[compact.slice(0, 2)];
      if (hint) {
        nextDraft = {
          ...nextDraft,
          country: 'Canada',
          country_code: 'CA',
          province_code: hint.province_code,
          province_state: hint.province_state,
          city: nextDraft.city || hint.city,
        };
      }
    }
    onDraftChange(nextDraft);
  };

  const handlePinCurrentLocation = () => {
    const label = formatStructuredLocationLabel(draftLocation);
    if (!label) return;
    const exists = pinnedLocations.some(
      (p) => formatStructuredLocationLabel(p).toLowerCase() === label.toLowerCase()
    );
    if (!exists) {
      onPinnedChange([...pinnedLocations, { ...draftLocation, label }]);
    }
  };

  const handleSaveGoogleMapsKey = async () => {
    setSavingKey(true);
    try {
      const updated = await api.updateLocationsConfig({
        google_maps_api_key: googleMapsKeyInput.trim(),
      });
      onKeysConfigUpdated(updated);
      setGoogleMapsKeyInput('');
      setShowGoogleKeyPanel(false);
      toast.success(
        updated.has_google_maps_key ? 'Google Maps Places API connected' : 'Switched to Canada/OSM Hybrid Geocoder',
        updated.has_google_maps_key
          ? 'Address & postal code suggestions now query Google Maps Places directly.'
          : 'Using live Government of Canada + OpenStreetMap geocoding.'
      );
    } catch (err) {
      toast.error('Could not save Google Maps key', err instanceof Error ? err.message : 'Error');
    } finally {
      setSavingKey(false);
    }
  };

  const activeDraftLabel = formatStructuredLocationLabel(draftLocation);
  const quickCities =
    draftLocation.country_code === 'CA'
      ? QUICK_CITIES_BY_PROVINCE[draftLocation.province_code] || ['Montréal', 'Toronto', 'Vancouver', 'Ottawa']
      : [];

  return (
    <div
      ref={containerRef}
      className="rounded-xl border border-indigo-200/80 dark:border-indigo-900/60 bg-indigo-50/35 dark:bg-slate-950/60 p-3 space-y-3"
    >
      {/* Header + Google Maps Connection Status */}
      <div className="flex items-center justify-between gap-2">
        <label className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-700 dark:text-slate-200">
          <MapPin className="h-3.5 w-3.5 text-indigo-500" />
          Target Location & Address
        </label>
        <button
          type="button"
          onClick={() => setShowGoogleKeyPanel((v) => !v)}
          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold border transition ${
            keysConfig?.has_google_maps_key
              ? 'bg-emerald-50 dark:bg-emerald-950/60 border-emerald-300 dark:border-emerald-800 text-emerald-700 dark:text-emerald-300'
              : 'bg-white dark:bg-slate-900 border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-indigo-400'
          }`}
          title="Configure Google Maps Places API key for address autocomplete"
        >
          {keysConfig?.has_google_maps_key ? (
            <>
              <CheckCircle2 className="h-2.5 w-2.5 text-emerald-500" />
              Google Maps Active
            </>
          ) : (
            <>
              <KeyRound className="h-2.5 w-2.5 text-indigo-500" />
              CA/OSM Live · Google Maps Key
            </>
          )}
        </button>
      </div>

      {/* Collapsible Google Maps API Key Input */}
      {showGoogleKeyPanel && (
        <div className="rounded-lg border border-indigo-200 dark:border-indigo-800 bg-white dark:bg-slate-900 p-2.5 space-y-2 text-xs">
          <div className="font-semibold text-slate-800 dark:text-slate-200 flex items-center justify-between">
            <span>Google Maps Places API Key</span>
            <button
              type="button"
              onClick={() => setShowGoogleKeyPanel(false)}
              className="text-slate-400 hover:text-slate-600"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            Paste a Google Maps API key (with Places API enabled) for official Google address autocomplete, or leave empty to use the built-in Gov. of Canada + OpenStreetMap live geocoder.
          </p>
          <div className="flex gap-1.5">
            <input
              type="password"
              value={googleMapsKeyInput}
              onChange={(e) => setGoogleMapsKeyInput(e.target.value)}
              placeholder={
                keysConfig?.has_google_maps_key
                  ? '•••••••••••• (leave empty & save to disconnect)'
                  : 'AIzaSy...'
              }
              className="input-field text-xs py-1 flex-1 font-mono"
            />
            <button
              type="button"
              disabled={savingKey}
              onClick={() => void handleSaveGoogleMapsKey()}
              className="btn-primary text-xs py-1 px-2.5"
            >
              {savingKey ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Save'}
            </button>
          </div>
        </div>
      )}

      {/* Live Address / City / Postal Code Autocomplete Input */}
      <div className="relative">
        <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-2.5" />
        <input
          type="text"
          value={autocompleteQuery}
          onChange={(e) => setAutocompleteQuery(e.target.value)}
          onFocus={() => suggestions.length > 0 && setDropdownOpen(true)}
          onKeyDown={(e) => {
            if (!dropdownOpen || suggestions.length === 0) return;
            if (e.key === 'ArrowDown') {
              e.preventDefault();
              setActiveIndex((prev) => (prev + 1) % suggestions.length);
            } else if (e.key === 'ArrowUp') {
              e.preventDefault();
              setActiveIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1));
            } else if (e.key === 'Enter' && activeIndex >= 0) {
              e.preventDefault();
              applySuggestion(suggestions[activeIndex]);
            } else if (e.key === 'Escape') {
              setDropdownOpen(false);
            }
          }}
          placeholder="Autocomplete address, city, or postal code (e.g. Montréal, H3B 4W5)..."
          className="input-field pl-8 pr-8 py-1.5 text-xs"
        />
        {loadingSuggestions ? (
          <Loader2 className="h-3.5 w-3.5 text-indigo-500 animate-spin absolute right-2.5 top-2.5" />
        ) : autocompleteQuery ? (
          <button
            type="button"
            onClick={() => {
              setAutocompleteQuery('');
              setSuggestions([]);
              setDropdownOpen(false);
            }}
            className="text-slate-400 hover:text-slate-600 absolute right-2.5 top-2.5"
            aria-label="Clear address search"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        ) : null}

        {dropdownOpen && suggestions.length > 0 && (
          <div className="absolute z-30 mt-1 w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl max-h-60 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
            {suggestions.map((item, idx) => (
              <button
                key={`${item.place_id}-${idx}`}
                type="button"
                onClick={() => applySuggestion(item)}
                className={`w-full text-left px-3 py-2 text-xs flex items-start gap-2 transition ${
                  idx === activeIndex
                    ? 'bg-indigo-50 dark:bg-indigo-950/60 text-indigo-900 dark:text-indigo-200'
                    : 'hover:bg-slate-50 dark:hover:bg-slate-800/60 text-slate-700 dark:text-slate-200'
                }`}
              >
                <Navigation className="h-3.5 w-3.5 text-indigo-500 shrink-0 mt-0.5" />
                <div className="min-w-0 flex-1">
                  <div className="font-medium truncate">{item.label}</div>
                  <div className="text-[10px] text-slate-500 dark:text-slate-400 flex items-center gap-2">
                    {item.postal_code && <span className="font-mono">{item.postal_code}</span>}
                    <span>
                      {item.provider === 'google_maps'
                        ? 'Google Maps'
                        : item.provider === 'canada_gov_geocoder'
                          ? 'Gov. of Canada Geocoder'
                          : 'OpenStreetMap'}
                    </span>
                  </div>
                </div>
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Structured Country + Province/State Grid */}
      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="block text-[11px] font-medium text-slate-600 dark:text-slate-400 mb-1">
            Country
          </label>
          <select
            value={draftLocation.country_code}
            onChange={(e) => handleCountryChange(e.target.value)}
            className="input-field py-1.5 text-xs"
            aria-label="Country"
          >
            {COUNTRIES.map((c) => (
              <option key={c.code || 'any'} value={c.code}>
                {c.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-[11px] font-medium text-slate-600 dark:text-slate-400 mb-1">
            {draftLocation.country_code === 'CA'
              ? 'Province / Territory'
              : draftLocation.country_code === 'US'
                ? 'State'
                : 'Province / State / Region'}
          </label>
          {draftLocation.country_code === 'CA' ? (
            <select
              value={draftLocation.province_code}
              onChange={(e) => handleProvinceChange(e.target.value)}
              className="input-field py-1.5 text-xs"
              aria-label="Province"
            >
              <option value="">All Canada</option>
              {CANADIAN_PROVINCES.map((p) => (
                <option key={p.code} value={p.code}>
                  {p.name} ({p.code})
                </option>
              ))}
            </select>
          ) : draftLocation.country_code === 'US' ? (
            <select
              value={draftLocation.province_code}
              onChange={(e) => handleProvinceChange(e.target.value)}
              className="input-field py-1.5 text-xs"
              aria-label="State"
            >
              <option value="">All States</option>
              {US_STATES.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name} ({s.code})
                </option>
              ))}
            </select>
          ) : (
            <input
              type="text"
              value={draftLocation.province_state}
              onChange={(e) => handleProvinceChange(e.target.value)}
              placeholder="Region / State"
              className="input-field py-1.5 text-xs"
            />
          )}
        </div>
      </div>

      {/* Structured City + Postal Code / ZIP + Radius Grid */}
      <div className="grid grid-cols-12 gap-2">
        <div className="col-span-5">
          <label className="block text-[11px] font-medium text-slate-600 dark:text-slate-400 mb-1">
            City / Municipality
          </label>
          <input
            type="text"
            value={draftLocation.city}
            onChange={(e) =>
              onDraftChange({
                ...draftLocation,
                city: e.target.value,
              })
            }
            placeholder={draftLocation.country_code === 'CA' ? 'Montréal' : 'City'}
            className="input-field py-1.5 text-xs"
          />
        </div>

        <div className="col-span-4">
          <label className="block text-[11px] font-medium text-slate-600 dark:text-slate-400 mb-1">
            {draftLocation.country_code === 'CA' ? 'Postal Code' : 'Postal / ZIP'}
          </label>
          <input
            type="text"
            value={draftLocation.postal_code}
            onChange={(e) => handlePostalChange(e.target.value)}
            placeholder={draftLocation.country_code === 'CA' ? 'H3A 1A1' : '10001'}
            maxLength={10}
            className="input-field py-1.5 text-xs font-mono uppercase"
          />
        </div>

        <div className="col-span-3">
          <label className="block text-[11px] font-medium text-slate-600 dark:text-slate-400 mb-1">
            Radius
          </label>
          <select
            value={draftLocation.radius_km}
            onChange={(e) =>
              onDraftChange({
                ...draftLocation,
                radius_km: Number(e.target.value),
              })
            }
            className="input-field py-1.5 text-xs px-1.5"
            aria-label="Search radius"
          >
            {RADIUS_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.value === 0 ? 'Exact' : `${opt.value}km`}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Quick City Chips for Selected Canadian Province */}
      {quickCities.length > 0 && (
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-[10px] font-semibold text-slate-500 dark:text-slate-400 mr-0.5">
            Quick Pick:
          </span>
          {quickCities.map((c) => {
            const isCurrent = draftLocation.city.trim().toLowerCase() === c.toLowerCase();
            return (
              <button
                key={c}
                type="button"
                onClick={() =>
                  onDraftChange({
                    ...draftLocation,
                    city: c,
                  })
                }
                className={`rounded-md px-2 py-0.5 text-[11px] font-medium border transition ${
                  isCurrent
                    ? 'bg-indigo-600 border-indigo-600 text-white'
                    : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-indigo-400'
                }`}
              >
                {c}
              </button>
            );
          })}
        </div>
      )}

      {/* Active Target Pill + Pin Multi-Location Action */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
        {activeDraftLabel ? (
          <div className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-100/90 dark:bg-indigo-950/80 px-2.5 py-1 text-[11px] font-semibold text-indigo-800 dark:text-indigo-200">
            <MapPin className="h-3 w-3 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <span className="truncate max-w-[190px]">{activeDraftLabel}</span>
            {draftLocation.radius_km > 0 && draftLocation.city && (
              <span className="text-[10px] opacity-80">+{draftLocation.radius_km}km</span>
            )}
            <button
              type="button"
              onClick={() =>
                onDraftChange({
                  street_address: '',
                  city: '',
                  province_state: '',
                  province_code: '',
                  country: '',
                  country_code: '',
                  postal_code: '',
                  radius_km: 25,
                })
              }
              className="ml-0.5 text-indigo-500 hover:text-indigo-800 dark:hover:text-white"
              title="Clear location filter"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        ) : (
          <span className="text-[11px] text-slate-500 dark:text-slate-400">
            Searching all locations worldwide
          </span>
        )}

        {activeDraftLabel && (
          <button
            type="button"
            onClick={handlePinCurrentLocation}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-600 dark:text-indigo-400 hover:underline"
            title="Pin this location so you can add another target city"
          >
            <Plus className="h-3 w-3" />
            Add Another City
          </button>
        )}
      </div>

      {/* Pinned Additional Locations */}
      {pinnedLocations.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {pinnedLocations.map((pl, idx) => {
            const lbl = pl.label || formatStructuredLocationLabel(pl);
            return (
              <span
                key={`${lbl}-${idx}`}
                className="inline-flex items-center gap-1 rounded-md bg-white dark:bg-slate-900 border border-indigo-300 dark:border-indigo-700 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:text-slate-200"
              >
                {lbl}
                <button
                  type="button"
                  onClick={() =>
                    onPinnedChange(pinnedLocations.filter((_, i) => i !== idx))
                  }
                  className="text-slate-400 hover:text-rose-500"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            );
          })}
        </div>
      )}

      {/* Include Country-Eligible Remote Toggle */}
      <label className="flex items-center gap-2 text-[11px] font-medium text-slate-700 dark:text-slate-300 cursor-pointer pt-0.5">
        <input
          type="checkbox"
          checked={includeCountryRemote}
          onChange={(e) => onIncludeCountryRemoteChange(e.target.checked)}
          className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
        />
        <span>
          Also include{' '}
          <strong>
            {draftLocation.country_code === 'CA' ? 'Canada-Wide Remote' : 'Country-Eligible Remote'}
          </strong>{' '}
          jobs (ranked below local city matches)
        </span>
      </label>
    </div>
  );
};
