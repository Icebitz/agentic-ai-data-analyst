export const fmt = {
  int: (n: number | null | undefined) => (n == null ? "—" : n.toLocaleString("en-US")),
  num: (n: number | null | undefined, digits = 2) =>
    n == null ? "—" : n.toLocaleString("en-US", { maximumFractionDigits: digits }),
  usd: (n: number | null | undefined, digits = 4) =>
    n == null ? "—" : `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: digits })}`,
  pct: (n: number | null | undefined, digits = 1) => (n == null ? "—" : `${(n * 100).toFixed(digits)}%`),
  ms: (n: number | null | undefined) => {
    if (n == null) return "—";
    return n < 1000 ? `${Math.round(n)} ms` : `${(n / 1000).toFixed(n < 10_000 ? 2 : 1)} s`;
  },
  bytes: (n: number) => (n < 1024 * 1024 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`),
  time: (iso: string) => new Date(iso).toLocaleTimeString("en-US", { hour12: false }),
  datetime: (iso: string) =>
    new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }),
  cell: (v: unknown): string => {
    if (v == null) return "∅";
    if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-US") : v.toLocaleString("en-US", { maximumFractionDigits: 4 });
    return String(v);
  },
};
