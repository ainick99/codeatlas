"use client";

import { useEffect, useState } from "react";

import { apiClient } from "@/lib/api/client";

type Status = { state: "checking" } | { state: "ok"; version: string } | { state: "error" };

export function ApiStatus() {
  const [status, setStatus] = useState<Status>({ state: "checking" });

  useEffect(() => {
    const controller = new AbortController();
    apiClient
      .GET("/api/healthz", { signal: controller.signal })
      .then(({ data }) => {
        setStatus(data ? { state: "ok", version: data.version } : { state: "error" });
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setStatus({ state: "error" });
        }
      });
    return () => controller.abort();
  }, []);

  return (
    <section
      aria-labelledby="api-status-heading"
      className="rounded-lg border border-slate-200 p-4 dark:border-slate-800"
    >
      <h2 id="api-status-heading" className="text-sm font-semibold">
        API connection
      </h2>
      <p role="status" className="mt-1 text-sm text-slate-700 dark:text-slate-300">
        {status.state === "checking" && "Checking the API…"}
        {status.state === "ok" && `API reachable (version ${status.version}).`}
        {status.state === "error" && "API unreachable. Is the backend running?"}
      </p>
    </section>
  );
}
