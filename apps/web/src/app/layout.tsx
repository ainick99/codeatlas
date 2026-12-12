import type { Metadata } from "next";
import { headers } from "next/headers";
import type { ReactNode } from "react";

import { Providers } from "@/components/app/providers";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "CodeAtlas Cloud Studio", template: "%s · CodeAtlas" },
  description:
    "Turn an unfamiliar repository into an explorable, searchable map built from static analysis.",
};

export default async function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  // Reading the request makes every page render per request, which the CSP nonce needs.
  await headers();
  return (
    <html lang="en">
      <body className="min-h-dvh bg-slate-50 text-slate-900 antialiased dark:bg-slate-950 dark:text-slate-100">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:shadow dark:focus:bg-slate-900"
        >
          Skip to content
        </a>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
