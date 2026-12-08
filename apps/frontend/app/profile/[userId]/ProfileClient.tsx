'use client';

import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useEffect, useState, useRef } from 'react';

import { AppShell } from '@/components/app-shell';
import {
  fetchPublicUser,
  formatRelativeTime,
  startConversation,
  newRequestKey,
  type PublicUserResponse,
  type UserSummary,
} from '@/lib/api';
import { useLanguage } from '@/lib/language-context';
import { useViewer } from '@/lib/use-viewer';
import { MessageSquarePlus, Sparkles, Zap } from 'lucide-react';

export default function ProfileClient() {
  const { t } = useLanguage();
  const params = useParams<{ userId: string }>();
  const userId = params?.userId;
  const router = useRouter();
  const { viewer } = useViewer();

  const [profile, setProfile] = useState<PublicUserResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Message-karo inline prompt
  const [messageOpen, setMessageOpen] = useState(false);
  const [messageText, setMessageText] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);

  useEffect(() => {
    if (!userId) return;
    let cancelled = false;
    setLoading(true);
    fetchPublicUser(userId)
      .then((p) => {
        if (!cancelled) setProfile(p);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [userId]);

  const canMessage = Boolean(viewer && profile && viewer.id !== profile.id && !profile.is_banned);
  const firstMessageKey = useRef(newRequestKey());   // retrying the first message cannot send it twice

  async function handleSendFirstMessage() {
    if (!profile || !messageText.trim()) return;
    setSending(true);
    setSendError(null);
    try {
      const res = await startConversation(profile.id, messageText.trim(), firstMessageKey.current);
      router.push(`/messages/${res.conversation.id}`);
    } catch (err) {
      setSendError(err instanceof Error ? err.message : 'Could not start the conversation.');
    } finally {
      setSending(false);
    }
  }

  if (loading) {
    return (
      <AppShell viewer={viewer} hideHero>
        <p className="muted">{t('state.loading')}</p>
      </AppShell>
    );
  }

  if (error || !profile) {
    return (
      <AppShell viewer={viewer} hideHero>
        <div className="empty-state">
          <h3>{t('profile.notFound')}</h3>
          {error && <p className="muted">{error}</p>}
        </div>
      </AppShell>
    );
  }

  if (profile.is_banned) {
    return (
      <AppShell viewer={viewer} hideHero>
        <div className="empty-state">
          <h3>{t('profile.banned')}</h3>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell viewer={viewer} hideHero>
      <div className="profile-immersion-container">
        <article className="premium-id-card">
          {/* Top Decorative Sparkle */}
          <div className="card-ambient-glow" />
          
          <header className="card-header-vision">
            <div className="author-avatar-premium">
              <span className="avatar-letter">{profile.anonymous_name.slice(0, 1).toUpperCase()}</span>
              <div className="avatar-ring-glow" />
            </div>
            
            <div className="identity-text-vision">
              <div className="name-row">
                <h1>{profile.anonymous_name}</h1>
                
              </div>
              <p className="meta-row">
                {profile.pronouns && <span className="pronoun-pill">{profile.pronouns}</span>}
                <span className="joined-text">{t('profile.joinedOn')} {formatRelativeTime(profile.created_at)}</span>
              </p>
            </div>
          </header>

          <section className="bio-section-vision">
            <p>{profile.bio || "No bio yet."}</p>
          </section>

          <div className="stats-grid-vision">
            <div className="stat-widget-premium">
              <div className="stat-icon-wrap"><Zap size={14} /></div>
              <div className="stat-content">
                <span className="stat-label">{t('profile.aura').toUpperCase()}</span>
                <span className="stat-value">{profile.aura}</span>
              </div>
            </div>


            <div className="stat-widget-premium">
              <div className="stat-icon-wrap"><Sparkles size={14} /></div>
              <div className="stat-content">
                <span className="stat-label">{t('profile.publicPosts').toUpperCase()}</span>
                <span className="stat-value">{profile.post_count}</span>
              </div>
            </div>
          </div>

          {canMessage ? (
            <footer className="card-actions-vision">
              {messageOpen ? (
                <div className="guftagoo-composer-premium">
                  <div className="composer-header">
                    <MessageSquarePlus size={16} />
                    <span>Naya Qissa Shuru Karo</span>
                  </div>
                  <textarea
                    rows={3}
                    value={messageText}
                    onChange={(event) => setMessageText(event.target.value)}
                    placeholder="Type your first message..."
                    autoFocus
                  />
                  {sendError ? <p className="error-text-mini">{sendError}</p> : null}
                  <div className="composer-footer">
                    <button
                      type="button"
                      className="ghost-btn-premium"
                      onClick={() => setMessageOpen(false)}
                      disabled={sending}
                    >
                      {t('explore.drawer.close').toUpperCase()}
                    </button>
                    <button
                      type="button"
                      className="primary-btn-glow"
                      onClick={handleSendFirstMessage}
                      disabled={sending || !messageText.trim()}
                    >
                      {sending ? 'SENDING...' : 'GUFTAGOO SHURU KARO'}
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  className="action-trigger-premium"
                  onClick={() => setMessageOpen(true)}
                >
                  <MessageSquarePlus size={18} />
                  <span>GUFTAGOO SHURU KARO</span>
                </button>
              )}
            </footer>
          ) : null}

          {viewer && viewer.id === profile.id ? (
            <div className="owner-status-vision">
              <Link href="/profile" className="edit-anchor-premium">
                <Zap size={12} />
                {t('identity.edit').toUpperCase()}
              </Link>
            </div>
          ) : null}
        </article>
      </div>

      <style jsx>{`
        .profile-immersion-container {
          min-height: 80vh; display: flex; align-items: center; justify-content: center;
          padding: 40px 20px; perspective: 1000px;
        }

        .premium-id-card {
          width: 100%; max-width: 580px; background: var(--surface);
          border: 1px solid var(--glass-border); border-radius: 40px;
          padding: 48px; position: relative; overflow: hidden;
          box-shadow: 0 40px 100px rgba(0,0,0,0.4);
          animation: card-entrance 0.8s cubic-bezier(0.16, 1, 0.3, 1);
        }
        @keyframes card-entrance {
          from { opacity: 0; transform: translateY(40px) rotateX(-5deg); }
          to { opacity: 1; transform: translateY(0) rotateX(0); }
        }

        .card-ambient-glow {
          position: absolute; top: -50px; right: -50px; width: 200px; height: 200px;
          background: var(--accent); filter: blur(100px); opacity: 0.15; pointer-events: none;
        }

        .card-header-vision { display: flex; gap: 32px; align-items: center; margin-bottom: 40px; }
        
        .author-avatar-premium {
          width: 90px; height: 90px; position: relative; flex-shrink: 0;
          background: var(--bg); border: 1px solid var(--glass-border);
          border-radius: 28px; display: grid; place-items: center;
        }
        .avatar-letter { font-size: 2.2rem; font-weight: 900; color: var(--accent); text-shadow: 0 0 15px var(--accent-glow); }
        .avatar-ring-glow {
          position: absolute; inset: -4px; border: 2px solid var(--accent); border-radius: 32px;
          opacity: 0.3; filter: blur(4px);
        }

        .identity-text-vision .name-row { display: flex; align-items: center; gap: 12px; margin-bottom: 6px; }
        .identity-text-vision { min-width: 0; }
        .identity-text-vision h1 { font-size: 2rem; font-weight: 900; color: var(--text); letter-spacing: -0.03em; margin: 0; overflow-wrap: anywhere; }
        .identity-text-vision .name-row, .meta-row { min-width: 0; flex-wrap: wrap; }
        /* Phones: a long alias was cut off by the card at 375 px. */
        @media (max-width: 560px) {
          .profile-immersion-container { padding: 20px 12px; }
          .premium-id-card { padding: 28px 20px; border-radius: 24px; }
          .card-header-vision { gap: 16px; margin-bottom: 24px; }
          .author-avatar-premium { width: 64px; height: 64px; border-radius: 20px; }
          .identity-text-vision h1 { font-size: 1.4rem; }
        }
        .verified-tint { color: var(--accent); }
        .meta-row { display: flex; align-items: center; gap: 12px; font-size: 0.85rem; }
        .pronoun-pill { background: var(--surface-strong); padding: 2px 10px; border-radius: 20px; color: var(--muted); font-weight: 700; }
        .joined-text { color: var(--muted); font-weight: 600; opacity: 0.6; }

        .bio-section-vision {
          padding: 24px; background: var(--surface-strong); border-radius: 24px;
          margin-bottom: 32px; border: 1px solid var(--glass-border);
        }
        .bio-section-vision p { margin: 0; color: var(--text); line-height: 1.6; font-weight: 500; font-size: 0.95rem; }

        .stats-grid-vision { display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; margin-bottom: 40px; }
        .stat-widget-premium {
          background: var(--surface-strong); border: 1px solid var(--glass-border);
          border-radius: 20px; padding: 16px; display: flex; flex-direction: column; gap: 12px;
        }
        .stat-widget-premium.highlight { border-color: var(--accent); background: rgba(var(--accent-rgb), 0.03); }
        .stat-icon-wrap { width: 28px; height: 28px; border-radius: 10px; background: var(--bg); display: grid; place-items: center; color: var(--muted); }
        .highlight .stat-icon-wrap { color: var(--accent); }
        .stat-content { display: flex; flex-direction: column; gap: 2px; }
        .stat-label { font-size: 0.6rem; font-weight: 900; color: var(--muted); letter-spacing: 0.1em; }
        .stat-value { font-size: 1.2rem; font-weight: 900; color: var(--text); font-family: var(--font-display); }
        .badge-text { font-size: 0.8rem; color: var(--accent); text-transform: uppercase; }

        .action-trigger-premium {
          width: 100%; padding: 20px; background: var(--accent); color: #000;
          border: none; border-radius: 20px; font-weight: 900; font-size: 0.9rem;
          display: flex; align-items: center; justify-content: center; gap: 12px;
          cursor: pointer; transition: 0.3s; box-shadow: 0 10px 30px var(--accent-glow);
        }
        .action-trigger-premium:hover { transform: translateY(-4px); box-shadow: 0 15px 40px var(--accent-glow); }

        .guftagoo-composer-premium {
          background: var(--surface-strong); border: 1px solid var(--accent);
          border-radius: 24px; padding: 24px; display: flex; flex-direction: column; gap: 16px;
        }
        .composer-header { display: flex; align-items: center; gap: 10px; font-size: 0.75rem; font-weight: 800; color: var(--accent); text-transform: uppercase; letter-spacing: 0.05em; }
        .guftagoo-composer-premium textarea {
          background: var(--bg); border: 1px solid var(--glass-border); border-radius: 16px;
          padding: 16px; color: var(--text); font-size: 1rem; outline: none; transition: 0.2s;
        }
        .guftagoo-composer-premium textarea:focus { border-color: var(--accent); }
        .composer-footer { display: flex; justify-content: flex-end; gap: 12px; }
        .ghost-btn-premium { background: transparent; border: none; color: var(--muted); font-weight: 800; font-size: 0.75rem; cursor: pointer; padding: 8px 16px; }
        .primary-btn-glow { background: var(--accent); color: #000; border: none; padding: 12px 24px; border-radius: 12px; font-weight: 900; font-size: 0.8rem; cursor: pointer; }

        .owner-status-vision { display: flex; justify-content: center; margin-top: 32px; }
        .edit-anchor-premium {
          display: flex; align-items: center; gap: 8px; font-size: 0.75rem; font-weight: 900;
          color: var(--muted); text-decoration: none; padding: 10px 20px;
          background: var(--surface-strong); border-radius: 16px; border: 1px solid var(--glass-border);
          transition: 0.2s;
        }
        .edit-anchor-premium:hover { color: var(--accent); border-color: var(--accent); }
      `}</style>
    </AppShell>
  );
}
