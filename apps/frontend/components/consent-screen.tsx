'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { isChunkError, reloadForNewVersion } from '@/lib/update-recovery';
import { ShieldCheck } from 'lucide-react';
import { errorStatus } from '@/lib/api';
import { consentSummary } from '@/lib/legal-text';
import { opensBeforeConsent } from '@/lib/open-routes';
import { useViewer } from '@/lib/use-viewer';
import { AccountRights } from '@/components/account-rights';
import { LegalLinks, NoticeLanguageSwitch, useLegalDetails, useNoticeLanguage } from '@/components/legal';

/** Nothing of the app opens before there is an accepted notice: no account is
 * made, no feed is asked for. The notice, the rules, the grievance page and
 * sign-in stay open. While the account loads a quiet splash stands in (the
 * pages asked the server twice before: once without the account, then again
 * with it). */
export function ConsentGate({ children }: { children: ReactNode }) {
  const { status, loading, viewer } = useViewer();
  const pathname = usePathname();
  // Outside any page's error boundary too (a failed import while moving
  // between pages): a tab from before a deploy loads the new version once.
  useEffect(() => {
    const onError = (event: ErrorEvent) => { if (isChunkError(event.error ?? { message: event.message })) reloadForNewVersion(); };
    const onRejection = (event: PromiseRejectionEvent) => { if (isChunkError(event.reason)) reloadForNewVersion(); };
    window.addEventListener('error', onError);
    window.addEventListener('unhandledrejection', onRejection);
    return () => { window.removeEventListener('error', onError); window.removeEventListener('unhandledrejection', onRejection); };
  }, []);
  if (opensBeforeConsent(pathname)) return <>{children}</>;
  if (status === 'needs-consent' || status === 'reconsent') return <ConsentScreen />;
  if (loading && !viewer && status === 'ok') return <div className="consent-splash" role="status" aria-label="Loading Sheheri"><span className="social-brand">sheheri<span>.</span></span></div>;
  return <>{children}</>;
}

