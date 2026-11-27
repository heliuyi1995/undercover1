import { vi } from "vitest";
import type { QueueItem } from "./api";

export function item(overrides: Partial<QueueItem> = {}): QueueItem {
  return {
    claim_id: "CLM-1001",
    customer_name: "Maya Patel",
    claim_type: "trip_delay",
    amount_claimed: 420,
    status: "waiting",
    decision: null,
    payout: null,
    ...overrides,
  };
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function urlOf(input: RequestInfo | URL): string {
  if (typeof input === "string") return input;
  return input instanceof URL ? input.href : input.url;
}

export type Route = (
  url: string,
  init?: RequestInit,
) => Response | Promise<Response>;

export function stubApi(route: Route) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    return Promise.resolve(route(urlOf(input), init));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
