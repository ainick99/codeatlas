"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";

import { queryDefaults } from "@/lib/api/queries";

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: queryDefaults } }));
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
