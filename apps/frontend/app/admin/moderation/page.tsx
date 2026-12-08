'use client';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { AppShell } from '@/components/app-shell';
import {
  decideReport, fetchModerationEvidence, fetchReportedItems, formatRelativeTime, serverDate, setAccountStanding,
  type AccountAction, type ModerationCandidate, type ReportDecision, type ReportedItem, type RestrictedAccount,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

const DECISIONS: Array<[ReportDecision, string]> = [
  ['dismiss', 'Dismiss'], ['warn', 'Warn author'], ['delete_content', 'Remove content'], ['ban_user', 'Ban author'],
];
const STANDING: Array<[AccountAction, string]> = [['active', 'Restore'], ['warning', 'Warn'], ['ghost_mode', 'Ghost mode'], ['banned', 'Ban']];
const LABEL: Record<string, string> = { active: 'Active', warning: 'Warned', ghost_mode: 'Ghost mode', banned: 'Banned' };

/** Moderators' screen: open reports with what was reported, and accounts the
 * automatic ladder is looking at. Every decision asks for a reason, which the
 * record keeps. */
export default function ModerationPage() {
  const { viewer } = useViewer();
  const [tab, setTab] = useState<'reports' | 'accounts'>('reports');
  const [reports, setReports] = useState<ReportedItem[]>([]), [nextReports, setNextReports] = useState<number | null>(null);
  const [candidates, setCandidates] = useState<ModerationCandidate[]>([]), [restricted, setRestricted] = useState<RestrictedAccount[]>([]);
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState<string | null>(null), [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const [r, m] = await Promise.all([fetchReportedItems(), fetchModerationEvidence()]);
      setReports(r.items); setNextReports(r.next_offset); setCandidates(m.candidates); setRestricted(m.restricted);
    } catch (e) { setError(e instanceof Error ? e.message : 'Admin access required.'); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { if (viewer) void load(); }, [viewer?.id, load]);

  async function more() {
    if (nextReports == null) return;
    try { const r = await fetchReportedItems(nextReports); setReports(list => [...list, ...r.items.filter(x => !list.some(y => y.target_id === x.target_id))]); setNextReports(r.next_offset); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load more reports.'); }
  }
  async function decide(item: ReportedItem, action: ReportDecision) {
    if (!item.report_id) return;
    const reason = window.prompt(action === 'dismiss' ? 'Why is this report not a problem? (optional)' : 'Reason, kept in the moderation record (at least 8 characters):') ?? null;
    if (reason === null) return;
    if (action !== 'dismiss' && reason.trim().length < 8) { setError('Give a reason of at least 8 characters.'); return; }
    setBusy(item.target_id); setError(''); setNotice('');
    try {
      const r = await decideReport(item.report_id, action, reason.trim());
      // One decision answers the item: every open report on it is closed.
      setReports(list => list.filter(x => !(x.target_type === item.target_type && x.target_id === item.target_id)));
      setNotice(`${DECISIONS.find(d => d[0] === action)?.[1]}: done (${r.closed} report${r.closed === 1 ? '' : 's'} closed).`);
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not apply the decision.'); }
    finally { setBusy(null); }
  }
  async function stand(userId: string, alias: string, action: AccountAction) {
    const reason = window.prompt(`${STANDING.find(s => s[0] === action)?.[1]} ${alias}: reason, kept in the record (at least 8 characters)`);
    if (!reason) return;
    if (reason.trim().length < 8) { setError('Give a reason of at least 8 characters.'); return; }
    setBusy(userId); setError(''); setNotice('');
    try { const r = await setAccountStanding(userId, action, reason.trim()); setNotice(`${alias}: ${LABEL[r.status] ?? r.status}.`); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not change the account.'); }
    finally { setBusy(null); }
  }

  return <AppShell viewer={viewer} title="Moderation" subtitle="Reports, and accounts the automatic steps are watching. Every decision is recorded with its reason.">
    <div className="review-page">
      <div className="social-feed-tabs" role="group" aria-label="Moderation sections">
        <button aria-pressed={tab === 'reports'} onClick={() => setTab('reports')}>Open reports ({reports.length}{nextReports != null ? '+' : ''})</button>
        <button aria-pressed={tab === 'accounts'} onClick={() => setTab('accounts')}>Accounts ({candidates.length + restricted.length})</button>
      </div>
      {error && <p role="alert" className="form-error">{error}</p>}
      {notice && <p role="status" className="muted">{notice}</p>}
      {loading && <p role="status" className="feed-end">Loading…</p>}
      {tab === 'reports' && <>
        {reports.map(r => <section className="review-card moderation-card" key={`${r.target_type}:${r.target_id}`}>
          <p className="muted">{r.target_type === 'user' ? 'Account' : r.target_type === 'post' ? 'Post' : 'Comment'} · {r.open_reports} open report{r.open_reports === 1 ? '' : 's'} · latest {formatRelativeTime(r.latest_report_at)}</p>
          {r.reasons.map((reason, i) => <blockquote key={i}>{reason.text}<small> · {reason.by ?? 'someone'}</small></blockquote>)}
          {r.target ? <div className="moderation-target">
            {r.target.title && <h2>{r.target.title}</h2>}
            {r.target.text && <p>{r.target.text}</p>}
            <p className="muted">By <Link href={`/profile/${r.target.author.id}`}>{r.target.author.alias}</Link> · {LABEL[r.target.author.status ?? 'active'] ?? r.target.author.status}{r.target.removed ? ' · already removed' : ''}{r.target.post_id ? <> · <Link href={`/post/${r.target.post_id}`}>open post</Link></> : null}</p>
          </div> : <p className="muted">The reported item no longer exists.</p>}
          <div className="social-sheet-actions">{DECISIONS.filter(([action]) => r.target_type === 'user' ? action !== 'delete_content' : true).map(([action, label]) =>
            <button key={action} className={action === 'ban_user' ? 'quiet-button danger-action' : 'quiet-button'} disabled={busy !== null} onClick={() => void decide(r, action)}>{busy === r.target_id ? 'Saving…' : label}</button>)}</div>
        </section>)}
        {!loading && !error && reports.length === 0 && <p className="muted">No open reports.</p>}
        {nextReports != null && <button className="quiet-button" onClick={() => void more()}>Load more reports</button>}
      </>}
      {tab === 'accounts' && <>
        <h2 className="moderation-heading">Reported often, recently</h2>
        {candidates.map(c => <section className="review-card moderation-card" key={c.user_id}>
          <h2><Link href={`/profile/${c.user_id}`}>{c.alias}</Link> <span className="muted">· {LABEL[c.status ?? 'active'] ?? c.status}</span></h2>
          <p className="muted">{c.unique_reporters} people reported {c.reports} times, out of {c.views} who saw the posts{c.ratio != null ? ` (${(c.ratio * 100).toFixed(1)}%)` : ''}.{c.requires_review ? ' Over a threshold: review.' : ''}</p>
          <div className="social-sheet-actions">{STANDING.map(([action, label]) => <button key={action} className={action === 'banned' ? 'quiet-button danger-action' : 'quiet-button'} disabled={busy !== null || c.status === action} onClick={() => void stand(c.user_id, c.alias, action)}>{label}</button>)}</div>
        </section>)}
        {!loading && candidates.length === 0 && <p className="muted">No account has been reported by enough people recently.</p>}
        <h2 className="moderation-heading">Restricted now</h2>
        {restricted.map(a => <section className="review-card moderation-card" key={a.user_id}>
          <h2><Link href={`/profile/${a.user_id}`}>{a.alias}</Link> <span className="muted">· {LABEL[a.status] ?? a.status}</span></h2>
          <p className="muted">Set by {a.set_by}{a.since ? ` ${formatRelativeTime(a.since)}` : ''}{a.ends_at ? ` · ends ${serverDate(a.ends_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}` : ''}</p>
          <div className="social-sheet-actions">{STANDING.map(([action, label]) => <button key={action} className={action === 'banned' ? 'quiet-button danger-action' : 'quiet-button'} disabled={busy !== null || a.status === action} onClick={() => void stand(a.user_id, a.alias, action)}>{label}</button>)}</div>
        </section>)}
        {!loading && restricted.length === 0 && <p className="muted">No account is restricted.</p>}
      </>}
    </div>
  </AppShell>;
}
