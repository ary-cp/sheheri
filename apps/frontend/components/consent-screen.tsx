'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { isChunkError, reloadForNewVersion } from '@/lib/update-recovery';
import { ArrowRight, ChevronDown, Lock, LogIn, MapPin, ShieldCheck, Sparkles } from 'lucide-react';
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
      ? (en ? 'Quick privacy check-in' : 'गोपनीयता सूचना स्वीकार करें')
      : (en ? 'We updated our Privacy Notice' : 'हमारी गोपनीयता सूचना अपडेट हुई है')
    : (en ? 'Join your local feed' : 'अपने इलाके से जुड़ें');
  const lead = reconsent
    ? neverAccepted
      ? (en ? 'Please review how Sheheri handles data. Your alias, posts, and Aura stay untouched.' : 'कृपया देखें कि शहरी डेटा कैसे संभालता है। आपका उपनाम, पोस्ट और ऑरा वैसे ही रहेंगे।')
      : (en ? 'Take a quick look at what changed to continue. Your alias and posts stay untouched.' : 'आगे बढ़ने के लिए बदलाव देखें। आपका उपनाम और पोस्ट वैसे ही रहेंगे।')
    : (en ? 'Share local updates, polls, and spots under a random alias — no real name required.' : 'बिना असली नाम दिखाए, एक उपनाम के साथ अपने कैंपस और आसपास की बातें साझा करें।');

  const highlights = en ? [
    {
      icon: Sparkles,
      title: 'Anonymous alias, real conversations',
      desc: 'Others see only your alias. You control or delete your data anytime.',
    },
    {
      icon: MapPin,
      title: 'Hyperlocal, never intrusive',
      desc: 'Posts round to ~250 m and exact GPS stays on your device. No data selling.',
    },
    {
      icon: Lock,
      title: '18+ safe & server-protected DMs',
      desc: 'DMs are encrypted at rest on servers (not E2E) so reported abuse can be moderated.',
    },
  ] : [
    {
      icon: Sparkles,
      title: 'उपनाम के साथ असली बातचीत',
      desc: 'लोगों को सिर्फ़ आपका उपनाम दिखता है। आप कभी भी डेटा डाउनलोड या डिलीट कर सकते हैं।',
    },
    {
      icon: MapPin,
      title: 'सटीक GPS फ़ोन से बाहर नहीं जाता',
      desc: 'पोस्ट ~250 मीटर तक गोल होती हैं और हम आपका डेटा कभी नहीं बेचते।',
    },
    {
      icon: Lock,
      title: 'सिर्फ़ 18+ और सुरक्षित कम्युनिटी',
      desc: 'मैसेज सर्वर पर सुरक्षित रखे जाते हैं (E2E नहीं) ताकि रिपोर्ट पर मॉडरेशन हो सके।',
    },
  ];

  return <main className="consent-screen" lang={lang}>
    <div className="consent-card">
      <div className="consent-top">
        <span className="social-brand">sheheri<span>.</span></span>
        <NoticeLanguageSwitch lang={lang} onChange={setLang} />
      </div>

      <div className="consent-head">
        <span className="consent-kicker">
          {reconsent ? (en ? 'Notice Update' : 'अपडेट') : (en ? 'Your Area · Your Alias' : 'आपका इलाका · आपका उपनाम')}
        </span>
        <h1>{reconsent && <ShieldCheck size={22} aria-hidden="true" />}{title}</h1>
        <p className="consent-lead">{lead}</p>
      </div>

      {!reconsent && previous && <p className="consent-previous" role="status">{en
        ? <>Your session as <b>{previous.alias}</b> ended on this device. <Link href="/login">Sign in</Link> to recover it, or continue below for a new alias.</>
        : <>इस डिवाइस पर <b>{previous.alias}</b> का सेशन ख़त्म हो गया। वापस पाने के लिए <Link href="/login">साइन इन करें</Link>, या नीचे नया उपनाम बनाएँ।</>}</p>}

      {legalError && <div className="form-error" role="alert"><p>{legalError}</p><button type="button" className="quiet-button" onClick={() => void reload(true)}>{en ? 'Try again' : 'फिर कोशिश करें'}</button></div>}
      {!legal && !legalError && <p role="status" className="consent-loading">{en ? 'Loading…' : 'लोड हो रहा है…'}</p>}

      {legal && <form onSubmit={agree}>
        <div className="consent-highlights">
          {highlights.map(({ icon: Icon, title: itemTitle, desc }) => (
            <div className="consent-highlight" key={itemTitle}>
              <div className="consent-highlight-icon"><Icon size={16} aria-hidden="true" /></div>
              <div><strong>{itemTitle}</strong><span>{desc}</span></div>
            </div>
          ))}
        </div>

        <details className="consent-details" open={Boolean(reconsent)}>
          <summary>
            <span>{en ? 'Full data summary, storage & grievance timelines' : 'डेटा, स्टोरेज और शिकायत समय-सीमा की पूरी जानकारी'}</span>
            <ChevronDown size={15} aria-hidden="true" />
          </summary>
          <div className="consent-details-body">
            <ul className="consent-points">{consentSummary(legal, lang).map(point => <li key={point}>{point}</li>)}</ul>
            <p className="consent-more">{en ? 'Read full ' : 'पूरा पढ़ें: '}<Link href="/privacy">{en ? 'Privacy Notice' : 'गोपनीयता सूचना'}</Link>, <Link href="/terms">{en ? 'Community Rules & Terms' : 'नियम व शर्तें'}</Link>{en ? ' · ' : ' · '}<Link href="/grievance">{en ? 'Grievance Officer' : 'शिकायत अधिकारी'}</Link></p>
          </div>
        </details>

        <label className="consent-age">
          <input type="checkbox" checked={adult} onChange={e => setAdult(e.target.checked)} />
          <span>
            {en
              ? <>I confirm I&apos;m <b>{legal.minimum_age}+</b> and agree to the <Link href="/privacy" onClick={e => e.stopPropagation()}>Privacy Notice</Link> &amp; <Link href="/terms" onClick={e => e.stopPropagation()}>Rules</Link>.</>
              : <>मेरी उम्र <b>{legal.minimum_age}+</b> है और मैं <Link href="/privacy" onClick={e => e.stopPropagation()}>गोपनीयता सूचना</Link> व <Link href="/terms" onClick={e => e.stopPropagation()}>नियमों</Link> से सहमत हूँ।</>}
          </span>
        </label>

        {error && <p className="form-error" role="alert">{error}</p>}

        <button className="primary-btn consent-agree" disabled={!adult || busy}>
          <span>{busy ? (en ? 'Setting up your alias…' : 'खाता बन रहा है…') : (reconsent ? (en ? 'Accept & continue' : 'स्वीकार करें और आगे बढ़ें') : (en ? 'Continue to Sheheri' : 'शहरी में प्रवेश करें'))}</span>
          {!busy && <ArrowRight size={17} aria-hidden="true" />}
        </button>
      </form>}

      {!reconsent && <>
        <div className="consent-divider"><span>{en ? 'or' : 'या'}</span></div>
        <Link href="/login" className="consent-signin-btn">
          <LogIn size={16} aria-hidden="true" />
          <span>{en ? 'Already have an alias? Sign in' : 'पहले से खाता है? साइन इन करें'}</span>
        </Link>
      </>}

      {reconsent && <details className="consent-decline"><summary>{en ? 'Don’t agree?' : 'सहमत नहीं?'}</summary>
        <p>{en ? 'Then Sheheri cannot keep your account. You can download a copy of your data, and delete the account: that withdraws your consent.' : 'तो शहरी आपका खाता नहीं रख सकता। आप अपने डेटा की कॉपी डाउनलोड कर सकते हैं, और खाता डिलीट कर सकते हैं: इससे आपकी सहमति वापस हो जाती है।'}</p>
        <AccountRights alias={viewer.anonymous_name} lang={lang} />
      </details>}

      <footer className="consent-foot">
        <LegalLinks lang={lang} className="legal-links consent-links" />
        {legal && <p className="consent-version">{en ? 'Notice version' : 'सूचना संस्करण'} {legal.notice_version}</p>}
      </footer>
    </div>
  </main>;
}
