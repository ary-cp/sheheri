/** Community place utilities. External geocoding is an optional future provider. */
import { fetchPlaces } from './api';
export type PlaceSuggestion = { placeId: string; description: string; mainText: string; secondaryText: string; lat?: number; lng?: number };
export async function searchPlaces(query: string): Promise<PlaceSuggestion[]> {
  if (query.trim().length < 2) return [];
  const r = await fetchPlaces({ lat: 26.471, lng: 73.114, radius_m: 50000, search: query.trim() });
  return r.places.filter(p => p.status === 'approved').slice(0, 8).map(p => ({ placeId: p.id, mainText: p.name, description: p.description, secondaryText: p.category, lat: p.latitude, lng: p.longitude }));
}
export async function geocodePlace(name: string) {
  const p = (await searchPlaces(name))[0]; return p?.lat != null && p.lng != null ? { lat: p.lat, lng: p.lng } : null;
}

