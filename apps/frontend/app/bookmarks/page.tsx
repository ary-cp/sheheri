'use client';

import { useEffect, useState } from 'react';

import { AppShell } from '@/components/app-shell';
import { PostCard } from '@/components/post-card';
import {
  castVote,
  fetchProfile,
  toggleBookmark,
  type PostRecord,
  type ProfileResponse,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

export default function BookmarksPage() {
  const { viewer } = useViewer();
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!viewer) return;

    let isCancelled = false;
    const loadProfile = async () => {
      setLoading(true);

      try {
        const response = await fetchProfile(viewer.id, viewer.id);
        if (!isCancelled) {
          setProfile(response);
        }
      } finally {
        if (!isCancelled) {
          setLoading(false);
        }
      }
    };

    loadProfile();

    return () => {
      isCancelled = true;
    };
  }, [viewer]);

  function patchPost(updatedPost: PostRecord) {
    setProfile((currentProfile) =>
      currentProfile
        ? {
            ...currentProfile,
            bookmarks: currentProfile.bookmarks
              .map((post) => (post.id === updatedPost.id ? updatedPost : post))
              .filter((post) => post.viewer_bookmarked),
          }
        : currentProfile,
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
      title="Your saved map of the city"
      subtitle="Bookmarks are implemented directly from the schema and grouped here as a personal reading list."
    >
      <section className="panel">
        <div className="panel-head">
          <div>
            <p className="panel-kicker">Saved stories</p>
            <h3>Return to the places worth remembering</h3>
          </div>
        </div>

        {loading ? (
          <div className="loader-grid">
            <div className="skeleton-card" />
            <div className="skeleton-card" />
          </div>
        ) : null}

        {!loading && profile?.bookmarks.length === 0 ? (
          <div className="empty-state">
            <h3>No saved stories yet</h3>
            <p>When a post sticks with you, save it and it shows up here.</p>
          </div>
        ) : null}

        <div className="stack">
          {profile?.bookmarks.map((post) => (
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
