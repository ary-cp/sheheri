'use client';

import { useParams } from 'next/navigation';
import { useEffect, useState } from 'react';

import { AppShell } from '@/components/app-shell';
import { PostCard } from '@/components/post-card';
import {
  castVote,
  fetchFeed,
  toggleBookmark,
  type FeedResponse,
  type PostRecord,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

export default function PlaceDetailPage() {
  const params = useParams<{ placeId: string }>();
  const { viewer } = useViewer();
  const [feed, setFeed] = useState<FeedResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const placeName = decodeURIComponent(params.placeId);

  useEffect(() => {
    if (!viewer || !placeName) {
      return;
    }

    let isCancelled = false;
    const loadPlaceFeed = async () => {
      setLoading(true);

      try {
        const response = await fetchFeed({ place: placeName, sort: 'trending', limit: 20 }, viewer.id);
        if (!isCancelled) {
          setFeed(response);
        }
      } finally {
        if (!isCancelled) {
          setLoading(false);
        }
      }
    };

    loadPlaceFeed();

    return () => {
      isCancelled = true;
    };
  }, [viewer, placeName]);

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

  return (
    <AppShell
      viewer={viewer}
      title={placeName}
      subtitle="A place-specific timeline, powered by the post table's place field and your new backend filters."
      sidebar={
        <section className="sidebar-card warm-card">
          <h3>Place snapshot</h3>
          <p>
            {feed?.posts.length ?? 0} stories from this place, spanning multiple moods and categories.
          </p>
        </section>
      }
    >
      <section className="panel">
        <div className="panel-head">
          <div>
            <p className="panel-kicker">Place feed</p>
            <h3>Every story anchored to {placeName}</h3>
          </div>
        </div>

        {loading ? (
          <div className="loader-grid">
            <div className="skeleton-card" />
            <div className="skeleton-card" />
          </div>
        ) : null}

        {!loading && feed?.posts.length === 0 ? (
          <div className="empty-state">
            <h3>No stories here yet</h3>
            <p>Be the first person to define the mood of this place.</p>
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
            />
          ))}
        </div>
      </section>
    </AppShell>
  );
}
