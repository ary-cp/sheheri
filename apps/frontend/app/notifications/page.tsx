'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { Bell, CheckCheck } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import {
  fetchNotifications,
  formatRelativeTime,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationRecord,
  type NotificationsResponse,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';

function notifLink(n: NotificationRecord): string {
  // A reply or a vote on a comment opens the comment's post: the target id is
  // the comment's, and /post/<comment id> showed "Post not found".
  if (n.post_id) return `/post/${n.post_id}`;
  if (n.target_type === 'post') return `/post/${n.target_id}`;
  if (n.target_type === 'conversation') return `/messages/${n.target_id}`;
  if (n.target_type === 'place') return `/place/${n.target_id}`;
  if (n.kind === 'aura_milestone') return '/profile?tab=aura';
  if (n.kind === 'grievance_new') return '/admin/grievances';      // to the grievance officer: a new complaint
  if (n.kind === 'grievance') return '/grievance#mine';            // to the person: the officer answered
  if (n.kind === 'breach') return '/grievance';                    // a security notice (docs/legal/BREACH_RUNBOOK.md)
  if (n.target_type === 'user') return '/profile';
  return '/notifications';
}

export default function NotificationsPage() {
  const { viewer } = useViewer();
  const { t } = useLanguage();
  const [data, setData] = useState<NotificationsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!viewer) return;
    let cancelled = false;
    setLoading(true);
    setError('');
    fetchNotifications()
      .then((r) => { if (!cancelled) setData(r); })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load notifications.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [viewer, refresh]);

  async function handleMarkAll() {
    if (!viewer) return;
    try {
      await markAllNotificationsRead();
      setData(await fetchNotifications());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not mark notifications as read.');
    }
  }

  async function handleMarkOne(id: string) {
    if (!viewer) return;
    try { await markNotificationRead(id); } catch { return; }
    setData((prev) =>
      prev
        ? {
            ...prev,
            unread_count: Math.max(prev.unread_count - 1, 0),
            notifications: prev.notifications.map((n) =>
              n.id === id ? { ...n, read_at: new Date().toISOString() } : n,
            ),
          }
        : prev,
    );
  }

  return (
    <AppShell
      viewer={viewer}
      title={t('notifications.title')}
      subtitle={t('notifications.subtitle')}
    >
      <section className="panel">
        <div className="panel-head-premium">
          <div className="head-text">
            <p className="panel-kicker">{t('notifications.kicker')}</p>
            <h3>{data?.unread_count ?? 0} {t('notifications.unreadSuffix')}</h3>
          </div>
          {data && data.unread_count > 0 && (
            <button className="primary-btn" onClick={handleMarkAll} type="button">
              <CheckCheck size={16} />
              {t('notifications.markAll').toUpperCase()}
            </button>
          )}
        </div>

        {error && (
          <div className="inline-error" role="alert">
            <span>{error}</span>
            <button className="quiet-button" type="button" onClick={() => setRefresh((v) => v + 1)}>Try again</button>
          </div>
        )}

        {loading && (
          <div className="loader-grid">
            <div className="skeleton-card" />
            <div className="skeleton-card" />
            <div className="skeleton-card" />
          </div>
        )}

        {!loading && !error && data?.notifications.length === 0 && (
          <div className="empty-state">
            <Bell size={48} className="empty-icon" />
            <h3>{t('notifications.emptyTitle')}</h3>
            <p>{t('notifications.emptyBody')}</p>
          </div>
        )}

        <div className="notif-stack">
          {data?.notifications.map((n) => (
            <Link
              key={n.id}
              href={notifLink(n)}
              className={`notif-card-premium ${!n.read_at ? 'unread' : ''}`}
              onClick={() => !n.read_at && handleMarkOne(n.id)}
            >
              <div className="notif-icon-wrap">
                <Bell size={18} />
                {!n.read_at && <span className="unread-pulse" />}
              </div>
              <div className="notif-body">
                <p className="notif-summary">{n.summary}</p>
                <span className="notif-time">{formatRelativeTime(n.created_at)}</span>
              </div>
            </Link>
          ))}
        </div>

        <style jsx>{`
          .notif-stack { display: flex; flex-direction: column; gap: 8px; margin-top: 24px; }
          .notif-card-premium {
            display: flex; align-items: center; gap: 16px; padding: 16px 20px;
            background: var(--surface-strong); border: 1px solid var(--glass-border);
            border-radius: 16px; text-decoration: none; transition: 0.2s;
            position: relative; overflow: hidden;
          }
          .notif-card-premium:hover { border-color: var(--accent); transform: translateX(8px); }
          .notif-card-premium.unread { background: rgba(255, 255, 255, 0.05); border-color: rgba(var(--accent-rgb), 0.3); }
          
          .notif-icon-wrap {
            width: 42px; height: 42px; border-radius: 12px; background: rgba(255,255,255,0.05);
            display: grid; place-items: center; flex-shrink: 0; color: var(--muted);
            position: relative;
          }
          .unread .notif-icon-wrap { color: var(--accent); background: var(--orange-d); }
          
          .unread-pulse {
            position: absolute; top: -2px; right: -2px; width: 8px; height: 8px;
            background: var(--accent); border-radius: 50%; border: 2px solid var(--bg);
          }
          
          .notif-body { flex: 1; display: flex; flex-direction: column; gap: 2px; }
          .notif-summary { font-size: 0.92rem; font-weight: 600; color: var(--text); margin: 0; }
          .notif-time { font-size: 0.72rem; color: var(--muted); font-weight: 800; text-transform: uppercase; letter-spacing: 0.05em; }
          
          .empty-state { padding: 80px 20px; text-align: center; color: var(--muted); }
          .empty-icon { opacity: 0.2; margin-bottom: 20px; }
          .empty-state h3 { font-size: 1.2rem; font-weight: 900; color: var(--text); margin-bottom: 8px; }
        `}</style>
      </section>
    </AppShell>
  );
}
