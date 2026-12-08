import { expect, test } from "vitest";

// Every source file under src/ as raw text (vite resolves the glob, so no node types are needed).
const sources = import.meta.glob<string>("../src/**/*.{ts,js,svelte}", {
  query: "?raw",
  import: "default",
  eager: true,
});

test("web/src never calls fetch directly (API goes through @vor/client)", () => {
  const files = Object.keys(sources);
  expect(files.length).toBeGreaterThan(0);
  const offenders = files.filter((f) => /\bfetch\s*\(/.test(sources[f]));
  expect(offenders).toEqual([]);
});

test("the shell page uses @vor/client", () => {
  expect(sources["../src/routes/+page.svelte"]).toContain("@vor/client");
});
