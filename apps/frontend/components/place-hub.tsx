'use client';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { BadgeCheck, MapPin } from 'lucide-react';
import { FlashOffers } from './flash-offers';
import { PostCard } from './post-card';
import { useFeed } from '@/lib/use-feed';
import { castVote, toggleBookmark, setPlaceCredit, withdrawPlace, type CommunityPlace, type PostRecord } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
export function PlaceConversations({ place }: { place: CommunityPlace }) {
  const { viewer } = useViewer();
  const { feed, setFeed, loading, loadingMore, error, loadMore, retry } = useFeed({ place_id: place.id, sort: 'fresh', limit: 12 }, viewer?.id);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!end.current || !feed?.next_cursor || loadingMore || error) return;
    const observer = new IntersectionObserver(e => { if (e[0].isIntersecting) void loadMore(); }, { rootMargin: '150px' }); observer.observe(end.current); return () => observer.disconnect();
  }, [feed?.next_cursor, loadingMore, error, loadMore]);
  function patch(post: PostRecord) { setFeed(f => f ? { ...f, posts: f.posts.map(p => p.id === post.id ? { ...p, ...post, distance_m: p.distance_m } : p.author.id === post.author.id ? { ...p, author: post.author } : p) } : f); }
  return <div>{loading && <p role="status">Loading discussions…</p>}{error && <p className="form-error" role="alert">{error}<button className="quiet-button" onClick={retry}>Retry</button></p>}
    {feed?.posts.map(p => <PostCard key={p.id} post={p} viewerId={viewer?.id} onVote={async (id, value) => { if (!viewer) return; patch((await castVote({ target_type: 'post', target_id: id, value })).target as PostRecord); }} onBookmark={async (id, saved) => { if (!viewer) return; patch((await toggleBookmark(id, saved)).post); }} />)}
    {!loading && !error && !feed?.posts.length && <p>No discussions yet. Start one here.</p>}<div ref={end} role="status">{loadingMore ? 'Loading more…' : ''}</div>{feed?.next_cursor && <button className="quiet-button" onClick={() => void loadMore()}>More discussions</button>}
  </div>;
}
export function PlaceHub({ place, onEdit, onChanged, onWithdrawn }: { place: CommunityPlace; onEdit?: () => void; onChanged?: (p: CommunityPlace) => void; onWithdrawn?: () => void }) {
  const [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<'conversations' | 'offers'>('conversations');
  async function changeCredit() { setBusy(true); try { onChanged?.((await setPlaceCredit(place.id, !place.show_credit)).place); } catch (e) { setError(e instanceof Error ? e.message : 'Could not update.'); } finally { setBusy(false); } }
  return <div>
    {place.business && <div className="place-business-title"><h2>{place.name}</h2><BadgeCheck size={19} className="merchant-badge" aria-label="Verified merchant" /><Link href={`/business/${place.business.id}`}>{place.business.business_name}</Link></div>}
    <p><MapPin size={13} style={{ display: 'inline', verticalAlign: 'middle' }} /> {place.category} {place.description ? '· ' + place.description : ''}</p>
    {place.status === 'pending' ? <><span className="pending-label">Pending review</span><p>Visible only to you and moderators. Your place will go public after approval.</p><div className="social-sheet-actions"><button className="quiet-button" onClick={onEdit}>Edit submission</button><button className="quiet-button" disabled={busy} onClick={async () => { setBusy(true); try { await withdrawPlace(place.id); onWithdrawn?.(); } catch (e) { setError(e instanceof Error ? e.message : 'Could not withdraw.'); } finally { setBusy(false); } }}>Withdraw</button></div></> :
      place.status === 'approved' ? <><div className="social-sheet-actions"><Link className="primary-btn" href={`/post/new?place_id=${place.id}&place=${encodeURIComponent(place.name)}`}>Post here</Link><Link className="quiet-button" href={`/place/${place.id}`}>Open place</Link><button className="quiet-button" onClick={onEdit}>Suggest an edit</button></div>{place.business && <div className="social-feed-tabs" role="group" aria-label="Place sections"><button aria-pressed={tab === 'conversations'} onClick={() => setTab('conversations')}>Conversations</button><button aria-pressed={tab === 'offers'} onClick={() => setTab('offers')}>Active Flash Offers</button></div>}{place.business && tab === 'offers' ? <FlashOffers placeId={place.id} /> : <PlaceConversations place={place} />}{place.discoverer && <div className="review-credit">📍 Discovered by {place.discoverer.id ? <Link href={`/profile/${place.discoverer.id}`}>{place.discoverer.alias}</Link> : place.discoverer.alias}</div>}{place.is_owner && <button className="quiet-button" disabled={busy} onClick={() => void changeCredit()}>{place.show_credit ? 'Hide my discoverer credit' : 'Show my discoverer credit'}</button>}</> :
      <p>{place.status === 'rejected' ? 'Submission was not approved. ' + (place.review_note ?? '') : 'Submission withdrawn.'}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>;
}

