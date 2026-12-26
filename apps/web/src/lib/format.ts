const numbers = new Intl.NumberFormat("en");
const dates = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

export function formatNumber(value: number): string {
  return numbers.format(value);
}

export function formatBytes(value: number): string {
  if (value < 1024) return `${value} B`;
  const units = ["KiB", "MiB", "GiB"];
  let size = value / 1024;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(size < 10 ? 1 : 0)} ${units[unit]}`;
}

export function formatDate(value: string | null | undefined): string {
  return value ? dates.format(new Date(value)) : "—";
}

/** "1 file", "3 files" */
export function plural(count: number, one: string, many = `${one}s`): string {
  return `${formatNumber(count)} ${count === 1 ? one : many}`;
}

/**
 * A redirect target from the query string, accepted only if it stays on this site. Resolved the
 * way the browser will: it drops tabs and line breaks, so "/\t/evil.example" leaves the site.
 */
export function safeNext(value: string | null): string {
  if (!value?.startsWith("/")) return "/app";
  const base = "http://this-site.invalid";
  const url = URL.canParse(value, base) ? new URL(value, base) : null;
  if (!url || url.origin !== base || url.pathname.startsWith("//")) return "/app";
  return url.pathname + url.search + url.hash;
}

/** Adds the current URL fragment, which carries an invitation's token through sign-in. */
export function withFragment(path: string): string {
  return `${path}${window.location.hash}`;
}
