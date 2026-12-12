import createClient, { type Middleware } from "openapi-fetch";

import type { components, paths } from "./schema";

// Typed client for the CodeAtlas API. Types are generated from the API's OpenAPI document
// (`pnpm openapi` at the repository root); requests go to the same origin, where the edge
// proxy routes /api/* to the API (ADR-0005). fetch is looked up per request, not captured once,
// so tests and instrumentation that replace it later are honoured.
export const apiClient = createClient<paths>({
  baseUrl: "",
  fetch: (request) => globalThis.fetch(request),
});

export type Schemas = components["schemas"];
export type Problem = Schemas["Problem"];

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
let csrfToken: string | null = null;

/** Remember the CSRF token the API issued with the current session (ADR-0009). */
export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}

const csrf: Middleware = {
  onRequest({ request }) {
    if (!SAFE_METHODS.has(request.method) && csrfToken) {
      request.headers.set("X-CSRF-Token", csrfToken);
    }
    return request;
  },
};
apiClient.use(csrf);

/** An error answer from the API (RFC 9457 problem details) or the network. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problem: Partial<Problem> | null;

  constructor(status: number, problem: Partial<Problem> | null, fallback = "The request failed.") {
    super(problem?.detail ?? problem?.title ?? fallback);
    this.name = "ApiError";
    this.status = status;
    this.code = problem?.code ?? (status === 0 ? "network_error" : "error");
    this.problem = problem;
  }
}

export function isApiError(error: unknown, status?: number): error is ApiError {
  return error instanceof ApiError && (status === undefined || error.status === status);
}

interface FetchResult<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

/** Await an openapi-fetch call and return its data, or throw an ApiError. */
export async function call<T>(request: Promise<FetchResult<T>>): Promise<T> {
  let result: FetchResult<T>;
  try {
    result = await request;
  } catch {
    throw new ApiError(0, null, "The service can't be reached. Check your connection and retry.");
  }
  if (!result.response.ok) {
    const problem =
      result.error && typeof result.error === "object" ? (result.error as Partial<Problem>) : null;
    throw new ApiError(result.response.status, problem);
  }
  return result.data as T;
}
