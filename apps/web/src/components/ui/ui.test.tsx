import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { MeterList } from "@/components/dashboard/meter-list";
import { ApiError } from "@/lib/api/client";

import { ErrorState } from "./states";

describe("MeterList", () => {
  it("prints every figure and scales bars to the largest", () => {
    const { container } = render(
      <MeterList
        label="Files by language"
        unit="file"
        rows={[
          { key: "a", label: "python", value: 4 },
          { key: "b", label: "json", value: 1 },
        ]}
      />,
    );

    expect(screen.getByRole("list", { name: "Files by language" })).toBeInTheDocument();
    expect(screen.getByText("4 files")).toBeInTheDocument();
    expect(screen.getByText("1 file")).toBeInTheDocument();
    const bars = Array.from(container.querySelectorAll<HTMLElement>("[style]")).map(
      (bar) => bar.style.width,
    );
    expect(bars).toEqual(["100%", "25%"]);
  });
});

describe("ErrorState", () => {
  it("shows a permission notice, not an alarm, for 403", () => {
    render(<ErrorState error={new ApiError(403, { code: "forbidden" })} />);

    expect(screen.getByRole("note")).toHaveTextContent(
      "Your role in this workspace doesn't allow this.",
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("offers a retry for other errors", async () => {
    const retry = vi.fn();
    render(<ErrorState error={new ApiError(0, null)} onRetry={retry} />);

    expect(screen.getByRole("alert")).toHaveTextContent("can't be reached");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retry).toHaveBeenCalledOnce();
  });
});
