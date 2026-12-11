import { render, screen } from "@testing-library/react";

import { ApiStatus } from "./api-status";

const { GET } = vi.hoisted(() => ({ GET: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiClient: { GET } }));

describe("ApiStatus", () => {
  it("starts in a checking state", () => {
    GET.mockReturnValue(new Promise(() => {}));

    render(<ApiStatus />);

    expect(screen.getByRole("status")).toHaveTextContent("Checking the API");
  });

  it("shows the API version when the API answers", async () => {
    GET.mockResolvedValue({ data: { status: "ok", version: "0.1.0" }, error: undefined });

    render(<ApiStatus />);

    expect(await screen.findByText("API reachable (version 0.1.0).")).toBeInTheDocument();
    expect(GET).toHaveBeenCalledWith(
      "/api/healthz",
      expect.objectContaining({ signal: expect.anything() }),
    );
  });

  it("shows an error when the request fails", async () => {
    GET.mockRejectedValue(new TypeError("Failed to fetch"));

    render(<ApiStatus />);

    expect(await screen.findByText(/API unreachable/)).toBeInTheDocument();
  });

  it("shows an error when the API returns an error response", async () => {
    GET.mockResolvedValue({ data: undefined, error: { code: "internal_error" } });

    render(<ApiStatus />);

    expect(await screen.findByText(/API unreachable/)).toBeInTheDocument();
  });
});
