import type { Metadata } from 'next';
import GrievanceClient from './GrievanceClient';

export const metadata: Metadata = {
  title: 'Complaints · Sheheri',
  description: 'Reach the grievance officer of Sheheri: content to remove, account appeals and personal data requests.',
};

export default function GrievancePage() {
  return <GrievanceClient />;
}
