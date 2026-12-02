import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { parseRoute } from "./route";
import { item, json, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.location.hash = "";
});

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

it("reads the route from the address", () => {
  expect(parseRoute("")).toEqual({ page: "queue" });
  expect(parseRoute("#/")).toEqual({ page: "queue" });
  expect(parseRoute("#/claims/CLM-1001")).toEqual({
    page: "claim",
    claimId: "CLM-1001",
  });
  expect(parseRoute("#/instructions")).toEqual({ page: "instructions" });
  expect(parseRoute("#/unknown")).toEqual({ page: "queue" });
});

it("shows the queue first and follows the header's links", async () => {
  stubApi((url) => {
    if (url === "/api/claims") return json([item()]);
    if (url === "/api/runs/latest") return json(null);
    if (url === "/api/instructions") {
      return json({ queue: "# Running the queue", claim: "# Working a claim" });
    }
    return json({ detail: "Not found" }, 404);
  });
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "Claims queue" }),
  ).toBeDefined();
  expect(
    screen.getByRole("link", { name: "Queue" }).getAttribute("aria-current"),
  ).toBe("page");
  go("#/instructions");
  expect(
    await screen.findByRole("heading", { name: "Running the queue" }),
  ).toBeDefined();
  expect(
    screen
      .getByRole("link", { name: "Instructions" })
      .getAttribute("aria-current"),
  ).toBe("page");
  go("#/claims/CLM-9999");
  expect(
    await screen.findByRole("heading", { name: "Claim not found" }),
  ).toBeDefined();
});
