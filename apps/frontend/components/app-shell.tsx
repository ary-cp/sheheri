'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState, type ReactNode } from 'react';
import { Bell, Compass, House, LogOut, MessageCircle, Plus, UserRound } from 'lucide-react';
import { fetchUnreadCount, logoutAuth, markNoticeShown, type UserSummary } from '@/lib/api';
import { ThemeToggle } from '@/components/theme-toggle';
import { LegalLinks } from '@/components/legal';
import { SuspendedScreen } from '@/components/suspended-screen';
import { isLegalRoute } from '@/lib/open-routes';
import { useLanguage } from '@/lib/language-context';
import { useViewer } from '@/lib/use-viewer';
import { forgetViewer } from '@/lib/viewer-context';
type AppShellProps = { viewer?: UserSummary | null; title?: string; subtitle?: string; actions?: ReactNode; sidebar?: ReactNode; hideHero?: boolean; fluid?: boolean; children: ReactNode; };
const navigation = [
  { href: '/', label: 'Home', icon: House }, { href: '/explore', label: 'Explore', icon: Compass },
  { href: '/post/new', label: 'Post', icon: Plus }, { href: '/messages', label: 'Inbox', icon: MessageCircle },
  { href: '/profile', label: 'Profile', icon: UserRound },
];
/** Sign out only means something for an account that can sign back in. For an
 * anonymous account the cookie is the only key: signing out destroyed it for
 * good (the next visit created a new alias), after one click and no warning. */
export function canSignOut(viewer?: UserSummary | null) {
  return Boolean(viewer && (viewer.google_linked || viewer.github_linked));
}
export async function signOut() {
  await logoutAuth();
  forgetViewer();
  window.location.href = '/';
}
export function AppShell({ viewer, title, subtitle, actions, sidebar, hideHero, fluid, children }: AppShellProps) {
  const pathname = usePathname();
  const { lang, toggle } = useLanguage();
  const { viewer: me, status, error: viewerError, notice, dismissNotice, refreshViewer, setViewer } = useViewer();
  const [unread, setUnread] = useState(0);
  const [signOutError, setSignOutError] = useState('');
  useEffect(() => {
    let cancelled = false;
    if (viewer) fetchUnreadCount().then(r => { if (!cancelled) setUnread(r.unread_count); }).catch(() => undefined);
    else setUnread(0);
    return () => { cancelled = true; };
  }, [viewer?.id]);
  const active = (href: string) => href === '/' ? pathname === '/' : pathname.startsWith(href);
  async function leave() {
    setSignOutError('');
    try { await signOut(); } catch (e) { setSignOutError(e instanceof Error ? e.message : 'Could not sign out. Try again.'); }
  }
  // The IT Rules 2021 ask for the rules and what breaking them leads to every
  // three months, the privacy notice every year. The server says when.
  const reminder = me?.consent?.rules_reminder_due ? 'rules' as const : me?.consent?.privacy_reminder_due ? 'privacy' as const : null;
  function reminded(kind: 'rules' | 'privacy') {
    if (me?.consent) setViewer({ ...me, consent: { ...me.consent, [`${kind}_reminder_due`]: false } });
    markNoticeShown(kind).then(r => setViewer(current => current && { ...current, consent: r.consent })).catch(() => undefined);
  }
  const banner = status === 'cookies-blocked'
    ? <div className="viewer-banner" role="alert"><p>Your browser is not keeping Sheheri&apos;s sign-in cookie, so nothing you do here can be saved. Allow cookies for this site (or turn off strict tracking protection) and reload.</p></div>
    : status === 'error'
      ? <div className="viewer-banner" role="alert"><p>{viewerError || 'Could not reach Sheheri.'}</p><button className="quiet-button" onClick={() => void refreshViewer()}>Try again</button></div>
      : notice
        ? <div className="viewer-banner" role="status"><p>{notice}</p><button className="quiet-button" onClick={dismissNotice}>OK</button></div>
        : reminder === 'rules'
          ? <div className="viewer-banner reminder-banner" role="status"><p>A reminder of Sheheri&apos;s community rules, and of what happens when they are broken.</p><Link className="quiet-button" href="/terms#consequences" onClick={() => reminded('rules')}>Read the rules</Link><button className="quiet-button" onClick={() => reminded('rules')}>OK</button></div>
          : reminder === 'privacy'
            ? <div className="viewer-banner reminder-banner" role="status"><p>Once a year we remind everyone how Sheheri uses their data.</p><Link className="quiet-button" href="/privacy" onClick={() => reminded('privacy')}>Privacy notice</Link><button className="quiet-button" onClick={() => reminded('privacy')}>OK</button></div>
            : null;
  return (
    <div className="social-shell">
      <aside className="social-desktop-nav">
        <Link href="/" className="social-brand">sheheri<span>.</span></Link>
        <p className="social-tagline">Your area. Your alias.</p>
        <nav aria-label="Main navigation">{navigation.map(({ href, label, icon: Icon }) => <Link key={href} href={href} aria-current={active(href) ? 'page' : undefined} className={active(href) ? 'active' : ''}><Icon size={21} /><span>{label}</span></Link>)}</nav>
        <div className="social-nav-foot"><span>{viewer?.anonymous_name ?? 'Explore anonymously'}</span>{canSignOut(viewer) && <button className="quiet-button" onClick={() => void leave()}><LogOut size={16} />Sign out</button>}{signOutError && <small className="form-error" role="alert">{signOutError}</small>}</div>
      </aside>
      <div className={`social-main ${fluid ? 'social-fluid' : ''}`}>
        <header className="social-header">
          <Link href="/" className="social-brand">sheheri<span>.</span></Link>
          <div className="social-header-actions"><button className="language-button" onClick={toggle} aria-label="Switch interface language">{lang === 'desi' ? 'Hinglish' : 'English'}</button><ThemeToggle /><Link className="icon-button" href="/notifications" aria-label={unread ? `${unread} unread notifications` : 'Notifications'}><Bell size={19} />{unread > 0 && <span className="notification-dot" />}</Link></div>
        </header>
        {banner}
        {status === 'suspended' && !isLegalRoute(pathname)
          ? <SuspendedScreen />
          : <>
            {!hideHero && (title || subtitle || actions) && <section className="social-page-heading">{title && <h1>{title}</h1>}{subtitle && <p>{subtitle}</p>}{actions}</section>}
            <div className={`social-content ${sidebar && !fluid ? 'with-sidebar' : ''}`}><main>{children}<LegalLinks className="legal-links shell-legal-links" /></main>{sidebar && !fluid && <aside className="social-context">{sidebar}</aside>}</div>
          </>}
      </div>
      <nav className="social-bottom-nav" aria-label="Mobile navigation">{navigation.map(({ href, label, icon: Icon }) => <Link key={href} href={href} aria-current={active(href) ? 'page' : undefined} className={`${active(href) ? 'active' : ''} ${label === 'Post' ? 'compose' : ''}`}><Icon size={21} /><span>{label}</span></Link>)}</nav>
    </div>
  );
}
