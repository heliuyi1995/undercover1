export type Status =
  | "waiting"
  | "in_progress"
  | "awaiting_sign_off"
  | "decided"
  | "left_for_handler";
export type DecisionKind = "approve" | "decline" | "refer";

export interface QueueItem {
  claim_id: string;
  customer_name: string;
  claim_type: string;
  amount_claimed: number;
  status: Status;
  attempts: number;
  decision: DecisionKind | null;
  payout: number | null;
}

export interface ClaimItem {
  description: string;
  category: string;
  amount: number;
}

export interface ClaimDocument {
  name: string;
  type: string;
  content: string;
}

export interface Decision {
  decision: DecisionKind;
  payout: number;
  reason: string;
  policy_section: string;
  decided_at: string;
}

export interface Payment {
  amount: number;
  paid_at: string;
  signed_off_by: string | null;
}

export interface Claim {
  claim_id: string;
  policy_id: string;
  customer_id: string;
  claim_type: string;
  submitted_on: string;
  incident_date: string;
  incident_location: string;
  summary: string;
  story: string;
  items: ClaimItem[];
  amount_claimed: number;
  documents: ClaimDocument[];
  status: Status;
  // How many times the agent has started this claim.
  attempts: number;
  decision: Decision | null;
  payment: Payment | null;
}

export interface Policy {
  policy_id: string;
  plan: string;
  add_ons: string[];
  purchased_on: string;
  trip: {
    destination: string;
    departs_on: string;
    returns_on: string;
    trip_cost: number;
  };
  travelers: string[];
}

export interface PreviousClaim {
  claim_id: string;
  filed_on: string;
  claim_type: string;
  summary: string;
  outcome: string;
  amount_paid: number;
}

export interface History {
  customer_id: string;
  previous_claims: PreviousClaim[];
}

export interface Step {
  thread_id: string;
  at: string;
  // "read" is a section of the policy wording or the claims manual the agent read.
  // "problem" is an attempt that failed, recorded when the claim was put back.
  kind: "tool_call" | "tool_result" | "read" | "answer" | "problem";
  text: string;
}

export type TodoStatus =
  "pending" | "in_progress" | "done" | "left_for_handler";

// One item on the agent's to-do list for a run.
export interface Todo {
  content: string;
  status: TodoStatus;
}

// One time the agent worked the queue: its cap, its plan and how it ended.
export interface Run {
  run_id: number;
  started_at: string;
  cap: number;
  todos: Todo[];
  summary: string | null;
  finished_at: string | null;
}

export interface Handler {
  handler_id: string;
  name: string;
  role: string;
  can_approve_over_limit: boolean;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    throw new ApiError(await detail(response), response.status);
  }
  return (await response.json()) as T;
}

async function detail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    return typeof body.detail === "string" ? body.detail : response.statusText;
  } catch {
    return response.statusText;
  }
}

export function getJson<T>(path: string): Promise<T> {
  return send<T>(path);
}

export function postJson<T>(path: string, body: unknown): Promise<T> {
  return send<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getQueue(): Promise<QueueItem[]> {
  return getJson<QueueItem[]>("/api/claims");
}

// The newest run, or null before the agent has ever run.
export function getLatestRun(): Promise<Run | null> {
  return getJson<Run | null>("/api/runs/latest");
}

// The agent's two sets of instructions, as Markdown: for the queue agent that
// runs the queue, and for the claim agent that works each claim.
export interface Instructions {
  queue: string;
  claim: string;
}

export function getInstructions(): Promise<Instructions> {
  return getJson<Instructions>("/api/instructions");
}
