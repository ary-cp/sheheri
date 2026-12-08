import type { Metadata } from 'next';
import { LegalDocPage } from '@/components/legal-page';

export const metadata: Metadata = {
  title: 'Privacy notice · Sheheri',
  description: 'What Sheheri keeps about you, why, for how long, and your rights.',
};

export default function PrivacyPage() {
  return <LegalDocPage kind="privacy" />;
}
