'use client';
import { useCallback, useEffect, useState } from 'react';
import { AppShell } from '@/components/app-shell';
import { when } from '@/components/legal';
import { answerGrievance, fetchGrievanceQueue, type OfficerGrievance } from '@/lib/api';
import { GRIEVANCE_CHOICES } from '@/lib/legal-text';
import { useViewer } from '@/lib/use-viewer';

type View = 'open' | 'closed' | 'all';
const VIEWS: Array<[View, string]> = [['open', 'Open'], ['closed', 'Closed'], ['all', 'All']];
const STATUS: Record<OfficerGrievance['status'], string> = { open: 'New', in_progress: 'In progress', resolved: 'Resolved', rejected: 'Rejected' };
const URGENT = new Set(['intimate_image', 'impersonation']);

/** Only an address of this or another web site becomes a link (never javascript: and the like). */
function TargetLink({ target }: { target: string }) {
  const safe = /^https?:\/\//i.test(target) || /^\/(?!\/)/.test(target);
  return safe ? <a href={target} target="_blank" rel="noreferrer noopener">{target}</a> : <span>{target}</span>;
}

/** The grievance officer's queue: the nearest deadline first, urgent before
 * the rest. Resolving or rejecting needs an answer, which the person reads
 * (and is notified of when they have an account). */
export default function GrievanceQueuePage() {
  const { viewer } = useViewer();
  const [view, setView] = useState<View>('open');
  const [items, setItems] = useState<OfficerGrievance[]>([]), [loading, setLoading] = useState(true), [error, setError] = useState('');
  const [answers, setAnswers] = useState<Record<string, string>>({}), [busy, setBusy] = useState<string | null>(null), [notice, setNotice] = useState('');

  const load = useCallback(async (which: View) => {
    setLoading(true); setError('');
    try { setItems((await fetchGrievanceQueue(which)).grievances); }
    catch (e) { setError(e instanceof Error ? e.message : 'Admin access required.'); }
    finally { setLoading(false); }
  }, []);
  const viewerId = viewer?.id;
  useEffect(() => { if (viewerId) void load(view); }, [viewerId, view, load]);

  async function act(g: OfficerGrievance, status: 'in_progress' | 'resolved' | 'rejected') {
    if (busy) return;
    const response = (answers[g.id] ?? '').trim();
    if (status !== 'in_progress' && !response) { setError('Write the answer the person will read before closing the ticket.'); return; }
    setBusy(g.id); setError(''); setNotice('');
    try {
      const r = await answerGrievance(g.id, { status, response: response || undefined });
      setItems(list => view === 'open' && (status === 'resolved' || status === 'rejected') ? list.filter(x => x.id !== g.id) : list.map(x => x.id === g.id ? r.grievance : x));
      setNotice(status === 'in_progress' ? `Ticket ${g.id} marked in progress.` : `Ticket ${g.id} closed${g.user_id ? '; the person was notified' : g.contact ? `; answer them at ${g.contact}` : ''}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save.');
      if (e instanceof Error && /already closed/i.test(e.message)) void load(view);
    } finally { setBusy(null); }
  }

  return <AppShell viewer={viewer} title="Grievances" subtitle="Complaints to the grievance officer. Nearest deadline first.">
    <div className="social-feed-tabs" role="group" aria-label="Which tickets">{VIEWS.map(([key, label]) => <button key={key} aria-pressed={view === key} onClick={() => setView(key)}>{label}</button>)}</div>
    {notice && <p className="viewer-banner" role="status">{notice}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    {loading && <p className="feed-end" role="status">Loading tickets…</p>}
    {!loading && !error && items.length === 0 && <div className="social-empty"><h2>No tickets here.</h2></div>}
    {items.map(g => {
      const label = GRIEVANCE_CHOICES.en.find(c => c.value === g.category)?.label ?? g.category;
      const open = g.status === 'open' || g.status === 'in_progress';
      return <section key={g.id} className={`review-card grievance-review ${g.overdue ? 'overdue' : ''}`} aria-labelledby={`${g.id}-h`}>
        <div className="grievance-ticket-head">
          <h2 id={`${g.id}-h`}>{URGENT.has(g.category) && <span className="grievance-badge">Urgent</span>}{label}</h2>
          <span className="grievance-status">{STATUS[g.status]}</span>
        </div>
        <p className="muted">Ticket {g.id} · filed {when(g.created_at)} · {open ? <b className={g.overdue ? 'grievance-late' : ''}>{g.overdue ? 'OVERDUE since' : 'due'} {when(g.due_at)}</b> : `closed ${when(g.closed_at)}`} · {g.language === 'hi' ? 'Hindi' : 'English'}</p>
        <p className="muted">{g.user_id ? `Account ${g.user_id}` : 'No account'}{g.contact ? ` · contact: ${g.contact}` : ''}</p>
        {g.target && <p>Concerns: <TargetLink target={g.target} /></p>}
        <p className="grievance-description">{g.description}</p>
        {g.response && <blockquote><b>Answer{g.responded_at ? ` (${when(g.responded_at)})` : ''}:</b> {g.response}</blockquote>}
        {open && <div className="place-form">
          <label>Answer to the person<textarea rows={3} maxLength={4000} value={answers[g.id] ?? ''} onChange={e => setAnswers(a => ({ ...a, [g.id]: e.target.value }))} placeholder="What was done, or why nothing will be done. In plain words." /></label>
          <div className="social-sheet-actions">
            {g.status === 'open' && <button className="quiet-button" disabled={busy !== null} onClick={() => void act(g, 'in_progress')}>Mark in progress</button>}
            <button className="primary-btn" disabled={busy !== null} onClick={() => void act(g, 'resolved')}>{busy === g.id ? 'Saving…' : 'Resolve'}</button>
            <button className="quiet-button danger-action" disabled={busy !== null} onClick={() => void act(g, 'rejected')}>Reject</button>
          </div>
        </div>}
      </section>;
    })}
  </AppShell>;
}
