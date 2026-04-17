'use client';

import { useEffect, useState } from 'react';
import { ShieldBan, Sparkles } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import { PostCard } from '@/components/post-card';
import {
  castVote,
  fetchProfile,
  toggleBlock,
  toggleBookmark,
  updateProfile,
  type PostRecord,
  type ProfileResponse,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

export default function ProfilePage() {
  const { viewer, refreshViewer } = useViewer();
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [form, setForm] = useState({
    username: '',
    anonymous_name: '',
    bio: '',
    pronouns: '',
    age: '',
    profile_image: '',
  });

  useEffect(() => {
    if (!viewer) {
      return;
    }

    let isCancelled = false;
    const loadProfile = async () => {
      setLoading(true);

      try {
        const response = await fetchProfile(viewer.id, viewer.id);
        if (!isCancelled) {
          setProfile(response);
          setForm({
            username: response.viewer.username || '',
            anonymous_name: response.viewer.anonymous_name || '',
            bio: response.viewer.bio || '',
            pronouns: response.viewer.pronouns || '',
            age: response.viewer.age ? String(response.viewer.age) : '',
            profile_image: response.viewer.profile_image || '',
          });
        }
      } catch (caughtError) {
        if (!isCancelled) {
          setMessage(caughtError instanceof Error ? caughtError.message : 'Unable to load profile.');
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
            posts: currentProfile.posts.map((post) =>
              post.id === updatedPost.id ? updatedPost : post,
            ),
            bookmarks: currentProfile.bookmarks.map((post) =>
              post.id === updatedPost.id ? updatedPost : post,
            ),
          }
        : currentProfile,
    );
  }

  async function handleSaveProfile() {
    if (!viewer) {
      return;
    }

    setSaving(true);
    setMessage(null);

    try {
      const response = await updateProfile(viewer.id, {
        username: form.username,
        anonymous_name: form.anonymous_name.trim() || profile?.viewer.anonymous_name,
        bio: form.bio,
        pronouns: form.pronouns,
        age: form.age ? Number(form.age) : null,
        profile_image: form.profile_image || undefined,
      });

      setProfile((currentProfile) =>
        currentProfile
          ? {
              ...currentProfile,
              viewer: response.viewer,
            }
          : currentProfile,
      );
      await refreshViewer();
      setMessage('Profile refreshed.');
    } catch (caughtError) {
      setMessage(caughtError instanceof Error ? caughtError.message : 'Save failed.');
    } finally {
      setSaving(false);
    }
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

  async function handleUnblock(blockedId: string) {
    if (!viewer) return;
    await toggleBlock(blockedId, viewer.id);
    const refreshed = await fetchProfile(viewer.id, viewer.id);
    setProfile(refreshed);
  }

  return (
    <AppShell
      viewer={viewer}
      title="Your identity layer"
      subtitle="This page uses the user, bookmark, aura history, and block tables from your DB pattern."
      sidebar={
        <section className="sidebar-card">
          <div className="sidebar-card-head">
            <Sparkles size={16} />
            <h3>Aura ledger</h3>
          </div>
          <div className="timeline">
            {profile?.aura_history.map((entry) => (
              <div key={entry.id} className="timeline-item">
                <strong className={entry.change > 0 ? 'tone-positive' : 'tone-negative'}>
                  {entry.change > 0 ? `+${entry.change}` : entry.change}
                </strong>
                <div>
                  <p>{entry.reason}</p>
                  <small>{new Date(entry.created_at).toLocaleString('en-IN')}</small>
                </div>
              </div>
            ))}
          </div>
        </section>
      }
    >
      {loading ? (
        <div className="loader-grid">
          <div className="skeleton-card" />
          <div className="skeleton-card" />
        </div>
      ) : null}

      {message ? <div className="notice">{message}</div> : null}

      {profile ? (
        <>
          <section className="panel profile-grid">
            <div className="profile-card">
              <div className="panel-head">
                <div>
                  <p className="panel-kicker">Profile editor</p>
                  <h3>Adjust the identity people see</h3>
                </div>
                <button className="primary-btn" onClick={handleSaveProfile} disabled={saving} type="button">
                  {saving ? 'Saving...' : 'Save profile'}
                </button>
              </div>

              <div className="profile-stats">
                <div className="stat-tile">
                  <span>Stories</span>
                  <strong>{profile.stats.posts}</strong>
                </div>
                <div className="stat-tile">
                  <span>Replies</span>
                  <strong>{profile.stats.comments}</strong>
                </div>
                <div className="stat-tile accent">
                  <span>Aura</span>
                  <strong>{profile.stats.aura}</strong>
                </div>
              </div>

              <label className="field-label">
                Username
                <input
                  className="input-field"
                  value={form.username}
                  onChange={(event) => setForm((current) => ({ ...current, username: event.target.value }))}
                />
              </label>

              <label className="field-label">
                Anonymous display name
                <input
                  className="input-field"
                  value={form.anonymous_name}
                  onChange={(event) =>
                    setForm((current) => ({ ...current, anonymous_name: event.target.value }))
                  }
                />
              </label>

              <label className="field-label">
                Bio
                <textarea
                  className="text-area"
                  rows={4}
                  value={form.bio}
                  onChange={(event) => setForm((current) => ({ ...current, bio: event.target.value }))}
                />
              </label>

              <div className="two-up">
                <label className="field-label">
                  Pronouns
                  <input
                    className="input-field"
                    value={form.pronouns}
                    onChange={(event) =>
                      setForm((current) => ({ ...current, pronouns: event.target.value }))
                    }
                  />
                </label>

                <label className="field-label">
                  Age
                  <input
                    className="input-field"
                    value={form.age}
                    onChange={(event) => setForm((current) => ({ ...current, age: event.target.value }))}
                  />
                </label>
              </div>

              <label className="field-label">
                Profile image URL
                <input
                  className="input-field"
                  value={form.profile_image}
                  onChange={(event) =>
                    setForm((current) => ({ ...current, profile_image: event.target.value }))
                  }
                />
              </label>
            </div>

            <div className="profile-card">
              <div className="panel-head">
                <div>
                  <p className="panel-kicker">Blocks</p>
                  <h3>People hidden from your feed</h3>
                </div>
                <div className="metric-pill">{profile.stats.blocks} active</div>
              </div>

              {profile.blocked_users.length === 0 ? (
                <div className="empty-state compact">
                  <h3>No blocks yet</h3>
                  <p>When you block someone, they appear here for quick release.</p>
                </div>
              ) : (
                <div className="sidebar-list">
                  {profile.blocked_users.map((blockedUser) => (
                    <div key={blockedUser.id} className="sidebar-link static">
                      <div>
                        <strong>{blockedUser.anonymous_name}</strong>
                        <small>{blockedUser.aura} aura</small>
                      </div>
                      <button
                        className="secondary-btn"
                        onClick={() => handleUnblock(blockedUser.id)}
                        type="button"
                      >
                        <ShieldBan size={14} />
                        Unblock
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>

          <section className="panel">
            <div className="panel-head">
              <div>
                <p className="panel-kicker">Recent stories</p>
                <h3>Your published feed</h3>
              </div>
            </div>

            <div className="stack">
              {profile.posts.map((post) => (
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
        </>
      ) : null}
    </AppShell>
  );
}
