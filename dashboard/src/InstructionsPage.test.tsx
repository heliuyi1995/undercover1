import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { InstructionsPage } from "./InstructionsPage";
import { json, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const QUEUE = `# Running the queue

Plan the run with \`write_todos\`.
`;

const CLAIM = `# Working a claim

Decide by the policy wording and the claims manual.

## The documents

| Benefit | Economy | Premium |
|---|---|---|
| Deductible | $100 | $50 |

<script>alert("no")</script>
`;

it("renders both sets of instructions as documents, read only", async () => {
  stubApi(() => json({ queue: QUEUE, claim: CLAIM }));
  const { container } = render(<InstructionsPage />);
  const headings = await screen.findAllByRole("heading", { level: 1 });
  expect(headings.map((h) => h.textContent)).toEqual([
    "Running the queue",
    "Working a claim",
  ]);
  expect(
    screen.getByRole("heading", { level: 2, name: "The documents" }),
  ).toBeDefined();
  const table = screen.getByRole("table");
  expect(
    within(table).getByRole("columnheader", { name: "Premium" }),
  ).toBeDefined();
  expect(within(table).getByRole("cell", { name: "$50" })).toBeDefined();
  expect(container.querySelector("script")).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(container.querySelector("[contenteditable]")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says when the backend cannot be reached", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
  );
  render(<InstructionsPage />);
  expect(await screen.findByRole("alert")).toBeDefined();
});
