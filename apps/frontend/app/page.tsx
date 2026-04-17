'use client';

import Link from 'next/link';
import { useDeferredValue, useEffect, useState, useTransition } from 'react';
import { ArrowRight, Search, Sparkles, TrendingUp } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import { PostCard } from '@/components/post-card';
import {
  castVote,
  fetchFeed,
  reportContent,
  toggleBlock,
  toggleBookmark,
  type FeedResponse,
  type PostRecord,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

const sortOptions = [
  { label: 'Trending', value: 'trending' },
  { label: 'Fresh', value: 'fresh' },
  { label: 'Aura-led', value: 'aura' },
];

export default function HomePage() {
  const { viewer, loading: viewerLoading, error: viewerError } = useViewer();
  const [feed, setFeed] = useState<FeedResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [searchText, setSearchText] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('All');
  const [selectedPlace, setSelectedPlace] = useState('All');
  const [selectedSort, setSelectedSort] = useState('trending');
  const [message, setMessage] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [isPending, startTransition] = useTransition();
  const deferredSearch = useDeferredValue(searchText);

  useEffect(() => {
    if (!viewer) {
      return;
    }

    let isCancelled = false;
    const loadFeed = async () => {
      setLoading(true);
      setMessage(null);

      try {
        const response = await fetchFeed(
          {
            search: deferredSearch || undefined,
            category: selectedCategory === 'All' ? undefined : selectedCategory,
            place: selectedPlace === 'All' ? undefined : selectedPlace,
            sort: selectedSort,
            limit: 18,
          },
          viewer.id,
        );

        if (!isCancelled) {
          setFeed(response);
        }
      } catch (caughtError) {
        if (!isCancelled) {
          setMessage(
            caughtError instanceof Error
              ? caughtError.message
              : 'Unable to load the street feed.',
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
  }, [
    viewer,
    deferredSearch,
    selectedCategory,
    selectedPlace,
    selectedSort,
    refreshKey,
  ]);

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

  async function handleVote(postId: string, value: -1 | 1) {
    if (!viewer) {
      return;
    }

    try {
      const response = await castVote(
        { target_type: 'post', target_id: postId, value },
        viewer.id,
      );
      patchPost(response.target as PostRecord);
    } catch (caughtError) {
      setMessage(caughtError instanceof Error ? caughtError.message : 'Vote failed.');
    }
  }

  async function handleBookmark(postId: string) {
    if (!viewer) {
      return;
    }

    try {
      const response = await toggleBookmark(postId, viewer.id);
      patchPost(response.post);
    } catch (caughtError) {
      setMessage(caughtError instanceof Error ? caughtError.message : 'Save failed.');
    }
  }

  async function handleReport(targetType: 'post' | 'user', targetId: string) {
    if (!viewer) {
      return;
    }

    const description = window.prompt('Tell Sheheri what feels off about this.');
    if (!description) {
      return;
    }

    try {
      await reportContent(
        {
          target_type: targetType,
          target_id: targetId,
          description,
        },
        viewer.id,
      );
      setMessage('Report received. Thanks for keeping the street honest.');
    } catch (caughtError) {
      setMessage(caughtError instanceof Error ? caughtError.message : 'Report failed.');
    }
  }

  async function handleBlock(userId: string) {
    if (!viewer) {
      return;
    }

    const confirmed = window.confirm(
      'Block this person? Their stories and replies will disappear from your feed.',
    );

    if (!confirmed) {
      return;
    }

    try {
      await toggleBlock(userId, viewer.id);
      setRefreshKey((value) => value + 1);
      setMessage('Your feed has been updated.');
    } catch (caughtError) {
      setMessage(caughtError instanceof Error ? caughtError.message : 'Block failed.');
    }
  }

  const heroActions = (
    <div className="hero-tools">
      <label className="search-shell">
        <Search size={18} />
        <input
          aria-label="Search stories"
          placeholder="Search place, tag, mood, or category"
          value={searchText}
          onChange={(event) => setSearchText(event.target.value)}
        />
      </label>

      <div className="hero-stat-row">
        <div className="stat-card">
          <span>Stories</span>
          <strong>{feed?.stats.total_posts ?? '...'}</strong>
        </div>
        <div className="stat-card">
          <span>Places</span>
          <strong>{feed?.stats.total_places ?? '...'}</strong>
        </div>
        <div className="stat-card accent">
          <span>Top mood</span>
          <strong>{feed?.filters.top_tags[0]?.name ?? 'urban-hush'}</strong>
        </div>
      </div>
    </div>
  );

  const sidebar = (
    <>
      <section className="sidebar-card">
        <div className="sidebar-card-head">
          <Sparkles size={16} />
          <h3>Spotlight aura</h3>
        </div>
        {feed?.spotlight ? (
          <div className="spotlight-card">
            <p>{feed.spotlight.anonymous_name}</p>
            <strong>{feed.spotlight.aura} aura</strong>
            <span>{feed.spotlight.bio || 'This voice is resonating with the city.'}</span>
          </div>
        ) : (
          <p className="subtle-copy">The strongest local voice shows up here.</p>
        )}
      </section>

      <section className="sidebar-card">
        <div className="sidebar-card-head">
          <TrendingUp size={16} />
          <h3>Trending places</h3>
        </div>
        <div className="sidebar-list">
          {feed?.filters.places.map((place) => (
            <Link key={place} href={`/place/${encodeURIComponent(place)}`} className="sidebar-link">
              <span>{place}</span>
              <ArrowRight size={15} />
            </Link>
          ))}
        </div>
      </section>

      <section className="sidebar-card">
        <div className="sidebar-card-head">
          <Sparkles size={16} />
          <h3>Signal tags</h3>
        </div>
        <div className="tag-cloud">
          {feed?.filters.top_tags.map((tag) => (
            <button
              key={tag.name}
              className="tag-cloud-chip"
              onClick={() => setSearchText(tag.name)}
              type="button"
            >
              #{tag.name}
              <small>{tag.count}</small>
            </button>
          ))}
        </div>
      </section>

      <section className="sidebar-card warm-card">
        <h3>Write like a local</h3>
        <p>
          Great Sheheri stories are specific, place-rooted, and honest about the mood of a
          neighborhood.
        </p>
        <Link href="/post/new" className="secondary-btn">
          Draft a story
        </Link>
      </section>
    </>
  );

  return (
    <AppShell
      viewer={viewer}
      title="Unfiltered stories, grounded in the places people actually live"
      subtitle="The new feed is built around your DB pattern: identity, bookmarks, blocks, reports, aura history, and threaded replies."
      actions={heroActions}
      sidebar={sidebar}
    >
      <section className="panel">
        <div className="panel-head">
          <div>
            <p className="panel-kicker">Street feed</p>
            <h3>What the city is saying right now</h3>
          </div>
          <Link href="/post/new" className="secondary-btn">
            New story
          </Link>
        </div>

        <div className="filter-row">
          {sortOptions.map((option) => (
            <button
              key={option.value}
              className={`filter-chip ${selectedSort === option.value ? 'active' : ''}`}
              onClick={() =>
                startTransition(() => {
                  setSelectedSort(option.value);
                })
              }
              type="button"
            >
              {option.label}
            </button>
          ))}
        </div>

        <div className="filter-row">
          {['All', ...(feed?.filters.categories ?? [])].map((category) => (
            <button
              key={category}
              className={`filter-chip ${selectedCategory === category ? 'active' : ''}`}
              onClick={() =>
                startTransition(() => {
                  setSelectedCategory(category);
                })
              }
              type="button"
            >
              {category}
            </button>
          ))}
        </div>

        <div className="filter-row">
          {['All', ...(feed?.filters.places ?? [])].map((place) => (
            <button
              key={place}
              className={`filter-chip ${selectedPlace === place ? 'active' : ''}`}
              onClick={() =>
                startTransition(() => {
                  setSelectedPlace(place);
                })
              }
              type="button"
            >
              {place}
            </button>
          ))}
        </div>

        {viewerLoading || loading || isPending ? (
          <div className="loader-grid">
            <div className="skeleton-card" />
            <div className="skeleton-card" />
            <div className="skeleton-card" />
          </div>
        ) : null}

        {viewerError ? <div className="notice error">{viewerError}</div> : null}
        {message ? <div className="notice">{message}</div> : null}

        {!loading && feed?.posts.length === 0 ? (
          <div className="empty-state">
            <h3>No stories match these filters</h3>
            <p>Try a different place, a softer search term, or open the feed back up.</p>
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
  );
}
