'use client';

// ────────────────────────────────────────────────────────────────────────────
// Sheheri · language context
//
// Two modes: "desi" | "street". Persisted in localStorage ("sheheri_lang").
// Default: "desi" — Sheheri leads with its own voice.
// ────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

import { resolveString, type LangMode } from './strings';

const STORAGE_KEY = 'sheheri_lang';
const DEFAULT_LANG: LangMode = 'desi';

type LanguageContextValue = {
  lang: LangMode;
  setLang: (next: LangMode) => void;
  toggle: () => void;
  t: (key: string) => string;
};

const LanguageContext = createContext<LanguageContextValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<LangMode>(DEFAULT_LANG);
  const [hydrated, setHydrated] = useState(false);

  // Pull persisted choice on mount.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      const stored = window.localStorage.getItem(STORAGE_KEY);
      if (stored === 'desi' || stored === 'street') {
        setLangState(stored);
      }
    } catch {
      // localStorage unavailable — fall back to default.
    } finally {
      setHydrated(true);
    }
  }, []);

  const setLang = useCallback((next: LangMode) => {
    setLangState(next);
    if (typeof window !== 'undefined') {
      try {
        window.localStorage.setItem(STORAGE_KEY, next);
      } catch {
        // ignore
      }
    }
  }, []);

  const toggle = useCallback(() => {
    setLang(lang === 'desi' ? 'street' : 'desi');
  }, [lang, setLang]);

  const t = useCallback((key: string) => resolveString(key, lang), [lang]);

  const value = useMemo<LanguageContextValue>(
    () => ({ lang, setLang, toggle, t }),
    [lang, setLang, toggle, t],
  );

  // `hydrated` is available if a consumer needs to avoid SSR mismatch, but
  // we keep the shape minimal. Server will always render `desi` strings.
  void hydrated;

  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}

export function useLanguage() {
  const ctx = useContext(LanguageContext);
  if (!ctx) {
    // Graceful fallback so pages work even if the provider is missing.
    return {
      lang: DEFAULT_LANG,
      setLang: () => undefined,
      toggle: () => undefined,
      t: (key: string) => resolveString(key, DEFAULT_LANG),
    } as LanguageContextValue;
  }
  return ctx;
}
