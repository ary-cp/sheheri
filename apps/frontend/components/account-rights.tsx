'use client';
import Link from 'next/link';
import { useState, type FormEvent } from 'react';
import { Download, Scale, Trash2 } from 'lucide-react';
import { deleteAccount, downloadMyData, type NoticeLanguage } from '@/lib/api';
import { forgetViewer } from '@/lib/viewer-context';

/** The alias as typed against the alias as stored: one Unicode form (a Hindi
 * keyboard may type ज़ as one character or as ज + nukta), any case. */
export function sameAlias(typed: string, alias: string) {
  return typed.normalize('NFC').trim().toLowerCase() === alias.normalize('NFC').toLowerCase();
}

/** Rights that stay with the account whatever happens to it: a copy of the
 * data, erasure (which also withdraws consent) and, for a suspension, an
 * appeal. On the suspended screen and on "the notice changed" screen. */
export function AccountRights({ alias, lang, appeal = false }: { alias: string; lang: NoticeLanguage; appeal?: boolean }) {
  const en = lang === 'en';
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [deleting, setDeleting] = useState(false), [confirm, setConfirm] = useState('');
  async function download() {
    if (busy) return;
    setBusy(true); setError('');
    try { await downloadMyData(); } catch (e) { setError(e instanceof Error ? e.message : 'Could not prepare your data.'); }
    finally { setBusy(false); }
  }
  async function remove(e: FormEvent) {
    e.preventDefault(); if (busy) return;
    setBusy(true); setError('');
    try { await deleteAccount(confirm.trim()); forgetViewer(); window.location.href = '/'; }
    catch (err) { setError(err instanceof Error ? err.message : 'Could not delete the account.'); setBusy(false); }
  }
  return <div className="account-rights">
    <div className="account-rights-actions">
      <button type="button" className="quiet-button" disabled={busy} onClick={() => void download()}><Download size={15} />{en ? 'Download my data' : 'मेरा डेटा डाउनलोड करें'}</button>
      <button type="button" className="quiet-button danger-action" disabled={busy} onClick={() => { setDeleting(v => !v); setConfirm(''); setError(''); }}><Trash2 size={15} />{en ? 'Delete my account' : 'मेरा खाता डिलीट करें'}</button>
      {appeal && <Link className="quiet-button" href="/grievance?category=account"><Scale size={15} />{en ? 'Appeal' : 'अपील करें'}</Link>}
    </div>
    {deleting && <form className="account-rights-delete" onSubmit={remove}>
      <p>{en ? 'Your alias, posts, replies, saved posts and the messages you sent are deleted for good. This cannot be undone.' : 'आपका उपनाम, पोस्ट, जवाब, सेव की हुई पोस्ट और आपके भेजे मैसेज हमेशा के लिए डिलीट हो जाते हैं। यह वापस नहीं हो सकता।'}</p>
      <label>{en ? <>Type your alias, <strong>{alias}</strong>, to confirm</> : <>पक्का करने के लिए अपना उपनाम <strong>{alias}</strong> लिखें</>}<input autoComplete="off" value={confirm} onChange={e => setConfirm(e.target.value)} /></label>
      <button className="primary-btn danger-action" disabled={busy || !sameAlias(confirm, alias)}>{busy ? (en ? 'Deleting…' : 'डिलीट हो रहा है…') : (en ? 'Delete my account' : 'मेरा खाता डिलीट करें')}</button>
    </form>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>;
}
