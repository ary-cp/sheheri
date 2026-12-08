'use client';
import Link from 'next/link';
import { useEffect, useState, type FormEvent } from 'react';
import { BadgeCheck, Store } from 'lucide-react';
import { AppShell } from '@/components/app-shell';
import { FlashOfferCard } from '@/components/flash-offer-card';
import { createFlashOffer, endFlashOffer, fetchBusiness, registerBusiness, type BusinessRegistration, type BusinessResponse } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';

const empty: BusinessRegistration = { business_name: '', business_category: 'Cafe & Food', business_phone: '', business_address: '' };
export default function BusinessManagePage() {
  const { viewer, loading: viewerLoading, refreshViewer } = useViewer();
  const userId = viewer?.id;
  const [data, setData] = useState<BusinessResponse | null>(null), [registration, setRegistration] = useState(empty), [placeId, setPlaceId] = useState('');
  const [title, setTitle] = useState(''), [description, setDescription] = useState(''), [discount, setDiscount] = useState('');
  const [loading, setLoading] = useState(true), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  useEffect(() => {
    if (!userId) { setLoading(false); return; }
    let cancelled = false; setLoading(true);
    fetchBusiness(userId).then(result => {
      if (cancelled) return;
      setData(result); setRegistration({ business_name: result.business.business_name ?? '', business_category: result.business.business_category ?? 'Cafe & Food', business_phone: result.business.business_phone ?? '', business_address: result.business.business_address ?? '' });
      setPlaceId(result.places[0]?.id ?? '');
    }).catch(e => { if (!cancelled && e instanceof Error && e.message !== 'Business not found.') setError(e.message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [userId]);
  async function register(e: FormEvent) {
    e.preventDefault(); if (!userId || busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const result = await registerBusiness(registration);
      setData(await fetchBusiness(userId)); await refreshViewer();
      setNotice(result.status === 'verified' ? 'Business details are unchanged. Verification retained.' : 'Submitted for admin review. You can publish after ownership is verified.');
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not register.'); }
    finally { setBusy(false); }
  }
  async function publish(e: FormEvent) {
    e.preventDefault(); if (!userId || busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await createFlashOffer({ place_id: placeId, title, description, discount_tag: discount });
      setData(await fetchBusiness(userId)); setTitle(''); setDescription(''); setDiscount(''); setNotice('Your offer is live for 24 hours.');
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not publish.'); }
    finally { setBusy(false); }
  }
  async function end(id: string) {
    if (!userId || busy) return;
    setBusy(true); setError('');
    try { await endFlashOffer(id); setData(await fetchBusiness(userId)); setNotice('Offer ended.'); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not end offer.'); }
    finally { setBusy(false); }
  }
  return <AppShell viewer={viewer} title="Business tools" subtitle="Your local business, on Sheheri.">
    <div className="business-page">
      {(loading || viewerLoading) && <p role="status">Loading business…</p>}
      {error && <p className="form-error" role="alert">{error}</p>}{notice && <p className="business-notice" role="status">{notice}</p>}
      {!viewerLoading && !viewer && <p><Link href="/login">Sign in</Link> to register your business.</p>}
      {viewer && !loading && <>
        <div className="business-status"><Store size={19} /><strong>{data?.business.is_verified_business ? 'Verified merchant' : data ? 'Awaiting verification' : 'Register a business'}</strong>{data?.business.is_verified_business && <BadgeCheck size={18} className="merchant-badge" />}</div>
        <form className="place-form business-form" onSubmit={register}>
          <p>Business name, category, phone and address become public after verification. Use business contact details. Changing these details requires another review and ends current offers.</p>
          <label>Business name<input required minLength={2} maxLength={120} value={registration.business_name} onChange={e => setRegistration(v => ({ ...v, business_name: e.target.value }))} /></label>
          <label>Category<select value={registration.business_category} onChange={e => setRegistration(v => ({ ...v, business_category: e.target.value }))}>{['Cafe & Food', 'Retail', 'Fitness', 'Services'].map(value => <option key={value}>{value}</option>)}</select></label>
          <label>Business phone<input required type="tel" minLength={8} maxLength={20} value={registration.business_phone} onChange={e => setRegistration(v => ({ ...v, business_phone: e.target.value }))} /></label>
          <label>Business address<textarea required minLength={5} maxLength={255} rows={2} value={registration.business_address} onChange={e => setRegistration(v => ({ ...v, business_address: e.target.value }))} /></label>
          <button className="quiet-button" disabled={busy}>{busy ? 'Saving…' : data ? 'Save business details' : 'Submit for verification'}</button>
        </form>
        {data?.business.is_verified_business && <>
          <Link className="quiet-button" href={`/business/${userId}`}>View public business profile</Link>
          <form className="place-form business-form" onSubmit={publish}><h2>New flash offer</h2><p>Live for 24 hours. Up to five active offers. Include any exclusions or minimum spend in the description.</p>
            <label>Linked place<select required value={placeId} onChange={e => setPlaceId(e.target.value)}><option value="">Choose your place</option>{data.places.map(place => <option key={place.id} value={place.id}>{place.name}</option>)}</select></label>
            {!data.places.length && <p>Ask an admin to link your approved place.</p>}
            <label>Offer title<input required minLength={3} maxLength={120} value={title} onChange={e => setTitle(e.target.value)} /></label>
            <label>Discount tag<input required minLength={2} maxLength={40} placeholder="Flat 20% OFF" value={discount} onChange={e => setDiscount(e.target.value)} /></label>
            <label>Description &amp; terms<textarea required minLength={8} maxLength={2200} rows={3} value={description} onChange={e => setDescription(e.target.value)} /></label>
            <button className="primary-btn" disabled={busy || !placeId}>{busy ? 'Saving…' : 'Publish for 24 hours'}</button>
          </form>
          <h2>Active offers</h2>{data.offers.length === 0 && <p className="muted">No active offers yet.</p>}
          {data.offers.map(offer => <div className="business-owned-offer" key={offer.id}><FlashOfferCard offer={offer} /><button className="quiet-button" disabled={busy} onClick={() => void end(offer.id)}>End offer</button></div>)}
        </>}
      </>}
    </div>
  </AppShell>;
}
