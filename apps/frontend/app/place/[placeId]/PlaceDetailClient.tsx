'use client';
import { useParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import { AppShell } from '@/components/app-shell';
import { SocialMap } from '@/components/social-map';
import { PlaceHub } from '@/components/place-hub';
import { PlaceForm } from '@/components/place-form';
import { PostCard } from '@/components/post-card';
import { fetchCommunityPlace, fetchFeed, type CommunityPlace, type PostRecord } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
// useParams() returns the segment still URL-encoded ("Connaught%20Place"), so a
// free-text place showed that as its title and matched no posts.
function decodeSegment(value: string) {
  try { return decodeURIComponent(value); } catch { return value; }
}
export default function PlaceDetailClient() {
  const { placeId: rawPlaceId } = useParams<{ placeId: string }>(), { viewer } = useViewer();
  const placeId = decodeSegment(rawPlaceId);
  const [place, setPlace] = useState<CommunityPlace | null>(null), [legacy, setLegacy] = useState<PostRecord[]>([]), [error, setError] = useState(''), [loading, setLoading] = useState(true), [editing, setEditing] = useState(false);
  useEffect(() => {
    let cancelled = false; setLoading(true); setError('');
    if (placeId.startsWith('plc_')) fetchCommunityPlace(placeId).then(r => { if (!cancelled) setPlace(r.place); }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Place unavailable.'); }).finally(() => { if (!cancelled) setLoading(false); });
    else fetchFeed({ place: placeId, sort: 'fresh' }).then(r => { if (!cancelled) setLegacy(r.posts); }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load discussions.'); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [placeId, viewer?.id]);
  return <AppShell viewer={viewer} title={place?.name ?? (placeId.startsWith('plc_') ? 'Place' : placeId)} subtitle="Local conversations, linked to one place.">
    <div className="place-detail-content">{loading && <p role="status">Loading place…</p>}{error && <p className="form-error" role="alert">{error}</p>}{place && <><SocialMap places={[place]} area={{ lat: place.latitude, lng: place.longitude }} height={260} /><PlaceHub place={place} onChanged={setPlace} onEdit={() => setEditing(true)} onWithdrawn={() => { window.location.href = '/explore'; }} /></>}{legacy.map(p => <PostCard key={p.id} post={p} viewerId={viewer?.id} interactive={false} />)}</div>
    {editing && place && <PlaceForm center={{ lat: place.latitude, lng: place.longitude }} existing={place} onClose={() => setEditing(false)} onExisting={() => undefined} onSaved={p => { setPlace(p); setEditing(false); }} />}
  </AppShell>;
}

