import type { Metadata, Viewport } from 'next';

import { LanguageProvider } from '@/lib/language-context';
import { ViewerProvider } from '@/lib/viewer-context';
import { AreaProvider } from '@/lib/area-context';
import { ConsentGate } from '@/components/consent-screen';

import './globals.css';

export const metadata: Metadata = {
  title: 'Sheheri',
  description: 'Anonymous conversations around you. Your area. Your alias.',
  manifest: '/manifest.json',
  icons: {
    icon: [
      { url: '/icon.svg', type: 'image/svg+xml' },
      { url: '/icon-192.png', sizes: '192x192', type: 'image/png' },
      { url: '/icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
    apple: [{ url: '/icon-192.png', sizes: '192x192', type: 'image/png' }],
  },
  appleWebApp: {
    capable: true,
    statusBarStyle: 'black-translucent',
    title: 'Sheheri',
  },
};

export const viewport: Viewport = {
  themeColor: '#121116',
  width: 'device-width',
  initialScale: 1,
};

// Inline pre-hydration script: resolve and apply the theme before React mounts
// so the first paint matches the user's saved preference (no flash).
const themeInitScript = `
(function () {
  try {
    var stored = localStorage.getItem('sheheri-theme');
    var theme = stored === 'light' || stored === 'dark' ? stored : 'dark';
    document.documentElement.setAttribute('data-theme', theme);
  } catch (_) {
    document.documentElement.setAttribute('data-theme', 'dark');
  }
})();
`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" data-theme="dark" data-scroll-behavior="smooth" suppressHydrationWarning>
      <head>
        <link rel="manifest" href="/manifest.json" />
        <meta name="theme-color" content="#121116" />
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
      </head>
      <body >
        <LanguageProvider>
          <ViewerProvider>
            <ConsentGate>
              <AreaProvider>{children}</AreaProvider>
            </ConsentGate>
          </ViewerProvider>
        </LanguageProvider>
      </body>
    </html>
  );
}
