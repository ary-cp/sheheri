'use client';

import { Suspense, useEffect } from 'react';
import { useRouter } from 'next/navigation';

function LoginCallbackContent() {
  const router = useRouter();

  useEffect(() => {
    // The backend OAuth redirect already set the sheheri_session cookie for us.
    // Just forward the user into the app.
    router.replace('/profile');
  }, [router]);

  return <div className="callback-screen">Finishing your login...</div>;
}

export default function LoginCallbackPage() {
  return (
    <Suspense fallback={<div className="callback-screen">Loading callback...</div>}>
      <LoginCallbackContent />
    </Suspense>
  );
}
