'use client';
import { useParams, useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { AppShell } from '@/components/app-shell';
import { CommentThread } from '@/components/comment-thread';
import { PostCard } from '@/components/post-card';
import { castVote, deleteComment, deletePost, fetchPostDetail, newRequestKey, reportContent, submitComment, toggleBlock, toggleBookmark, type CommentRecord, type PostDetailResponse, type PostRecord } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';
export default function PostDetailClient() {
  const { postId } = useParams<{ postId: string }>(), router = useRouter();
  const { viewer } = useViewer(), { t } = useLanguage();
  const [detail, setDetail] = useState<PostDetailResponse | null>(null), [loading, setLoading] = useState(true), [error, setError] = useState(''), [refresh, setRefresh] = useState(0);
  const [body, setBody] = useState(''), [reply, setReply] = useState<CommentRecord | null>(null), [sending, setSending] = useState(false), [notice, setNotice] = useState('');
  const replyKey = useRef(newRequestKey());   // same key while retrying one reply
  useEffect(() => {
    let cancelled = false; setLoading(true); setError(''); setDetail(null);
    fetchPostDetail(postId).then(r => { if (!cancelled) setDetail(r); }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load post.'); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [postId, viewer?.id, refresh]);
  function patch(post: PostRecord) { setDetail(d => d ? { ...d, post } : d); }
  async function report(type: 'post' | 'user' | 'comment', id: string) {
    const reason = window.prompt('What should moderators know?'); if (!reason?.trim()) return;
    if (reason.trim().length < 8) { setNotice('Please add a little more detail to the report.'); return; }
    try { await reportContent({ target_type: type, target_id: id, description: reason.trim() }); setNotice('Report submitted.'); }
    catch (e) { setNotice(e instanceof Error ? e.message : 'Could not submit report.'); }
  }
  async function commentVote(id: string, value: -1 | 0 | 1) {
    const r = await castVote({ target_type: 'comment', target_id: id, value });
    setDetail(d => d ? { ...d, comments: d.comments.map(c => c.id === id ? r.target as CommentRecord : c) } : d);
  }
  async function send() {
    if (!viewer || sending || body.trim().length < 2) return;
    setSending(true); setNotice('');
    try {
      const r = await submitComment(postId, { content: body.trim(), reply_to_id: reply?.id }, replyKey.current);
      replyKey.current = newRequestKey();
      setDetail(d => d ? { ...d, post: r.post, comments: d.comments.some(c => c.id === r.comment.id) ? d.comments : [...d.comments, r.comment] } : d); setBody(''); setReply(null);
    }
    catch (e) { setNotice(e instanceof Error ? e.message : 'Reply failed. Try again.'); }
    finally { setSending(false); }
  }
  async function removeComment(id: string) {
    try {
      await deleteComment(id);
      setDetail(d => d ? { ...d, comments: d.comments.filter(c => c.id !== id), post: { ...d.post, comment_count: Math.max(0, d.post.comment_count - 1) } } : d);
    } catch (e) { setNotice(e instanceof Error ? e.message : 'Could not delete the comment.'); }
  }
  return <AppShell viewer={viewer} hideHero>
    {loading && <p role="status" className="feed-end">Loading post…</p>}
    {error && <div className="social-empty" role="alert"><p>{error}</p><button className="quiet-button" onClick={() => setRefresh(v => v + 1)}>Retry</button></div>}
    {notice && <p className="form-error" role="status">{notice}</p>}
    {detail && <><PostCard post={detail.post} viewerId={viewer?.id} onVote={async (id, value) => patch((await castVote({ target_type: 'post', target_id: id, value })).target as PostRecord)} onBookmark={async (id, saved) => patch((await toggleBookmark(id, saved)).post)} onReport={(type, id) => report(type, id)} onBlock={async id => { await toggleBlock(id); router.push('/'); }} onDelete={async id => { await deletePost(id); router.push('/'); }} />
      <section className="social-replies"><h2>{detail.comments.length} {t('post.comments')}</h2>
        {reply && <div className="reply-target">Replying to {reply.author.anonymous_name}<button className="quiet-button" onClick={() => setReply(null)}>Cancel</button></div>}
        <label className="reply-input"><span className="sr-only">Your reply</span><textarea aria-label="Your reply" maxLength={1200} rows={3} placeholder={t('postDetail.replyPlaceholder')} value={body} onChange={e => setBody(e.target.value)} /></label>
        <button className="primary-btn" disabled={!viewer || sending || body.trim().length < 2} onClick={() => void send()}>{sending ? 'Sending…' : 'Reply'}</button>
        <CommentThread comments={detail.comments} viewerId={viewer?.id} onReply={setReply} onVote={commentVote} onReport={id => void report('comment', id)} onDelete={removeComment} />
      </section></>}
  </AppShell>;
}
