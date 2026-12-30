import type { ReactNode } from 'react';

export type BadgeTone = 'ok' | 'warn' | 'err' | 'neutral';

const TONE_CLASSES: Record<BadgeTone, string> = {
  ok: 'bg-[#def5e7] text-[#14693a]',
  warn: 'bg-[#fdf0d2] text-[#8a5a0b]',
  err: 'bg-[#fde0e0] text-[#9b1c1c]',
  neutral: 'bg-steel text-[#3a4558]',
};

interface StatusBadgeProps {
  tone: BadgeTone;
  children: ReactNode;
}

export function StatusBadge({ tone, children }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ${TONE_CLASSES[tone]}`}
    >
      {children}
    </span>
  );
}
