'use client';
import Link from 'next/link';
import { memo, useEffect, useRef, useState } from 'react';
import { BadgeCheck, Bookmark, MapPin, MessageCircle, MoreHorizontal, UserRound } from 'lucide-react';
import { PollCard } from '@/components/poll-card';
import { VoteControls } from '@/components/vote-controls';
import { formatDistance, formatRelativeTime, recordPostView, resolveImageUrl, type PollRecord, type PostRecord } from '@/lib/api';
type PostCardProps = {
  post: PostRecord; viewerId?: string | null; interactive?: boolean;
  onVote?: (id: string, value: -1 | 0 | 1) => void | Promise<void>;
  /** `saved`: the state asked for (not a flip), so a retried tap cannot undo itself. */
  onBookmark?: (id: string, saved: boolean) => void | Promise<void>;
  onReport?: (type: 'post' | 'user', id: string) => void | Promise<void>;
  onBlock?: (id: string) => void | Promise<void>;
  /** Shown on the viewer's own posts only. */
  onDelete?: (id: string) => void | Promise<void>;
  onPollUpdate?: (id: string, poll: PollRecord) => void;
};
function PostCardComponent({ post, viewerId, interactive = true, onVote, onBookmark, onReport, onBlock, onDelete, onPollUpdate }: PostCardProps) {
  const [menu, setMenu] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const actionLock = useRef(false);
  const [optimisticSaved, setOptimisticSaved] = useState<boolean | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const cardRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!interactive || !viewerId || viewerId === post.author.id || !cardRef.current) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let recorded = false;
    const observer = new IntersectionObserver(entries => {
      if (timer) clearTimeout(timer);
      if (entries[0].isIntersecting && !recorded) timer = setTimeout(() => {
        recorded = true; void recordPostView(post.id).catch(() => undefined); observer.disconnect();
      }, 1000);
    }, { threshold: .5 });
    observer.observe(cardRef.current);
    return () => { observer.disconnect(); if (timer) clearTimeout(timer); };
  }, [post.id, viewerId, interactive, post.author.id]);
  useEffect(() => {
    if (!menu) return;
    const close = (event: PointerEvent) => { if (!menuRef.current?.contains(event.target as Node)) setMenu(false); };
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setMenu(false); };
    document.addEventListener('pointerdown', close); document.addEventListener('keydown', escape);
    return () => { document.removeEventListener('pointerdown', close); document.removeEventListener('keydown', escape); };
  }, [menu]);
  async function act(action?: () => void | Promise<void>) {
    if (!action || actionLock.current) return;
    actionLock.current = true;
    setBusy(true); setError('');
    try { await action(); } catch (e) { setError(e instanceof Error ? e.message : 'Could not update. Try again.'); }
    finally { setBusy(false); actionLock.current = false; }
  }
  const saved = optimisticSaved ?? post.viewer_bookmarked;
  const own = !!viewerId && viewerId === post.author.id;
  async function save() {
    if (!onBookmark || actionLock.current) return;
    setOptimisticSaved(!saved);
    try { await act(() => onBookmark(post.id, !saved)); }
    finally { setOptimisticSaved(null); }
  }
  // Without a listed place only the neighbourhood is known: "~".
  const distance = formatDistance(post.distance_m, !post.place_id);
  const image = resolveImageUrl(post.image_url);
  const merchant = post.author.is_verified_business;
  const authorName = merchant ? post.author.business_name || post.author.anonymous_name : post.author.anonymous_name;
  const authorHref = merchant ? `/business/${post.author.id}` : `/profile/${post.author.id}`;
  return <article ref={cardRef} className="social-post">
    <header className="social-post-head">
      <Link href={authorHref} className="anonymous-avatar" aria-label={`${authorName}'s profile`}><UserRound size={17} /></Link>
      <div className="social-author-meta">
        <div className="social-alias-row"><Link href={authorHref} className="social-alias">{authorName}</Link>{merchant && <BadgeCheck size={15} className="merchant-badge" aria-label="Verified merchant" />}</div>
        <div className="social-post-meta">{merchant && post.author.business_category && <span className="merchant-category">{post.author.business_category}</span>}<Link href={`/place/${encodeURIComponent(post.place_id ?? post.place)}`}><MapPin size={11} />{post.place}</Link><span>· {formatRelativeTime(post.created_at)}</span>{distance && <span>· {distance}</span>}</div>
      </div>
      {interactive && (onReport || onBlock || (onDelete && own)) && <div className="social-post-menu" ref={menuRef}><button className="icon-button" aria-label="Post options" aria-expanded={menu} onClick={() => setMenu(!menu)}><MoreHorizontal size={20} /></button>{menu && <div className="social-popover">{onDelete && own && <button className="danger-action" onClick={() => { setMenu(false); if (window.confirm('Delete this post? It disappears for everyone, and cannot be brought back.')) void act(() => onDelete(post.id)); }}>Delete post</button>}{onReport && !own && <button onClick={() => { setMenu(false); void act(() => onReport('post', post.id)); }}>Report post</button>}{onBlock && !own && <button onClick={() => { setMenu(false); void act(() => onBlock(post.author.id)); }}>Block author</button>}</div>}</div>}
    </header>
    <Link href={`/post/${post.id}`} className="social-post-body"><h2>{post.title}</h2><p>{post.content}</p></Link>
    {image && <Link href={`/post/${post.id}`}><img className="social-post-image" src={image} alt={`Photo attached to ${post.title}`} loading="lazy" referrerPolicy="no-referrer" /></Link>}
    {post.poll && <PollCard poll={post.poll} viewerId={viewerId} onUpdate={onPollUpdate ? p => onPollUpdate(post.id, p) : undefined} />}
    <footer className="social-post-actions">
      <VoteControls vote={post.viewer_vote ?? 0} score={post.vote_score} disabled={!interactive || !onVote || !viewerId || viewerId === post.author.id} pending={busy}
        onVote={value => act(() => onVote?.(post.id, value))} />
      <Link href={`/post/${post.id}`} aria-label={`${post.comment_count} replies`}><MessageCircle size={18} /><span>{post.comment_count}</span></Link>
      <button className="save-action" aria-label={saved ? 'Unsave post' : 'Save post'} aria-pressed={saved} data-pending={interactive && !!onBookmark && busy} disabled={!interactive || !onBookmark || busy} onClick={() => void save()}><Bookmark size={18} /></button>
    </footer>
    {error && <p className="form-error" role="alert">{error}</p>}
  </article>;
}
export const PostCard = memo(PostCardComponent);
