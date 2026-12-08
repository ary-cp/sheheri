'use client';
import { useEffect, useState } from 'react';
import { fetchPlaces } from '@/lib/api';
import { useArea } from '@/lib/area-context';
import type { PlaceSuggestion } from '@/lib/google-maps';
type Props = { value: string; onChange: (value: string) => void; onSelect: (place: PlaceSuggestion) => void; placeholder: string; className?: string; maxLength?: number };
export function PlaceAutocomplete({ value, onChange, onSelect, placeholder, className, maxLength }: Props) {
  const { area } = useArea();
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]), [focused, setFocused] = useState(false), [loading, setLoading] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    if (!focused || value.trim().length < 2) { setSuggestions([]); setLoading(false); return; }
    const timer = setTimeout(() => {
      setLoading(true);
      fetchPlaces({ lat: area?.lat ?? 26.471, lng: area?.lng ?? 73.114, radius_m: 50000, search: value.trim() }, controller.signal)
        .then(r => { if (!controller.signal.aborted) setSuggestions(r.places.filter(p => p.status === 'approved').slice(0, 8).map(p => ({ placeId: p.id, mainText: p.name, description: p.description, secondaryText: p.category, lat: p.latitude, lng: p.longitude }))); })
        .catch(() => { if (!controller.signal.aborted) setSuggestions([]); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 350);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [value, focused, area?.lat, area?.lng]);
  return <div className={`community-autocomplete ${className ?? ''}`}><input className="input-field" aria-label="Place" maxLength={maxLength} value={value} onChange={e => onChange(e.target.value)} onFocus={() => setFocused(true)} onBlur={() => setTimeout(() => setFocused(false), 150)} placeholder={placeholder} />
    {focused && (loading || suggestions.length > 0) && <div className="community-suggestions">{loading && <span>Searching community places…</span>}{suggestions.map(p => <button key={p.placeId} type="button" onClick={() => { onChange(p.mainText); onSelect(p); setSuggestions([]); setFocused(false); }}><strong>{p.mainText}</strong><small>{p.secondaryText}</small></button>)}</div>}
  </div>;
}

