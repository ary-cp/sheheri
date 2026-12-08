'use client';
import { useMemo } from 'react';
import { SocialMap } from './social-map';
import type { PostRecord, CommunityPlace } from '@/lib/api';
import type { PlaceSuggestion } from '@/lib/google-maps';
type Props = { posts: PostRecord[]; selectedPlace: string | null; focusSuggestion?: PlaceSuggestion | null; onPlaceSelect?: (place: string) => void; userLocation?: { lat: number; lng: number } | null; fullscreen?: boolean; height?: string; initialPlace?: string };
export function CityMapView({ posts, selectedPlace, focusSuggestion, onPlaceSelect, userLocation, height }: Props) {
  const places = useMemo(() => {
    const grouped = new Map<string, CommunityPlace>();
    for (const p of posts) {
      if (p.latitude == null || p.longitude == null) continue;
      const id = p.place_id ?? p.place;
      const old = grouped.get(id);
      if (old) old.post_count += 1;
      else grouped.set(id, { id, name: p.place, category: 'other', description: '', aliases: [], latitude: p.latitude, longitude: p.longitude, status: 'approved', post_count: 1, distance_m: null, discoverer: null, is_owner: false, show_credit: null, review_note: null, created_at: p.created_at });
    }
    return [...grouped.values()];
  }, [posts]);
  return <SocialMap places={places} selectedId={places.find(p => p.name === selectedPlace)?.id} area={focusSuggestion?.lat != null && focusSuggestion.lng != null ? { lat: focusSuggestion.lat, lng: focusSuggestion.lng } : userLocation} onSelect={p => onPlaceSelect?.(p.name)} height={height && height !== '100%' ? parseInt(height) || 400 : 400} />;
}

