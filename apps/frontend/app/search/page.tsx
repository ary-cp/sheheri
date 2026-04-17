'use client';

import { useDeferredValue, useEffect, useState, useTransition } from 'react';
import { Compass, MapPinned, Search, Tags } from 'lucide-react';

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

export default function SearchPage() {
  const { viewer } = useViewer();
  const [feed, setFeed] = useState<FeedResponse | null>(null);
  const [query, setQuery] = useState('');
  const [selectedPlace, setSelectedPlace] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [isPending, startTransition] = useTransition();
  const deferredQuery = useDeferredValue(query);

  useEffect(() => {
    if (!viewer) {
      return;
    }

    let isCancelled = false;
    const loadFeed = async () => {
      setLoading(true);

      try {
        const response = await fetchFeed(
          {
            search: deferredQuery || undefined,
            place: selectedPlace || undefined,
            sort: 'fresh',
            limit: 16,
          },
          viewer.id,
        );

        if (!isCancelled) {
          setFeed(response);
        }
      } catch (caughtError) {
        if (!isCancelled) {
          setMessage(
            caughtError instanceof Error ? caughtError.message : 'Unable to explore right now.',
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
  }, [viewer, deferredQuery, selectedPlace]);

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
    if (!viewer) return;
    const response = await castVote({ target_type: 'post', target_id: postId, value }, viewer.id);
    patchPost(response.target as PostRecord);
  }

  async function handleBookmark(postId: string) {
    if (!viewer) return;
    const response = await toggleBookmark(postId, viewer.id);
    patchPost(response.post);
  }

  async function handleReport(targetType: 'post' | 'user', targetId: string) {
    if (!viewer) return;
    const description = window.prompt('What should moderators know?');
    if (!description) return;
    await reportContent({ target_type: targetType, target_id: targetId, description }, viewer.id);
    setMessage('Report sent.');
  }

  async function handleBlock(userId: string) {
    if (!viewer) return;
    await toggleBlock(userId, viewer.id);
    setSelectedPlace(null);
    setMessage('Blocked. Explore refreshed.');
  }

  const sidebar = (
    <>
      <section className="sidebar-card">
        <div className="sidebar-card-head">
          <Compass size={16} />
          <h3>Explore by place</h3>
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
          <h3>Tag cloud</h3>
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
    <AppShell
      viewer={viewer}
      title="Explore Sheheri like a map made out of stories"
      subtitle="Search by neighborhood, tag, or vibe. This view is tuned for discovery and quick pattern-spotting."
      actions={
        <label className="search-shell">
          <Search size={18} />
          <input
            placeholder="Search place, topic, tag, or category"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
      }
      sidebar={sidebar}
    >
      <section className="panel">
        <div className="panel-head">
          <div>
            <p className="panel-kicker">Atlas mode</p>
            <h3>Discovery results</h3>
          </div>
          <div className="metric-pill">
            {selectedPlace ? `Filtered by ${selectedPlace}` : 'Across every place'}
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
            <h3>No results yet</h3>
            <p>Try a broader term or jump into a trending place from the sidebar.</p>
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
