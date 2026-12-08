'use client';
import { useEffect, useRef, useState } from 'react';
import type { GeoJSONSource, Map as MapInstance, Marker, StyleSpecification } from 'maplibre-gl';
import type { CommunityPlace } from '@/lib/api';
import type { Area } from '@/lib/area-context';
import 'maplibre-gl/dist/maplibre-gl.css';
type Point = { lat: number; lng: number };
type Props = { places: CommunityPlace[]; selectedId?: string | null; area?: Area | Point | null; onSelect?: (place: CommunityPlace) => void; onViewChange?: (point: Point) => void; onPick?: (point: Point) => void; pin?: Point | null; height?: number; };
const icons: Record<string, string> = {
  cafe: '<path d="M4 8h12v7a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4V8z"/><path d="M16 9h2a3 3 0 0 1 0 6h-2M7 3v2m4-2v2m4-2v2"/>',
  restaurant: '<path d="M5 3v6m3-6v6m3-6v6M5 7h6M8 9v12M18 3v18M18 3c-4 3-4 7 0 7"/>',
  shop: '<path d="M4 8h16v13H4zM8 8V6a4 4 0 0 1 8 0v2"/>',
  library: '<path d="M12 5c-3-2-6-2-9-1v15c3-1 6-1 9 1 3-2 6-2 9-1V4c-3-1-6-1-9 1zM12 5v15"/>',
  campus: '<path d="m2 9 10-5 10 5-10 5-10-5zM6 11v7c4 3 8 3 12 0v-7M22 9v8"/>',
  park: '<path d="m12 3-6 8h3l-4 6h14l-4-6h3l-6-8zM12 17v4"/>',
  sports: '<circle cx="12" cy="12" r="9"/><path d="m12 7 5 4-2 6H9l-2-6 5-4z"/>',
  other: '<path d="M20 10c0 6-8 11-8 11S4 16 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="2"/>',
};
export function SocialMap(props: Props) {
  const canvas = useRef<HTMLDivElement>(null), mapRef = useRef<MapInstance | null>(null);
  const latest = useRef(props);
  useEffect(() => { latest.current = props; }, [props]);
  const markers = useRef<Marker[]>([]), pinMarker = useRef<Marker | null>(null);
  const [ready, setReady] = useState(false), [error, setError] = useState(''), [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let map: MapInstance | undefined, observer: ResizeObserver | undefined;
    const timeout = setTimeout(() => { if (!map?.loaded()) setError('Map is taking longer to load. Places are still listed below.'); }, 15000);
    setReady(false); setError('');
    async function mount() {
      const gl = await import('maplibre-gl');
      gl.setWorkerUrl('/maplibre/maplibre-gl-worker.mjs');
      const response = await fetch('https://tiles.openfreemap.org/styles/positron', { signal: controller.signal });
      if (!response.ok) throw new Error('Map style unavailable.');
      const style: StyleSpecification = await response.json();
      // Own style document: neutral map with Sheheri's orange reserved for UGC.
      for (const layer of style.layers) {
        if (layer.type === 'background') layer.paint = { ...layer.paint, 'background-color': '#f3f1ec' };
        if (layer.type === 'symbol' && /poi/i.test(layer.id)) layer.layout = { ...layer.layout, visibility: 'none' };
      }
      if (controller.signal.aborted || !canvas.current) return;
      const center = latest.current.area ?? { lat: 26.471, lng: 73.114 };
      map = new gl.Map({ container: canvas.current, style, center: [center.lng, center.lat], zoom: 14, attributionControl: { compact: true } });
      mapRef.current = map;
      map.addControl(new gl.NavigationControl({ showCompass: false }), 'top-right');
      observer = new ResizeObserver(() => map?.resize()); observer.observe(canvas.current);
      map.on('load', () => {
        if (!map) return;
        clearTimeout(timeout); setError('');
        map.addSource('sheheri-places', { type: 'geojson', data: { type: 'FeatureCollection', features: [] }, cluster: true, clusterMaxZoom: 15, clusterRadius: 45 });
        map.addLayer({ id: 'sheheri-clusters', type: 'circle', source: 'sheheri-places', filter: ['has', 'point_count'], paint: { 'circle-color': '#7c3aed', 'circle-radius': 20, 'circle-stroke-color': '#121116', 'circle-stroke-width': 2 } });
        map.addLayer({ id: 'sheheri-counts', type: 'symbol', source: 'sheheri-places', filter: ['has', 'point_count'], layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-size': 12 }, paint: { 'text-color': '#f5f3f7' } });
        map.on('click', 'sheheri-clusters', async event => {
          const feature = event.features?.[0]; if (!feature || !map || feature.geometry.type !== 'Point') return;
          const zoom = await (map.getSource('sheheri-places') as GeoJSONSource).getClusterExpansionZoom(feature.properties.cluster_id);
          map.easeTo({ center: feature.geometry.coordinates as [number, number], zoom });
        });
        map.on('click', event => { if (!map?.queryRenderedFeatures(event.point, { layers: ['sheheri-clusters'] }).length) latest.current.onPick?.({ lat: event.lngLat.lat, lng: event.lngLat.lng }); });
        map.on('moveend', () => { const p = map?.getCenter(); if (p) latest.current.onViewChange?.({ lat: p.lat, lng: p.lng }); });
        const p = map.getCenter(); latest.current.onViewChange?.({ lat: p.lat, lng: p.lng }); setReady(true);
      });
    }
    mount().catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Map unavailable.'); });
    return () => { controller.abort(); clearTimeout(timeout); observer?.disconnect(); markers.current.forEach(m => m.remove()); markers.current = []; pinMarker.current?.remove(); pinMarker.current = null; map?.remove(); mapRef.current = null; };
  }, [retry]);
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    let cancelled = false;
    const data: GeoJSON.FeatureCollection<GeoJSON.Point> = { type: 'FeatureCollection', features: props.places.map(p => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [p.longitude, p.latitude] }, properties: { id: p.id } })) };
    (map.getSource('sheheri-places') as GeoJSONSource).setData(data);
    const draw = async () => {
      const gl = await import('maplibre-gl'); if (cancelled) return;
      markers.current.forEach(m => m.remove()); markers.current = [];
      const ids = new Set<string>();
      for (const f of map.querySourceFeatures('sheheri-places')) {
        if (f.properties?.cluster || f.geometry.type !== 'Point' || ids.has(f.properties.id)) continue;
        const place = latest.current.places.find(p => p.id === f.properties.id); if (!place) continue; ids.add(place.id);
        const element = document.createElement('button');
        element.type = 'button'; element.className = 'map-marker' + (place.status === 'pending' ? ' pending' : '') + (place.id === latest.current.selectedId ? ' selected' : '');
        element.title = place.name; element.setAttribute('aria-label', place.name + (place.status === 'pending' ? ', pending review, visible only to you' : ', ' + place.post_count + ' posts'));
        element.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (icons[place.category] ?? icons.other) + '</svg>';
        element.onclick = e => { e.stopPropagation(); latest.current.onSelect?.(place); };
        markers.current.push(new gl.Marker({ element }).setLngLat([place.longitude, place.latitude]).addTo(map));
      }
    };
    const sourceChanged = (event: { sourceId?: string; isSourceLoaded?: boolean }) => { if (event.sourceId === 'sheheri-places' && event.isSourceLoaded) void draw(); };
    const moved = () => { void draw(); };
    map.on('sourcedata', sourceChanged); map.on('moveend', moved); void draw();
    return () => { cancelled = true; map.off('sourcedata', sourceChanged); map.off('moveend', moved); };
  }, [ready, props.places, props.selectedId]);
  useEffect(() => {
    if (!ready || !props.area) return;
    mapRef.current?.easeTo({ center: [props.area.lng, props.area.lat], duration: 300 });
  }, [ready, props.area?.lat, props.area?.lng]);
  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    import('maplibre-gl').then(gl => { if (cancelled || !mapRef.current) return; pinMarker.current?.remove(); pinMarker.current = null; if (props.pin) { const el = document.createElement('div'); el.className = 'map-marker pending'; el.textContent = '+'; pinMarker.current = new gl.Marker({ element: el }).setLngLat([props.pin.lng, props.pin.lat]).addTo(mapRef.current); } });
    return () => { cancelled = true; };
  }, [ready, props.pin?.lat, props.pin?.lng]);
  return <div className="social-map" style={{ height: props.height ?? 500 }}><div className="social-map-canvas" ref={canvas} aria-label="Explore places on the map" />{error && <div className="map-unavailable" role="alert"><p>{error}</p><button className="quiet-button" onClick={() => setRetry(v => v + 1)}>Retry map</button></div>}</div>;
}

