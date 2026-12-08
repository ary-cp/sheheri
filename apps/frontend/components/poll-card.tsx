'use client';

import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { BarChart3, Check, Target } from 'lucide-react';

import { castPollVote, type PollRecord } from '@/lib/api';
import { useLanguage } from '@/lib/language-context';

type PollCardProps = {
  poll: PollRecord;
  viewerId?: string | null;
  onUpdate?: (poll: PollRecord) => void;
};

export function PollCard({ poll: initial, viewerId, onUpdate }: PollCardProps) {
  const { t } = useLanguage();
  // The card keeps the latest answer itself: no page passed onUpdate, so a vote
  // used to change nothing on screen until the page was reloaded.
  const [poll, setPoll] = useState(initial);
  const [voting, setVoting] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => { setPoll(initial); }, [initial]);
  const hasVoted = poll.viewer_vote_option !== null;
  const showResults = hasVoted || poll.is_closed;

  async function handleVote(optionId: string) {
    if (!viewerId || voting) return;
    setVoting(true);
    setError('');
    try {
      const r = await castPollVote(poll.id, optionId);
      const next = { ...r.poll, viewer_vote_option: r.poll.viewer_vote_option ?? optionId };
      setPoll(next);
      onUpdate?.(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not record your vote. Try again.');
    } finally {
      setVoting(false);
    }
  }

  const voteWord = poll.total_votes === 1 ? t('poll.voteSingular') : t('poll.votePlural');

  return (
    <div className="hud-poll-module">
      <div className="poll-header-cyber">
        <Target size={16} className="blink" />
        <span className="label">ACTIVE_BALLOT // {poll.question.toUpperCase()}</span>
      </div>

      <div className="poll-grid-cyber">
        {poll.options.map((opt) => (
          <button
            key={opt.id}
            className={`cyber-option ${poll.viewer_vote_option === opt.id ? 'selected' : ''}`}
            onClick={() => handleVote(opt.id)}
            disabled={poll.is_closed || voting}
            aria-pressed={poll.viewer_vote_option === opt.id}
            type="button"
          >
            <div className="option-content">
              <span className="text">
                {poll.viewer_vote_option === opt.id && <Check size={14} className="check-icon" />}
                {opt.label.toUpperCase()}
              </span>
              {showResults && <span className="pct">{opt.percentage}%</span>}
            </div>
            
            {showResults && (
              <motion.div 
                initial={{ width: 0 }}
                animate={{ width: `${opt.percentage}%` }}
                className="progress-glow" 
              />
            )}
          </button>
        ))}
      </div>

      {error && <p className="poll-error" role="alert">{error}</p>}

      <div className="poll-footer-cyber">
        <div className="meta-item">
          <span className="label">TOTAL_SIGNAL_COUNT:</span>
          <span className="val">{poll.total_votes}</span>
        </div>
        <div className="meta-item">
          <span className="label">STATUS:</span>
          <span className={`val ${poll.is_closed ? 'closed' : 'open'}`}>
            {poll.is_closed ? 'ARCHIVED' : 'RECEIVING'}
          </span>
        </div>
      </div>

      <style jsx>{`
        .hud-poll-module {
          margin-top: 15px;
          padding: 15px;
          background: rgba(0,0,0,0.3);
          border: 1px solid var(--glass-border);
          border-radius: 8px;
        }
        .poll-header-cyber {
          display: flex;
          align-items: center;
          gap: 10px;
          color: var(--accent);
          margin-bottom: 15px;
        }
        .poll-header-cyber .label {
          font-family: 'Space Grotesk';
          font-size: 0.65rem;
          font-weight: 900;
          letter-spacing: 1.5px;
        }
        .poll-grid-cyber {
          display: flex;
          flex-direction: column;
          gap: 8px;
        }
        .cyber-option {
          position: relative;
          padding: 12px 15px;
          background: rgba(255,255,255,0.02);
          border: 1px solid var(--glass-border);
          border-radius: 4px;
          color: var(--text);
          text-align: left;
          cursor: pointer;
          overflow: hidden;
          transition: all 0.2s;
        }
        .cyber-option:hover:not(:disabled) {
          background: rgba(255,255,255,0.05);
          border-color: var(--accent);
        }
        .cyber-option.selected {
          border-color: var(--accent);
          background: var(--accent-soft);
        }
        .option-content {
          position: relative;
          z-index: 2;
          display: flex;
          justify-content: space-between;
          align-items: center;
          font-family: 'Space Grotesk';
          font-weight: 700;
          font-size: 0.75rem;
        }
        .check-icon { margin-right: 8px; color: var(--accent); }
        .progress-glow {
          position: absolute;
          top: 0; left: 0; bottom: 0;
          background: linear-gradient(90deg, transparent, var(--accent-soft));
          border-right: 2px solid var(--accent);
          opacity: 0.4;
        }
        .poll-footer-cyber {
          margin-top: 15px;
          display: flex;
          gap: 20px;
          padding-top: 10px;
          border-top: 1px solid var(--glass-border);
        }
        .meta-item { display: flex; flex-direction: column; gap: 2px; }
        .meta-item .label { font-size: 0.5rem; color: var(--soft); font-weight: 900; }
        .meta-item .val { font-family: 'Space Grotesk'; font-size: 0.7rem; font-weight: 900; color: var(--text); }
        .val.open { color: #00ffaa; }
        .val.closed { color: #ff3366; }
        .blink { animation: blink 2s infinite; }
        @keyframes blink { 0%, 100% { opacity: 1; } 50% { opacity: 0.3; } }
      `}</style>
    </div>
  );
}
