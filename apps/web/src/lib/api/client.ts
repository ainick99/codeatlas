import createClient from "openapi-fetch";

import type { paths } from "./schema";

// Typed client for the CodeAtlas API. Types are generated from the API's OpenAPI document
// (`pnpm openapi` at the repository root); requests go to the same origin, where the edge
// proxy routes /api/* to the API (ADR-0005).
export const apiClient = createClient<paths>({ baseUrl: "" });
