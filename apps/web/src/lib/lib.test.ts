import { parseLines } from "@/components/explorer/source-view";

import { ApiError } from "./api/client";
import { checkArchive, MAX_UPLOAD_BYTES } from "./api/upload";
import { formatBytes, plural, revealHidden, safeNext } from "./format";
import { describeError } from "./messages";
import { ranked, readStats } from "./stats";

function file(name: string, bytes: Uint8Array<ArrayBuffer>, size?: number): File {
  const made = new File([bytes], name);
  if (size !== undefined) Object.defineProperty(made, "size", { value: size });
  return made;
}

const ZIP_HEAD = new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0, 0]);

describe("checkArchive", () => {
  it("accepts a ZIP archive", async () => {
    expect(await checkArchive(file("repo.zip", ZIP_HEAD))).toBeNull();
    expect(await checkArchive(file("REPO.ZIP", new Uint8Array([0x50, 0x4b, 5, 6])))).toBeNull();
  });

  it.each([
    ["repo.tar.gz", ZIP_HEAD, undefined, "Choose a ZIP archive"],
    ["empty.zip", new Uint8Array(), undefined, "empty"],
    ["huge.zip", ZIP_HEAD, MAX_UPLOAD_BYTES + 1, "50 MiB"],
    ["renamed.zip", new TextEncoder().encode("not a zip"), undefined, "isn't a ZIP"],
  ])("refuses %s before sending it", async (name, bytes, size, message) => {
    expect(await checkArchive(file(name, bytes, size))).toContain(message);
  });
});

describe("safeNext", () => {
  it.each([
    [null, "/app"],
    ["/w/1/p/2", "/w/1/p/2"],
    ["https://evil.example", "/app"],
    ["//evil.example/path", "/app"],
    ["/\\evil.example", "/app"],
    ["/\t/evil.example", "/app"],
    ["/\n/evil.example", "/app"],
    ["/.//evil.example", "/app"],
    ["/invite?a=1#b", "/invite?a=1#b"],
    ["javascript:alert(1)", "/app"],
  ])("only follows %s if it stays on this site", (value, expected) => {
    expect(safeNext(value)).toBe(expected);
  });
});

describe("revealHidden", () => {
  it.each([
    ["a right-to-left override", "invoice\u202Esj.exe", "invoice[U+202E]sj.exe"],
    ["a zero-width space", "ad\u200Bmin.ts", "ad[U+200B]min.ts"],
    ["a joiner between Latin letters", "ad\u200Dmin.ts", "ad[U+200D]min.ts"],
    ["a variation selector after a letter", "a\uFE0F.ts", "a[U+FE0F].ts"],
    ["a filler that looks like a space", "a\u3164.ts", "a[U+3164].ts"],
    ["several, beyond the basic plane too", "\u2066a\u{E0041}", "[U+2066]a[U+E0041]"],
  ])("shows %s", (_what, name, shown) => {
    expect(revealHidden(name)).toBe(shown);
  });

  it.each([
    ["plain", "src/lib/math.ts"],
    ["Hebrew", "שלום.ts"],
    ["Persian, whose spelling needs a non-joiner", "می\u200Cخواهم.py"],
    ["Hindi, whose spelling needs a joiner", "क्\u200Dष.py"],
    ["emoji made of several characters", "👩🏽\u200D💻-❤️\u200D🔥-1️⃣.md"],
  ])("leaves %s names as they are", (_what, name) => {
    expect(revealHidden(name)).toBe(name);
  });
});

describe("formatting", () => {
  it("pluralizes and sizes", () => {
    expect(plural(1, "file")).toBe("1 file");
    expect(plural(1200, "file")).toBe("1,200 files");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MiB");
  });

  it("reads line ranges from the URL", () => {
    expect(parseLines("12")).toEqual([12, 12]);
    expect(parseLines("5-9")).toEqual([5, 9]);
    expect(parseLines("9-5")).toBeNull();
    expect(parseLines("0")).toBeNull();
    expect(parseLines("x")).toBeNull();
    expect(parseLines(null)).toBeNull();
  });
});

describe("readStats", () => {
  it("reads a schema 2 summary and ranks counts", () => {
    const stats = readStats({
      files: 3,
      symbols: 7,
      lines: { code: 10, comment: 2, blank: 1 },
      languages: { python: 1, typescript: 2, json: 0 },
    });
    expect(stats.lines.code).toBe(10);
    expect(ranked(stats.languages)).toEqual([
      ["typescript", 2],
      ["python", 1],
    ]);
  });

  it("tolerates a Milestone 4 summary", () => {
    const stats = readStats({ files: 2, directories: 1, bytes: 9, skipped: {} });
    expect(stats.files).toBe(2);
    expect(stats.symbols).toBe(0);
    expect(stats.languages).toEqual({});
  });
});

describe("describeError", () => {
  it("explains known codes and keeps the API's message otherwise", () => {
    expect(
      describeError(new ApiError(422, { code: "archive_unsafe_path", detail: "Entry 3." })),
    ).toMatch(/unsafe/);
    expect(
      describeError(new ApiError(409, { code: "something_new", detail: "Server says why." })),
    ).toBe("Server says why.");
    expect(describeError(new Error("boom"))).toBe("Something went wrong. Try again.");
  });
});