export function ConsentScreen() {
  const { status, viewer, previous, acceptConsent } = useViewer();
  const { data: legal, error: legalError, reload } = useLegalDetails();
  const [lang, setLang] = useNoticeLanguage();
  const [adult, setAdult] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState('');
  // A double tap on a slow connection must not make two accounts: the second
  // tap can arrive before the button has re-rendered as disabled.
  const sending = useRef(false);
  const en = lang === 'en';
  const reconsent = status === 'reconsent' && viewer;
  const neverAccepted = reconsent && !viewer.consent?.accepted_version;

  async function agree(e: FormEvent) {
    e.preventDefault();
    if (!legal || !adult || busy || sending.current) return;
    sending.current = true;
    setBusy(true); setError('');
    try {
      await acceptConsent({ notice_version: legal.notice_version, adult: true, language: lang });
    } catch (err) {
      if (errorStatus(err) === 409) {
        await reload(true);
        setError(en ? 'The notice changed while you were reading it. Please read it again.' : 'आपके पढ़ते समय सूचना बदल गई। कृपया इसे फिर से पढ़ें।');
      } else {
        setError(err instanceof Error ? err.message : 'Could not continue. Try again.');
      }
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  const title = reconsent
    ? neverAccepted
      ? (en ? 'Please accept our privacy notice' : 'कृपया हमारी गोपनीयता सूचना स्वीकार करें')
      : (en ? 'Our privacy notice has changed' : 'हमारी गोपनीयता सूचना बदल गई है')
    : (en ? 'Before you start' : 'शुरू करने से पहले');
  const lead = reconsent
    ? neverAccepted
      ? (en ? 'Sheheri now asks everyone to read and accept how it uses their data. Your alias and posts stay as they are.' : 'शहरी अब सबसे पूछता है कि वे पढ़ें और मानें कि उनका डेटा कैसे इस्तेमाल होता है। आपका उपनाम और पोस्ट वैसे ही रहेंगे।')
      : (en ? 'Please read the new version and accept it to go on. Your alias and posts stay as they are.' : 'कृपया नया संस्करण पढ़ें और आगे बढ़ने के लिए उसे स्वीकार करें। आपका उपनाम और पोस्ट वैसे ही रहेंगे।')
    : (en ? 'Sheheri is a local community where you talk under an alias. To make yours, we need your OK to the following.' : 'शहरी एक स्थानीय कम्युनिटी है जहाँ आप एक उपनाम से बात करते हैं। आपका उपनाम बनाने के लिए हमें इन बातों पर आपकी सहमति चाहिए।');

  return <main className="consent-screen" lang={lang}>
    <div className="consent-card">
      <div className="consent-top"><span className="social-brand">sheheri<span>.</span></span><NoticeLanguageSwitch lang={lang} onChange={setLang} /></div>
      <h1><ShieldCheck size={22} aria-hidden="true" />{title}</h1>
      <p className="consent-lead">{lead}</p>
      {!reconsent && previous && <p className="consent-previous" role="status">{en
        ? <>Your session as <b>{previous.alias}</b> ended on this device. <Link href="/login">Sign in with Google or GitHub</Link> to get it back, or accept below for a new alias.</>
        : <>इस डिवाइस पर <b>{previous.alias}</b> का सेशन ख़त्म हो गया। उसे वापस पाने के लिए <Link href="/login">Google या GitHub से साइन इन करें</Link>, या नए उपनाम के लिए नीचे स्वीकार करें।</>}</p>}
      {legalError && <div className="form-error" role="alert"><p>{legalError}</p><button type="button" className="quiet-button" onClick={() => void reload(true)}>{en ? 'Try again' : 'फिर कोशिश करें'}</button></div>}
      {!legal && !legalError && <p role="status" className="consent-loading">{en ? 'Loading the notice…' : 'सूचना लोड हो रही है…'}</p>}
      {legal && <form onSubmit={agree}>
        <ul className="consent-points">{consentSummary(legal, lang).map(point => <li key={point}>{point}</li>)}</ul>
        <p className="consent-more">{en ? 'Read the full ' : 'पूरा पढ़ें: '}<Link href="/privacy">{en ? 'privacy notice' : 'गोपनीयता सूचना'}</Link>{en ? ', the ' : ', '}<Link href="/terms">{en ? 'community rules' : 'कम्युनिटी के नियम'}</Link>{en ? ' and how to reach the ' : ' और '}<Link href="/grievance">{en ? 'grievance officer' : 'शिकायत अधिकारी'}</Link>{en ? '.' : ' से संपर्क।'}</p>
        <label className="consent-age"><input type="checkbox" checked={adult} onChange={e => setAdult(e.target.checked)} />
          <span>{en ? `I am ${legal.minimum_age} years old or older.` : `मेरी उम्र ${legal.minimum_age} साल या उससे ज़्यादा है।`}<small>{en ? `Sheheri is only for people aged ${legal.minimum_age} and older.` : `शहरी सिर्फ़ ${legal.minimum_age} साल और उससे ज़्यादा उम्र के लोगों के लिए है।`}</small></span>
        </label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="primary-btn consent-agree" disabled={!adult || busy}>{busy ? (en ? 'Please wait…' : 'रुकिए…') : (en ? 'I agree, continue' : 'मैं सहमत हूँ, आगे बढ़ें')}</button>
        <p className="consent-version">{en ? 'Notice version' : 'सूचना संस्करण'} {legal.notice_version}</p>
      </form>}
      {!reconsent && <p className="consent-alt">{en ? 'Already have an account? ' : 'पहले से खाता है? '}<Link href="/login">{en ? 'Sign in' : 'साइन इन करें'}</Link></p>}
      {reconsent && <details className="consent-decline"><summary>{en ? 'Don’t agree?' : 'सहमत नहीं?'}</summary>
        <p>{en ? 'Then Sheheri cannot keep your account. You can download a copy of your data, and delete the account: that withdraws your consent.' : 'तो शहरी आपका खाता नहीं रख सकता। आप अपने डेटा की कॉपी डाउनलोड कर सकते हैं, और खाता डिलीट कर सकते हैं: इससे आपकी सहमति वापस हो जाती है।'}</p>
        <AccountRights alias={viewer.anonymous_name} lang={lang} />
      </details>}
      <LegalLinks lang={lang} className="legal-links consent-links" />
    </div>
  </main>;
}
