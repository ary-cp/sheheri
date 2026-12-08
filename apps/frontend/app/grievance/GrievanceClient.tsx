'use client';
import { Suspense, useEffect, useRef, useState, type FormEvent } from 'react';
import { useSearchParams } from 'next/navigation';
import { AlertTriangle, Copy, Send } from 'lucide-react';
import { AppShell } from '@/components/app-shell';
import { MissingDetails, NoticeLanguageSwitch, useLegalDetails, useNoticeLanguage, when } from '@/components/legal';
import {
  fetchGrievanceStatus, fetchMyGrievances, fileGrievance, newRequestKey,
  type GrievanceCategory, type GrievanceRecord, type NoticeLanguage,
} from '@/lib/api';
import { GRIEVANCE_CHOICES, OfficerCard, grievanceAfter, grievanceTimeline } from '@/lib/legal-text';
import { useViewer } from '@/lib/use-viewer';

const URGENT: GrievanceCategory[] = ['intimate_image', 'impersonation'];
const STATUS: Record<NoticeLanguage, Record<GrievanceRecord['status'], string>> = {
  en: { open: 'Received', in_progress: 'Being looked at', resolved: 'Answered', rejected: 'Closed: not upheld' },
  hi: { open: 'प्राप्त', in_progress: 'जाँच जारी', resolved: 'जवाब दिया गया', rejected: 'बंद: मंज़ूर नहीं' },
};

const isCategory = (value: string | null): value is GrievanceCategory => GRIEVANCE_CHOICES.en.some(c => c.value === value);

export default function GrievanceClient() {
  return <Suspense fallback={<AppShell hideHero><p className="feed-end" role="status">Loading…</p></AppShell>}><GrievancePage /></Suspense>;
}

function TicketCard({ g, lang }: { g: GrievanceRecord; lang: NoticeLanguage }) {
  const en = lang === 'en', label = GRIEVANCE_CHOICES[lang].find(c => c.value === g.category)?.label ?? g.category;
  return <li className={`grievance-ticket status-${g.status}`}>
    <div className="grievance-ticket-head"><strong>{label}</strong><span className="grievance-status">{STATUS[lang][g.status]}</span></div>
    <small>{en ? 'Ticket' : 'टिकट'} {g.id} · {en ? 'filed' : 'दर्ज'} {when(g.created_at, lang)}{g.status === 'open' || g.status === 'in_progress' ? ` · ${en ? 'answer due by' : 'जवाब की आख़िरी तारीख़'} ${when(g.due_at, lang)}` : ''}</small>
    {g.response && <blockquote><b>{en ? 'Answer' : 'जवाब'} ({when(g.responded_at, lang)}):</b> {g.response}</blockquote>}
  </li>;
}

