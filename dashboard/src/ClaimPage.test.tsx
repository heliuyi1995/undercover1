import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Claim, Step } from "./api";
import { ClaimPage } from "./ClaimPage";
import { claim, handlers, json, stubClaimApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const decided = claim({
  status: "decided",
  decision: {
    decision: "approve",
    payout: 420,
    reason: "The delay is covered. The receipts support the costs.",
    policy_section: "3. Trip Delay",
    decided_at: "2026-11-27T09:47:15+00:00",
  },
  payment: {
    amount: 420,
    paid_at: "2026-11-27T09:47:23+00:00",
    signed_off_by: null,
  },
});

function waitingForSignOff(payout = 1200): Claim {
  return claim({
    status: "awaiting_sign_off",
    amount_claimed: 2000,
    decision: {
      decision: "approve",
      payout,
      reason: "Covered.",
      policy_section: "5. Baggage and Personal Effects",
      decided_at: "2026-11-27T09:47:15+00:00",
    },
  });
}

it("shows the claim in full with the decision and its reasons", async () => {
  stubClaimApi({
    claim: () => decided,
    steps: [
      { thread_id: "t", at: "1", kind: "tool_call", text: "get_claim({})" },
      { thread_id: "t", at: "2", kind: "answer", text: "Approved and paid." },
    ],
  });
  render(<ClaimPage claimId="CLM-1001" />);
  expect(
    await screen.findByRole("heading", { name: "CLM-1001" }),
  ).toBeDefined();
  expect(screen.getByText("Decided")).toBeDefined();
  expect(screen.getByText("Approve")).toBeDefined();
  expect(screen.getByText(/3\. Trip Delay/)).toBeDefined();
  expect(screen.getByText(/The receipts support the costs/)).toBeDefined();
  expect(screen.getByText("Paid $420.00 on Nov 27, 2026.")).toBeDefined();
  expect(screen.getByText(/canceled by Meridian Air/)).toBeDefined();
  expect(screen.getByText("Airport hotel, one night")).toBeDefined();
  expect(screen.getByText("Meridian Air cancellation notice")).toBeDefined();
  expect(screen.getByText("Premium")).toBeDefined();
  expect(screen.getByText("Electronics plus")).toBeDefined();
  expect(screen.getByText(/Rome, Italy, Jun 10, 2026 to/)).toBeDefined();
  expect(screen.getByText(/Checked bag arrived 30 hours late/)).toBeDefined();
});

it("says what is missing on a claim not yet worked", async () => {
  stubClaimApi({
    claim: () => claim(),
    history: { customer_id: "CUS-3001", previous_claims: [] },
  });
  render(<ClaimPage claimId="CLM-1001" />);
  expect(await screen.findByText("No decision yet.")).toBeDefined();
  expect(
    screen.getByText("The agent has not worked this claim yet."),
  ).toBeDefined();
  expect(
    screen.getByText("The agent has not read any sections yet."),
  ).toBeDefined();
  expect(screen.getByText("No earlier claims.")).toBeDefined();
});

it("lists the sections the agent read, in the order it read them", async () => {
  const read = (at: string, text: string): Step => ({
    thread_id: "t",
    at,
    kind: "read",
    text,
  });
  stubClaimApi({
    claim: () => decided,
    steps: [
      read("1", "Policy wording, 1. Your plan\n\n| Benefit | Economy |"),
      { thread_id: "t", at: "2", kind: "tool_call", text: "get_claim({})" },
      read("3", "Claims manual, 9. Repeat claims\n\nBefore deciding any claim"),
    ],
  });
  const { container } = render(<ClaimPage claimId="CLM-1001" />);
  expect(
    await screen.findByRole("heading", { name: "What the agent read" }),
  ).toBeDefined();
  expect(
    [...container.querySelectorAll(".reads li")].map((li) => li.textContent),
  ).toEqual([
    "Policy wording, 1. Your plan",
    "Claims manual, 9. Repeat claims",
  ]);
  // In the steps, each read shows as Read, opening to the section's text.
  expect(screen.getAllByText("Read")).toHaveLength(2);
});

it("says when a claim is left for a handler, with its problems", async () => {
  const problem = (at: string, text: string): Step => ({
    thread_id: "t",
    at,
    kind: "problem",
    text,
  });
  stubClaimApi({
    claim: () => claim({ status: "left_for_handler", attempts: 2 }),
    steps: [
      problem("1", "Attempt 1 failed. Back in the queue. ReadTimeout"),
      problem("2", "Attempt 2 failed. Left for a handler. ReadTimeout"),
    ],
  });
  render(<ClaimPage claimId="CLM-1001" />);
  expect(
    (await screen.findByRole("status")).textContent.replaceAll(/\s+/g, " "),
  ).toBe(
    "Left for a handler after 2 attempts. The problems are in the agent's steps.",
  );
  expect(screen.getAllByText("Left for a handler")).toHaveLength(1);
  expect(screen.getAllByText("Problem")).toHaveLength(2);
  expect(
    screen.getByText("Attempt 2 failed. Left for a handler. ReadTimeout", {
      selector: "summary span",
    }),
  ).toBeDefined();
  expect(screen.getByText("No decision yet.")).toBeDefined();
});

it("says when a claim is not found, with a way back", async () => {
  stubClaimApi({ claim: () => null });
  render(<ClaimPage claimId="CLM-9999" />);
  expect(
    await screen.findByRole("heading", { name: "Claim not found" }),
  ).toBeDefined();
  expect(
    screen
      .getByRole("link", { name: "Back to the queue" })
      .getAttribute("href"),
  ).toBe("#/");
});

it("shows each step as one line that opens to its full detail", async () => {
  const long = `get_claim: ${"x".repeat(300)}`;
  stubClaimApi({
    claim: () => decided,
    steps: [{ thread_id: "t", at: "1", kind: "tool_result", text: long }],
  });
  const { container } = render(<ClaimPage claimId="CLM-1001" />);
  const summary = await screen.findByText(/^get_claim: x+…$/);
  expect(summary.textContent.length).toBeLessThan(100);
  const details = container.querySelector("details");
  expect(details?.open).toBe(false);
  expect(details?.querySelector("pre")?.textContent).toBe(long);
  fireEvent.click(screen.getByText("Got back"));
  expect(details?.open).toBe(true);
});

it("shows new steps as they arrive", async () => {
  const steps: Step[] = [];
  stubClaimApi({
    claim: () => claim({ status: "in_progress" }),
    steps,
  });
  render(<ClaimPage claimId="CLM-1001" refreshMs={50} />);
  expect(
    await screen.findByText("The agent has not worked this claim yet."),
  ).toBeDefined();
  steps.push({
    thread_id: "t",
    at: "1",
    kind: "tool_call",
    text: "get_policy({})",
  });
  expect(
    await screen.findByText("get_policy({})", { selector: "summary span" }),
  ).toBeDefined();
});

it("lets only a chosen handler sign off, naming the payout", async () => {
  stubClaimApi({
    claim: () => waitingForSignOff(),
    handlers: [
      ...handlers,
      {
        handler_id: "HND-99",
        name: "Junior Handler",
        role: "Claims Assistant",
        can_approve_over_limit: false,
      },
    ],
  });
  render(<ClaimPage claimId="CLM-1001" />);
  const button = await screen.findByRole("button", {
    name: "Sign off $1,200.00",
  });
  const choice = screen.getByRole("combobox", { name: /Handler/ });
  expect((choice as HTMLSelectElement).value).toBe("");
  expect((button as HTMLButtonElement).disabled).toBe(true);
  const options = within(choice)
    .getAllByRole("option")
    .map((o) => o.textContent);
  expect(options).toEqual([
    "Choose a handler",
    "Dana Whitfield",
    "Marcus Oyelaran",
  ]);
  fireEvent.change(choice, { target: { value: "HND-01" } });
  expect((button as HTMLButtonElement).disabled).toBe(false);
});

it("signs off once and shows the claim decided and paid", async () => {
  let current = waitingForSignOff();
  let release: () => void = () => undefined;
  const signOff = vi.fn((body: unknown) => {
    expect(body).toEqual({ handler_id: "HND-02" });
    return new Promise<Response>((resolve) => {
      release = () => {
        current = {
          ...current,
          status: "decided",
          payment: {
            amount: 1200,
            paid_at: "2026-11-27T10:00:00+00:00",
            signed_off_by: "Marcus Oyelaran",
          },
        };
        resolve(json(current));
      };
    });
  });
  stubClaimApi({ claim: () => current, signOff });
  render(<ClaimPage claimId="CLM-1001" refreshMs={60_000} />);
  const button = await screen.findByRole("button", {
    name: "Sign off $1,200.00",
  });
  fireEvent.change(screen.getByRole("combobox", { name: /Handler/ }), {
    target: { value: "HND-02" },
  });
  fireEvent.click(button);
  expect((button as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(button);
  expect(signOff).toHaveBeenCalledTimes(1);
  await act(async () => {
    release();
    await Promise.resolve();
  });
  expect(
    await screen.findByText(
      "Paid $1,200.00 on Nov 27, 2026, signed off by Marcus Oyelaran.",
    ),
  ).toBeDefined();
  expect(screen.getByText("Decided")).toBeDefined();
  expect(screen.queryByRole("button", { name: /Sign off/ })).toBeNull();
});

it("does not sign off again once a sign-off has gone through", async () => {
  const signOff = vi.fn(() => json(waitingForSignOff()));
  // The page has not caught up yet: the claim still reads as waiting.
  stubClaimApi({ claim: () => waitingForSignOff(), signOff });
  render(<ClaimPage claimId="CLM-1001" refreshMs={60_000} />);
  const button = await screen.findByRole("button", {
    name: "Sign off $1,200.00",
  });
  fireEvent.change(screen.getByRole("combobox", { name: /Handler/ }), {
    target: { value: "HND-02" },
  });
  fireEvent.click(button);
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  expect(signOff).toHaveBeenCalledTimes(1);
  expect((button as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(button);
  expect(signOff).toHaveBeenCalledTimes(1);
});

it("shows the backend's refusal", async () => {
  stubClaimApi({
    claim: () => waitingForSignOff(),
    signOff: () =>
      json(
        { detail: "Junior Handler may not sign off payouts over the limit" },
        403,
      ),
  });
  render(<ClaimPage claimId="CLM-1001" refreshMs={60_000} />);
  const button = await screen.findByRole("button", {
    name: "Sign off $1,200.00",
  });
  fireEvent.change(screen.getByRole("combobox", { name: /Handler/ }), {
    target: { value: "HND-01" },
  });
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Junior Handler may not sign off payouts over the limit",
  );
});

it("says when the backend cannot be reached", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
  );
  render(<ClaimPage claimId="CLM-1001" />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Cannot load the claim from the backend",
  );
});
