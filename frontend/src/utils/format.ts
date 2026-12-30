export function truncateHash(hash: string | undefined | null, start = 10, end = 6): string {
  if (!hash) return "Unavailable";
  if (hash.length <= start + end + 3) return hash;
  return `${hash.slice(0, start)}...${hash.slice(-end)}`;
}

export function formatNumber(value: number | undefined | null, decimals = 4): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value.toFixed(decimals);
}

export function formatInteger(value: number | undefined | null): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return Math.trunc(value).toLocaleString("en-US");
}

export function formatPercent(value: number | undefined | null, decimals = 2): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(decimals)}%`;
}

export function formatElapsedSeconds(seconds: number | undefined | null): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds)) return "—";
  return `${seconds.toLocaleString("en-US", { maximumFractionDigits: 2 })}s`;
}

export function formatAmountUnspecified(amount: number | undefined | null): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return "—";
  return amount.toFixed(2);
}

export function formatScientific(value: number | undefined | null, digits = 3): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (value === 0) return "0.000";
  if (Math.abs(value) >= 0.001 && Math.abs(value) < 1000) return value.toFixed(4);
  return value.toExponential(digits);
}

export function formatUtcTimestamp(iso: string | undefined | null): string {
  if (!iso) return "Unavailable";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toISOString().replace("T", " ").replace(/\.\d{3}Z$/, " UTC");
}

export function formatModelFamily(family: string | undefined | null): string {
  if (!family) return "Unknown";
  const labels: Record<string, string> = {
    logistic_regression: "Logistic Regression",
    random_forest: "Random Forest",
    xgboost: "XGBoost",
    isolation_forest: "Isolation Forest",
  };
  return labels[family] ?? family;
}
