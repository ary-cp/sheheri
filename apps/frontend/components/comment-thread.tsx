'use client';

import type { ReactNode } from 'react';
import { ArrowBigDown, ArrowBigUp, CornerDownRight, Flag, Reply } from 'lucide-react';

import { formatRelativeTime, type CommentRecord } from '@/lib/api';

type CommentThreadProps = {
  comments: CommentRecord[];
  onVote?: (commentId: string, value: -1 | 1) => void;
  onReply?: (comment: CommentRecord) => void;
  onReport?: (commentId: string) => void;
};

function groupComments(comments: CommentRecord[]) {
  const map = new Map<string | null, CommentRecord[]>();

  for (const comment of comments) {
    const key = comment.reply_to_id ?? null;
    const bucket = map.get(key) ?? [];
    bucket.push(comment);
    map.set(key, bucket);
  }

  for (const bucket of map.values()) {
    bucket.sort((left, right) => {
      const scoreDelta = right.vote_score - left.vote_score;
      if (scoreDelta !== 0) {
        return scoreDelta;
      }
      return new Date(left.created_at).getTime() - new Date(right.created_at).getTime();
    });
  }

  return map;
}

export function CommentThread({
  comments,
  onVote,
  onReply,
  onReport,
}: CommentThreadProps) {
  const grouped = groupComments(comments);
  const roots = grouped.get(null) ?? [];

  const renderBranch = (comment: CommentRecord, depth = 0): ReactNode => {
    const children = grouped.get(comment.id) ?? [];

    return (
      <div key={comment.id} className="comment-branch" style={{ ['--depth' as string]: depth }}>
        <article className="comment-card">
          <div className="comment-head">
            <div>
              <strong>{comment.author.anonymous_name}</strong>
              <p>{formatRelativeTime(comment.created_at)}</p>
            </div>
            <span className="metric-pill">{comment.author.aura} aura</span>
          </div>

          {comment.reply_to_author ? (
            <div className="reply-mention">
              <CornerDownRight size={14} />
              replying to {comment.reply_to_author}
            </div>
          ) : null}

          <p className="comment-content">{comment.content}</p>

          {comment.media_url ? (
            <a
              href={comment.media_url}
              className="inline-link"
              target="_blank"
              rel="noreferrer"
            >
              view attached media
            </a>
          ) : null}

          <div className="comment-actions">
            <button
              className={`action-btn ${comment.viewer_vote === 1 ? 'active' : ''}`}
              onClick={() => onVote?.(comment.id, 1)}
              type="button"
            >
              <ArrowBigUp size={16} />
              {comment.vote_score}
            </button>
            <button
              className={`action-btn ${comment.viewer_vote === -1 ? 'negative' : ''}`}
              onClick={() => onVote?.(comment.id, -1)}
              type="button"
            >
              <ArrowBigDown size={16} />
              React
            </button>
            <button className="action-btn" onClick={() => onReply?.(comment)} type="button">
              <Reply size={15} />
              Reply
            </button>
            <button
              className="action-btn subtle-btn"
              onClick={() => onReport?.(comment.id)}
              type="button"
            >
              <Flag size={15} />
              Report
            </button>
          </div>
        </article>

        {children.length > 0 ? (
          <div className="comment-children">
            {children.map((child) => renderBranch(child, depth + 1))}
          </div>
        ) : null}
      </div>
    );
  };

  if (roots.length === 0) {
    return (
      <div className="empty-state">
        <h3>No replies yet</h3>
        <p>Be the first person to add context, agree, disagree, or extend the story.</p>
      </div>
    );
  }

  return <div className="comment-thread">{roots.map((comment) => renderBranch(comment))}</div>;
}
