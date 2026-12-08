'use client';

import { useCallback, useDeferredValue, useEffect, useState, useTransition } from 'react';
import { Compass, List, MapPinned, Search, Tags } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import { CityMapView } from '@/components/city-map-view';
import { PlaceAutocomplete } from '@/components/place-autocomplete';
import { PostCard } from '@/components/post-card';
import {
  castVote,
  fetchFeed,
  reportContent,
  searchable,
  toggleBlock,
  toggleBookmark,
  type FeedResponse,
  type PostRecord,
} from '@/lib/api';
import type { PlaceSuggestion } from '@/lib/google-maps';
import { useLanguage } from '@/lib/language-context';
import { useViewer } from '@/lib/use-viewer';
import { useArea } from '@/lib/area-context';

export default function SearchPage() {
  const { viewer } = useViewer();
  const { t } = useLanguage();
  const [feed, setFeed] = useState<FeedResponse | null>(null);
  const [query, setQuery] = useState('');
  const [selectedPlace, setSelectedPlace] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [mapMode, setMapMode] = useState(false);
  const [focusSuggestion, setFocusSuggestion] = useState<PlaceSuggestion | null>(null);
  const [isPending, startTransition] = useTransition();
  const deferredQuery = useDeferredValue(query);
  const [refreshKey, setRefreshKey] = useState(0);
  // The map centres on the feed area the person chose. This page used to ask
  // for the phone's location as soon as it opened, with no tap to explain why.
  const { area } = useArea();
  const userLocation = area ? { lat: area.lat, lng: area.lng } : null;

  // Map now uses Leaflet + OpenStreetMap — no API key needed
  const mapKeyMissing = false;

  useEffect(() => {
    if (!viewer) {
      return;
    }

    let isCancelled = false;
    const loadFeed = async () => {
      setLoading(true);

      try {
        const response = await fetchFeed({
          search: searchable(deferredQuery),
          place: selectedPlace || undefined,
          sort: 'fresh',
          limit: 16,
        });

        if (!isCancelled) {
          setFeed(response);
        }
      } catch (caughtError) {
        if (!isCancelled) {
          setMessage(
            caughtError instanceof Error ? caughtError.message : t('search.error'),
          );
        }
      } finally {
        if (!isCancelled) {
          setLoading(false);
        }
      }
    };

    loadFeed();

    return () => {
      isCancelled = true;
    };
  }, [viewer, deferredQuery, selectedPlace, refreshKey, t]);

  function patchPost(updatedPost: PostRecord) {
    setFeed((currentFeed) =>
      currentFeed
        ? {
            ...currentFeed,
            posts: currentFeed.posts.map((post) =>
              post.id === updatedPost.id ? updatedPost : post,
            ),
          }
        : currentFeed,
    );
  }

  async function handleVote(postId: string, value: -1 | 0 | 1) {
    if (!viewer) return;
    const response = await castVote({ target_type: 'post', target_id: postId, value });
    patchPost(response.target as PostRecord);
  }

  async function handleBookmark(postId: string, saved: boolean) {
    if (!viewer) return;
    const response = await toggleBookmark(postId, saved);
    patchPost(response.post);
  }

  async function handleReport(targetType: 'post' | 'user', targetId: string) {
    if (!viewer) return;
    const description = window.prompt(t('search.reportPrompt'))?.trim();
    if (!description) return;
    if (description.length < 8) throw new Error('Please add a little more detail (at least 8 characters).');
    await reportContent({ target_type: targetType, target_id: targetId, description });
    setMessage(t('search.reportSent'));
  }

  async function handleBlock(userId: string) {
    if (!viewer) return;
    await toggleBlock(userId);
    setSelectedPlace(null);
    setRefreshKey((value) => value + 1);   // with no place selected, the line above changed nothing: the blocked posts stayed
    setMessage(t('search.blockDone'));
  }

  const handlePlaceSelect = useCallback((placeName: string) => {
    setSelectedPlace(placeName);
  }, []);

  const sidebar = (
    <>
      <section className="sidebar-card">
        <div className="sidebar-card-head">
          <Compass size={16} />
          <h3>{t('search.sidebarPlaces')}</h3>
        </div>
        <div className="sidebar-list">
          {feed?.filters.places.map((place) => (
            <button
              key={place}
              className={`sidebar-link button-link ${selectedPlace === place ? 'active' : ''}`}
              onClick={() =>
                startTransition(() => {
                  setSelectedPlace((current) => (current === place ? null : place));
                })
              }
              type="button"
            >
              <span>{place}</span>
              <MapPinned size={15} />
            </button>
          ))}
        </div>
      </section>

      <section className="sidebar-card">
        <div className="sidebar-card-head">
          <Tags size={16} />
          <h3>{t('search.sidebarTags')}</h3>
        </div>
        <div className="tag-cloud">
          {feed?.filters.top_tags.map((tag) => (
            <button
              key={tag.name}
              className="tag-cloud-chip"
              onClick={() => setQuery(tag.name)}
              type="button"
            >
              #{tag.name}
              <small>{tag.count}</small>
            </button>
          ))}
        </div>
      </section>
    </>
  );

  return (
    <>
      {/* ── Full-screen map overlay — rendered outside AppShell so it truly fills viewport ── */}
      {mapMode && (
        <div style={{
          position: 'fixed',
          inset: 0,
          zIndex: 200,
          background: 'var(--bg)',
          display: 'flex',
          flexDirection: 'column',
        }}>
          {/* Map topbar */}
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            padding: '10px 16px',
            background: 'rgba(8,6,4,0.9)',
            backdropFilter: 'blur(16px)',
            borderBottom: '1px solid var(--line)',
            flexShrink: 0,
          }}>
            <button
              type="button"
              className="map-toggle-pill active"
              onClick={() => setMapMode(false)}
              style={{ flexShrink: 0 }}
            >
              <List size={16} />
              <span>{t('nav.feed')}</span>
            </button>
            <PlaceAutocomplete
              value={selectedPlace ?? ''}
              onChange={(next) => setSelectedPlace(next || null)}
              placeholder={t('search.placeJump')}
              onSelect={(suggestion) => {
                setSelectedPlace(suggestion.mainText);
                setFocusSuggestion(suggestion);
              }}
            />
            {userLocation ? (
              <span className="map-loc-pill" style={{ flexShrink: 0 }}>📍 Near you</span>
            ) : null}
          </div>
          {/* Map fills remaining space */}
          <div style={{ flex: 1, minHeight: 0 }}>
            <CityMapView
              posts={feed?.posts ?? []}
              selectedPlace={selectedPlace}
              focusSuggestion={focusSuggestion}
              onPlaceSelect={handlePlaceSelect}
              userLocation={userLocation}
              fullscreen
            />
          </div>
        </div>
      )}

      <AppShell
        viewer={viewer}
        title={t('search.title')}
        subtitle={t('search.subtitle')}
        actions={
          <div className="search-actions-wrap">
            <label className="search-shell">
              <Search size={18} />
              <input
                aria-label={t('search.placeholder')}
                placeholder={t('search.placeholder')}
                maxLength={100}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            {query.trim() && !searchable(query) ? <p className="search-hint" role="status">{t('search.minLetters')}</p> : null}
            <PlaceAutocomplete
              value={selectedPlace ?? ''}
              onChange={(next) => setSelectedPlace(next || null)}
              placeholder={t('search.placeJump')}
              onSelect={(suggestion) => {
                setSelectedPlace(suggestion.mainText);
                setFocusSuggestion(suggestion);
              }}
            />
          </div>
        }
        sidebar={sidebar}
      >
        <section className="panel">
          <div className="map-toggle-bar">
            <button
              type="button"
              className={`map-toggle-pill ${mapMode ? 'active' : ''}`}
              onClick={() => setMapMode((current) => !current)}
              aria-pressed={mapMode}
            >
              <MapPinned size={16} />
              <span>{t('action.mapToggle')}</span>
            </button>
            <div className="metric-pill">
              {selectedPlace ? `📍 ${selectedPlace}` : t('filter.allPlaces')}
            </div>
            {userLocation ? (
              <span className="map-loc-pill">📍 Near you</span>
            ) : null}
          </div>

        <div className="panel-head-premium">
          <div className="head-text">
            <p className="panel-kicker">{t('search.panelKicker')}</p>
            <h3>{query ? `${t('search.resultsFor')} "${query}"` : t('search.allStories')}</h3>
          </div>
        </div>

          {loading || isPending ? (
            <div className="loader-grid">
              <div className="skeleton-card" />
              <div className="skeleton-card" />
            </div>
          ) : null}

          {message ? <div className="notice">{message}</div> : null}

          {!loading && feed?.posts.length === 0 ? (
            <div className="empty-state">
              <h3>{t('search.emptyTitle')}</h3>
              <p>{t('search.emptyBody')}</p>
            </div>
          ) : null}

          <div className="stack">
            {feed?.posts.map((post) => (
              <PostCard
                key={post.id}
                post={post}
                viewerId={viewer?.id}
                onVote={handleVote}
                onBookmark={handleBookmark}
                onReport={handleReport}
                onBlock={handleBlock}
              />
            ))}
          </div>
        </section>
      </AppShell>
    </>
  );
}
