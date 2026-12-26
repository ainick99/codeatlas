import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { type Schemas } from "@/lib/api/client";
import { renderWithQueries, stubApi } from "@/test-utils";

import { toElements } from "./graph-canvas";
import { GraphList } from "./graph-list";
import { FileTree } from "./file-tree";

const PATH = { workspace_id: "w1", snapshot_id: "s1" };

function entry(kind: "directory" | "file", path: string, status = "analyzed") {
  const name = path.split("/").pop() ?? path;
  return {
    kind,
    id: `id-${path}`,
    name,
    path,
    directory: null,
    file: kind === "file" ? { status } : null,
  };
}

const TREE: Record<string, ReturnType<typeof entry>[]> = {
  "": [entry("directory", "src"), entry("file", "README.md", "skipped_unsupported")],
  src: [entry("directory", "src/lib"), entry("file", "src/app.ts")],
  "src/lib": [entry("file", "src/lib/util.ts")],
};

describe("a file name with a right-to-left override", () => {
  const SPOOFED = "invoice\u202Esj.exe"; // displayed as "invoiceexe.js"
  const SHOWN = "invoice[U+202E]sj.exe";

  it("shows the hidden character in the tree and to screen readers", async () => {
    stubApi(() => ({
      body: { directory: {}, entries: [entry("file", SPOOFED)], next_cursor: null },
    }));
    const chosen = vi.fn();
    renderWithQueries(<FileTree path={PATH} selectedFile={null} onSelectFile={chosen} />);

    const item = await screen.findByRole("treeitem", { name: SHOWN });
    expect(item).toHaveTextContent(SHOWN);

    // Only the display changes: the real path is still what gets opened.
    await userEvent.click(screen.getByText(SHOWN));
    expect(chosen).toHaveBeenCalledWith(expect.objectContaining({ path: SPOOFED }));
  });

  it("shows it in the graph's diagram and list", () => {
    const node = {
      id: `file:${SPOOFED}`,
      kind: "file",
      label: SPOOFED,
      path: `src/${SPOOFED}`,
      file_id: "f1",
      language: null,
      status: "analyzed",
      metrics: { fan_in: 0, fan_out: 0 },
    };
    const graph = {
      level: "file",
      nodes: [node],
      edges: [],
      counts: { nodes: 1, edges: 0 },
    } as unknown as Schemas["GraphOut"];

    expect(toElements(graph).map((element) => element.data.label)).toContain(SHOWN);
    renderWithQueries(<GraphList graph={graph} selected={node.id} onSelect={vi.fn()} />);
    expect(screen.getByRole("button", { name: `src/${SHOWN}` })).toBeVisible();
    expect(screen.getByRole("table", { name: `Edges of src/${SHOWN}` })).toBeVisible();
  });
});

describe("FileTree", () => {
  it("is a keyboard-operable tree that loads folders when opened", async () => {
    const calls = stubApi((url) =>
      url.pathname.endsWith("/tree")
        ? {
            body: {
              directory: {},
              entries: TREE[url.searchParams.get("path") ?? ""] ?? [],
              next_cursor: null,
            },
          }
        : undefined,
    );
    const chosen = vi.fn();
    const user = userEvent.setup();
    renderWithQueries(<FileTree path={PATH} selectedFile={null} onSelectFile={chosen} />);

    const tree = await screen.findByRole("tree", { name: "Repository files" });
    const src = await within(tree).findByRole("treeitem", { name: "src" });
    expect(src).toHaveAttribute("tabindex", "0"); // one tab stop
    expect(
      within(tree).getByRole("treeitem", { name: "README.md, skipped unsupported" }),
    ).toHaveAttribute("tabindex", "-1");

    src.focus();
    await user.keyboard("{ArrowRight}");
    expect(src).toHaveAttribute("aria-expanded", "true");
    const lib = await within(tree).findByRole("treeitem", { name: "lib" });
    expect(calls.some((url) => url.searchParams.get("path") === "src")).toBe(true);

    await user.keyboard("{ArrowDown}");
    expect(lib).toHaveFocus();
    await user.keyboard("{ArrowDown}{Enter}");
    expect(chosen).toHaveBeenCalledWith(expect.objectContaining({ path: "src/app.ts" }));

    await user.keyboard("{ArrowLeft}");
    expect(src).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    await waitFor(() => expect(src).toHaveAttribute("aria-expanded", "false"));
    await user.keyboard("{End}");
    expect(
      within(tree).getByRole("treeitem", { name: "README.md, skipped unsupported" }),
    ).toHaveFocus();
  });
});

const GRAPH: Schemas["GraphOut"] = {
  schema_version: "graph.v1",
  snapshot_id: "s1",
  level: "file",
  focus: null,
  depth: null,
  nodes: [
    {
      id: "file:src/a.ts",
      kind: "file",
      label: "a.ts",
      path: "src/a.ts",
      file_id: "f1",
      language: "typescript",
      status: "analyzed",
      languages: {},
      metrics: { fan_in: 0, fan_out: 1, loc_code: 10 },
    },
    {
      id: "file:src/b.ts",
      kind: "file",
      label: "b.ts",
      path: "src/b.ts",
      file_id: "f2",
      language: "typescript",
      status: "parse_error",
      languages: {},
      metrics: { fan_in: 1, fan_out: 0, loc_code: 4 },
    },
    {
      id: "ext:react",
      kind: "external",
      label: "react",
      path: null,
      file_id: null,
      language: null,
      status: "external",
      languages: {},
      metrics: { fan_in: 1, fan_out: 0 },
    },
  ],
  edges: [
    {
      id: "file:src/a.ts->file:src/b.ts",
      source: "file:src/a.ts",
      target: "file:src/b.ts",
      kind: "imports",
      import_kinds: ["import"],
      weight: 2,
      resolution: "resolved",
    },
    {
      id: "file:src/a.ts->ext:react",
      source: "file:src/a.ts",
      target: "ext:react",
      kind: "imports",
      import_kinds: ["import"],
      weight: 1,
      resolution: "external",
    },
  ],
  counts: { nodes: 3, edges: 2, omitted_nodes: 0, omitted_edges: 0 },
  truncated: false,
  warnings: [],
};

describe("graph", () => {
  it("maps nodes into folders and marks what's partial or external", () => {
    const elements = toElements(GRAPH);
    const byId = new Map(elements.map((element) => [element.data.id, element]));

    expect(byId.get("group:src")?.classes).toBe("group");
    expect(byId.get("file:src/a.ts")?.data.parent).toBe("group:src");
    expect(byId.get("file:src/b.ts")?.classes).toBe("file partial");
    expect(byId.get("ext:react")?.data.parent).toBeUndefined();
    expect(byId.get("file:src/a.ts->ext:react")?.classes).toBe("external");
  });

  it("lists the same graph as tables and follows the selection", async () => {
    const select = vi.fn();
    const { rerender } = renderWithQueries(
      <GraphList graph={GRAPH} selected={null} onSelect={select} />,
    );

    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((row) => row.querySelector("th")?.textContent)).toEqual([
      "react", // ties on "imported by" break by id
      "src/b.ts(partly parsed)",
      "src/a.ts",
    ]);
    expect(screen.getByText("(partly parsed)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "src/a.ts" }));
    expect(select).toHaveBeenCalledWith("file:src/a.ts");

    rerender(<GraphList graph={GRAPH} selected="file:src/a.ts" onSelect={select} />);
    const edges = screen.getByRole("table", { name: "Edges of src/a.ts" });
    expect(within(edges).getAllByRole("row")).toHaveLength(3);
  });
});
