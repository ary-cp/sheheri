'use client';

/**
 * Aura rankings (Task 8).
 *
 * Pulls GET /api/users/rankings (top 50, safe fields only). Top 3 rows pick up
 * .rank-podium (gold, silver, bronze via --gold CSS token and darkened variants)
 * and link to the public profile.
 */

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { Trophy } from 'lucide-react';
import { motion } from 'framer-motion';

import { AppShell } from '@/components/app-shell';
import { fetchRankings, type RankingEntry } from '@/lib/api';
import { useLanguage } from '@/lib/language-context';
import { useViewer } from '@/lib/use-viewer';

export default function RankingsPage() {
  const { t } = useLanguage();
  const { viewer } = useViewer();
  const [rankings, setRankings] = useState<RankingEntry[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetchRankings()
      .then((r) => {
        if (!cancelled) setRankings(r.rankings);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load rankings.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <AppShell 
      viewer={viewer} 
      title={t('rankings.title')}
      subtitle={t('rankings.subtitle')}
    >
      <div className="rankings-container-premium">
        {loading ? (
          <div className="loading-grid-vision">
            {[1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="skeleton-row-premium" />
            ))}
          </div>
        ) : error ? (
          <div className="error-card-vision">
            <p>{error}</p>
          </div>
        ) : !rankings || rankings.length === 0 ? (
          <div className="empty-state-vision">
            <h3>{t('rankings.empty')}</h3>
          </div>
        ) : (
          <div className="leaderboard-stack-premium">
            {rankings.map((entry, idx) => {
              const rank = idx + 1;
              const isTop3 = rank <= 3;
              return (
                <motion.div 
                  key={entry.id} 
                  initial={{ opacity: 0, x: -30 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: idx * 0.05 }}
                  className={`rank-item-premium ${isTop3 ? 'top-tier' : ''}`}
                >
                  <div className="rank-numeric">
                    {rank === 1 ? '🥇' : rank === 2 ? '🥈' : rank === 3 ? '🥉' : `#${rank}`}
                  </div>
                  
                  <Link href={`/profile/${entry.id}`} className="rank-user-card">
                    <div className="rank-avatar">
                      {entry.anonymous_name.slice(0, 1).toUpperCase()}
                      {isTop3 && <div className="avatar-crown" />}
                    </div>
                    <div className="rank-user-info">
                      <span className="rank-username">{entry.anonymous_name}</span>
                      <span className="rank-badge-tag">{entry.aura_badge}</span>
                    </div>
                  </Link>

                  <div className="rank-score-wrap">
                    <div className="rank-score-item">
                      <span className="score-num">{entry.aura}</span>
                      <span className="score-label">{t('profile.aura')}</span>
                    </div>
                    <div className="rank-score-divider" />
                    <div className="rank-score-item">
                      <span className="score-num">{entry.post_count}</span>
                      <span className="score-label">{t('rankings.posts')}</span>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </div>
        )}
      </div>

      <style jsx global>{`
        .rankings-container-premium {
          max-width: 1000px; margin: 40px auto; padding: 0 20px;
          display: flex; flex-direction: column; gap: 40px;
        }

        .leaderboard-stack-premium { display: flex; flex-direction: column; gap: 16px; }
        
        .rank-item-premium {
          display: flex; align-items: center; gap: 24px;
          background: var(--surface-strong); border: 1px solid var(--glass-border);
          border-radius: 24px; padding: 20px 32px;
          backdrop-filter: blur(20px); transition: 0.3s cubic-bezier(0.23, 1, 0.32, 1);
        }
        .rank-item-premium:hover { border-color: var(--accent); transform: translateX(12px) scale(1.01); background: rgba(255,255,255,0.05); }
        .rank-item-premium.top-tier { border-color: var(--acid-glow); background: linear-gradient(90deg, rgba(204, 255, 0, 0.05), transparent); }

        .rank-numeric {
          width: 60px; font-size: 1.8rem; font-weight: 900; color: var(--acid);
          font-family: var(--font-display); flex-shrink: 0;
        }

        .rank-user-card { flex: 1; display: flex; align-items: center; gap: 20px; text-decoration: none; }
        .rank-avatar {
          width: 56px; height: 56px; border-radius: 16px; background: var(--bg);
          border: 2px solid var(--glass-border); display: grid; place-items: center;
          color: var(--text); font-weight: 900; font-size: 1.4rem; position: relative;
        }
        .top-tier .rank-avatar { border-color: var(--acid); }
        .avatar-crown { position: absolute; top: -12px; left: 50%; transform: translateX(-50%); font-size: 1.2rem; }

        .rank-user-info { display: flex; flex-direction: column; line-height: 1.2; }
        .rank-username { font-size: 1.2rem; font-weight: 900; color: var(--text); text-transform: lowercase; }
        .rank-badge-tag { font-size: 0.7rem; font-weight: 900; color: var(--acid); text-transform: uppercase; letter-spacing: 0.1em; margin-top: 4px; }

        .rank-score-wrap { display: flex; align-items: center; gap: 24px; min-width: 200px; justify-content: flex-end; }
        .rank-score-item { display: flex; flex-direction: column; align-items: flex-end; }
        .score-num { font-size: 1.6rem; font-weight: 900; color: var(--text); font-family: var(--font-display); line-height: 1; }
        .score-label { font-size: 0.65rem; font-weight: 800; color: var(--muted); text-transform: uppercase; letter-spacing: 0.15em; }
        .rank-score-divider { width: 1px; height: 32px; background: var(--glass-border); }

        .skeleton-row-premium { height: 90px; background: var(--surface-strong); border-radius: 24px; border: 1px solid var(--glass-border); animation: pulse-vision 2s infinite; margin-bottom: 16px; }

        /* Phones: the row needed about 480-640 px, so Aura and Posts were cut off. */
        .rank-user-card, .rank-user-info { min-width: 0; }
        .rank-username { overflow-wrap: anywhere; }
        @media (max-width: 560px) {
          .rankings-container-premium { margin: 20px auto; padding: 0 12px; gap: 20px; }
          .rank-item-premium { flex-wrap: wrap; gap: 12px; padding: 14px 16px; border-radius: 16px; }
          .rank-item-premium:hover { transform: none; }
          .rank-numeric { width: 36px; font-size: 1.3rem; }
          .rank-user-card { gap: 12px; }
          .rank-avatar { width: 44px; height: 44px; border-radius: 12px; font-size: 1.1rem; }
          .rank-username { font-size: 1rem; }
          .rank-score-wrap { min-width: 0; width: 100%; justify-content: flex-start; gap: 16px; padding-left: 48px; }
          .rank-score-item { align-items: flex-start; }
          .score-num { font-size: 1.2rem; }
        }
      `}</style>
    </AppShell>
  );
}
