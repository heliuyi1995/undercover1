import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { InstructionsPage } from "./InstructionsPage";
import { json, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const INSTRUCTIONS = `# The UnderCover Agent

Decide by the policy wording alone.

## 1. Your plan

| Benefit | Economy | Premium |
|---|---|---|
| Deductible | $100 | $50 |

<script>alert("no")</script>
`;

it("renders the instructions as a formatted document, read only", async () => {
  stubApi(() => json({ instructions: INSTRUCTIONS }));
  const { container } = render(<InstructionsPage />);
  expect(
    await screen.findByRole("heading", {
      level: 1,
      name: "The UnderCover Agent",
    }),
  ).toBeDefined();
  expect(
    screen.getByRole("heading", { level: 2, name: "1. Your plan" }),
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
