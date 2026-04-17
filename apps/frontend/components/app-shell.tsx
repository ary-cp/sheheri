'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import type { ReactNode } from 'react';
import {
  Bookmark,
  Compass,
  PenSquare,
  Sparkles,
  UserRound,
} from 'lucide-react';

import type { UserSummary } from '@/lib/api';

type AppShellProps = {
  viewer?: UserSummary | null;
  title: string;
  subtitle: string;
  actions?: ReactNode;
  sidebar?: ReactNode;
  children: ReactNode;
};

const navItems = [
  { href: '/', label: 'Feed', icon: Sparkles },
  { href: '/search', label: 'Explore', icon: Compass },
  { href: '/bookmarks', label: 'Saved', icon: Bookmark },
  { href: '/profile', label: 'Profile', icon: UserRound },
];

export function AppShell({
  viewer,
  title,
  subtitle,
  actions,
  sidebar,
  children,
}: AppShellProps) {
  const pathname = usePathname();

  return (
    <div className="app-shell">
      <div className="ambient ambient-1" />
      <div className="ambient ambient-2" />

      <header className="topbar">
        <Link href="/" className="brand-lockup">
          <span className="brand-mark">S</span>
          <div>
            <p className="brand-kicker">City stories, redesigned</p>
            <h1 className="brand-title">sheheri</h1>
          </div>
        </Link>

        <nav className="desktop-nav" aria-label="Primary">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = pathname === item.href;

            return (
              <Link
                key={item.href}
                href={item.href}
                className={`nav-link ${isActive ? 'active' : ''}`}
              >
                <Icon size={17} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="topbar-actions">
          <Link href="/post/new" className="primary-btn topbar-compose">
            <PenSquare size={16} />
            New story
          </Link>
          {viewer ? (
            <div className="viewer-chip">
              <div className="viewer-chip-label">
                <span>{viewer.anonymous_name}</span>
                <small>{viewer.username || 'Street voice'}</small>
              </div>
              <div className="aura-pill">{viewer.aura} aura</div>
            </div>
          ) : null}
        </div>
      </header>

      <section className="hero-panel">
        <div className="hero-copy">
          <p className="eyebrow">Built for place-first conversations</p>
          <h2>{title}</h2>
          <p>{subtitle}</p>
        </div>
        {actions ? <div className="hero-actions">{actions}</div> : null}
      </section>

      <div className="content-grid">
        <main className="content-main">{children}</main>
        {sidebar ? <aside className="content-side">{sidebar}</aside> : null}
      </div>

      <nav className="mobile-nav" aria-label="Mobile primary">
        {navItems.map((item) => {
          const Icon = item.icon;
          const isActive = pathname === item.href;

          return (
            <Link
              key={item.href}
              href={item.href}
              className={`mobile-nav-link ${isActive ? 'active' : ''}`}
            >
              <Icon size={18} />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
