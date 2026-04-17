import { redirect } from 'next/navigation';

export default function NicknameRedirectPage() {
  redirect('/profile');
}
