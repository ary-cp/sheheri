'use client';

import Link from 'next/link';
import {
  ArrowBigDown,
  ArrowBigUp,
  Bookmark,
  Flag,
  MapPin,
  MessageSquare,
  ShieldBan,
  Sparkles,
} from 'lucide-react';

import { formatRelativeTime, type PostRecord } from '@/lib/api';

type PostCardProps = {
  post: PostRecord;
  viewerId?: string | null;
  interactive?: boolean;
  onVote?: (postId: string, value: -1 | 1) => void;
  onBookmark?: (postId: string) => void;
  onReport?: (targetType: 'post' | 'user', targetId: string) => void;
  onBlock?: (userId: string) => void;
};

export function PostCard({
  post,
  viewerId,
  interactive = true,
  onVote,
  onBookmark,
  onReport,
  onBlock,
}: PostCardProps) {
  const canModerateAuthor = interactive && viewerId && viewerId !== post.author.id;

  return (
    <article className="post-card">
      <div className="post-card-head">
        <div className="post-card-meta">
          <span className="category-pill">{post.category}</span>
          <Link href={`/place/${encodeURIComponent(post.place)}`} className="place-link">
            <MapPin size={14} />
            {post.place}
          </Link>
        </div>
        <span className="post-time">{formatRelativeTime(post.created_at)}</span>
      </div>

      <div className="post-author-row">
        <div className="author-stamp">
          <div className="author-avatar">
            {post.author.anonymous_name.slice(0, 1).toUpperCase()}
          </div>
          <div>
            <strong>{post.author.anonymous_name}</strong>
            <p>{post.author.aura} aura</p>
          </div>
        </div>
        <div className="metric-pill">
          <Sparkles size={13} />
          {post.tags.length > 0 ? post.tags[0] : 'city-note'}
        </div>
      </div>

      <Link href={`/post/${post.id}`} className="post-body-link">
        <h3 className="post-title">{post.title}</h3>
        <p className="post-content">{post.content}</p>
      </Link>

      {post.image_url ? (
        <div
          className="post-media"
          style={{ backgroundImage: `linear-gradient(180deg, transparent 0%, rgba(28, 21, 18, 0.35) 100%), url(${post.image_url})` }}
        />
      ) : null}

      <div className="tag-row">
        {post.tags.map((tag) => (
          <span key={tag} className="tag-chip">
            #{tag}
          </span>
        ))}
      </div>

      {interactive ? (
        <div className="post-actions">
          <button
            className={`action-btn ${post.viewer_vote === 1 ? 'active' : ''}`}
            onClick={() => onVote?.(post.id, 1)}
            type="button"
          >
            <ArrowBigUp size={17} />
            {post.vote_score}
          </button>
          <button
            className={`action-btn ${post.viewer_vote === -1 ? 'negative' : ''}`}
            onClick={() => onVote?.(post.id, -1)}
            type="button"
          >
            <ArrowBigDown size={17} />
            Push back
          </button>
          <Link href={`/post/${post.id}`} className="action-btn">
            <MessageSquare size={16} />
            {post.comment_count}
          </Link>
          <button
            className={`action-btn ${post.viewer_bookmarked ? 'active' : ''}`}
            onClick={() => onBookmark?.(post.id)}
            type="button"
          >
            <Bookmark size={15} />
            {post.bookmark_count}
          </button>
          <button
            className="action-btn subtle-btn"
            onClick={() => onReport?.('post', post.id)}
            type="button"
          >
            <Flag size={15} />
            Report
          </button>
          {canModerateAuthor ? (
            <>
              <button
                className="action-btn subtle-btn"
                onClick={() => onReport?.('user', post.author.id)}
                type="button"
              >
                <Flag size={15} />
                Author
              </button>
              <button
                className="action-btn subtle-btn"
                onClick={() => onBlock?.(post.author.id)}
                type="button"
              >
                <ShieldBan size={15} />
                Block
              </button>
            </>
          ) : null}
        </div>
      ) : (
        <div className="post-actions preview-only">
          <span className="metric-pill">{post.vote_score} city votes</span>
          <span className="metric-pill">{post.comment_count} replies</span>
          <span className="metric-pill">{post.bookmark_count} saves</span>
        </div>
      )}
    </article>
  );
}