function GrievancePage() {
  const { viewer, status } = useViewer();
  // A suspended account has no viewer in the app, but it is an account: its
  // appeal is filed under it and its tickets are listed.
  const hasAccount = Boolean(viewer) || status === 'suspended';
  const { data: legal, error: legalError, reload } = useLegalDetails();
  const [lang, setLang] = useNoticeLanguage();
  const en = lang === 'en';
  const params = useSearchParams();
  const asked = params.get('category');
  const [category, setCategory] = useState<GrievanceCategory | ''>(isCategory(asked) ? asked : '');
  const [target, setTarget] = useState(() => (params.get('target') ?? '').slice(0, 300));
  const [description, setDescription] = useState(''), [contact, setContact] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [filed, setFiled] = useState<GrievanceRecord | null>(null), [copied, setCopied] = useState(false);
  const draft = useRef(newRequestKey()), sending = useRef(false);
  const [mine, setMine] = useState<GrievanceRecord[] | null>(null), [mineError, setMineError] = useState('');
  const [lookupId, setLookupId] = useState(''), [lookupKey, setLookupKey] = useState(''), [found, setFound] = useState<GrievanceRecord | null>(null), [lookupError, setLookupError] = useState(''), [looking, setLooking] = useState(false);

  useEffect(() => {
    if (!hasAccount) { setMine(null); return; }
    let cancelled = false;
    setMineError('');
    fetchMyGrievances().then(r => { if (!cancelled) setMine(r.grievances); })
      .catch(e => { if (!cancelled) setMineError(e instanceof Error ? e.message : 'Could not load your tickets.'); });
    return () => { cancelled = true; };
  }, [hasAccount, filed?.id]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!category) { setError(en ? 'Choose what the complaint is about.' : 'चुनें कि शिकायत किस बारे में है।'); return; }
    if (description.trim().length < 10) { setError(en ? 'Please describe the problem in at least 10 characters.' : 'कृपया समस्या कम से कम 10 अक्षरों में बताएँ।'); return; }
    if (!hasAccount && !contact.trim()) { setError(en ? 'Leave an email address or phone number, so the grievance officer can answer you.' : 'ईमेल या फ़ोन नंबर दें, ताकि शिकायत अधिकारी आपको जवाब दे सकें।'); return; }
    if (sending.current) return;
    sending.current = true;
    setBusy(true); setError('');
    try {
      const r = await fileGrievance({ category, description: description.trim(), target: target.trim() || undefined, contact: contact.trim() || undefined, language: lang }, draft.current);
      setFiled(r.grievance); setCopied(false);
      draft.current = newRequestKey();          // the next complaint is a new draft
      setDescription(''); setTarget(''); setCategory('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send the complaint. Try again.');
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  async function look(e: FormEvent) {
    e.preventDefault();
    if (looking || !lookupId.trim() || !lookupKey.trim()) return;
    setLooking(true); setLookupError(''); setFound(null);
    try { setFound((await fetchGrievanceStatus(lookupId.trim(), lookupKey.trim())).grievance); }
    catch (err) { setLookupError(err instanceof Error ? err.message : 'No such ticket.'); }
    finally { setLooking(false); }
  }

  async function copyKey(key: string) {
    try { await navigator.clipboard.writeText(key); setCopied(true); } catch { setCopied(false); }
  }

  const choice = GRIEVANCE_CHOICES[lang].find(c => c.value === category);
  return <AppShell viewer={viewer} hideHero>
    <div className="legal-page grievance-page" lang={lang}>
      <NoticeLanguageSwitch lang={lang} onChange={setLang} />
      <h1>{en ? 'Complaints and grievance officer' : 'शिकायत और शिकायत अधिकारी'}</h1>
      <p className="legal-lead">{en
        ? 'Tell us about content that should come down, a problem with your account, or a request about your data. You do not need an account.'
        : 'हमें बताएँ: कोई पोस्ट जो हटनी चाहिए, आपके खाते की कोई समस्या, या आपके डेटा के बारे में कोई अनुरोध। इसके लिए खाते की ज़रूरत नहीं।'}</p>
      {legalError && <div className="form-error" role="alert"><p>{legalError}</p><button className="quiet-button" onClick={() => void reload(true)}>{en ? 'Try again' : 'फिर कोशिश करें'}</button></div>}
      {legal && <>
        <MissingDetails d={legal} lang={lang} />
        <OfficerCard d={legal} lang={lang} />
        <ul className="grievance-timeline">{grievanceTimeline(legal, lang).map(line => <li key={line}>{line}</li>)}</ul>
      </>}

      {filed
        ? <section className="grievance-filed" role="status" aria-live="polite">
            <h2>{en ? 'Complaint received' : 'शिकायत मिल गई'}</h2>
            <p>{en ? 'Ticket number' : 'टिकट नंबर'}: <code>{filed.id}</code></p>
            <p>{en ? 'Answer due by' : 'जवाब की आख़िरी तारीख़'} {when(filed.due_at, lang)}. {hasAccount ? (en ? 'You will get a notification when the grievance officer answers.' : 'शिकायत अधिकारी के जवाब देने पर आपको नोटिफ़िकेशन मिलेगा।') : (en ? 'The grievance officer will answer at the contact you gave.' : 'शिकायत अधिकारी आपके दिए संपर्क पर जवाब देंगे।')}</p>
            {filed.access_key && <div className="grievance-key">
              <p><AlertTriangle size={15} aria-hidden="true" /> {en ? 'Save this key now: with the ticket number it shows the status of your complaint here. It is shown only once.' : 'यह कुंजी अभी सेव कर लें: टिकट नंबर के साथ यह यहाँ आपकी शिकायत की स्थिति दिखाती है। यह सिर्फ़ एक बार दिखाई जाती है।'}</p>
              <code>{filed.access_key}</code>
              <button type="button" className="quiet-button" onClick={() => void copyKey(filed.access_key!)}><Copy size={14} />{copied ? (en ? 'Copied' : 'कॉपी हो गया') : (en ? 'Copy' : 'कॉपी करें')}</button>
            </div>}
            <button type="button" className="quiet-button" onClick={() => setFiled(null)}>{en ? 'File another complaint' : 'एक और शिकायत दर्ज करें'}</button>
          </section>
        : <form className="grievance-form place-form" onSubmit={submit} noValidate>
            <h2>{en ? 'File a complaint' : 'शिकायत दर्ज करें'}</h2>
            <fieldset>
              <legend>{en ? 'What is it about?' : 'यह किस बारे में है?'}</legend>
              {GRIEVANCE_CHOICES[lang].map(c => <label key={c.value} className={`grievance-choice ${category === c.value ? 'selected' : ''}`}>
                <input type="radio" name="category" value={c.value} checked={category === c.value} onChange={() => setCategory(c.value)} />
                <span><b>{c.label}</b><small>{c.hint}</small></span>
              </label>)}
            </fieldset>
            {category && URGENT.includes(category) && legal && <p className="grievance-urgent" role="note">{en
              ? `We act on this within ${legal.grievance_timelines.urgent_hours} hours. Do not attach or re-share the image: a link to the post or the account is enough.`
              : `हम इस पर ${legal.grievance_timelines.urgent_hours} घंटे के अंदर कार्रवाई करते हैं। फ़ोटो दोबारा न भेजें, न शेयर करें: पोस्ट या खाते का लिंक काफ़ी है।`}</p>}
            <label>{en ? 'Link to the post, reply or profile (if there is one)' : 'पोस्ट, जवाब या प्रोफ़ाइल का लिंक (अगर है)'}
              <input inputMode="url" maxLength={300} value={target} onChange={e => setTarget(e.target.value)} placeholder="https://…/post/…" /></label>
            <label>{en ? 'What happened?' : 'क्या हुआ?'}
              <textarea rows={5} maxLength={4000} value={description} onChange={e => setDescription(e.target.value)} placeholder={choice?.hint ?? (en ? 'Describe the problem.' : 'समस्या बताएँ।')} /></label>
            <label>{hasAccount ? (en ? 'Email or phone for the answer (optional: you also get a notification here)' : 'जवाब के लिए ईमेल या फ़ोन (ज़रूरी नहीं: आपको यहाँ नोटिफ़िकेशन भी मिलेगा)') : (en ? 'Email or phone number for the answer' : 'जवाब के लिए ईमेल या फ़ोन नंबर')}
              <input autoComplete="email" maxLength={200} value={contact} onChange={e => setContact(e.target.value)} required={!hasAccount} /></label>
            {error && <p className="form-error" role="alert">{error}</p>}
            <button className="primary-btn" disabled={busy}><Send size={15} />{busy ? (en ? 'Sending…' : 'भेजा जा रहा है…') : (en ? 'Send to the grievance officer' : 'शिकायत अधिकारी को भेजें')}</button>
          </form>}

      {hasAccount && <section id="mine" className="grievance-mine" aria-labelledby="mine-h">
        <h2 id="mine-h">{en ? 'Your complaints' : 'आपकी शिकायतें'}</h2>
        {mineError && <p className="form-error" role="alert">{mineError}</p>}
        {mine && !mine.length && <p className="muted">{en ? 'You have not filed any complaint.' : 'आपने कोई शिकायत दर्ज नहीं की है।'}</p>}
        {mine && mine.length > 0 && <ul>{mine.map(g => <TicketCard key={g.id} g={g} lang={lang} />)}</ul>}
      </section>}

      {!hasAccount && <form className="grievance-lookup place-form" onSubmit={look}>
        <h2>{en ? 'Check a complaint filed without an account' : 'बिना खाते के दर्ज शिकायत देखें'}</h2>
        <label>{en ? 'Ticket number' : 'टिकट नंबर'}<input value={lookupId} maxLength={40} onChange={e => setLookupId(e.target.value)} /></label>
        <label>{en ? 'Key' : 'कुंजी'}<input value={lookupKey} maxLength={64} autoComplete="off" onChange={e => setLookupKey(e.target.value)} /></label>
        {lookupError && <p className="form-error" role="alert">{lookupError}</p>}
        <button className="quiet-button" disabled={looking || !lookupId.trim() || !lookupKey.trim()}>{looking ? '…' : (en ? 'Show status' : 'स्थिति दिखाएँ')}</button>
        {found && <ul><TicketCard g={found} lang={lang} /></ul>}
      </form>}

      <section className="grievance-after">{grievanceAfter(lang)}</section>
    </div>
  </AppShell>;
}
