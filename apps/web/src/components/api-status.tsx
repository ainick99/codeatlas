"use client";

import { useQuery } from "@tanstack/react-query";

import { apiClient, call } from "@/lib/api/client";

/** A compact service-status line: proves the web app, edge proxy and API are wired together. */
export function ApiStatus() {
  const health = useQuery({
    queryKey: ["healthz"],
    queryFn: () => call(apiClient.GET("/api/healthz")),
    retry: false,
  });
  return (
    <p role="status" className="flex items-center gap-2 text-sm">
      <span
        aria-hidden
        className={
          "size-2 rounded-full " +
          (health.isSuccess ? "bg-emerald-500" : health.isError ? "bg-red-500" : "bg-slate-400")
        }
      />
      {health.isPending && "Checking the API…"}
      {health.isSuccess && `API reachable (version ${health.data.version}).`}
      {health.isError && "API unreachable. Is the backend running?"}
    </p>
  );
}
