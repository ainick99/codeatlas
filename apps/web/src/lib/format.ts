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

// Characters that draw nothing or reorder their neighbours. Joiners and variation selectors are fine
// where spelling (Persian, Hindi) or emoji need them; after a Latin letter they only hide.
const HIDDEN =
  /(?<![\p{Lo}\p{M}\p{Extended_Pictographic}\p{Emoji_Modifier}])[\u200C\u200D\p{Variation_Selector}](?!\u20E3)|[^\P{Default_Ignorable_Code_Point}\u200C\u200D\p{Variation_Selector}]/gu;

/**
 * A repository path as it really is: "invoice\u202Esj.exe" would display as "invoiceexe.js", so its
 * hidden character is written out (threat model T-UPL-6). For display only, never for look-ups.
 */
export function revealHidden(text: string): string {
  return text.replace(
    HIDDEN,
    (char) => `[U+${char.codePointAt(0)?.toString(16).toUpperCase().padStart(4, "0")}]`,
  );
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
