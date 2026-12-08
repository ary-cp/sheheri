'use client';

import { useEffect } from 'react';
import { AppShell } from '@/components/app-shell';
import { isChunkError, reloadForNewVersion } from '@/lib/update-recovery';

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const updated = isChunkError(error);
  useEffect(() => {
    console.error('Next.js Error Boundary:', error);
    // A tab opened before a deploy: its page files are gone. Load the new version.
    if (updated) reloadForNewVersion();
  }, [error, updated]);

  return (
    <AppShell title={updated ? 'Sheheri was updated' : 'Kuch toot gaya'} subtitle={updated ? 'Naya version aa gaya' : 'Error detected'}>
      {updated
        ? <div className="error-card-premium" role="alert">
            <h2>Sheheri was just updated.</h2>
            <p className="muted">Reload the page to get the new version. Nothing you saved is lost.</p>
            <button className="primary-btn" onClick={() => window.location.reload()}>Reload</button>
          </div>
        : <div className="error-card-premium">
            <h2>Oops! Pichhe se error aaya.</h2>
            <p className="muted">{error.message || 'Something went wrong.'}</p>
            <button className="primary-btn" onClick={() => reset()}>
              PHIR SE TRY KARO
            </button>
          </div>}

      <style jsx>{`
        .error-card-premium {
          max-width: 500px; margin: 100px auto; padding: 40px;
          background: var(--surface-strong); border: 1px solid var(--glass-border);
          border-radius: 24px; text-align: center;
        }
        h2 { margin-bottom: 16px; color: var(--text); }
        p { margin-bottom: 32px; }
      `}</style>
    </AppShell>
  );
}
