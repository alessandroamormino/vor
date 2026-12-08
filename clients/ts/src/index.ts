import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type { components, paths };
export type Health = components["schemas"]["Health"];

export function createVorClient(options: { baseUrl?: string; fetch?: typeof globalThis.fetch } = {}) {
  return createClient<paths>({ baseUrl: options.baseUrl ?? "", fetch: options.fetch });
}
