'use client';

import { AppShell } from '@/components/app-shell';
import Link from 'next/link';

export default function NotFound() {
  return (
    <AppShell title="404 - Raasta gum gaya" subtitle="Page not found">
      <div className="not-found-premium">
        <h2>Ye mod sheher mein nahi hai.</h2>
        <p className="muted">This page could not be found.</p>
        <Link href="/" className="primary-btn">Back to Home</Link>
      </div>

      <style jsx>{`
        .not-found-premium {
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
