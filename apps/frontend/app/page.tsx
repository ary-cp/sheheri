'use client';
import Link from 'next/link';
import { useDeferredValue, useEffect, useRef, useState } from 'react';
import { LocateFixed, MapPin, Plus, Search, UserRound } from 'lucide-react';
import { AppShell } from '@/components/app-shell';
import { PostCard } from '@/components/post-card';
import { FlashOffers } from '@/components/flash-offers';
import { castVote, deletePost, reportContent, searchable, toggleBlock, toggleBookmark, type PostRecord } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';
import { useArea } from '@/lib/area-context';
import { useFeed } from '@/lib/use-feed';
export default function HomePage() {
  const { viewer } = useViewer(), { lang, t } = useLanguage(), { area, locate, locating, error: locationError } = useArea();
  const [mode, setMode] = useState('nearby'), [radius, setRadius] = useState(1000), [search, setSearch] = useState('');
  const query = useDeferredValue(search);
  const { feed, setFeed, loading, loadingMore, error, canResume, loadMore, retry } = useFeed({ sort: 'fresh', limit: 12, search: searchable(query), ...(mode === 'nearby' && area ? { user_lat: area.lat, user_lng: area.lng, radius_m: radius } : {}) }, viewer?.id);
  const sentinel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!sentinel.current || !feed?.next_cursor || loading || loadingMore || error) return;
    const observer = new IntersectionObserver(entries => { if (entries[0].isIntersecting) void loadMore(); }, { rootMargin: '300px' });
    observer.observe(sentinel.current); return () => observer.disconnect();
  }, [feed?.next_cursor, loading, loadingMore, error, loadMore]);
  function patch(post: PostRecord) { setFeed(f => f ? { ...f, posts: f.posts.map(p => p.id === post.id ? { ...p, ...post, distance_m: p.distance_m } : p.author.id === post.author.id ? { ...p, author: post.author } : p) } : f); }
  const login = () => { window.location.href = '/login'; };
  return <AppShell viewer={viewer} hideHero>
    <div className="feed-area-row"><MapPin size={14} /><span>{area?.label ?? 'Choose your area'}</span><Link href="/explore">Change</Link></div>
    <div className="social-feed-tabs" role="group" aria-label="Feed view">{['nearby', 'latest'].map(value => <button key={value} aria-pressed={mode === value} onClick={() => setMode(value)}>{value === 'nearby' ? 'Nearby' : 'Latest'}</button>)}</div>
    <div className="social-radius-row"><span id="feed-radius-hint">{!area ? (lang === 'desi' ? 'Pehle area select karo' : 'Select an area for radius') : mode === 'nearby' ? 'Around your selected point' : 'Latest across Sheheri'}</span><label><span className="sr-only">Feed radius</span><select aria-describedby={!area ? 'feed-radius-hint' : undefined} value={radius} disabled={mode !== 'nearby' || !area} onChange={e => setRadius(Number(e.target.value))}><option value={500}>Within 500 m</option><option value={1000}>Within 1 km</option><option value={3000}>Within 3 km</option></select></label></div>
    {!area && mode === 'nearby' && <div className="area-prompt"><p>{lang === 'desi' ? 'Apna area choose karo. Tab nearby posts dikhenge.' : 'Choose an area to see nearby conversations.'}</p><div><button className="quiet-button" disabled={locating} onClick={locate}><LocateFixed size={15} />{locating ? 'Locating…' : 'Use my location'}</button><Link className="quiet-button" href="/explore?pick=area">Choose on map</Link></div></div>}
    {locationError && <p className="form-error" role="alert">{locationError}</p>}
    <Link href="/post/new" className="social-compose-row"><span className="anonymous-avatar"><UserRound size={17} /></span><span>{t('home.composePrompt')}</span><Plus size={20} /></Link>
    <label className="social-search"><Search size={17} /><input aria-label="Search posts and places" placeholder="Search posts, places…" maxLength={100} value={search} onChange={e => setSearch(e.target.value)} /></label>
    {search.trim() && !searchable(search) && <p className="search-hint" role="status">{lang === 'desi' ? 'Kam se kam 3 akshar likho.' : 'Type at least 3 letters to search.'}</p>}
    {mode === 'nearby' && area && !query && <FlashOffers radius={radius} compact />}
    {loading && <div aria-label="Loading posts" role="status">{[0, 1, 2].map(i => <div className="social-skeleton" key={i}><span /><span /><span /></div>)}</div>}
    {error && <div className="social-empty" role="alert"><p>{error}</p><button className="quiet-button" onClick={feed && canResume ? () => void loadMore() : retry}>Try again</button></div>}
    {feed?.posts.map(post => <PostCard key={post.id} post={post} viewerId={viewer?.id}
      onVote={async (id, value) => { if (!viewer) return login(); const r = await castVote({ target_type: 'post', target_id: id, value }); patch(r.target as PostRecord); }}
      onBookmark={async (id, saved) => { if (!viewer) return login(); patch((await toggleBookmark(id, saved)).post); }}
      onDelete={async id => { await deletePost(id); setFeed(f => f ? { ...f, posts: f.posts.filter(p => p.id !== id) } : f); }}
      onReport={async (type, id) => { if (!viewer) return login(); const description = window.prompt('What should the moderators know? (At least 8 characters)')?.trim(); if (!description) return; if (description.length < 8) throw new Error('Please add a little more detail (at least 8 characters).'); await reportContent({ target_type: type, target_id: id, description }); window.alert('Report sent for review.'); }}
      onBlock={async id => { if (!viewer) return login(); if (window.confirm('Block this author? Their posts will be hidden from your feed.')) { await toggleBlock(id); retry(); } }}
    />)}
    {!loading && !error && feed?.posts.length === 0 && <div className="social-empty"><MapPin size={26} /><h2>{lang === 'desi' ? 'Abhi yahan koi post nahi hai.' : 'No posts here yet.'}</h2><p>Try a wider radius or start a conversation.</p><Link href="/post/new" className="primary-btn">Create a post</Link></div>}
    <div ref={sentinel} className="feed-end" role="status">{loadingMore ? 'Loading more…' : feed && !feed.next_cursor && feed.posts.length > 0 ? 'You’re caught up.' : ''}</div>
    {feed?.next_cursor && !loadingMore && <button className="feed-load-more quiet-button" onClick={() => void loadMore()}>Load more</button>}
  </AppShell>;
}
