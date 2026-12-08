'use client';
import { useEffect, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';
export function SocialDialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);
  useEffect(() => { const el = dialog.current; el?.showModal(); const cancel = (e: Event) => { e.preventDefault(); close.current(); }; el?.addEventListener('cancel', cancel); return () => { el?.removeEventListener('cancel', cancel); el?.close(); }; }, []);
  return <dialog ref={dialog} className="social-sheet" aria-label={title}><header><h2>{title}</h2><button className="icon-button" aria-label="Close" onClick={onClose}><X size={20} /></button></header>{children}</dialog>;
}

