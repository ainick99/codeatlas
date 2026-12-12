import { screen } from "@testing-library/react";

import { renderWithQueries, stubApi } from "@/test-utils";

import { ApiStatus } from "./api-status";

describe("ApiStatus", () => {
  it("shows the API version when the API answers", async () => {
    stubApi((url) =>
      url.pathname === "/api/healthz" ? { body: { status: "ok", version: "0.1.0" } } : undefined,
    );

    renderWithQueries(<ApiStatus />);

    expect(screen.getByRole("status")).toHaveTextContent("Checking the API");
    expect(await screen.findByText("API reachable (version 0.1.0).")).toBeInTheDocument();
  });

  it("shows an error when the API answers with an error", async () => {
    stubApi(() => ({
      status: 500,
      body: { code: "internal_error", title: "Internal Server Error", status: 500 },
    }));

    renderWithQueries(<ApiStatus />);

    expect(await screen.findByText(/API unreachable/)).toBeInTheDocument();
  });

  it("shows an error when the network fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

    renderWithQueries(<ApiStatus />);

    expect(await screen.findByText(/API unreachable/)).toBeInTheDocument();
  });
});
