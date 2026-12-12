import Link from "next/link";

export function BrandMark({ className = "size-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={className}>
      <rect width="24" height="24" rx="6" className="fill-indigo-600 dark:fill-indigo-500" />
      <circle cx="7" cy="8" r="2" fill="white" />
      <circle cx="17" cy="8" r="2" fill="white" />
      <circle cx="12" cy="17" r="2" fill="white" />
      <path d="M7 8 12 17 17 8" stroke="white" strokeWidth="1.5" fill="none" />
    </svg>
  );
}

export function Brand({ href = "/" }: { href?: string }) {
  return (
    <Link href={href} className="flex items-center gap-2 font-semibold tracking-tight">
      <BrandMark />
      <span>CodeAtlas</span>
    </Link>
  );
}
