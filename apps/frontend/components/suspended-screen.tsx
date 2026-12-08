'use client';
import { useEffect, useState } from 'react';
import { fetchAccountStatus } from '@/lib/api';
import { AccountRights } from '@/components/account-rights';
import { LegalLinks, NoticeLanguageSwitch, useNoticeLanguage } from '@/components/legal';

/** A suspended account cannot post, reply, vote or message, but keeps its
 * rights: a copy of its data, erasure, and an appeal to the grievance officer.
 * Before, this screen only said "suspended", with no way to do any of that. */
export function SuspendedScreen() {
  const [lang, setLang] = useNoticeLanguage();
  const [alias, setAlias] = useState<string | null>(null), [error, setError] = useState(''), [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setError('');
    fetchAccountStatus().then(r => { if (!cancelled) setAlias(r.alias); }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Could not load your account.'); });
    return () => { cancelled = true; };
  }, [attempt]);
  const en = lang === 'en';
  return <section className="suspended-screen" aria-labelledby="suspended-title" lang={lang}>
    <NoticeLanguageSwitch lang={lang} onChange={setLang} />
    <h1 id="suspended-title" role="alert">{en ? 'This account is suspended' : 'यह खाता निलंबित है'}</h1>
    <p>{en
      ? 'A moderator suspended this account for breaking the community rules, so it can no longer post, reply, vote or send messages.'
      : 'कम्युनिटी के नियम तोड़ने पर एक मॉडरेटर ने इस खाते को निलंबित किया है, इसलिए यह अब पोस्ट, जवाब, वोट या मैसेज नहीं कर सकता।'}</p>
    <p>{en
      ? 'You can still appeal, download a copy of your data or delete the account.'
      : 'आप फिर भी अपील कर सकते हैं, अपने डेटा की कॉपी डाउनलोड कर सकते हैं, या खाता डिलीट कर सकते हैं।'}</p>
    {alias && <AccountRights alias={alias} lang={lang} appeal />}
    {error && <div className="form-error"><p>{error}</p><button className="quiet-button" onClick={() => setAttempt(v => v + 1)}>{en ? 'Try again' : 'फिर कोशिश करें'}</button></div>}
    <LegalLinks lang={lang} />
  </section>;
}
