'use client';

import React, { createContext, useContext, useEffect, useState, useCallback } from 'react';
import { acceptNotice, fetchCurrentUser, bootstrapViewer, errorStatus, setServerClock, SESSION_ENDED_EVENT, SUSPENDED_EVENT, type ConsentInput, type UserSummary } from './api';

/**
 * ok: the viewer is loaded (or loading).
 * needs-consent: no account in this browser. Before round 4 one was made at
 *   once, silently; now the person first reads the privacy notice and says
 *   they are 18 or older (DPDP Act 2023, sections 5, 6 and 9), and
 *   acceptConsent() makes the account.
 * reconsent: an account whose accepted notice is older than the current one
 *   (or that predates the notice): asked again before the app opens.
 * suspended: the session belongs to a banned account. The app shows that,
 *   instead of quietly creating a new account (which made every ban last until
 *   the next reload).
 * cookies-blocked: a new anonymous account was created but the browser did not
 *   keep its cookie (third-party cookies blocked, a private window, or the API
 *   on another site), so nothing the person does could be saved.
 * error: the server could not be reached; nothing was replaced.
 */
export type ViewerStatus = 'ok' | 'needs-consent' | 'reconsent' | 'suspended' | 'cookies-blocked' | 'error';

type ViewerUpdate = UserSummary | null | ((current: UserSummary | null) => UserSummary | null);

type ViewerContextType = {
  viewer: UserSummary | null;
  loading: boolean;
  error: string | null;
  status: ViewerStatus;
  /** Shown once when a session ran out and a new alias had to be created. */
  notice: string | null;
  dismissNotice: () => void;
  refreshViewer: () => Promise<void>;
  setViewer: (user: ViewerUpdate) => void;
  /** The alias this browser had before, when its session ended (for the consent screen). */
  previous: { id: string; alias: string } | null;
  /** Accept the privacy notice: makes the account (needs-consent) or records it (reconsent). Throws the server's refusal. */
  acceptConsent: (consent: ConsentInput) => Promise<void>;
};

const ViewerContext = createContext<ViewerContextType | undefined>(undefined);

const LAST_VIEWER_KEY = 'sheheri-last-viewer';

function readLastViewer(): { id: string; alias: string } | null {
  try {
    const value = JSON.parse(window.localStorage.getItem(LAST_VIEWER_KEY) ?? 'null');
    return value && typeof value.id === 'string' && typeof value.alias === 'string' ? value : null;
  } catch {
    return null;
  }
}

/** After a deliberate sign-out the next anonymous alias is expected: no notice. */
export function forgetViewer() {
  try {
    window.localStorage.removeItem(LAST_VIEWER_KEY);
  } catch {}
}

function rememberViewer(user: UserSummary) {
  try {
    window.localStorage.setItem(LAST_VIEWER_KEY, JSON.stringify({ id: user.id, alias: user.anonymous_name }));
  } catch {}
}

export function ViewerProvider({ children }: { children: React.ReactNode }) {
  const [viewer, setViewerState] = useState<UserSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<ViewerStatus>('ok');
  const [notice, setNotice] = useState<string | null>(null);
  const [previous, setPrevious] = useState<{ id: string; alias: string } | null>(null);

  const setViewer = useCallback((next: ViewerUpdate) => {
    setViewerState(current => {
      const user = typeof next === 'function' ? next(current) : next;
      if (user) rememberViewer(user);
      return user;
    });
  }, []);

  const refreshViewer = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const me = await fetchCurrentUser();
      setServerClock(me.server_time);
      setViewer(me.viewer);
      setStatus(me.viewer.consent?.required ? 'reconsent' : 'ok');
    } catch (err) {
      setViewerState(null);
      const code = errorStatus(err);
      if (code === 401) {
        // No session yet (or it ran out). Not a reason to make an account on
        // the spot any more: the consent screen asks first.
        setPrevious(readLastViewer());
        setStatus('needs-consent');
      } else if (code === 403) {
        setStatus('suspended');
        setError('This account has been suspended.');
      } else {
        setStatus('error');
        setError(err instanceof Error ? err.message : 'Failed to load viewer');
      }
    } finally {
      setLoading(false);
    }
  }, [setViewer]);

  const acceptConsent = useCallback(async (consent: ConsentInput) => {
    if (status === 'reconsent' && viewer) {
      const accepted = await acceptNotice(consent);
      setViewer({ ...accepted.viewer, is_admin: accepted.viewer.is_admin ?? viewer.is_admin });
      setStatus('ok');
      return;
    }
    // Read before setViewer below replaces it with the new account.
    const before = readLastViewer() ?? previous;
    let made: { viewer: UserSummary };
    try {
      made = await bootstrapViewer(consent);
    } catch (err) {
      // With the age confirmed, a 403 is the cookie of a suspended account.
      if (errorStatus(err) === 403 && consent.adult) { setStatus('suspended'); setError('This account has been suspended.'); return; }
      throw err;
    }
    // The cookie must have been kept, or every later write fails and the
    // next page load asks for consent again and makes yet another account.
    try {
      await fetchCurrentUser();
    } catch (err) {
      if (errorStatus(err) === 401) {
        setViewerState(made.viewer);
        setStatus('cookies-blocked');
        return;
      }
    }
    setViewer(made.viewer);
    setStatus(made.viewer.consent?.required ? 'reconsent' : 'ok');
    if (before && before.id !== made.viewer.id) {
      setNotice(`Your session as ${before.alias} ended on this device, so you now have a new alias: ${made.viewer.anonymous_name}. Sign in with Google next time to keep an alias across devices.`);
    }
    setPrevious(null);
  }, [status, viewer, previous, setViewer]);

  useEffect(() => {
    refreshViewer();
  }, [refreshViewer]);

  // A request elsewhere found the session gone or the account suspended: show
  // it (the notice screen naming the old alias, or the suspended screen) instead
  // of a page that still looks signed in. Not while cookies are blocked: then
  // every request fails and the banner already says why.
  const signedIn = Boolean(viewer) && status === 'ok';
  useEffect(() => {
    const ended = () => { if (signedIn) void refreshViewer(); };
    const suspended = () => { setViewerState(null); setStatus('suspended'); setError('This account has been suspended.'); };
    window.addEventListener(SESSION_ENDED_EVENT, ended);
    window.addEventListener(SUSPENDED_EVENT, suspended);
    return () => { window.removeEventListener(SESSION_ENDED_EVENT, ended); window.removeEventListener(SUSPENDED_EVENT, suspended); };
  }, [signedIn, refreshViewer]);

  const dismissNotice = useCallback(() => setNotice(null), []);

  return (
    <ViewerContext.Provider value={{ viewer, loading, error, status, notice, dismissNotice, refreshViewer, setViewer, previous, acceptConsent }}>
      {children}
    </ViewerContext.Provider>
  );
}

export function useViewerContext() {
  const context = useContext(ViewerContext);
  if (context === undefined) {
    throw new Error('useViewerContext must be used within a ViewerProvider');
  }
  return context;
}
