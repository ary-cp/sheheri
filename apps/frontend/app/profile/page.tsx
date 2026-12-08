'use client';
import Link from 'next/link';
import { Suspense, useEffect, useState, type FormEvent } from 'react';
import { useSearchParams } from 'next/navigation';
import { ArrowDown, ArrowUp, Bookmark, ChevronRight, Download, MapPin, Pencil, Plus, Shield, Trash2, UserRound } from 'lucide-react';
import { AppShell } from '@/components/app-shell';
import { PostCard } from '@/components/post-card';
import { SocialDialog } from '@/components/social-dialog';
import { LegalLinks, when } from '@/components/legal';
import { sameAlias } from '@/components/account-rights';
import { castVote, deleteAccount, deletePost, downloadMyData, fetchProfile, formatRelativeTime, toggleBlock, toggleBookmark, updateProfile, type ProfileResponse, type PostRecord } from '@/lib/api';
import { forgetViewer } from '@/lib/viewer-context';
import { canSignOut, signOut } from '@/components/app-shell';
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';
function isLegacyBonus(reason: string) { return /^(Upvote|Downvote) (received|removed)/.test(reason) || reason.startsWith('community participation (') || reason === 'story bookmarked' || reason === 'bookmark removed'; }
function activityLabel(reason: string) {
  if (reason === 'community participation (upvote)') return 'Vote cast · previous rules';
  if (reason === 'community participation (upvote removed)') return 'Vote removed · previous rules';
  if (reason === 'story bookmarked') return 'Post saved · previous rules';
  if (reason === 'bookmark removed') return 'Save removed · previous rules';
  return /^(Upvote|Downvote) (received|removed)/.test(reason) ? `${reason} · previous rules` : reason;
}
type Tab = 'posts' | 'places' | 'saved' | 'aura';
function profileTab(value: string | null): Tab {
  return value === 'places' || value === 'saved' || value === 'aura' ? value : 'posts';
}
export default function ProfilePage() {
  return <Suspense fallback={<AppShell hideHero><p className="feed-end" role="status">Loading your profile…</p></AppShell>}><ProfileContent /></Suspense>;
}
function ProfileContent() {
  const { viewer, loading: viewerLoading, error: viewerError, setViewer, refreshViewer } = useViewer(), { lang, t } = useLanguage();
  const [unblocking, setUnblocking] = useState<string | null>(null);
  const requestedTab = profileTab(useSearchParams().get('tab'));
  const userId = viewer?.id;
  const [profile, setProfile] = useState<ProfileResponse | null>(null), [loading, setLoading] = useState(true), [refresh, setRefresh] = useState(0);
  const [alias, setAlias] = useState(''), [bio, setBio] = useState(''), [tab, setTab] = useState<Tab>(requestedTab), [editing, setEditing] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [deleting, setDeleting] = useState(false), [confirmAlias, setConfirmAlias] = useState(''), [dataBusy, setDataBusy] = useState(false), [dataError, setDataError] = useState('');
  useEffect(() => { setTab(requestedTab); }, [requestedTab]);
  useEffect(() => {
    if (!userId) { setLoading(false); return; }
    let cancelled = false; setLoading(true); setError('');
    fetchProfile(userId).then(r => { if (!cancelled) { setProfile(r); setViewer(currentViewer(r.viewer)); } }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load profile.'); }).finally(() => { if (!cancelled) setLoading(false); });
    function currentViewer(fresh: ProfileResponse['viewer']) { return { ...fresh, is_admin: viewer?.is_admin }; }
    const onFocus = () => setRefresh(v => v + 1); window.addEventListener('focus', onFocus);
    return () => { cancelled = true; window.removeEventListener('focus', onFocus); };
    // Identity is the fetch key; edits and focus explicitly refresh the profile.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, refresh, setViewer]);
  useEffect(() => {
    if (!profile?.aura_status.next_update_at) return;
    const delay = Math.max(10000, Date.parse(profile.aura_status.next_update_at) - Date.now() + 10000);
    const timer = window.setTimeout(() => setRefresh(v => v + 1), delay);
    return () => window.clearTimeout(timer);
  }, [profile?.aura_status.next_update_at]);
  async function save(e: FormEvent) {
    e.preventDefault(); if (!userId || busy) return;
    setBusy(true); setError('');
    try { const r = await updateProfile({ anonymous_name: alias.trim(), bio: bio.trim() }); setViewer(r.viewer); setProfile(p => p ? { ...p, viewer: r.viewer } : p); setEditing(false); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not save.'); }
    finally { setBusy(false); }
  }
  async function unblock(id: string) {
    if (unblocking) return;
    setUnblocking(id); setError('');
    try {
      const r = await toggleBlock(id);
      if (!r.blocked) setProfile(p => p ? { ...p, blocked_users: p.blocked_users.filter(u => u.id !== id), stats: { ...p.stats, blocks: Math.max(0, p.stats.blocks - 1) } } : p);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not unblock. Try again.'); }
    finally { setUnblocking(null); }
  }
  async function download() {
    if (dataBusy) return;
    setDataBusy(true); setDataError('');
    try { await downloadMyData(); } catch (e) { setDataError(e instanceof Error ? e.message : 'Could not prepare your data.'); }
    finally { setDataBusy(false); }
  }
  async function removeAccount(e: FormEvent) {
    e.preventDefault(); if (dataBusy) return;
    setDataBusy(true); setDataError('');
    try { await deleteAccount(confirmAlias.trim()); forgetViewer(); window.location.href = '/'; }
    catch (err) { setDataError(err instanceof Error ? err.message : 'Could not delete the account.'); setDataBusy(false); }
  }
  function edit() { setAlias(profile?.viewer.anonymous_name ?? viewer?.anonymous_name ?? ''); setBio(profile?.viewer.bio ?? ''); setError(''); setEditing(true); }
  function patch(post: PostRecord) {
    const update = (p: PostRecord) => p.id === post.id ? post : p.author.id === post.author.id ? { ...p, author: post.author } : p;
    setProfile(p => {
      if (!p) return p;
      // The Saved count is the full number from the server; keep it in step with a save or unsave here.
      const before = [...p.posts, ...p.bookmarks].find(item => item.id === post.id)?.viewer_bookmarked;
      const delta = before === undefined || before === post.viewer_bookmarked ? 0 : post.viewer_bookmarked ? 1 : -1;
      return { ...p, posts: p.posts.map(update), bookmarks: p.bookmarks.map(update).filter(v => v.viewer_bookmarked), stats: { ...p.stats, bookmarks: Math.max(0, p.stats.bookmarks + delta) } };
    });
  }
  const person = profile?.viewer ?? viewer;
  const cards = tab === 'posts' ? profile?.posts : profile?.bookmarks;
  return <AppShell viewer={viewer} hideHero>
    <div className="profile-topline"><h1>Your profile</h1><button className="icon-button" aria-label="Edit profile" disabled={!person} onClick={edit}><Pencil size={18} /></button></div>
    {(viewerLoading || (loading && !profile)) && <p className="feed-end" role="status">Loading your profile…</p>}
    {(error || viewerError) && !editing && <div className="profile-feedback" role="alert"><p>{error || viewerError}</p><button className="quiet-button" onClick={() => { if (!viewer) void refreshViewer(); setRefresh(v => v + 1); }}>Retry</button></div>}
    {person && <>
      <section className="profile-identity"><span className="profile-avatar"><UserRound size={31} strokeWidth={1.5} /></span><div><h2>{person.anonymous_name}</h2><p>Your local alias</p></div></section>
      <div className="profile-bio">{person.bio ? <p>{person.bio}</p> : <button onClick={edit}>{lang === 'desi' ? 'Apne baare mein thoda batao.' : 'Add a little about yourself.'}</button>}</div>
      <div className="profile-stats"><div><strong>{profile?.stats.posts ?? '—'}</strong><span>Posts</span></div><div><strong>{profile?.stats.discoveries ?? '—'}</strong><span>Discoveries</span></div><div><strong>{profile?.stats.bookmarks ?? '—'}</strong><span>Saved</span></div></div>
      <button className="profile-aura-card" onClick={() => setTab('aura')} aria-label="View Aura rules and activity"><span className="profile-aura-label">Aura</span><span className="profile-aura-score">{profile?.stats.aura ?? person.aura}<ChevronRight size={18} /></span><span className="profile-aura-copy">Your community reputation. View activity.</span></button>
      <section className="profile-lifetime" aria-label="Lifetime interactions received"><div className="profile-lifetime-heading"><h3>Lifetime interactions</h3><span>Received on your posts &amp; replies</span></div><div className="profile-stats"><div><strong>{profile?.lifetime_interactions.totals.likes ?? '—'}</strong><span><ArrowUp size={13} />Likes</span></div><div><strong>{profile?.lifetime_interactions.totals.dislikes ?? '—'}</strong><span><ArrowDown size={13} />Dislikes</span></div><div><strong>{profile?.lifetime_interactions.totals.bookmarks ?? '—'}</strong><span><Bookmark size={13} />Bookmarks</span></div></div></section>
      <div className="profile-shortcuts"><Link href="/notifications">Notifications<ChevronRight size={15} /></Link><Link href="/rankings">Community rankings<ChevronRight size={15} /></Link><Link href="/business/manage">Business tools<ChevronRight size={15} /></Link>{viewer?.is_admin && <><Link href="/admin/moderation">Moderation<ChevronRight size={15} /></Link><Link href="/admin/places">Review places<ChevronRight size={15} /></Link><Link href="/admin/businesses">Verify businesses<ChevronRight size={15} /></Link><Link href="/admin/grievances">Grievances<ChevronRight size={15} /></Link></>}{canSignOut(viewer) && <button className="quiet-button" onClick={() => { void signOut().catch(e => setError(e instanceof Error ? e.message : 'Could not sign out.')); }}>Sign out</button>}</div>
      {profile && profile.blocked_users.length > 0 && <details className="profile-blocked"><summary>Blocked people ({profile.blocked_users.length})</summary><ul>{profile.blocked_users.map(u => <li key={u.id}><span>{u.anonymous_name}</span><button className="quiet-button" disabled={unblocking === u.id} onClick={() => void unblock(u.id)}>{unblocking === u.id ? 'Unblocking…' : 'Unblock'}</button></li>)}</ul></details>}
      <div className="social-feed-tabs profile-tabs" role="group" aria-label="Profile sections">{([['posts', 'Posts'], ['places', 'Places'], ['saved', 'Saved'], ['aura', 'Aura']] as const).map(([key, title]) => <button key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>{title}</button>)}</div>
      {(tab === 'posts' || tab === 'saved') && <>{profile && cards && (tab === 'posts' ? profile.stats.posts : profile.stats.bookmarks) > cards.length && <p className="feed-end">Showing the newest {cards.length} of {tab === 'posts' ? profile.stats.posts : profile.stats.bookmarks}.</p>}{cards?.map(p => <PostCard key={p.id} post={p} viewerId={userId} onVote={async (id, value) => patch((await castVote({ target_type: 'post', target_id: id, value })).target as PostRecord)} onBookmark={async (id, saved) => patch((await toggleBookmark(id, saved)).post)} onDelete={tab === 'posts' ? async id => { await deletePost(id); setProfile(p => p ? { ...p, posts: p.posts.filter(x => x.id !== id), stats: { ...p.stats, posts: Math.max(0, p.stats.posts - 1) } } : p); } : undefined} />)}{profile && !cards?.length && <div className={`social-empty ${tab === 'saved' ? 'saved-empty' : ''}`}>{tab === 'saved' && <span className="saved-empty-icon" aria-hidden="true"><Bookmark size={26} strokeWidth={1.5} /></span>}<h2>{tab === 'posts' ? 'Your first post starts here.' : t('bookmarks.emptyTitle')}</h2><p>{tab === 'posts' ? 'Ask, share or start a conversation nearby.' : t('bookmarks.emptyBody')}</p><Link href={tab === 'posts' ? '/post/new' : '/'} className="quiet-button">{tab === 'posts' ? <><Plus size={15} />Create a post</> : t('bookmarks.browse')}</Link></div>}</>}
      {tab === 'places' && <div className="profile-place-section"><p className="profile-section-copy">Your discoveries and submissions. Pending places stay private.</p>{profile?.discoveries.map(p => <Link key={p.id} href={`/place/${p.id}`} className="profile-place-row"><span className="profile-place-icon"><MapPin size={19} /></span><span><strong>{p.name}</strong><small>{p.category} · {p.status === 'approved' ? p.show_credit ? 'Discoverer credit visible' : 'Discoverer credit hidden' : p.status === 'pending' ? 'Visible only to you and moderators' : p.review_note || 'Not approved'}</small></span><span className={`profile-place-status ${p.status}`}>{p.status === 'approved' ? 'Live' : p.status === 'pending' ? 'Pending' : 'Reviewed'}</span></Link>)}{profile && !profile.discoveries.length && <div className="social-empty"><h2>Know a place we missed?</h2><p>Add it to the map. Approved discoveries earn {profile.aura_rules.approved_discovery} Aura.</p><Link href="/explore" className="quiet-button"><MapPin size={15} />Explore places</Link></div>}</div>}
      {tab === 'aura' && profile && <section className="profile-aura-section"><h2>How Aura works</h2><p className="profile-section-copy">Aura reflects eligible community response across your posts and replies. Popular posts earn progressively less per extra vote.</p><div className="profile-privacy"><Shield size={15} /><p>{profile.aura_status.delayed ? 'Aura updates are delayed. Your last published score stays visible.' : `Updated in ${profile.aura_rules.publish_minutes}-minute batches, in ${profile.aura_rules.display_step}-point steps.`}{profile.aura_status.published_at && ` Last published ${formatRelativeTime(profile.aura_status.published_at)}.`}</p></div><div className="profile-milestones"><div className="profile-milestone"><div className="profile-milestone-title"><span><ArrowUp size={17} />Community response</span></div><p>Likes and dislikes count using their latest state. At least {profile.aura_rules.min_voters} eligible accounts and sufficient weighted votes are needed.</p></div><div className="profile-milestone"><div className="profile-milestone-title"><span><Bookmark size={17} />Useful posts</span></div><p>A save adds a small bonus only when that person also upvoted. Save bonuses are capped at {profile.aura_rules.bookmark_bonus_cap_percent}% of the vote contribution.</p></div><div className="profile-milestone"><div className="profile-milestone-title"><span><Shield size={17} />Fair contribution limits</span></div><p>One account can qualify on the first {profile.aura_rules.pair_daily_cap} different posts or replies from one author first interacted with each day. Content created on one day can contribute at most {profile.aura_rules.author_daily_cap} positive Aura in total.</p></div></div><p className="profile-section-copy">Accounts under 24 hours old have no vote weight, accounts aged 1–7 days have reduced weight, and accounts under a moderator voting hold do not qualify. Account age is not identity verification.</p><div className="profile-discovery-rule"><MapPin size={18} /><span>Approved discovery</span><strong>+{profile.aura_rules.approved_discovery} Aura</strong></div><p className="profile-section-copy">Discovery rewards and moderator adjustments publish immediately. Your own interactions earn nothing. Removing or switching a vote cannot accumulate rewards; it changes the next batch calculation. Lifetime activity totals retain first reactions, while Aura uses current eligible response.</p><div className="profile-privacy"><Shield size={15} /><p>Aura never falls below zero. It reflects community activity, not verified identity or proof that a post is true. Downvotes alone never trigger a ban.</p></div><h3>Recent Aura activity</h3>{profile.aura_history.some(e => isLegacyBonus(e.reason) || e.reason.startsWith('Lifetime')) && <p className="profile-section-copy">Earlier entries used previous rules. New updates use the karma policy.</p>}{profile.aura_history.length ? <ol className="profile-aura-history">{profile.aura_history.map(e => <li key={e.id}><span><strong>{activityLabel(e.reason)}</strong><small>{formatRelativeTime(e.created_at)}</small></span><b className={e.change > 0 ? 'positive' : ''}>{e.change > 0 ? '+' : ''}{e.change}</b></li>)}</ol> : <p className="profile-section-copy">Your first reputation update will appear here.</p>}</section>}
      <p className="profile-private-note"><Shield size={12} />Saved posts and Aura activity are visible only to you.</p>
      <section className="profile-data" aria-labelledby="profile-data-heading">
        <h3 id="profile-data-heading">Your data</h3>
        <p>Download a copy of everything Sheheri keeps about you, or delete your account for good. Deleting it also withdraws your consent to the privacy notice.</p>
        {viewer?.consent?.accepted_at && <p className="muted">You accepted the privacy notice (version {viewer.consent.accepted_version}) on {when(viewer.consent.accepted_at)}.</p>}
        <div className="profile-data-actions">
          <button className="quiet-button" disabled={dataBusy} onClick={() => void download()}><Download size={15} />{dataBusy && !deleting ? 'Preparing…' : 'Download my data'}</button>
          <button className="quiet-button danger-action" onClick={() => { setConfirmAlias(''); setDataError(''); setDeleting(true); }}><Trash2 size={15} />Delete account</button>
        </div>
        {dataError && !deleting && <p className="form-error" role="alert">{dataError}</p>}
        <LegalLinks />
      </section>
    </>}
    {deleting && person && <SocialDialog title="Delete your account" onClose={() => { if (!dataBusy) setDeleting(false); }}><form className="place-form" onSubmit={removeAccount}>
      <p>Your alias, bio, posts, comments, saved posts and the messages you sent are deleted, for good. This cannot be undone. Votes you gave stay in the totals, without your name.</p>
      <p className="muted">Where Indian law asks for it, a sealed record of your sign-in details and of any reported posts or comments is kept for 180 days, only for legal requests, then erased.</p>
      {!canSignOut(viewer) && <p className="muted">Download your data first if you want a copy: this anonymous account cannot be recovered.</p>}
      <label>Type your alias, <strong>{person.anonymous_name}</strong>, to confirm<input autoComplete="off" value={confirmAlias} onChange={e => setConfirmAlias(e.target.value)} /></label>
      {dataError && <p className="form-error" role="alert">{dataError}</p>}
      <button className="primary-btn danger-action" disabled={dataBusy || !sameAlias(confirmAlias, person.anonymous_name)}>{dataBusy ? 'Deleting…' : 'Delete my account'}</button>
    </form></SocialDialog>}
    {editing && <SocialDialog title="Edit your profile" onClose={() => { if (!busy) setEditing(false); }}><form className="place-form" onSubmit={save}><p>Your alias and bio are public. Keep your primary identity out of them.</p><label>Alias<input required minLength={3} maxLength={30} value={alias} onChange={e => setAlias(e.target.value)} /></label><label>Bio<textarea rows={3} maxLength={240} value={bio} onChange={e => setBio(e.target.value)} placeholder="A little about you, without the personal details." /></label>{error && <p className="form-error" role="alert">{error}</p>}<button className="primary-btn" disabled={busy}>{busy ? 'Saving…' : 'Save changes'}</button></form></SocialDialog>}
  </AppShell>;
}
