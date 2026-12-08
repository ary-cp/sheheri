import type { Metadata } from 'next';
import { LegalDocPage } from '@/components/legal-page';

export const metadata: Metadata = {
  title: 'Community rules · Sheheri',
  description: 'The rules and terms of Sheheri, and what happens when they are broken.',
};

export default function TermsPage() {
  return <LegalDocPage kind="terms" />;
}
