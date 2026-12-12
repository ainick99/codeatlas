import { FileSearch, GitBranch, Network, ScanSearch, ShieldCheck, Upload } from "lucide-react";
import type { ReactNode } from "react";

import { ApiStatus } from "@/components/api-status";
import { Brand } from "@/components/app/brand";
import { ButtonLink } from "@/components/ui/button";

const FEATURES: { icon: ReactNode; title: string; text: string }[] = [
  {
    icon: <Network className="size-5" />,
    title: "Dependency graph",
    text: "Folders and files linked by the imports the analyzer verified, with what it couldn't resolve listed, not hidden.",
  },
  {
    icon: <ScanSearch className="size-5" />,
    title: "Symbol search",
    text: "Classes, functions, interfaces and constants across Python, JavaScript and TypeScript, with locations and references.",
  },
  {
    icon: <GitBranch className="size-5" />,
    title: "Change impact",
    text: "Which files depend on the one you're about to change, how far away they are, and the import chain that connects them.",
  },
  {
    icon: <FileSearch className="size-5" />,
    title: "Source with context",
    text: "Read any parsed file with line numbers, next to its symbols, its imports and the files that import it.",
  },
];

export default function LandingPage() {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <nav
          aria-label="Main"
          className="mx-auto flex max-w-6xl items-center justify-between px-6 py-3"
        >
          <Brand />
          <div className="flex items-center gap-2">
            <ButtonLink href="/sign-in" variant="ghost">
              Sign in
            </ButtonLink>
            <ButtonLink href="/sign-up">Create an account</ButtonLink>
          </div>
        </nav>
      </header>

      <main id="main" className="flex-1">
        <section className="mx-auto max-w-6xl px-6 pt-16 pb-12">
          <p className="text-sm font-medium text-indigo-700 dark:text-indigo-300">
            Static analysis for unfamiliar codebases
          </p>
          <h1 className="mt-3 max-w-3xl text-4xl font-semibold tracking-tight sm:text-5xl">
            CodeAtlas Cloud Studio
          </h1>
          <p className="mt-4 max-w-2xl text-lg text-slate-700 dark:text-slate-300">
            Upload a repository as a ZIP archive and get an explorable map of it: its structure,
            symbols, dependencies and what a change would affect. Every fact comes from parsing the
            code, and every approximation says so.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <ButtonLink href="/sign-up">
              <Upload aria-hidden className="size-4" />
              Analyze a repository
            </ButtonLink>
            <ButtonLink href="/sign-in" variant="secondary">
              Sign in
            </ButtonLink>
          </div>
        </section>

        <section aria-labelledby="features" className="mx-auto max-w-6xl px-6 py-12">
          <h2 id="features" className="text-2xl font-semibold tracking-tight">
            What you get
          </h2>
          <ul className="mt-6 grid gap-4 sm:grid-cols-2">
            {FEATURES.map((feature) => (
              <li
                key={feature.title}
                className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
              >
                <span aria-hidden className="text-indigo-600 dark:text-indigo-400">
                  {feature.icon}
                </span>
                <h3 className="mt-3 font-semibold">{feature.title}</h3>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{feature.text}</p>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="how" className="mx-auto max-w-6xl px-6 py-12">
          <h2 id="how" className="text-2xl font-semibold tracking-tight">
            How it works
          </h2>
          <ol className="mt-6 grid gap-4 sm:grid-cols-3">
            {[
              [
                "Upload",
                "Send a ZIP of your repository (up to 50 MiB). It's checked before anything is stored.",
              ],
              [
                "Analyze",
                "An isolated process reads the archive and parses Python, JavaScript and TypeScript. Nothing is run.",
              ],
              [
                "Explore",
                "Browse files and symbols, follow dependencies, and check the impact of a change.",
              ],
            ].map(([title, text], index) => (
              <li
                key={title}
                className="rounded-lg border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900"
              >
                <span className="font-mono text-sm text-slate-500">0{index + 1}</span>
                <h3 className="mt-1 font-semibold">{title}</h3>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{text}</p>
              </li>
            ))}
          </ol>
        </section>

        <section aria-labelledby="honest" className="mx-auto max-w-6xl px-6 py-12">
          <div className="flex gap-4 rounded-lg border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
            <ShieldCheck
              aria-hidden
              className="size-6 shrink-0 text-emerald-600 dark:text-emerald-400"
            />
            <div>
              <h2 id="honest" className="text-lg font-semibold">
                What it won&apos;t do
              </h2>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700 dark:text-slate-300">
                <li>Run your code, its tests, its build or its package scripts.</li>
                <li>
                  Guess relationships: imports it can&apos;t resolve are labeled, and impact results
                  say when they may be incomplete.
                </li>
                <li>Send your code to an AI provider unless a workspace owner turns that on.</li>
              </ul>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-slate-200 dark:border-slate-800">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-6 text-sm text-slate-600 dark:text-slate-400">
          <span>CodeAtlas Cloud Studio</span>
          <ApiStatus />
        </div>
      </footer>
    </div>
  );
}
