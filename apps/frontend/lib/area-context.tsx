'use client';
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
export type Area = { lat: number; lng: number; label: string; source: 'gps' | 'manual' };
const AreaContext = createContext<{ area: Area | null; setArea: (a: Area) => void; locate: () => void; locating: boolean; error: string }>({ area: null, setArea: () => undefined, locate: () => undefined, locating: false, error: '' });
export function AreaProvider({ children }: { children: ReactNode }) {
  const [area, updateArea] = useState<Area | null>(null), [locating, setLocating] = useState(false), [error, setError] = useState('');
  useEffect(() => { try { const v = JSON.parse(localStorage.getItem('sheheri-area') ?? 'null'); if (v && Number.isFinite(v.lat) && Number.isFinite(v.lng) && Math.abs(v.lat) <= 90 && Math.abs(v.lng) <= 180 && !(v.lat === 0 && v.lng === 0)) updateArea(v); } catch {} }, []);
  function setArea(value: Area) { updateArea(value); setError(''); try { localStorage.setItem('sheheri-area', JSON.stringify(value)); } catch {} }
  function locate() {
    setError('');
    if (!navigator.geolocation) { setError('Choose your area on the map instead.'); return; }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(p => {
      // A phone without a GPS fix (or an emulator) answers exactly 0, 0: the Atlantic, where no post would ever be found.
      if (p.coords.latitude === 0 && p.coords.longitude === 0) { setError('Your phone did not give a real position. Choose your area on the map.'); setLocating(false); return; }
      setArea({ lat: p.coords.latitude, lng: p.coords.longitude, label: 'Your location', source: 'gps' }); setLocating(false);
    }, () => { setError('Location unavailable. You can choose an area on the map.'); setLocating(false); }, { timeout: 10000, maximumAge: 60000 });
  }
  return <AreaContext.Provider value={{ area, setArea, locate, locating, error }}>{children}</AreaContext.Provider>;
}
export const useArea = () => useContext(AreaContext);

