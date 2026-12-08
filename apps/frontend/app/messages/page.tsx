'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { MessageCircle } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import {
  fetchConversations,
  formatRelativeTime,
  type ConversationRecord,
} from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';

export default function MessagesPage() {
  const { viewer } = useViewer();
  const { t } = useLanguage();
  const [convos, setConvos] = useState<ConversationRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!viewer) return;
    let cancelled = false;
    setLoading(true);
    setError('');
    fetchConversations()
      .then((r) => { if (!cancelled) setConvos(r.conversations); })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load your chats.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [viewer, refresh]);

  return (
    <AppShell
      viewer={viewer}
      title={t('messagesList.title')}
      subtitle={t('messagesList.subtitle')}
    >
      <section className="panel">
        <div className="panel-head-premium">
          <div className="head-text">
            <p className="panel-kicker">{t('messagesList.kicker')}</p>
            <h3>{t('messagesList.heading')}</h3>
          </div>
        </div>

        {loading && (
          <div className="loader-grid">
            <div className="skeleton-card" />
            <div className="skeleton-card" />
          </div>
        )}

        {error && (
          <div className="inline-error" role="alert">
            <span>{error}</span>
            <button className="quiet-button" type="button" onClick={() => setRefresh((v) => v + 1)}>Try again</button>
          </div>
        )}

        {!loading && !error && convos.length === 0 && (
          <div className="empty-state">
            <MessageCircle size={48} className="empty-icon" />
            <h3>{t('messagesList.emptyTitle')}</h3>
            <p>{t('messagesList.emptyBody')}</p>
          </div>
        )}

        <div className="convo-stack">
          {convos.map((c) => (
            <Link key={c.id} href={`/messages/${c.id}`} className={`convo-card-premium ${c.unread_count > 0 ? 'unread' : ''}`}>
              <div className="convo-avatar">
                {c.other_user.anonymous_name.charAt(0)}
              </div>
              <div className="convo-body">
                <div className="convo-header">
                  <span className="convo-name">{c.other_user.anonymous_name}</span>
                  <span className="convo-time">{formatRelativeTime(c.last_message_at)}</span>
                </div>
                <div className="convo-preview-row">
                  <p className="convo-preview">
                    {c.last_message
                      ? c.last_message.length > 70
                        ? c.last_message.slice(0, 70) + '...'
                        : c.last_message
                      : t('messagesList.noMessages')}
                  </p>
                  {c.unread_count > 0 && <span className="unread-badge">{c.unread_count}</span>}
                </div>
              </div>
            </Link>
          ))}
        </div>

        <style jsx>{`
          .convo-stack { display: flex; flex-direction: column; gap: 8px; margin-top: 24px; }
          .convo-card-premium {
            display: flex; align-items: center; gap: 16px; padding: 18px 24px;
            background: var(--surface-strong); border: 1px solid var(--glass-border);
            border-radius: 20px; text-decoration: none; transition: 0.2s;
          }
          .convo-card-premium:hover { border-color: var(--accent); transform: scale(1.01); background: rgba(255,255,255,0.04); }
          .convo-card-premium.unread { border-color: rgba(var(--accent-rgb), 0.2); background: rgba(255,255,255,0.05); }

          .convo-avatar {
            width: 52px; height: 52px; border-radius: 14px; background: var(--surface-strong);
            display: grid; place-items: center; font-weight: 900; font-size: 1.2rem; color: var(--text);
            border: 1px solid var(--glass-border); flex-shrink: 0;
          }
          .unread .convo-avatar { border-color: var(--accent); color: var(--accent); }

          .convo-body { flex: 1; display: flex; flex-direction: column; gap: 4px; overflow: hidden; }
          .convo-header { display: flex; justify-content: space-between; align-items: baseline; }
          .convo-name { font-size: 1.05rem; font-weight: 900; color: var(--text); }
          .convo-time { font-size: 0.72rem; color: var(--muted); font-weight: 800; text-transform: uppercase; letter-spacing: 0.05em; }
          
          .convo-preview-row { display: flex; align-items: center; gap: 12px; }
          .convo-preview { 
            flex: 1; font-size: 0.9rem; color: var(--muted); margin: 0; 
            white-space: nowrap; overflow: hidden; text-overflow: ellipsis; 
          }
          .unread .convo-preview { color: var(--text); font-weight: 500; }

          .unread-badge {
            min-width: 22px; height: 22px; padding: 0 6px; border-radius: 11px;
            background: var(--accent); color: #000; font-size: 0.75rem; font-weight: 900;
            display: grid; place-items: center;
          }

          .empty-state { padding: 80px 20px; text-align: center; color: var(--muted); }
          .empty-icon { opacity: 0.2; margin-bottom: 20px; }
          .empty-state h3 { font-size: 1.2rem; font-weight: 900; color: var(--text); margin-bottom: 8px; }
        `}</style>
      </section>
    </AppShell>
  );
}
