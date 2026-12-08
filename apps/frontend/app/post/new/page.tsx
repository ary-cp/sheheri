'use client';
import { Suspense, useEffect, useRef, useState, type FormEvent } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { ImagePlus, UserRound, X } from 'lucide-react';
import { AppShell } from '@/components/app-shell';
import { PlaceAutocomplete } from '@/components/place-autocomplete';
import { API_BASE_URL, coarseLocation, createPost, fetchCommunityPlace, newRequestKey, resolveImageUrl, type CommunityPlace } from '@/lib/api';
import { shrinkPhoto } from '@/lib/image';
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';
import { useArea } from '@/lib/area-context';
const DRAFT_STORE = 'sheheri-post-draft';

function Composer() {
  const router = useRouter(), params = useSearchParams();
  const { viewer, loading: viewerLoading, error: viewerError } = useViewer();
  const { lang } = useLanguage(), { area } = useArea();
  const [title, setTitle] = useState(''), [content, setContent] = useState(''), [place, setPlace] = useState(params.get('place') ?? ''), [selected, setSelected] = useState<CommunityPlace | null>(null);
  const [category, setCategory] = useState('Campus'), [tags, setTags] = useState(''), [ephemeral, setEphemeral] = useState(false), [poll, setPoll] = useState(''), [options, setOptions] = useState('');
  const [image, setImage] = useState<string | null>(null), [preview, setPreview] = useState<string | null>(null), [uploading, setUploading] = useState(false), [saving, setSaving] = useState(false), [error, setError] = useState('');
  const input = useRef<HTMLInputElement>(null);
  // One key per draft: tapping Publish again after a lost answer cannot post twice.
  const draftKey = useRef<string>(newRequestKey());
  // The draft survives a reload or a crash of the tab (weak signal, low memory):
  // kept on this phone only, removed once the post is published.
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(DRAFT_STORE) ?? 'null');
      if (saved && typeof saved === 'object') {
        if (typeof saved.title === 'string') setTitle(t => t || saved.title);
        if (typeof saved.content === 'string') setContent(c => c || saved.content);
      }
    } catch {}
  }, []);
  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        if (title || content) localStorage.setItem(DRAFT_STORE, JSON.stringify({ title, content }));
        else localStorage.removeItem(DRAFT_STORE);
      } catch {}
    }, 400);
    return () => clearTimeout(timer);
  }, [title, content]);
  useEffect(() => { const id = params.get('place_id'); if (!id) return; let cancelled = false; fetchCommunityPlace(id).then(r => { if (!cancelled) { if (r.place.status !== 'approved') throw new Error('This place is awaiting approval.'); setSelected(r.place); setPlace(r.place.name); } }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load place.'); }); return () => { cancelled = true; }; }, [params]);
  useEffect(() => () => { if (preview?.startsWith('blob:')) URL.revokeObjectURL(preview); }, [preview]);
  async function upload(original?: File) {
    if (!original) return; setError('');
    if (original.size > 40 * 1024 * 1024) { setError('Choose an image smaller than 40 MB.'); return; }
    setPreview(URL.createObjectURL(original)); setImage(null); setUploading(true);
    try {
      // Shrunk here first: a few hundred KB instead of several MB on a slow connection.
      const file = await shrinkPhoto(original);
      if (file.size > 8 * 1024 * 1024) throw new Error('Choose an image smaller than 8 MB.');
      const body = new FormData(); body.append('file', file); const response = await fetch(API_BASE_URL + '/media/upload', { method: 'POST', credentials: 'include', body }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Upload failed.'); setImage(resolveImageUrl(data.url) ?? null); }
    catch (e) { setPreview(null); setImage(null); setError(e instanceof Error ? e.message : 'Upload failed.'); }   // no preview of a photo that will not be posted
    finally { setUploading(false); if (input.current) input.current.value = ''; }
  }
  async function publish(e: FormEvent) {
    e.preventDefault(); if (!viewer || saving || uploading) return; setSaving(true); setError('');
    try {
      const pollOptions = options.split(',').map(v => v.trim()).filter(Boolean);
      if (poll.trim() && pollOptions.length < 2) throw new Error('Add at least two poll options.');
      if (pollOptions.some(o => o.length > 120)) throw new Error('Each poll option can be at most 120 characters.');
      if (new Set(pollOptions.map(o => o.toLowerCase())).size !== pollOptions.length) throw new Error('Poll options must be different from each other.');
      // An unlisted place gets the feed area rounded to about 250 m: the phone's
      // exact position never leaves it (it used to be sent and stored as is).
      const approximate = !selected && area ? coarseLocation(area.lat, area.lng) : null;
      const response = await createPost({ title: title.trim(), content: content.trim(), place: place.trim(), place_id: selected?.id, category, tags: tags.split(',').map(t => t.trim()).filter(Boolean).slice(0, 6), image_url: image, is_ephemeral: ephemeral, latitude: selected?.latitude ?? approximate?.lat ?? null, longitude: selected?.longitude ?? approximate?.lng ?? null, poll_question: poll.trim() || null, poll_options: pollOptions.slice(0, 8) }, draftKey.current);
      try { localStorage.removeItem(DRAFT_STORE); } catch {}
      draftKey.current = newRequestKey();
      router.push('/post/' + response.post.id);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not publish. Your text is still here.'); } finally { setSaving(false); }
  }
  return <AppShell viewer={viewer} title="New post" subtitle="Your alias is public. Your primary identity stays private.">
    <form className="social-composer place-form" onSubmit={publish}>
      <div className="social-alias-row"><span className="anonymous-avatar"><UserRound size={17} /></span><span>{viewer?.anonymous_name ?? 'Loading your alias…'}</span></div>
      <label>Title<input required minLength={6} maxLength={120} placeholder="Give your post a title" value={title} onChange={e => setTitle(e.target.value)} /></label>
      <label>Your post<textarea required minLength={16} maxLength={2200} rows={6} placeholder={lang === 'desi' ? 'Koi update, sawaal ya recommendation?' : 'Share a question, experience or local recommendation…'} value={content} onChange={e => setContent(e.target.value)} /><small>{content.length}/2200</small></label>
      <div><span className="field-label">Place</span><PlaceAutocomplete value={place} maxLength={120} placeholder="Search a community place or name your area" onChange={v => { setPlace(v); setSelected(null); }} onSelect={p => { fetchCommunityPlace(p.placeId).then(r => setSelected(r.place)).catch(e => setError(e instanceof Error ? e.message : 'Could not select place.')); }} /><p className="muted" style={{ fontSize: 12, marginTop: 8 }}>{selected ? 'Linked to ' + selected.name : area ? 'Unlisted places share only your feed area, rounded to about 250 m.' : 'Choose a listed place to include this post in a radius feed.'}</p></div>
      <label>Category<select value={category} onChange={e => setCategory(e.target.value)}>{['Campus', 'Cafe', 'Food', 'Culture', 'Commute', 'Question'].map(c => <option key={c}>{c}</option>)}</select></label>
      {preview ? <div className="composer-photo"><img src={preview} alt="Attachment preview" /><button className="icon-button" type="button" aria-label="Remove photo" disabled={uploading} onClick={() => { setPreview(null); setImage(null); }}><X size={18} /></button>{uploading && <p>Uploading…</p>}</div> : <button type="button" className="quiet-button" disabled={!viewer || uploading} onClick={() => input.current?.click()}><ImagePlus size={17} />Add photo</button>}
      <input ref={input} type="file" hidden accept="image/*" onChange={e => void upload(e.target.files?.[0])} />
      <details><summary>More options</summary><div className="place-form" style={{ paddingTop: 12 }}><label>Tags (optional)<input maxLength={180} value={tags} onChange={e => setTags(e.target.value)} placeholder="campus, food" /></label><label className="checkbox-label"><input type="checkbox" checked={ephemeral} onChange={e => setEphemeral(e.target.checked)} />Expire this post after 24 hours</label><label>Poll question (optional)<input maxLength={200} value={poll} onChange={e => setPoll(e.target.value)} /></label>{poll && <label>Poll options, separated by commas<input value={options} onChange={e => setOptions(e.target.value)} placeholder="Option one, option two" /></label>}</div></details>
      {(error || viewerError) && <p className="form-error" role="alert">{error || viewerError}</p>}
      <button className="primary-btn" disabled={saving || uploading || viewerLoading || !viewer || title.trim().length < 6 || content.trim().length < 16 || place.trim().length < 2}>{saving ? 'Publishing…' : uploading ? 'Uploading photo…' : 'Publish post'}</button>
    </form>
  </AppShell>;
}
export default function CreatePostPage() { return <Suspense fallback={<p>Loading composer…</p>}><Composer /></Suspense>; }
