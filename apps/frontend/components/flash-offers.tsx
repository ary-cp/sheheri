'use client';
import { useEffect, useState } from 'react';
import { FlashOfferCard } from './flash-offer-card';
import { fetchFlashOffers, type FlashOffer } from '@/lib/api';
import { useArea } from '@/lib/area-context';
import { useViewer } from '@/lib/use-viewer';

export function FlashOffers({ placeId, radius = 1000, compact = false }: { placeId?: string; radius?: number; compact?: boolean }) {
  const { area } = useArea(), { viewer } = useViewer();
  const [offers, setOffers] = useState<FlashOffer[]>([]), [loading, setLoading] = useState(true), [error, setError] = useState(''), [refresh, setRefresh] = useState(0), [offset, setOffset] = useState(0);
  const lat = area?.lat, lng = area?.lng;
  useEffect(() => {
    if (!placeId && (lat === undefined || lng === undefined)) { setOffers([]); setLoading(false); return; }
    const controller = new AbortController(); setLoading(true); setError('');
    fetchFlashOffers({ place_id: placeId, ...(!placeId && lat !== undefined && lng !== undefined ? { lat, lng, radius_m: radius } : {}), limit: compact ? 5 : 20 }, controller.signal)
      .then(r => { if (!controller.signal.aborted) { setOffers(r.offers); setOffset(Date.parse(r.server_time) - Date.now()); } })
      .catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Could not load offers.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [placeId, lat, lng, radius, compact, refresh, viewer?.id]);
  useEffect(() => {
    const timer = window.setInterval(() => setRefresh(v => v + 1), 60000);
    const focus = () => setRefresh(v => v + 1); window.addEventListener('focus', focus);
    return () => { window.clearInterval(timer); window.removeEventListener('focus', focus); };
  }, []);
  if (compact && !offers.length && !error) return null;
  return <section className={`flash-offers ${compact ? 'flash-offers-compact' : ''}`} aria-label="Active flash offers">
    {compact && <div className="flash-section-heading"><h2>Local deals</h2><span>From verified merchants</span></div>}
    {loading && !offers.length && <p role="status">Loading offers…</p>}
    {error && <p className="form-error" role="alert">{error}<button className="quiet-button" onClick={() => setRefresh(v => v + 1)}>Retry</button></p>}
    <div className="flash-offer-list">{offers.map(offer => <FlashOfferCard key={offer.id} offer={offer} clockOffsetMs={offset} />)}</div>
    {!loading && !error && !offers.length && <p className="muted">No active offers right now. Check back later.</p>}
  </section>;
}
