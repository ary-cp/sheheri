'use client';

import { useRef, useState } from 'react';
import { useLanguage } from '@/lib/language-context';

type Vote = -1 | 0 | 1;
type VoteControlsProps = {
  vote: Vote;
  score: number;
  disabled?: boolean;
  pending?: boolean;
  onVote?: (value: Vote) => void | Promise<void>;
};

export function VoteControls({ vote, score, disabled = false, pending = false, onVote }: VoteControlsProps) {
  const { t } = useLanguage();
  const locked = useRef(false);
  const [optimistic, setOptimistic] = useState<{ vote: Vote; score: number } | null>(null);
  const [error, setError] = useState('');
  const activeVote = optimistic?.vote ?? vote;
  const busy = optimistic !== null || pending;
  const unavailable = disabled || !onVote;

  async function respond(direction: -1 | 1) {
    if (unavailable || pending || locked.current || !onVote) return;
    const nextVote = activeVote === direction ? 0 : direction;
    locked.current = true;
    setError('');
    setOptimistic({ vote: nextVote, score: score + nextVote - vote });
    try { await onVote(nextVote); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not update your response. Try again.'); }
    finally { setOptimistic(null); locked.current = false; }
  }

  return <>
    <div className="response-controls" role="group" aria-label={t('action.response')} aria-busy={busy}>
      <button type="button" aria-label={`+1 · ${t('action.upvote')}`} title={t('action.upvote')} aria-pressed={activeVote === 1}
        disabled={unavailable || busy} data-pending={!unavailable && busy} onClick={() => void respond(1)}>+1 <span>{t('action.upvote')}</span></button>
      <span className="response-score" aria-label={`${t('action.responseScore')}: ${optimistic?.score ?? score}`} aria-live="polite" aria-atomic="true">{optimistic?.score ?? score}</span>
      <button type="button" aria-label={`−1 · ${t('action.downvote')}`} title={t('action.downvote')} aria-pressed={activeVote === -1}
        disabled={unavailable || busy} data-pending={!unavailable && busy} onClick={() => void respond(-1)}>−1 <span>{t('action.downvote')}</span></button>
    </div>
    {error && <span className="response-error" role="alert">{error}</span>}
  </>;
}
