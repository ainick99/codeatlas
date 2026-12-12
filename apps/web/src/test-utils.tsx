import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

/** Render inside a fresh query client that never retries, so failures show at once. */
export function renderWithQueries(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

type Route = (url: URL, init: Request) => { status?: number; body: unknown } | undefined;

/** Answer fetch calls from a table of routes; anything unmatched is a 404 problem. */
export function stubApi(route: Route) {
  const calls: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request =
        input instanceof Request ? input : new Request(new URL(String(input), "http://test"), init);
      const url = new URL(request.url, "http://test");
      calls.push(url);
      const answer = route(url, request) ?? {
        status: 404,
        body: { code: "not_found", title: "Not Found", status: 404 },
      };
      return new Response(JSON.stringify(answer.body), {
        status: answer.status ?? 200,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}
