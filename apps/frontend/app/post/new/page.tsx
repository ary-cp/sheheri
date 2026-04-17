'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { ImagePlus, MapPin, PenSquare, Tags } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import { PostCard } from '@/components/post-card';
import { createPost, type PostRecord } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

const categories = ['Campus', 'Cafe', 'Nightlife', 'Culture', 'Food', 'Commute'];

export default function CreatePostPage() {
  const router = useRouter();
  const { viewer } = useViewer();
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [place, setPlace] = useState('');
  const [category, setCategory] = useState('Campus');
  const [tagsText, setTagsText] = useState('');
  const [imageUrl, setImageUrl] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const tags = tagsText
    .split(',')
    .map((entry) => entry.trim())
    .filter(Boolean)
    .slice(0, 6);

  const previewPost: PostRecord = {
    id: 'preview',
    title: title || 'A headline that sounds like a local finally telling the truth',
    content:
      content ||
      'Use this space to describe the mood, the people, the timing, and what the place really feels like when nobody is pretending.',
    image_url: imageUrl || null,
    tags: tags.length > 0 ? tags : ['city-note', 'after-hours'],
    place: place || 'Pick the exact place',
    category,
    created_at: new Date().toISOString(),
    vote_score: 28,
    comment_count: 7,
    bookmark_count: 15,
    report_count: 0,
    viewer_vote: null,
    viewer_bookmarked: false,
    author: viewer ?? {
      id: 'preview',
      username: 'Street voice',
      anonymous_name: 'preview_signal',
      bio: 'Preview mode',
      pronouns: null,
      age: null,
      profile_image: null,
      created_at: new Date().toISOString(),
      is_deleted: false,
      is_banned: false,
      aura: 0,
    },
  };

  async function handleSubmit() {
    if (!viewer) {
      setMessage('Waiting for your local identity to boot.');
      return;
    }

    if (title.trim().length < 6 || content.trim().length < 16 || place.trim().length < 2) {
      setMessage('Add a stronger title, a fuller story, and the exact place.');
      return;
    }

    setSaving(true);
    setMessage(null);

    try {
      const response = await createPost(
        {
          title,
          content,
          place,
          category,
          tags,
          image_url: imageUrl || null,
        },
        viewer.id,
      );
      router.push(`/post/${response.post.id}`);
    } catch (caughtError) {
      setMessage(caughtError instanceof Error ? caughtError.message : 'Unable to publish.');
    } finally {
      setSaving(false);
    }
  }

  return (
    <AppShell
      viewer={viewer}
      title="Draft a story that feels like it belongs to the street"
      subtitle="This composer is built around your post schema: title, content, image, tags, place, category, and a strong preview loop."
      actions={
        <div className="hero-stat-row">
          <div className="stat-card">
            <span>Character guide</span>
            <strong>{content.length} / 2200</strong>
          </div>
          <div className="stat-card accent">
            <span>Tags added</span>
            <strong>{tags.length}</strong>
          </div>
        </div>
      }
      sidebar={
        <section className="sidebar-card warm-card">
          <h3>What makes a Sheheri post work</h3>
          <p>Lead with the place, then describe the behavior, mood, or pattern that regular maps miss.</p>
        </section>
      }
    >
      <section className="composer-grid">
        <div className="panel composer-form">
          <div className="panel-head">
            <div>
              <p className="panel-kicker">Composer</p>
              <h3>Shape the story</h3>
            </div>
            <button className="primary-btn" onClick={handleSubmit} disabled={saving} type="button">
              <PenSquare size={16} />
              {saving ? 'Publishing...' : 'Publish'}
            </button>
          </div>

          <label className="field-label">
            Story title
            <input
              className="input-field"
              placeholder="What is the truth about this place?"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>

          <label className="field-label">
            Place
            <div className="input-with-icon">
              <MapPin size={16} />
              <input
                className="input-field"
                placeholder="Connaught Place, Khan Market, Indiranagar..."
                value={place}
                onChange={(event) => setPlace(event.target.value)}
              />
            </div>
          </label>

          <div className="filter-row">
            {categories.map((option) => (
              <button
                key={option}
                className={`filter-chip ${category === option ? 'active' : ''}`}
                onClick={() => setCategory(option)}
                type="button"
              >
                {option}
              </button>
            ))}
          </div>

          <label className="field-label">
            Story
            <textarea
              className="text-area"
              placeholder="Describe the real atmosphere, the pattern, the people, and why this place stays in your head."
              value={content}
              onChange={(event) => setContent(event.target.value)}
              rows={8}
            />
          </label>

          <label className="field-label">
            Tags
            <div className="input-with-icon">
              <Tags size={16} />
              <input
                className="input-field"
                placeholder="after-hours, soft-launch, student-zone"
                value={tagsText}
                onChange={(event) => setTagsText(event.target.value)}
              />
            </div>
          </label>

          <label className="field-label">
            Optional image URL
            <div className="input-with-icon">
              <ImagePlus size={16} />
              <input
                className="input-field"
                placeholder="https://..."
                value={imageUrl}
                onChange={(event) => setImageUrl(event.target.value)}
              />
            </div>
          </label>

          {message ? <div className="notice">{message}</div> : null}
        </div>

        <div className="panel composer-preview">
          <div className="panel-head">
            <div>
              <p className="panel-kicker">Live preview</p>
              <h3>How the city will see it</h3>
            </div>
          </div>
          <PostCard post={previewPost} interactive={false} />
        </div>
      </section>
    </AppShell>
  );
}
