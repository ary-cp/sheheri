'use client';

import Link from 'next/link';
import type { ReactNode } from 'react';
import { CornerDownRight, Flag, Reply, Trash2 } from 'lucide-react';
import { VoteControls } from '@/components/vote-controls';

import { formatRelativeTime, resolveImageUrl, type CommentRecord } from '@/lib/api';
import { useLanguage } from '@/lib/language-context';

type CommentThreadProps = {
  comments: CommentRecord[];
  viewerId?: string | null;
  onVote?: (commentId: string, value: -1 | 0 | 1) => void | Promise<void>;
  onReply?: (comment: CommentRecord) => void;
  onReport?: (commentId: string) => void;
  /** Shown on the viewer's own comments only. */
  onDelete?: (commentId: string) => void | Promise<void>;
};

function groupComments(comments: CommentRecord[]) {
  const map = new Map<string | null, CommentRecord[]>();
  const ids = new Set(comments.map(c => c.id));

  for (const comment of comments) {
    const key = comment.reply_to_id && ids.has(comment.reply_to_id) ? comment.reply_to_id : null;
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
  viewerId,
  onVote,
  onReply,
  onReport,
  onDelete,
}: CommentThreadProps) {
  const { t } = useLanguage();
  const grouped = groupComments(comments);
  const roots = grouped.get(null) ?? [];

  const renderBranch = (comment: CommentRecord, depth = 0): ReactNode => {
    const children = grouped.get(comment.id) ?? [];

    return (
      <div key={comment.id} className="comment-branch">
        <article className="comment-card">
          <header className="comment-head">
            <Link href={`/profile/${comment.author.id}`} className="comment-author-link">
              <strong>{comment.author.anonymous_name}</strong>
              <p>{formatRelativeTime(comment.created_at)}</p>
            </Link>
          </header>

          {comment.reply_to_author && (
            <div className="reply-mention">
              <CornerDownRight size={14} />
              <span>{t('comment.replyingTo')} {comment.reply_to_author}</span>
            </div>
          )}

          <p className="comment-content">{comment.content}</p>

          {resolveImageUrl(comment.media_url) && (
            <a href={resolveImageUrl(comment.media_url)} className="inline-media-link" target="_blank" rel="noreferrer noopener">
              {t('comment.viewMedia')}
            </a>
          )}

          <div className="comment-actions">
            <VoteControls vote={comment.viewer_vote ?? 0} score={comment.vote_score}
              disabled={!onVote || !viewerId || viewerId === comment.author.id}
              onVote={value => onVote?.(comment.id, value)} />
            <button className="action-btn" disabled={!onReply || !viewerId} onClick={() => onReply?.(comment)} type="button">
              <Reply size={15} />
              <span>{t('comment.reply')}</span>
            </button>
            {viewerId && viewerId === comment.author.id ? (onDelete && (
              <button
                className="action-btn"
                onClick={() => { if (window.confirm('Delete your comment? It disappears for everyone.')) void onDelete(comment.id); }}
                type="button"
              >
                <Trash2 size={15} />
                <span>Delete</span>
              </button>
            )) : (
              <button
                className="action-btn"
                disabled={!onReport || !viewerId}
                onClick={() => onReport?.(comment.id)}
                type="button"
              >
                <Flag size={15} />
                <span>{t('comment.report')}</span>
              </button>
            )}
          </div>
        </article>

        {children.length > 0 && (
          <div className="comment-children">
            {children.map((child) => renderBranch(child, depth + 1))}
          </div>
        )}
      </div>
    );
  };

  return (
    <>
      {roots.length === 0 ? (
        <div className="empty-state">
          <h3>{t('comment.emptyTitle')}</h3>
          <p>{t('comment.emptyBody')}</p>
        </div>
      ) : (
        <div className="comment-thread">
          {roots.map((comment) => renderBranch(comment))}
        </div>
      )}

      <style jsx global>{`
        .comment-thread {
          display: flex; flex-direction: column; gap: 16px;
        }
        .comment-branch {
          display: flex; flex-direction: column; gap: 12px;
        }
        .comment-card {
          padding: 16px 20px;
          background: rgba(255, 255, 255, 0.02);
          border: 1px solid var(--glass-border);
          border-radius: 16px;
          transition: border-color 0.2s, background 0.2s;
        }
        .comment-card:hover {
          border-color: rgba(255, 255, 255, 0.15);
          background: rgba(255, 255, 255, 0.03);
        }

        .comment-head {
          display: flex; justify-content: space-between; align-items: center;
          margin-bottom: 12px;
        }
        .comment-author-link {
          display: flex; flex-direction: column; gap: 2px;
          text-decoration: none; color: inherit;
        }
        .comment-author-link strong {
          font-size: 0.95rem; font-weight: 800; color: var(--text);
        }
        .comment-author-link p {
          font-size: 0.7rem; color: var(--muted); font-weight: 600; text-transform: uppercase; margin: 0;
        }

        .metric-pill {
          display: flex; align-items: baseline; gap: 4px;
          padding: 4px 8px; background: var(--accent-soft);
          border: 1px solid var(--border); border-radius: 99px;
        }

        .reply-mention {
          display: flex; align-items: center; gap: 8px; margin-bottom: 8px;
          font-size: 0.8rem; color: var(--accent); font-weight: 600;
        }

        .comment-content {
          font-size: 1rem; line-height: 1.5; color: var(--text2);
          margin: 0 0 16px 0; word-break: break-word;
        }

        .inline-media-link {
          display: inline-block; padding: 6px 12px; margin-bottom: 16px;
          background: rgba(255, 255, 255, 0.05); border-radius: 8px;
          font-size: 0.8rem; font-weight: 700; color: var(--text); text-decoration: none;
        }
        .inline-media-link:hover { background: rgba(255, 255, 255, 0.1); }

        .comment-actions {
          display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
        }
        .action-btn {
          display: flex; align-items: center; gap: 6px;
          padding: 6px 12px; background: transparent; border: 1px solid var(--glass-border);
          border-radius: 8px; color: var(--muted); font-size: 0.75rem; font-weight: 700;
          cursor: pointer; transition: 0.2s;
        }
        .action-btn:hover {
          background: rgba(255, 255, 255, 0.05); color: var(--text); border-color: rgba(255, 255, 255, 0.2);
        }
        .action-btn.active {
          background: var(--accent-soft); color: var(--accent); border-color: var(--accent);
        }
        .rotate-180 { transform: rotate(180deg); }

        .comment-children {
          margin-left: 8px; padding-left: 8px;
          border-left: 2px solid var(--glass-border);
          display: flex; flex-direction: column; gap: 12px;
        }

        .empty-state {
          padding: 40px; text-align: center; background: rgba(255, 255, 255, 0.02);
          border: 1px dashed var(--glass-border); border-radius: 16px;
        }
        .empty-state h3 { font-size: 1.1rem; font-weight: 800; color: var(--text); margin: 0 0 8px; }
        .empty-state p { font-size: 0.85rem; color: var(--muted); margin: 0; }
      `}</style>
    </>
  );
}
