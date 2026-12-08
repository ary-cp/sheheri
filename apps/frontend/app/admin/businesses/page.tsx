'use client';
import { useEffect, useState, type FormEvent } from 'react';
import { AppShell } from '@/components/app-shell';
import { fetchBusinessReviewQueue, verifyBusiness, type BusinessProfile } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

export default function BusinessReviewPage() {
  const { viewer, loading: viewerLoading } = useViewer();
  const [businesses, setBusinesses] = useState<BusinessProfile[]>([]), [verified, setVerified] = useState(false), [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!viewer?.is_admin) { setLoading(false); return; }
    let cancelled = false; setLoading(true); setError('');
    fetchBusinessReviewQueue(verified).then(r => { if (!cancelled) setBusinesses(r.businesses); }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load review queue.'); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [viewer?.is_admin, verified, refresh]);
  async function decide(e: FormEvent<HTMLFormElement>, id: string) {
    e.preventDefault(); if (busy) return;
    const fields = new FormData(e.currentTarget); setBusy(true); setError('');
    try { await verifyBusiness(id, { action: verified ? 'revoke' : 'approve', ...(verified ? {} : { place_id: String(fields.get('place_id')) }), reason: String(fields.get('reason')) }); setRefresh(v => v + 1); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not review business.'); }
    finally { setBusy(false); }
  }
  return <AppShell viewer={viewer} title="Business verification" subtitle="Verify shop ownership before linking a place or enabling offers."><div className="business-page">
    {!viewerLoading && !viewer?.is_admin && <p role="alert">Admin access required.</p>}
    {viewer?.is_admin && <><div className="social-feed-tabs" role="group" aria-label="Business review status"><button aria-pressed={!verified} onClick={() => setVerified(false)}>Pending</button><button aria-pressed={verified} onClick={() => setVerified(true)}>Verified</button></div>
      {loading && <p role="status">Loading businesses…</p>}{error && <p className="form-error" role="alert">{error}</p>}
      {!loading && businesses.length === 0 && <p className="muted">No businesses in this queue.</p>}
      {businesses.map(b => <section className="review-card" key={b.id}><h2>{b.business_name}</h2><p>{b.business_category} · {b.business_phone}</p><p>{b.business_address}</p>
        <form className="place-form" onSubmit={e => void decide(e, b.id)}>{!verified && <label>Approved place ID<input name="place_id" required maxLength={40} placeholder="plc_…" /><small>Confirm ownership independently and use the approved place’s ID from its URL.</small></label>}
          <label>Review notes<textarea name="reason" required minLength={8} maxLength={500} rows={2} placeholder={verified ? 'Reason for revoking verification' : 'How shop ownership was checked'} /></label>
          <button className="quiet-button" disabled={busy}>{busy ? 'Saving…' : verified ? 'Revoke verification & end offers' : 'Verify & link place'}</button>
        </form></section>)}
    </>}
  </div></AppShell>;
}
