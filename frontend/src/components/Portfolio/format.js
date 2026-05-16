// Shared INR/percentage formatters for portfolio components.
// Indian comma grouping (lakh/crore) is achieved via en-IN locale.

const NF_INR_0 = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
const NF_INR_2 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function inr(v, decimals = 0) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  const fmt = decimals === 0 ? NF_INR_0 : NF_INR_2;
  const sign = n < 0 ? '−' : '';
  return `${sign}₹${fmt.format(Math.abs(n))}`;
}

export function inrSigned(v, decimals = 0) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  if (n === 0) return inr(n, decimals);
  const fmt = decimals === 0 ? NF_INR_0 : NF_INR_2;
  const sign = n < 0 ? '−' : '+';
  return `${sign}₹${fmt.format(Math.abs(n))}`;
}

export function num(v, decimals = 2) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  return n.toLocaleString('en-IN', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function pct(v, decimals = 2) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  const sign = n > 0 ? '+' : n < 0 ? '−' : '';
  return `${sign}${(Math.abs(n) * 100).toFixed(decimals)}%`;
}

export function pnlClass(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n === 0) return '';
  return n > 0 ? 'pos' : 'neg';
}

export function dt(v) {
  if (!v) return '—';
  try {
    const d = new Date(v);
    if (Number.isNaN(d.getTime())) return String(v);
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    const h = String(d.getHours()).padStart(2, '0');
    const min = String(d.getMinutes()).padStart(2, '0');
    return `${y}-${m}-${day} ${h}:${min}`;
  } catch {
    return String(v);
  }
}

export function dateOnly(v) {
  if (!v) return '—';
  try {
    const d = new Date(v);
    if (Number.isNaN(d.getTime())) return String(v);
    return d.toISOString().slice(0, 10);
  } catch {
    return String(v);
  }
}

export function timeOnly(v) {
  if (!v) return '—';
  try {
    const d = new Date(v);
    if (Number.isNaN(d.getTime())) return String(v);
    return d.toLocaleTimeString('en-IN', { hour12: false });
  } catch {
    return String(v);
  }
}

// Indian short scale (lakh / crore) for big-number cards.
export function inrCompact(v) {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  const a = Math.abs(n);
  const sign = n < 0 ? '−' : '';
  if (a >= 1e7) return `${sign}₹${(a / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(2)} L`;
  if (a >= 1e3) return `${sign}₹${(a / 1e3).toFixed(2)}K`;
  return `${sign}₹${a.toFixed(0)}`;
}
