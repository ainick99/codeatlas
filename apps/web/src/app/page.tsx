import { ApiStatus } from "@/components/api-status";

// Foundation build: this page only proves the web app, edge proxy and API are wired together.
// The product UI (landing page, sign-in, projects, exploration) arrives in Milestone 7.
export default function HomePage() {
  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-6 px-6 py-16">
      <header className="flex flex-col gap-2">
        <p className="text-sm font-medium text-slate-500 dark:text-slate-400">Foundation build</p>
        <h1 className="text-3xl font-semibold tracking-tight">CodeAtlas Cloud Studio</h1>
      </header>
      <p className="text-slate-700 dark:text-slate-300">
        CodeAtlas turns an unfamiliar repository into an explorable, searchable map built from
        static analysis. This build contains the repository foundation only; sign-in, projects and
        analysis arrive in later milestones.
      </p>
      <ApiStatus />
    </main>
  );
}
