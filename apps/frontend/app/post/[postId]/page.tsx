'use client';

import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { CornerDownRight, MessageCircleMore } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import { CommentThread } from '@/components/comment-thread';
import { PostCard } from '@/components/post-card';
import {
  castVote,
  fetchPostDetail,
  reportContent,
  submitComment,
  toggleBlock,
  toggleBookmark,
  type CommentRecord,
  type PostDetailResponse,
  type PostRecord,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

export default function PostDetailPage() {
  const params = useParams<{ postId: string }>();
  const router = useRouter();
  const { viewer } = useViewer();
  const [detail, setDetail] = useState<PostDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [commentBody, setCommentBody] = useState('');
  const [commentMedia, setCommentMedia] = useState('');
  const [replyTarget, setReplyTarget] = useState<CommentRecord | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!viewer || !params.postId) {
      return;
    }

    let isCancelled = false;
    const loadPost = async () => {
      setLoading(true);

      try {
        const response = await fetchPostDetail(params.postId, viewer.id);
        if (!isCancelled) {
          setDetail(response);
        }
      } catch (caughtError) {
        if (!isCancelled) {
          setMessage(caughtError instanceof Error ? caughtError.message : 'Unable to load post.');
        }
      } finally {
        if (!isCancelled) {
          setLoading(false);
        }
      }
    };

    loadPost();

    return () => {
      isCancelled = true;
    };
  }, [viewer, params.postId]);

  function patchPost(updatedPost: PostRecord) {
    setDetail((currentDetail) =>
      currentDetail
        ? {
            ...currentDetail,
            post: updatedPost,
            related_posts: currentDetail.related_posts.map((post) =>
              post.id === updatedPost.id ? updatedPost : post,
            ),
          }
        : currentDetail,
    );
  }

  function patchComment(updatedComment: CommentRecord) {
    setDetail((currentDetail) =>
      currentDetail
        ? {
            ...currentDetail,
            comments: currentDetail.comments.map((comment) =>
              comment.id === updatedComment.id ? updatedComment : comment,
            ),
          }
        : currentDetail,
    );
  }

  async function handleVote(targetType: 'post' | 'comment', targetId: string, value: -1 | 1) {
    if (!viewer) return;
    const response = await castVote({ target_type: targetType, target_id: targetId, value }, viewer.id);
    if (targetType === 'post') {
      patchPost(response.target as PostRecord);
    } else {
      patchComment(response.target as CommentRecord);
    }
  }

  async function handleBookmark() {
    if (!viewer || !detail) return;
    const response = await toggleBookmark(detail.post.id, viewer.id);
    patchPost(response.post);
  }

  async function handleReport(targetType: 'post' | 'comment' | 'user', targetId: string) {
    if (!viewer) return;
    const description = window.prompt('What should moderators know?');
    if (!description) return;
    await reportContent({ target_type: targetType, target_id: targetId, description }, viewer.id);
    setMessage('Report submitted.');
  }

  async function handleBlock(userId: string) {
    if (!viewer) return;
    const confirmed = window.confirm(
      'Block this author and return to the feed? Their stories and replies will be hidden.',
    );
    if (!confirmed) return;
    await toggleBlock(userId, viewer.id);
    router.push('/');
  }

  async function handleSubmitComment() {
    if (!viewer || !detail) return;
    if (commentBody.trim().length < 2) {
      setMessage('Write a fuller reply first.');
      return;
    }

    setSubmitting(true);
    setMessage(null);

    try {
      const response = await submitComment(
        detail.post.id,
        {
          content: commentBody,
          reply_to_id: replyTarget?.id ?? null,
          media_url: commentMedia || null,
        },
        viewer.id,
      );

      setDetail((currentDetail) =>
        currentDetail
          ? {
              ...currentDetail,
              post: response.post,
              comments: [...currentDetail.comments, response.comment],
            }
          : currentDetail,
      );
      setCommentBody('');
      setCommentMedia('');
      setReplyTarget(null);
    } catch (caughtError) {
      setMessage(caughtError instanceof Error ? caughtError.message : 'Reply failed.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AppShell
      viewer={viewer}
      title="Post detail, built for threaded context"
      subtitle="Comments, replies, moderation, bookmarks, aura, and related stories all live together here."
      sidebar={
        <section className="sidebar-card">
          <div className="sidebar-card-head">
            <MessageCircleMore size={16} />
            <h3>Related stories</h3>
          </div>
          <div className="sidebar-stack">
            {detail?.related_posts.map((post) => (
              <PostCard key={post.id} post={post} interactive={false} />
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

      {detail ? (
        <>
          <section className="panel">
            <PostCard
              post={detail.post}
              viewerId={viewer?.id}
              onVote={(postId, value) => handleVote('post', postId, value)}
              onBookmark={() => handleBookmark()}
              onReport={handleReport}
              onBlock={handleBlock}
            />
          </section>

          <section className="panel">
            <div className="panel-head">
              <div>
                <p className="panel-kicker">Reply composer</p>
                <h3>Extend the conversation</h3>
              </div>
              {replyTarget ? (
                <button className="secondary-btn" onClick={() => setReplyTarget(null)} type="button">
                  Clear reply target
                </button>
              ) : null}
            </div>

            {replyTarget ? (
              <div className="reply-banner">
                <CornerDownRight size={15} />
                replying to {replyTarget.author.anonymous_name}
              </div>
            ) : null}

            <textarea
              className="text-area"
              placeholder="Add context, disagree with care, or leave a sharper observation."
              value={commentBody}
              onChange={(event) => setCommentBody(event.target.value)}
              rows={5}
            />

            <input
              className="input-field"
              placeholder="Optional media URL"
              value={commentMedia}
              onChange={(event) => setCommentMedia(event.target.value)}
            />

            <div className="row-actions">
              <button className="primary-btn" onClick={handleSubmitComment} disabled={submitting} type="button">
                {submitting ? 'Posting reply...' : 'Post reply'}
              </button>
              <Link href={`/place/${encodeURIComponent(detail.post.place)}`} className="secondary-btn">
                More from {detail.post.place}
              </Link>
            </div>
          </section>

          <section className="panel">
            <div className="panel-head">
              <div>
                <p className="panel-kicker">Thread</p>
                <h3>{detail.comments.length} replies</h3>
              </div>
            </div>

            <CommentThread
              comments={detail.comments}
              onVote={(commentId, value) => handleVote('comment', commentId, value)}
              onReply={setReplyTarget}
              onReport={(commentId) => handleReport('comment', commentId)}
            />
          </section>
        </>
      ) : null}
    </AppShell>
  );
}
