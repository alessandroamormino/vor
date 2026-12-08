import { expect, test } from "vitest";
import { createVorClient } from "../src/index";

test("GET /v1/health goes through the injected fetch and is typed", async () => {
  const urls: string[] = [];
  const stub = (async (input: Request | URL | string) => {
    urls.push(input instanceof Request ? input.url : String(input));
    return new Response(JSON.stringify({ status: "ok", schema_revision: "0002" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof globalThis.fetch;

  const client = createVorClient({ baseUrl: "http://vor.test", fetch: stub });
  const { data } = await client.GET("/v1/health");

  expect(data?.status).toBe("ok");
  expect(urls[0]).toMatch(/\/v1\/health$/);
});
