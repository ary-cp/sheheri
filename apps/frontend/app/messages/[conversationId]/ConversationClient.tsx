'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { Send } from 'lucide-react';

import { AppShell } from '@/components/app-shell';
import {
  errorStatus,
  fetchMessages,
  formatRelativeTime,
  sendMessage,
  newRequestKey,
  type ConversationRecord,
  type DirectMessageRecord,
} from '@/lib/api';

const MAX_MESSAGE = 1200;   // the server's limit
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';

export default function ConversationClient() {
  const params = useParams<{ conversationId: string }>();
  const { viewer } = useViewer();
  const { t } = useLanguage();
  const [convo, setConvo] = useState<ConversationRecord | null>(null);
  const [messages, setMessages] = useState<DirectMessageRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState('');
  const sendingRef = useRef(false);
  // One key per message being sent: a retry after a lost answer is not sent twice.
  const messageKey = useRef(newRequestKey());
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!viewer || !params.conversationId) return;
    let cancelled = false;
    setLoading(true);
    setLoadError('');
    fetchMessages(params.conversationId)
      .then((r) => {
        if (!cancelled) {
          setConvo(r.conversation);
          setMessages(r.messages);
        }
      })
      .catch((e) => {
        if (!cancelled) setLoadError(errorStatus(e) === 404 || errorStatus(e) === 403 ? 'This conversation does not exist or is not yours.' : e instanceof Error ? e.message : 'Could not load this conversation.');
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [viewer, params.conversationId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  async function handleSend() {
    const text = draft.trim();
    // The ref, not the state: two Enter presses arrive before React re-renders,
    // and both used to send the message.
    if (!viewer || !params.conversationId || !text || sendingRef.current) return;
    if (text.length > MAX_MESSAGE) { setSendError(`Messages can be at most ${MAX_MESSAGE} characters.`); return; }
    sendingRef.current = true;
    setSending(true);
    setSendError('');
    try {
      const r = await sendMessage(params.conversationId, text, messageKey.current);
      messageKey.current = newRequestKey();
      setMessages((prev) => (prev.some(m => m.id === r.message.id) ? prev : [...prev, r.message]));
      setDraft('');
    } catch (e) {
      setSendError(e instanceof Error ? e.message : 'Could not send. Your message is still here.');
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }

  return (
    <AppShell
      viewer={viewer}
      title={convo ? `${t('messagesThread.chatWithPrefix')} ${convo.other_user.anonymous_name}` : t('messagesThread.fallbackTitle')}
      subtitle={t('messagesThread.subtitle')}
    >
      <section className="panel">
        <div className="panel-head-premium">
          <div className="head-text">
            <p className="panel-kicker">{t('messages.kicker')}</p>
            <h3>{convo?.other_user.anonymous_name}</h3>
          </div>
          {convo && (
            <Link href={`/profile/${convo.other_user.id}`} className="secondary-btn-premium">
              
              View profile
            </Link>
          )}
        </div>

        {loading && (
          <div className="loader-grid">
            <div className="skeleton-card" />
          </div>
        )}

        {loadError ? (
          <div className="inline-error" role="alert">
            <span>{loadError}</span>
            <Link className="quiet-button" href="/messages">Back to Inbox</Link>
          </div>
        ) : <>
        <div className="dm-thread">
          {messages.map((m) => (
            <div
              key={m.id}
              className={`dm-bubble ${m.sender.id === viewer?.id ? 'dm-mine' : 'dm-theirs'}`}
            >
              <p>{m.content}</p>
              <small>{formatRelativeTime(m.created_at)}</small>
            </div>
          ))}
          <div ref={bottomRef} />
        </div>

        <div className="dm-composer">
          <input
            className="input-field"
            aria-label="Message"
            placeholder={t('messagesThread.placeholder')}
            value={draft}
            maxLength={MAX_MESSAGE}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              // Enter while a Hindi or other IME is composing a word picks the word; it must not send.
              if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
              e.preventDefault();
              void handleSend();
            }}
          />
          <button
            className="primary-btn"
            aria-label="Send message"
            onClick={() => void handleSend()}
            disabled={sending || !draft.trim()}
            type="button"
          >
            <Send size={16} />
          </button>
        </div>
        {sendError && <p className="dm-error" role="alert">{sendError}</p>}
        </>}
      </section>

      <style jsx>{`
        .dm-thread {
          display: flex; flex-direction: column; gap: 12px; padding: 20px 0;
          height: 600px; overflow-y: auto; margin-bottom: 24px;
        }
        .dm-bubble { max-width: 70%; padding: 12px 18px; border-radius: 20px; position: relative; }
        .dm-mine { align-self: flex-end; background: var(--accent); color: #000; border-bottom-right-radius: 4px; }
        .dm-theirs { align-self: flex-start; background: var(--surface-strong); color: var(--text); border-bottom-left-radius: 4px; border: 1px solid var(--glass-border); }
        .dm-bubble p { margin: 0 0 4px; font-weight: 500; font-size: 0.95rem; line-height: 1.5; }
        .dm-bubble small { font-size: 0.65rem; opacity: 0.7; font-weight: 700; text-transform: uppercase; }
        .dm-composer { display: flex; gap: 12px; background: var(--surface-strong); padding: 12px; border-radius: 20px; border: 1px solid var(--glass-border); }
        .dm-composer .input-field { flex: 1; background: transparent; border: none; padding: 12px; font-weight: 500; }
      `}</style>
    </AppShell>
  );
}
