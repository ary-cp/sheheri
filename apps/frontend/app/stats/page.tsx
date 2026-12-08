'use client';

import { useEffect, useState } from 'react';
import { Activity, Award, BarChart3, Flame, TrendingUp, Users } from 'lucide-react';
import { motion } from 'framer-motion';

import { AppShell } from '@/components/app-shell';
import { fetchTrending, type TrendingResponse } from '@/lib/api';
import { useLanguage } from '@/lib/language-context';
import { useViewer } from '@/lib/use-viewer';

export default function StatsPage() {
  const { t } = useLanguage();
  const { viewer } = useViewer();
  const [data, setData] = useState<TrendingResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    fetchTrending(24)
      .then((r) => { if (!cancelled) setData(r); })
      .catch((e) => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load the city pulse.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [refresh]);

  return (
    <AppShell 
      viewer={viewer} 
      title="Sheher ka Pulse" 
      subtitle="Trending neighborhoods, buzzing spots, and city-wide activity."
    >
      {error && (
        <div className="inline-error" role="alert">
          <span>{error}</span>
          <button className="quiet-button" type="button" onClick={() => setRefresh((v) => v + 1)}>Try again</button>
        </div>
      )}
      <div className="stats-container">
        {/* ── High-Impact Stats Grid ── */}
        <div className="stats-grid">
          <motion.div 
            className="stat-card-premium"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.1 }}
          >
            <div className="stat-icon-wrap acid"><Flame size={24} /></div>
            <div className="stat-info">
              <span className="stat-label">Buzzing Now</span>
              <span className="stat-value">{data?.top_places[0]?.name || '---'}</span>
            </div>
            <div className="stat-glow" />
          </motion.div>

          <motion.div 
            className="stat-card-premium"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.2 }}
          >
            <div className="stat-icon-wrap blue"><TrendingUp size={24} /></div>
            <div className="stat-info">
              <span className="stat-label">Active Spots</span>
              <span className="stat-value">{data?.top_places.length || 0}</span>
            </div>
          </motion.div>

          <motion.div 
            className="stat-card-premium"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.3 }}
          >
            <div className="stat-icon-wrap purple"><Users size={24} /></div>
            <div className="stat-info">
              <span className="stat-label">Top Voices</span>
              <span className="stat-value">{data?.aura_leaderboard.length || 0}</span>
            </div>
          </motion.div>
        </div>

        {/* ── Rankings / Leaderboard ── */}
        <div className="rankings-section">
          <header className="section-head-vision">
            <Award className="icon-acid" size={20} />
            <h3>Top Sheheris (Waqar)</h3>
          </header>

          <div className="leaderboard-list">
            {loading ? (
              <div className="loading-shimmer" />
            ) : data?.aura_leaderboard.map((user, idx) => (
              <motion.div 
                key={user.id}
                className="leaderboard-item-premium"
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: idx * 0.05 }}
              >
                <div className="rank-badge">{idx + 1}</div>
                <div className="user-avatar-mini">{user.anonymous_name.charAt(0)}</div>
                <div className="user-meta">
                  <span className="user-handle">{user.anonymous_name}</span>
                  <span className="user-aura-badge">{user.aura_badge}</span>
                </div>
                <div className="aura-score">
                  <span className="score-val">{user.aura}</span>
                  <span className="score-label">waqar</span>
                </div>
              </motion.div>
            ))}
          </div>
        </div>

        {/* ── Trending Places List ── */}
        <div className="places-section">
          <header className="section-head-vision">
            <BarChart3 className="icon-blue" size={20} />
            <h3>Trending Neighborhoods</h3>
          </header>

          <div className="places-trend-grid">
            {data?.top_places.map((place, idx) => (
              <div key={place.name} className="place-trend-card">
                <div className="place-rank">#{idx + 1}</div>
                <div className="place-name">{place.name}</div>
                <div className="place-score-bar">
                  <div 
                    className="score-fill" 
                    style={{ width: `${Math.min(100, (place.score / (data.top_places[0]?.score || 1)) * 100)}%` }} 
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <style jsx global>{`
        .stats-container { 
          display: flex; flex-direction: column; gap: 40px; padding-bottom: 60px; 
          max-width: 900px; margin: 40px auto; padding: 0 20px;
        }
        
        .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 24px; }
        .stat-card-premium {
          background: var(--surface-strong); border: 1px solid var(--glass-border);
          border-radius: 20px; padding: 24px; display: flex; align-items: center; gap: 20px;
          position: relative; overflow: hidden; transition: 0.3s;
        }
        .stat-card-premium:hover { border-color: var(--acid); transform: translateY(-4px); }
        .stat-icon-wrap {
          width: 52px; height: 52px; border-radius: 14px; display: grid; place-items: center;
          background: rgba(255, 255, 255, 0.05); flex-shrink: 0;
        }
        .stat-icon-wrap.acid { color: var(--acid); background: rgba(212, 255, 0, 0.1); }
        .stat-icon-wrap.blue { color: #0088ff; background: rgba(0, 136, 255, 0.1); }
        .stat-icon-wrap.purple { color: #a78bfa; background: rgba(167, 139, 250, 0.1); }
        
        .stat-info { display: flex; flex-direction: column; }
        .stat-label { font-size: 0.75rem; font-weight: 800; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
        .stat-value { font-size: 1.3rem; font-weight: 900; color: var(--text); }
        
        .section-head-vision { display: flex; align-items: center; gap: 12px; margin-bottom: 32px; }
        .section-head-vision h3 { font-size: 1.6rem; font-weight: 900; margin: 0; color: var(--text); letter-spacing: -0.04em; text-transform: uppercase; }
        .icon-acid { color: var(--acid); }
        .icon-blue { color: #0088ff; }

        .leaderboard-list { display: flex; flex-direction: column; gap: 12px; width: 100%; }
        .leaderboard-item-premium {
          background: rgba(255, 255, 255, 0.05) !important; 
          backdrop-filter: blur(20px) !important;
          border: 1px solid var(--glass-border) !important;
          border-radius: 16px !important; 
          padding: 16px 24px !important; 
          display: flex !important; 
          align-items: center !important; 
          gap: 24px !important;
          transition: 0.3s cubic-bezier(0.23, 1, 0.32, 1);
          margin-bottom: 8px;
        }
        .leaderboard-item-premium:hover { border-color: var(--acid) !important; transform: translateX(12px); background: rgba(255, 255, 255, 0.08) !important; }
        
        .rank-badge { width: 48px; font-weight: 900; font-size: 1.6rem; color: var(--acid); font-family: var(--font-display); flex-shrink: 0; }
        .user-avatar-mini {
          width: 48px; height: 48px; border-radius: 12px; background: var(--surface-strong);
          color: var(--text); font-weight: 900; display: grid; place-items: center; font-size: 1.2rem;
          border: 1px solid var(--glass-border); flex-shrink: 0;
        }
        .user-meta { flex: 1; display: flex; flex-direction: column; line-height: 1.3; }
        .user-handle { font-weight: 900; color: var(--text); font-size: 1.1rem; text-transform: lowercase; }
        .user-aura-badge { font-size: 0.7rem; font-weight: 900; color: var(--acid); text-transform: uppercase; letter-spacing: 0.08em; }
        
        .aura-score { text-align: right; display: flex; flex-direction: column; align-items: flex-end; min-width: 100px; }
        .score-val { font-size: 1.6rem; font-weight: 900; color: var(--text); font-family: var(--font-display); line-height: 1; }
        .score-label { font-size: 0.65rem; font-weight: 900; color: var(--muted); text-transform: uppercase; letter-spacing: 0.15em; }

        .places-trend-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 20px; }
        .place-trend-card {
          background: var(--surface-strong); border-radius: 16px; padding: 20px;
          border: 1px solid var(--glass-border);
        }
        .place-rank { font-size: 0.8rem; font-weight: 900; color: var(--acid); margin-bottom: 4px; }
        .place-name { font-weight: 800; color: var(--text); margin-bottom: 16px; font-size: 1.1rem; }
        .place-score-bar { height: 6px; background: rgba(255, 255, 255, 0.05); border-radius: 3px; overflow: hidden; }
        .score-fill { height: 100%; background: var(--accent); border-radius: 3px; }
      `}</style>
    </AppShell>
  );
}
