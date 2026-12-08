import { redirect } from 'next/navigation';

// Preserve old links while keeping saved posts inside the private profile.
export default function BookmarksPage() {
  redirect('/profile?tab=saved');
}
