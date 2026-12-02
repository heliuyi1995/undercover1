import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { QueuePage } from "./QueuePage";
import type { Todo } from "./api";
import { item, json, run, stubApi, stubQueueApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows each claim in queue order, with links and money", async () => {
  stubQueueApi(() => [
    item(),
    item({
      claim_id: "CLM-1002",
      customer_name: "Tom Reyes",
      claim_type: "baggage",
      amount_claimed: 1150,
      status: "decided",
      decision: "approve",
      payout: 1000,
    }),
  ]);
  render(<QueuePage />);
  const rows = within(await screen.findByRole("table")).getAllByRole("row");
  expect(rows).toHaveLength(3);
  expect(rows[1]?.textContent).toContain("CLM-1001");
  expect(rows[2]?.textContent).toContain("CLM-1002");
  const link = screen.getByRole("link", { name: "CLM-1002" });
  expect(link.getAttribute("href")).toBe("#/claims/CLM-1002");
  expect(screen.getByText("Trip delay")).toBeDefined();
  expect(screen.getByText("$1,150.00")).toBeDefined();
  expect(screen.getByText("$1,000.00")).toBeDefined();
  expect(screen.getByText("Approve")).toBeDefined();
});

it("counts the claims in every state", async () => {
  stubQueueApi(() => [
    item({ claim_id: "A" }),
    item({ claim_id: "B" }),
    item({ claim_id: "C", status: "in_progress" }),
    item({ claim_id: "D", status: "awaiting_sign_off" }),
    item({ claim_id: "E", status: "decided" }),
    item({ claim_id: "F", status: "decided" }),
    item({ claim_id: "G", status: "decided" }),
    item({ claim_id: "H", status: "left_for_handler", attempts: 2 }),
  ]);
  render(<QueuePage />);
  expect((await screen.findByLabelText("Waiting count")).textContent).toBe("2");
  expect(screen.getByLabelText("In progress count").textContent).toBe("1");
  expect(screen.getByLabelText("Waiting for sign-off count").textContent).toBe(
    "1",
  );
  expect(screen.getByLabelText("Decided count").textContent).toBe("3");
  expect(screen.getByLabelText("Left for a handler count").textContent).toBe(
    "1",
  );
});

it("labels every status in words, not by color alone", async () => {
  stubQueueApi(() => [
    item({ claim_id: "A" }),
    item({ claim_id: "B", status: "in_progress" }),
    item({ claim_id: "C", status: "awaiting_sign_off" }),
    item({ claim_id: "D", status: "decided" }),
    item({ claim_id: "E", status: "left_for_handler" }),
  ]);
  render(<QueuePage />);
  const table = await screen.findByRole("table");
  for (const label of [
    "Waiting",
    "In progress",
    "Waiting for sign-off",
    "Decided",
    "Left for a handler",
  ]) {
    expect(within(table).getByText(label).className).toContain("status");
  }
});

it("refreshes the queue on its own", async () => {
  let decided = false;
  stubQueueApi(() => [item({ status: decided ? "decided" : "waiting" })]);
  render(<QueuePage refreshMs={50} />);
  const table = await screen.findByRole("table");
  expect(await within(table).findByText("Waiting")).toBeDefined();
  decided = true;
  expect(await within(table).findByText("Decided")).toBeDefined();
});

it("says when the backend cannot be reached", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
  );
  render(<QueuePage />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Cannot load the queue from the backend",
  );
  expect(screen.queryByRole("table")).toBeNull();
});

it("says so when the backend answers with an error", async () => {
  stubApi(() => json({ detail: "Database is locked" }, 500));
  render(<QueuePage />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Cannot load the queue from the backend",
  );
});

const PLAN: Todo[] = [
  { content: "Work CLM-1001", status: "done" },
  { content: "Work CLM-1002", status: "in_progress" },
  { content: "Work CLM-1003", status: "pending" },
  { content: "Work CLM-1004", status: "left_for_handler" },
];

it("says when the agent has not run yet", async () => {
  stubQueueApi(() => [item()]);
  render(<QueuePage />);
  expect(await screen.findByText("The agent has not run yet.")).toBeDefined();
});

it("shows the current run's to-do list, each status in words", async () => {
  stubQueueApi(
    () => [item()],
    () => run({ cap: 4, todos: PLAN }),
  );
  render(<QueuePage />);
  const list = await screen.findByRole("list", { name: "To-do list" });
  const items = within(list).getAllByRole("listitem");
  expect(items.map((li) => li.textContent)).toEqual([
    "DoneWork CLM-1001",
    "In progressWork CLM-1002",
    "To doWork CLM-1003",
    "Left for a handlerWork CLM-1004",
  ]);
  for (const li of items) {
    expect(li.querySelector(".status")?.className).toMatch(/status-/);
  }
  expect(screen.getByText(/up to 4 claims · 1 of 4 done/)).toBeDefined();
  expect(screen.getByText(/^Started Dec 2, /)).toBeDefined();
});

it("ticks the list off as it changes, with no reload", async () => {
  let todos = PLAN.slice(0, 2);
  stubQueueApi(
    () => [item()],
    () => run({ todos }),
  );
  render(<QueuePage refreshMs={50} />);
  expect(await screen.findByText(/1 of 2 done/)).toBeDefined();
  todos = [
    { content: "Work CLM-1001", status: "done" },
    { content: "Work CLM-1002", status: "done" },
  ];
  expect(await screen.findByText(/2 of 2 done/)).toBeDefined();
});

it("shows the summary when the run finishes", async () => {
  stubQueueApi(
    () => [item()],
    () =>
      run({
        cap: 1,
        todos: [{ content: "Work CLM-1001", status: "done" }],
        summary: "One claim worked.\nApproved: 1, paid $340.00.",
        finished_at: "2026-12-02T10:51:00+00:00",
      }),
  );
  render(<QueuePage />);
  expect(
    await screen.findByRole("heading", { name: "Summary for the handlers" }),
  ).toBeDefined();
  expect(screen.getByText(/Approved: 1, paid \$340\.00\./)).toBeDefined();
  expect(
    screen.getByText(/, finished Dec 2, .* · up to 1 claim ·/),
  ).toBeDefined();
});

it("says when the run has no to-do list yet", async () => {
  stubQueueApi(
    () => [item()],
    () => run(),
  );
  render(<QueuePage />);
  expect(
    await screen.findByText("The agent has not written its to-do list yet."),
  ).toBeDefined();
});
