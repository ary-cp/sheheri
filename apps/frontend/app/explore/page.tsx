'use client';
import Link from 'next/link';
import { useDeferredValue, useEffect, useState } from 'react';
import { LocateFixed, MapPin, Plus, Search } from 'lucide-react';
import { AppShell } from '@/components/app-shell';
import { SocialMap } from '@/components/social-map';
import { SocialDialog } from '@/components/social-dialog';
import { PlaceForm } from '@/components/place-form';
import { PlaceHub } from '@/components/place-hub';
import { fetchPlaces, type CommunityPlace } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
import { useArea } from '@/lib/area-context';
type Point = { lat: number; lng: number };
const CAMPUS = { lat: 26.471, lng: 73.114 };
export default function ExplorePage() {
  const { viewer } = useViewer(), { area, setArea, locate, locating, error: locationError } = useArea();
  const [places, setPlaces] = useState<CommunityPlace[]>([]), [selected, setSelected] = useState<CommunityPlace | null>(null);
  const [focus, setFocus] = useState<Point | null>(null), [view, setView] = useState<Point>(CAMPUS), [searchArea, setSearchArea] = useState<Point>(CAMPUS);
  const [query, setQuery] = useState(''), [loading, setLoading] = useState(true), [error, setError] = useState(''), [refresh, setRefresh] = useState(0), [more, setMore] = useState(false);
  const [form, setForm] = useState(false), [editing, setEditing] = useState<CommunityPlace | null>(null);
  const search = useDeferredValue(query);
  useEffect(() => { if (area) { setFocus(area); setSearchArea(area); } }, [area?.lat, area?.lng]);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    fetchPlaces({ ...searchArea, radius_m: 5000, search }, controller.signal).then(r => { if (!controller.signal.aborted) { setPlaces(r.places); setMore(r.has_more); } }).catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Could not load places.'); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [searchArea.lat, searchArea.lng, search, viewer?.id, refresh]);
  function changed(place: CommunityPlace) { setPlaces(previous => [...previous.filter(p => p.id !== place.id), place]); setSelected(place); }
  return <AppShell viewer={viewer} hideHero fluid>
    <div className="feed-area-row"><MapPin size={14} /><span>{area?.label ?? 'Explore IIT Jodhpur'}</span><span style={{ marginLeft: 'auto' }}>Places, not people</span></div>
    <label className="social-search"><Search size={17} /><input aria-label="Search community places" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search a place…" /></label>
    <div className="map-toolbar"><button className="quiet-button" onClick={() => setSearchArea(view)}>Search this area</button><button className="quiet-button" onClick={() => setArea({ ...view, source: 'manual', label: 'Selected map area' })}>Use this area for my feed</button><button className="quiet-button" disabled={locating} onClick={locate}><LocateFixed size={15} />{locating ? 'Locating…' : 'My location'}</button><button className="quiet-button" disabled={!viewer} onClick={() => { setEditing(null); setForm(true); }}><Plus size={15} />Add a place</button></div>
    {locationError && <p className="form-error" role="alert">{locationError}</p>}
    <div className="explore-map-frame"><SocialMap places={places} selectedId={selected?.id} area={focus} onSelect={setSelected} onViewChange={setView} height={480} /></div>
    <div className="explore-place-list">
      {loading && <p className="muted" role="status">Loading places…</p>}
      {error && <p className="form-error" role="alert">{error}<button className="quiet-button" onClick={() => setRefresh(v => v + 1)}>Retry</button></p>}
      {more && <p className="muted">Showing the closest 200 places. Refine your search.</p>}
      {!loading && !error && places.length === 0 && <div className="social-empty"><h2>No places found in this area.</h2><p>Search another area or add a missing place.</p></div>}
      {places.map(p => <button className="place-list-row" key={p.id} onClick={() => setSelected(p)}><MapPin size={18} /><div><strong>{p.name}</strong><small>{p.category} · {p.post_count} posts</small></div>{p.status === 'pending' && <span className="pending-label">Pending review</span>}</button>)}
      <p className="feed-end">Community places within 5 km of the searched point.</p>
      {!viewer && <Link className="quiet-button" href="/login">Join to add a place</Link>}
    </div>
    {selected && !form && <SocialDialog title={selected.name} onClose={() => setSelected(null)}><PlaceHub place={selected} onChanged={changed} onEdit={() => { setEditing(selected); setForm(true); }} onWithdrawn={() => { setSelected(null); setRefresh(v => v + 1); }} /></SocialDialog>}
    {form && <PlaceForm center={view} existing={editing} onClose={() => setForm(false)} onExisting={p => { setForm(false); setSelected(p); }} onSaved={p => { setForm(false); setFocus({ lat: p.latitude, lng: p.longitude }); changed(p); }} />}
  </AppShell>;
}

