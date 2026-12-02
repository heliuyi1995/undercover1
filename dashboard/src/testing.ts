import { vi } from "vitest";
import type {
  Claim,
  Handler,
  History,
  Policy,
  QueueItem,
  Run,
  Step,
} from "./api";

export function item(overrides: Partial<QueueItem> = {}): QueueItem {
  return {
    claim_id: "CLM-1001",
    customer_name: "Maya Patel",
    claim_type: "trip_delay",
    amount_claimed: 420,
    status: "waiting",
    attempts: 0,
    decision: null,
    payout: null,
    ...overrides,
  };
}

export function claim(overrides: Partial<Claim> = {}): Claim {
  return {
    claim_id: "CLM-1001",
    policy_id: "POL-2001",
    customer_id: "CUS-3001",
    claim_type: "trip_delay",
    submitted_on: "2026-06-24",
    incident_date: "2026-06-18",
    incident_location: "Rome, Italy",
    summary: "Flight home canceled by the airline",
    story: "My flight home from Rome was canceled by Meridian Air.",
    items: [
      {
        description: "Airport hotel, one night",
        category: "accommodation",
        amount: 245,
      },
      { description: "Dinner and breakfast", category: "meals", amount: 175 },
    ],
    amount_claimed: 420,
    documents: [
      {
        name: "Meridian Air cancellation notice",
        type: "carrier_report",
        content: "Flight MA 611 was canceled because of crew availability.",
      },
    ],
    status: "waiting",
    attempts: 0,
    decision: null,
    payment: null,
    ...overrides,
  };
}

export const policy: Policy = {
  policy_id: "POL-2001",
  plan: "premium",
  add_ons: ["electronics_plus"],
  purchased_on: "2026-04-22",
  trip: {
    destination: "Rome, Italy",
    departs_on: "2026-06-10",
    returns_on: "2026-06-18",
    trip_cost: 3100,
  },
  travelers: ["Maya Patel"],
};

export const history: History = {
  customer_id: "CUS-3001",
  previous_claims: [
    {
      claim_id: "CLM-0412",
      filed_on: "2024-08-19",
      claim_type: "baggage_delay",
      summary: "Checked bag arrived 30 hours late in Lisbon",
      outcome: "approved",
      amount_paid: 140,
    },
  ],
};

export const handlers: Handler[] = [
  {
    handler_id: "HND-01",
    name: "Dana Whitfield",
    role: "Senior Claims Handler",
    can_approve_over_limit: true,
  },
  {
    handler_id: "HND-02",
    name: "Marcus Oyelaran",
    role: "Claims Handler",
    can_approve_over_limit: true,
  },
];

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

// How a test answers each request the page makes, by its URL.
type StubRoute = (
  url: string,
  init?: RequestInit,
) => Response | Promise<Response>;

export function stubApi(route: StubRoute) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    return Promise.resolve(route(urlOf(input), init));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

interface ClaimApi {
  claim: () => Claim | null;
  steps?: Step[];
  history?: History;
  handlers?: Handler[];
  signOff?: (body: unknown) => Response | Promise<Response>;
}

export function stubClaimApi(api: ClaimApi) {
  return stubApi((url, init) => {
    if (url.endsWith("/sign-off") && api.signOff) {
      const body = typeof init?.body === "string" ? init.body : "null";
      return api.signOff(JSON.parse(body));
    }
    if (url.endsWith("/steps")) return json(api.steps ?? []);
    if (url.startsWith("/api/policies/")) return json(policy);
    if (url.startsWith("/api/customers/")) return json(api.history ?? history);
    if (url === "/api/handlers") return json(api.handlers ?? handlers);
    const current = api.claim();
    return current ? json(current) : json({ detail: "Claim not found" }, 404);
  });
}

export function run(overrides: Partial<Run> = {}): Run {
  return {
    run_id: 1,
    started_at: "2026-12-02T10:42:00+00:00",
    cap: 5,
    todos: [],
    summary: null,
    finished_at: null,
    ...overrides,
  };
}

// The queue page asks for the claims and for the latest run on each refresh.
export function stubQueueApi(
  claims: () => QueueItem[],
  latest: () => Run | null = () => null,
) {
  return stubApi((url) => {
    if (url === "/api/runs/latest") return json(latest());
    return json(claims());
  });
}
