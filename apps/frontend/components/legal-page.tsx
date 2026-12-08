'use client';
import Link from 'next/link';
import { AppShell } from '@/components/app-shell';
import { LegalDocView, MissingDetails, NoticeLanguageSwitch, useLegalDetails, useNoticeLanguage } from '@/components/legal';
import { communityRules, privacyNotice } from '@/lib/legal-text';
import { useViewer } from '@/lib/use-viewer';

/** /privacy and /terms: open to everyone, also before accepting and while suspended. */
export function LegalDocPage({ kind }: { kind: 'privacy' | 'terms' }) {
  const { viewer, status } = useViewer();
  const { data, error, reload } = useLegalDetails();
  const [lang, setLang] = useNoticeLanguage();
  const en = lang === 'en';
  const waiting = status === 'needs-consent' || status === 'reconsent';
  return <AppShell viewer={viewer} hideHero>
    <div className="legal-page">
      <NoticeLanguageSwitch lang={lang} onChange={setLang} />
      {error && <div className="social-empty" role="alert"><p>{error}</p><button className="quiet-button" onClick={() => void reload(true)}>{en ? 'Try again' : 'फिर कोशिश करें'}</button></div>}
      {!data && !error && <p className="feed-end" role="status">{en ? 'Loading…' : 'लोड हो रहा है…'}</p>}
      {data && <>
        <MissingDetails d={data} lang={lang} />
        <LegalDocView doc={kind === 'privacy' ? privacyNotice(data, lang) : communityRules(data, lang)} lang={lang} />
      </>}
      {waiting && <Link className="primary-btn legal-back" href="/">{en ? 'Back to accept and continue' : 'स्वीकार करने और आगे बढ़ने के लिए वापस जाएँ'}</Link>}
    </div>
  </AppShell>;
}
