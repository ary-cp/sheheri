'use client';
import { useEffect, useState, type FormEvent } from 'react';
import { SocialMap } from './social-map';
import { SocialDialog } from './social-dialog';
import { ApiError, checkPlace, editPendingPlace, submitPlaceChecked, suggestPlaceEdit, type CommunityPlace, type PlaceInput } from '@/lib/api';
type Point = { lat: number; lng: number };
export function PlaceForm({ center, existing, onClose, onSaved, onExisting }: { center: Point; existing?: CommunityPlace | null; onClose: () => void; onSaved: (place: CommunityPlace) => void; onExisting: (place: CommunityPlace) => void }) {
  const [name, setName] = useState(existing?.name ?? ''), [category, setCategory] = useState(existing?.category ?? 'cafe'), [description, setDescription] = useState(existing?.description ?? ''), [aliases, setAliases] = useState(existing?.aliases.join(', ') ?? ''), [credit, setCredit] = useState(existing?.show_credit ?? true);
  const [pin, setPin] = useState<Point | null>(existing ? { lat: existing.latitude, lng: existing.longitude } : null);
  const [mapCenter, setMapCenter] = useState(center), [candidates, setCandidates] = useState<CommunityPlace[]>([]), [distinct, setDistinct] = useState(false), [saving, setSaving] = useState(false), [error, setError] = useState('');
  const payload = (): PlaceInput => ({ name: name.trim(), category, description: description.trim(), aliases: aliases.split(',').map(a => a.trim()).filter(Boolean), latitude: pin!.lat, longitude: pin!.lng, show_credit: credit });
  useEffect(() => {
    let cancelled = false; setDistinct(false); setCandidates([]);
    if (name.trim().length < 2 || !pin) return;
    const timer = setTimeout(() => { checkPlace(payload()).then(r => { if (!cancelled) setCandidates(r.candidates.filter(p => p.id !== existing?.id)); }).catch(() => undefined); }, 500);
    return () => { cancelled = true; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name, aliases, pin?.lat, pin?.lng, existing?.id]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!pin || saving || (candidates.length > 0 && !distinct)) return;
    setSaving(true); setError('');
    try {
      if (existing?.status === 'approved') { await suggestPlaceEdit(existing.id, payload()); window.alert('Edit submitted for review. The public place stays unchanged until approval.'); onClose(); }
      // A new place goes through the duplicate-checked endpoint: the check above
      // runs half a second after typing and its errors are ignored, so a quick
      // or failed check used to let a duplicate through unwarned.
      else { const r = existing ? await editPendingPlace(existing.id, payload()) : await submitPlaceChecked({ ...payload(), confirmed_distinct: distinct }); onSaved(r.place); }
    }
    catch (e) {
      const found = e instanceof ApiError && e.status === 409 && e.detail && typeof e.detail === 'object' ? (e.detail as { candidates?: CommunityPlace[] }).candidates : undefined;
      if (found?.length) { setCandidates(found.filter(p => p.id !== existing?.id)); setDistinct(false); }
      setError(e instanceof Error ? e.message : 'Could not save. Try again.');
    }
    finally { setSaving(false); }
  }
  return <SocialDialog title={existing ? existing.status === 'approved' ? 'Suggest an edit' : 'Edit your place' : 'Add a place'} onClose={onClose}>
    <p>{existing?.status === 'approved' ? 'Suggest a correction. A moderator reviews it before the public place changes.' : 'A missing public place? Pin it here. Approved discoveries earn 100 Aura.'}</p>
    <form className="place-form" onSubmit={submit}>
      <label>Place name<input required minLength={2} maxLength={120} value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Campus Food Court" /></label>
      <label>Category<select value={category} onChange={e => setCategory(e.target.value)}>{['cafe', 'restaurant', 'shop', 'campus', 'library', 'park', 'sports', 'other'].map(c => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}</select></label>
      <label>Other names (optional)<input maxLength={300} value={aliases} onChange={e => setAliases(e.target.value)} placeholder="e.g. FC, Foodcourt" /></label>
      <div><p>Tap the map to place your pin.</p><SocialMap places={[]} area={center} pin={pin} onPick={setPin} onViewChange={setMapCenter} height={240} /><button type="button" className="quiet-button" onClick={() => setPin(mapCenter)}>Use map center</button><p role="status">{pin ? 'Pin selected. Tap again to adjust.' : 'Choose a pin before submitting.'}</p></div>
      {candidates.length > 0 && <div className="duplicate-candidates"><p>Is this the same place?</p>{candidates.map(p => <button key={p.id} type="button" onClick={() => onExisting(p)}>{p.name} · {Math.round(p.distance_m ?? 0)} m from your pin</button>)}<label className="checkbox-label"><input type="checkbox" checked={distinct} onChange={e => setDistinct(e.target.checked)} />This is a different place</label></div>}
      <label>Description (optional)<textarea maxLength={500} rows={3} value={description} onChange={e => setDescription(e.target.value)} /></label>
      {existing?.status !== 'approved' && <label className="checkbox-label"><input type="checkbox" checked={credit} onChange={e => setCredit(e.target.checked)} />Show my alias in the discoverer credit</label>}
      <p>{existing?.status === 'approved' ? 'Edits do not earn a discoverer reward.' : 'Your pending place is visible only to you and moderators.'}</p>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="primary-btn" disabled={!pin || saving || (candidates.length > 0 && !distinct)}>{saving ? 'Saving…' : existing ? 'Save changes' : 'Submit for review'}</button>
    </form>
  </SocialDialog>;
}

