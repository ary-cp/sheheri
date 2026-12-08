'use client';
import { useEffect, useState } from 'react';
import { AppShell } from '@/components/app-shell';
import { fetchPlaceReviewQueue, fetchPlaceEditQueue, reviewPlace, reviewPlaceEdit, type CommunityPlace, type PlaceInput } from '@/lib/api';
import { SocialMap } from '@/components/social-map';
import { useViewer } from '@/lib/use-viewer';
export default function PlaceReviewPage() {
  const { viewer } = useViewer();
  const [places, setPlaces] = useState<CommunityPlace[]>([]), [edits, setEdits] = useState<{ id: string; place_id: string; proposed: PlaceInput }[]>([]), [error, setError] = useState(''), [busy, setBusy] = useState<string | null>(null), [refresh, setRefresh] = useState(0);
  useEffect(() => {
    if (!viewer) return; let cancelled = false;
    Promise.all([fetchPlaceReviewQueue(), fetchPlaceEditQueue()]).then(([p, e]) => { if (!cancelled) { setPlaces(p.places); setEdits(e.edits); setError(''); } }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Admin access required.'); });
    return () => { cancelled = true; };
  }, [viewer?.id, refresh]);
  async function decide(id: string, action: 'approve' | 'reject', edit = false) {
    const reason = action === 'reject' ? window.prompt('Explain why this submission cannot be approved.') : '';
    if (action === 'reject' && !reason?.trim()) return;
    setBusy(id); setError('');
    try { if (edit) await reviewPlaceEdit(id, action, reason ?? ''); else await reviewPlace(id, action, reason ?? ''); setRefresh(v => v + 1); }
    catch (e) {
      const message = e instanceof Error ? e.message : 'Could not review.';
      if (action === 'approve' && message.includes('Resolve possible duplicate')) {
        const explanation = window.prompt('A nearby place has a similar name. After checking both pins, explain why this is a separate place (at least 8 characters). Cancel to keep it pending.');
        if (explanation && explanation.trim().length >= 8) {
          try { if (edit) await reviewPlaceEdit(id, action, explanation.trim(), true); else await reviewPlace(id, action, explanation.trim(), true); setRefresh(v => v + 1); }
          catch (retryError) { setError(retryError instanceof Error ? retryError.message : 'Could not review.'); }
        } else setError('Submission kept pending. Check the possible duplicate before approval.');
      } else setError(message);
    } finally { setBusy(null); }
  }
  return <AppShell viewer={viewer} title="Place review" subtitle="Approve unique public places. Discovery rewards are applied once.">
    <div className="review-page">{error && <p role="alert" className="form-error">{error}</p>}
    {places.map(p => <section className="review-card" key={p.id}><h2>{p.name}</h2><p>{p.category} · {p.description || 'No description'}</p><SocialMap places={[p]} area={{ lat: p.latitude, lng: p.longitude }} height={220} /><div className="social-sheet-actions"><button className="primary-btn" disabled={busy !== null} onClick={() => void decide(p.id, 'approve')}>{busy === p.id ? 'Saving…' : 'Approve & reward'}</button><button className="quiet-button" disabled={busy !== null} onClick={() => void decide(p.id, 'reject')}>Reject</button></div></section>)}
    {!error && places.length === 0 && <p className="muted">No pending place submissions.</p>}
    {edits.map(e => <section className="review-card" key={e.id}><h2>Suggested edit: {e.proposed.name}</h2><p>{e.proposed.description}</p><div className="social-sheet-actions"><button className="primary-btn" disabled={busy !== null} onClick={() => void decide(e.id, 'approve', true)}>Approve edit</button><button className="quiet-button" disabled={busy !== null} onClick={() => void decide(e.id, 'reject', true)}>Reject edit</button></div></section>)}</div>
  </AppShell>;
}
