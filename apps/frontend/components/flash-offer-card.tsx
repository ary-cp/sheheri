'use client';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { BadgeCheck, Clock3, MapPin, Zap } from 'lucide-react';
import type { FlashOffer } from '@/lib/api';

export function FlashOfferCard({ offer, clockOffsetMs = 0 }: { offer: FlashOffer; clockOffsetMs?: number }) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const tick = () => setNow(Date.now() + clockOffsetMs);
    tick(); const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [clockOffsetMs]);
  const expiry = Date.parse(offer.expires_at);
  const remaining = now === null ? null : Math.max(0, Math.ceil((expiry - now) / 1000));
  if (!offer.is_active || !Number.isFinite(expiry) || remaining === 0) return null;
  const hours = remaining === null ? 0 : Math.floor(remaining / 3600);
  const minutes = remaining === null ? 0 : Math.floor((remaining % 3600) / 60);
  const time = remaining === null ? 'Checking expiry…' : hours > 0 ? `${hours}h ${minutes}m left` : minutes > 0 ? `${minutes}m left` : `${remaining}s left`;
  const distance = offer.distance_m === null ? null : offer.distance_m < 1000 ? `${Math.round(offer.distance_m)}m away` : `${(offer.distance_m / 1000).toFixed(1)}km away`;
  return <article className="flash-offer-card">
    <div className="flash-offer-top"><span className="flash-deal-label"><Zap size={13} />Flash deal</span><strong className="flash-discount">{offer.discount_tag}</strong></div>
    <Link className="flash-merchant" href={`/business/${offer.business_id}`}>{offer.business.business_name}<BadgeCheck size={14} className="merchant-badge" aria-label="Verified merchant" /></Link>
    <h3>{offer.title}</h3><p className="flash-description">{offer.description}</p>
    <div className="flash-offer-meta"><span><MapPin size={13} />{offer.place.name}{distance && ` · ${distance}`}</span><span><Clock3 size={13} /><time dateTime={offer.expires_at} title={`Expires ${offer.expires_at}`}>{time}</time></span></div>
    <Link className="quiet-button flash-visit" href={`/place/${offer.place.id}`}>Visit place</Link>
  </article>;
}
