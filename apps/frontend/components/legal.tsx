'use client';
import Link from 'next/link';
import { useCallback, useEffect, useState } from 'react';
import { fetchLegal, type LegalDetails, type NoticeLanguage } from '@/lib/api';
import type { LegalDoc } from '@/lib/legal-text';

const LANGUAGE_KEY = 'sheheri-notice-lang';

/** English or Hindi for the notice, the rules and the grievance page; kept per device. */
export function useNoticeLanguage(): [NoticeLanguage, (lang: NoticeLanguage) => void] {
  const [lang, setLangState] = useState<NoticeLanguage>('en');
  useEffect(() => {
    try { const stored = window.localStorage.getItem(LANGUAGE_KEY); if (stored === 'en' || stored === 'hi') setLangState(stored); } catch {}
  }, []);
  const setLang = useCallback((next: NoticeLanguage) => {
    setLangState(next);
    try { window.localStorage.setItem(LANGUAGE_KEY, next); } catch {}
  }, []);
  return [lang, setLang];
}

export function NoticeLanguageSwitch({ lang, onChange }: { lang: NoticeLanguage; onChange: (lang: NoticeLanguage) => void }) {
  return <div className="notice-language" role="group" aria-label="Language / भाषा">
    <button type="button" aria-pressed={lang === 'en'} onClick={() => onChange('en')}>English</button>
    <button type="button" aria-pressed={lang === 'hi'} lang="hi" onClick={() => onChange('hi')}>हिंदी</button>
  </div>;
}

/** GET /api/legal, once per page load (shared by every caller). */
export function useLegalDetails() {
  const [data, setData] = useState<LegalDetails | null>(null);
  const [error, setError] = useState('');
  const load = useCallback(async (fresh = false) => {
    setError('');
    try { const details = await fetchLegal(fresh); setData(details); return details; }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load this page.'); return null; }
  }, []);
  useEffect(() => { void load(); }, [load]);
  return { data, error, reload: load };
}

export function LegalDocView({ doc, lang }: { doc: LegalDoc; lang: NoticeLanguage }) {
  return <article className="legal-doc" lang={lang}>
    <h1>{doc.title}</h1>
    <p className="legal-lead">{doc.lead}</p>
    <nav className="legal-toc" aria-label={lang === 'en' ? 'On this page' : 'इस पेज पर'}>{doc.sections.map(s => <a key={s.id} href={`#${s.id}`}>{s.heading}</a>)}</nav>
    {doc.sections.map(s => <section key={s.id} id={s.id} aria-labelledby={`${s.id}-h`}><h2 id={`${s.id}-h`}>{s.heading}</h2>{s.body}</section>)}
  </article>;
}

/** Shown on the legal pages while the operator's details are not set on the server. */
export function MissingDetails({ d, lang }: { d: LegalDetails; lang: NoticeLanguage }) {
  if (!d.missing.length) return null;
  return <p className="legal-missing" role="note">{lang === 'en'
    ? 'The operator of this Sheheri server has not published all of its contact details yet.'
    : 'इस शहरी सर्वर के संचालक ने अपनी पूरी संपर्क जानकारी अभी प्रकाशित नहीं की है।'}</p>;
}

export function LegalLinks({ lang = 'en', className = 'legal-links' }: { lang?: NoticeLanguage; className?: string }) {
  return <nav className={className} aria-label={lang === 'en' ? 'Privacy and rules' : 'गोपनीयता और नियम'}>
    <Link href="/privacy">{lang === 'en' ? 'Privacy notice' : 'गोपनीयता सूचना'}</Link>
    <Link href="/terms">{lang === 'en' ? 'Community rules' : 'कम्युनिटी के नियम'}</Link>
    <Link href="/grievance">{lang === 'en' ? 'Complaints' : 'शिकायत'}</Link>
  </nav>;
}

/** A server time (UTC, ISO) in the reader's own clock and language. */
export function when(iso: string | null | undefined, lang: NoticeLanguage = 'en') {
  if (!iso) return '';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString(lang === 'en' ? 'en-IN' : 'hi-IN', { dateStyle: 'medium', timeStyle: 'short' });
}
