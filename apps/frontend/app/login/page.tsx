'use client';

import Link from 'next/link';
import { LogIn, ShieldAlert, ArrowRight, Activity } from 'lucide-react';
import { motion } from 'framer-motion';

import { AppShell } from '@/components/app-shell';
import { buildGithubAuthUrl, buildGoogleAuthUrl, fetchAuthConfig } from '@/lib/api';
import { useViewer } from '@/lib/use-viewer';
import { useLanguage } from '@/lib/language-context';
import { useEffect, useState } from 'react';

export default function LoginPage() {
  const { viewer } = useViewer();
  const { t } = useLanguage();
  const [googleEnabled, setGoogleEnabled] = useState(false);
  const [githubEnabled, setGithubEnabled] = useState(false);
  const [problem, setProblem] = useState('');

  useEffect(() => {
    // The API sends a cancelled or failed sign-in back here with a reason.
    const reason = new URLSearchParams(window.location.search).get('error');
    if (reason === 'cancelled') setProblem('Sign-in was cancelled. Nothing changed.');
    else if (reason === 'banned') setProblem('This account is suspended, so it cannot be linked to a sign-in.');
    // A sign-in that belongs to no account yet: the account is made only with
    // the privacy notice accepted, which happens in the app, not at Google.
    else if (reason === 'consent') setProblem('This sign-in is not linked to a Sheheri alias yet. Go to the home page, accept the privacy notice to get your alias, then come back here to link Google or GitHub to it.');
    else if (reason) setProblem('Sign-in did not work. Please try again.');
  }, []);

  useEffect(() => {
    fetchAuthConfig()
      .then((response) => {
        setGoogleEnabled(response.google_oauth_enabled);
        setGithubEnabled(response.github_oauth_enabled);
      })
      .catch(() => {
        setGoogleEnabled(false);
        setGithubEnabled(false);
      });
  }, []);

  return (
    <AppShell
      viewer={viewer}
      hideHero
    >
      <div className="login-container-premium">
        <motion.div 
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          className="login-card-premium"
        >
          <header className="login-head">
            <div className="status-badge">
              <Activity size={14} />
              <span>{t('auth.loginPrompt').toUpperCase()}</span>
            </div>
            <h1>{t('auth.login')}</h1>
            <p>{t('login.subtitle')}</p>
          </header>

          <div className="login-options">
            {problem && <p className="form-error" role="alert">{problem}</p>}
            {(googleEnabled || githubEnabled) && (
              <p className="login-note">
                {viewer && !viewer.google_linked && !viewer.github_linked
                  ? `Your current alias, ${viewer.anonymous_name}, its posts and Aura stay yours: the sign-in is linked to it. Your Google or GitHub name is never shown to anyone.`
                  : 'Use the same sign-in on another device to get back to your alias.'}
              </p>
            )}
            {googleEnabled ? (
              <a className="oauth-btn-premium google" href={buildGoogleAuthUrl()}>
                <div className="provider-logo">G</div>
                <span>{t('auth.loginWith')}</span>
                <ArrowRight size={18} />
              </a>
            ) : null}

            {githubEnabled ? (
              <a className="oauth-btn-premium github" href={buildGithubAuthUrl()}>
                <div className="provider-logo">GH</div>
                <span>CONTINUE WITH GITHUB</span>
                <ArrowRight size={18} />
              </a>
            ) : null}

            {!googleEnabled && !githubEnabled && (
              <div className="error-module">
                <ShieldAlert size={20} />
                <span>Sign-in with Google or GitHub is not available right now. You can keep using Sheheri anonymously on this device.</span>
              </div>
            )}

            <div className="or-divider">
              <div className="line" />
              <span>SOON</span>
              <div className="line" />
            </div>

            <button className="secondary-btn-premium disabled" type="button" disabled aria-disabled="true">
              <span>X (coming soon)</span>
            </button>
            
            <button className="secondary-btn-premium disabled" type="button" disabled aria-disabled="true">
              <span>Phone OTP (coming soon)</span>
            </button>
          </div>

          <footer className="login-footer">
            <p>By connecting, you agree to the community guidelines. Your real identity remains hidden.</p>
            <Link href="/" className="back-link">
              {t('login.backToProfile')}
            </Link>
          </footer>
        </motion.div>
      </div>

      <style jsx>{`
        .login-container-premium {
          min-height: 80vh; display: grid; place-items: center; padding: 40px 20px;
        }
        .login-card-premium {
          max-width: 500px; width: 100%;
          background: var(--surface);
          border: 1px solid var(--glass-border);
          padding: 60px 40px;
          border-radius: var(--radius-xl);
          box-shadow: var(--shadow-premium);
        }
        
        .login-head { text-align: center; margin-bottom: 48px; }
        .status-badge {
          display: inline-flex; align-items: center; gap: 8px;
          color: var(--accent); font-size: 0.75rem; font-weight: 900;
          letter-spacing: 0.1em; margin-bottom: 20px;
        }
        .login-head h1 { font-size: 3rem; margin: 0 0 16px; font-weight: 900; }
        .login-head p { color: var(--muted); font-size: 1rem; line-height: 1.6; font-weight: 500; }
        
        .login-options { display: flex; flex-direction: column; gap: 16px; }
        .oauth-btn-premium {
          padding: 18px 24px;
          display: flex; align-items: center; justify-content: space-between;
          font-weight: 900; font-size: 0.85rem; border-radius: 16px;
          transition: all 0.3s cubic-bezier(0.175, 0.885, 0.32, 1.275); text-decoration: none; border: 1px solid var(--glass-border);
        }
        .oauth-btn-premium.google { background: var(--text); color: var(--bg); border: none; }
        .oauth-btn-premium.github { background: var(--surface-strong); color: var(--text); }
        
        .oauth-btn-premium:hover { transform: translateY(-4px); box-shadow: 0 10px 30px var(--accent-glow); border-color: var(--accent); }
        .provider-logo { width: 28px; height: 28px; background: var(--accent); color: var(--bg); display: grid; place-items: center; font-size: 0.75rem; font-weight: 900; border-radius: 8px; }
        
        .or-divider { display: flex; align-items: center; gap: 16px; margin: 8px 0; }
        .or-divider .line { flex: 1; height: 1px; background: var(--glass-border); }
        .or-divider span { font-size: 0.65rem; font-weight: 900; color: var(--soft); letter-spacing: 0.2em; }
        
        .secondary-btn-premium {
          background: var(--surface-strong); border: 1px solid var(--glass-border);
          color: var(--soft); padding: 18px; font-weight: 900; font-size: 0.85rem;
          cursor: not-allowed; opacity: 0.5; border-radius: 16px;
        }
        
        .login-note { font-size: 0.85rem; color: var(--muted); line-height: 1.6; margin: 0; }
        .error-module {
          background: var(--accent-soft); border: 1px solid var(--accent);
          padding: 20px; border-radius: 16px; display: flex; align-items: center; gap: 16px;
          color: var(--accent); font-size: 0.85rem; font-weight: 900;
        }

        .login-footer { margin-top: 48px; text-align: center; }
        .login-footer p { font-size: 0.85rem; color: var(--soft); line-height: 1.6; margin-bottom: 24px; font-weight: 500; }
        .back-link { font-size: 0.85rem; font-weight: 800; color: var(--accent); text-decoration: none; }
        .back-link:hover { text-decoration: underline; }
      `}</style>
    </AppShell>
  );
}
