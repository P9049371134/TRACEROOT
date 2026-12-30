/** Organization-timezone-aware business date helpers (default Asia/Kolkata). */

export function factoryTodayDate(orgTimezone?: string | null, serverToday?: string | null): string {
  if (serverToday && /^\d{4}-\d{2}-\d{2}$/.test(serverToday)) {
    return serverToday;
  }
  const tz = (orgTimezone || 'Asia/Kolkata').trim() || 'Asia/Kolkata';
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: tz,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(new Date());
  } catch {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Kolkata',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(new Date());
  }
}

export function formatIndianDate(isoDate?: string | null): string {
  if (!isoDate) return '—';
  const m = isoDate.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return isoDate;
  const [, y, mo, d] = m;
  const dt = new Date(Number(y), Number(mo) - 1, Number(d));
  return new Intl.DateTimeFormat('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(dt);
}
