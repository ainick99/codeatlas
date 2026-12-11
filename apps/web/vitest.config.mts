import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Based on the Next.js Vitest guide, with two deliberate differences:
// - Vite 8 resolves tsconfig path aliases itself (`resolve.tsconfigPaths`), so the
//   vite-tsconfig-paths plugin (and its unmaintained tsconfck dependency) isn't needed;
// - happy-dom instead of jsdom: jsdom 31 needs Node.js 24.15+ on the 24.x line, while
//   happy-dom supports every Node.js version this project allows.
export default defineConfig({
  plugins: [react()],
  resolve: { tsconfigPaths: true },
  test: {
    environment: "happy-dom",
    globals: true,
    setupFiles: ["./vitest.setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
  },
});
