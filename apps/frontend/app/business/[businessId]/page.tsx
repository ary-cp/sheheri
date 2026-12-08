'use client';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useEffect, useState } from 'react';
import { BadgeCheck, MapPin, Phone } from 'lucide-react';
import { AppShell } from '@/components/app-shell';
import { FlashOfferCard } from '@/components/flash-offer-card';
import { fetchBusiness, type BusinessResponse } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

export default function BusinessProfilePage() {
  const { businessId } = useParams<{ businessId: string }>(), { viewer } = useViewer();
  const [data, setData] = useState<BusinessResponse | null>(null), [error, setError] = useState(''), [loading, setLoading] = useState(true);
  useEffect(() => {
    let cancelled = false; setLoading(true); setError(''); setData(null);
    fetchBusiness(businessId).then(r => { if (!cancelled) setData(r); }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Business unavailable.'); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [businessId]);
  return <AppShell viewer={viewer} title="Business profile"><div className="business-page">
    {loading && <p role="status">Loading business…</p>}{error && <p className="form-error" role="alert">{error}</p>}
    {data && <><div className="place-business-title"><h2>{data.business.business_name}</h2>{data.business.is_verified_business && <BadgeCheck size={19} className="merchant-badge" aria-label="Verified merchant" />}</div>
      <p className="muted">{data.business.business_category}{!data.business.is_verified_business && ' · Pending review'}</p>
      <p className="business-contact"><MapPin size={15} />{data.business.business_address}</p>
      {data.business.business_phone && <a className="business-contact" href={`tel:${data.business.business_phone.replace(/[^+0-9]/g, '')}`}><Phone size={15} />{data.business.business_phone}</a>}
      <div className="social-sheet-actions">{data.places.map(p => <Link key={p.id} className="quiet-button" href={`/place/${p.id}`}>{p.name}</Link>)}</div>
      <h2>Active flash offers</h2><div className="flash-offer-list">{data.offers.map(offer => <FlashOfferCard key={offer.id} offer={offer} />)}</div>{!data.offers.length && <p className="muted">No active offers right now.</p>}
    </>}
  </div></AppShell>;
}
