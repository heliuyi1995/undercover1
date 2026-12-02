import { type APIRequestContext, expect, test } from "@playwright/test";

// The tests share one database and run in order, one at a time. The first
// checks the fresh queue, so it must stay first; each later test works claims
// of its own, so none depends on what another did.

// Tests never call a model, so these act as the agent through the API.
async function start(request: APIRequestContext, claimId: string) {
  expect((await request.post(`/api/claims/${claimId}/start`)).ok()).toBe(true);
}

async function work(
  request: APIRequestContext,
  claimId: string,
  decision: Record<string, unknown>,
) {
  await start(request, claimId);
  const response = await request.post(`/api/claims/${claimId}/decision`, {
    data: decision,
  });
  expect(response.ok()).toBe(true);
}

async function step(
  request: APIRequestContext,
  claimId: string,
  text: string,
  kind = "tool_call",
) {
  const response = await request.post(`/api/claims/${claimId}/steps`, {
    data: { thread_id: "e2e", kind, text },
  });
  expect(response.ok()).toBe(true);
}

test("the queue shows the 25 claims waiting", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("tbody tr")).toHaveCount(25);
  await expect(page.getByLabel("Waiting count")).toHaveText("25");
  await expect(page.locator("tbody tr").first()).toContainText("CLM-1001");
});

test("a worked claim shows its decision and steps", async ({
  page,
  request,
}) => {
  await work(request, "CLM-1002", {
    decision: "decline",
    payout: 0,
    reason: "The loss is not covered by the policy wording.",
    policy_section: "5. Baggage and Personal Effects",
  });
  await step(request, "CLM-1002", "get_claim({})");
  await page.goto("/#/claims/CLM-1002");
  await expect(page.getByText("Decline", { exact: true })).toBeVisible();
  await expect(
    page.getByText(/not covered by the policy wording/),
  ).toBeVisible();
  await expect(
    page.getByText(/5\. Baggage and Personal Effects/),
  ).toBeVisible();
  await expect(page.locator(".steps summary")).toContainText("get_claim({})");
});

test("steps appear on an open claim page without a reload", async ({
  page,
  request,
}) => {
  await page.goto("/#/claims/CLM-1003");
  await expect(
    page.getByText("The agent has not worked this claim yet."),
  ).toBeVisible();
  await page.evaluate(() => {
    document.body.dataset.loaded = "once";
  });
  await start(request, "CLM-1003");
  await step(request, "CLM-1003", "get_policy({})");
  await expect(page.locator(".steps summary")).toContainText("get_policy({})");
  await expect(page.locator(".claim-title")).toContainText("In progress");
  await expect(page.locator("body")).toHaveAttribute("data-loaded", "once");
});

test("a payout over the limit waits for a handler's sign-off", async ({
  page,
  request,
}) => {
  await work(request, "CLM-1016", {
    decision: "approve",
    payout: 1500,
    reason: "The treatment is covered. The bill supports the amount.",
    policy_section: "7. Emergency Medical",
  });
  const refused = await request.post("/api/claims/CLM-1016/payment", {
    data: { amount: 1500 },
  });
  expect(refused.status()).toBe(403);
  await page.goto("/#/claims/CLM-1016");
  await expect(page.locator(".claim-title")).toContainText(
    "Waiting for sign-off",
  );
  const signOff = page.getByRole("button", { name: "Sign off $1,500.00" });
  await expect(signOff).toBeDisabled();
  await page.getByLabel("Handler").selectOption({ label: "Dana Whitfield" });
  await signOff.click();
  await expect(page.locator(".claim-title")).toContainText("Decided");
  await expect(page.getByText(/signed off by Dana Whitfield/)).toBeVisible();
});

test("the instructions page shows the agent's instructions", async ({
  page,
}) => {
  await page.goto("/#/instructions");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText([
    "Running the queue",
    "Working a claim",
  ]);
  await expect(
    page.getByRole("heading", { name: "The summary for the handlers" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Reading guide" }),
  ).toBeVisible();
  // The contents of the claims manual, as a table of its sections.
  await expect(
    page.getByRole("heading", { name: "Claims manual: claims_manual" }),
  ).toBeVisible();
  await expect(page.getByRole("cell", { name: "Repeat claims" })).toBeVisible();
});

test("a claim that fails twice is left for a handler", async ({
  page,
  request,
}) => {
  for (const reason of ["ReadTimeout: no answer", "ConnectError: no network"]) {
    await start(request, "CLM-1005");
    const released = await request.post("/api/claims/CLM-1005/release", {
      data: { thread_id: "e2e", reason },
    });
    expect(released.ok()).toBe(true);
  }
  await page.goto("/");
  await expect(page.getByLabel("Left for a handler count")).toHaveText("1");
  await expect(page.locator("tbody tr", { hasText: "CLM-1005" })).toContainText(
    "Left for a handler",
  );
  await page.goto("/#/claims/CLM-1005");
  await expect(page.locator(".claim-title")).toContainText(
    "Left for a handler",
  );
  await expect(page.getByRole("status")).toContainText("after 2 attempts");
  await expect(page.locator(".steps summary")).toHaveText([
    "Problem Attempt 1 failed. Back in the queue. ReadTimeout: no answer",
    "Problem Attempt 2 failed. Left for a handler. ConnectError: no network",
  ]);
});

test("the claim page lists the sections the agent read", async ({
  page,
  request,
}) => {
  await start(request, "CLM-1004");
  for (const text of [
    "Policy wording, 5. Baggage and Personal Effects\n\nWe pay for loss.",
    "Claims manual, 7. Interpretation notes\n\nThese notes record.",
  ]) {
    await step(request, "CLM-1004", text, "read");
  }
  await page.goto("/#/claims/CLM-1004");
  const reads = page.locator(".reads li");
  await expect(reads).toHaveText([
    "Policy wording, 5. Baggage and Personal Effects",
    "Claims manual, 7. Interpretation notes",
  ]);
});

test("the queue page shows the run's to-do list as the agent ticks it off", async ({
  page,
  request,
}) => {
  const started = await request.post("/api/runs", { data: { cap: 2 } });
  expect(started.ok()).toBe(true);
  const { run_id: runId } = (await started.json()) as { run_id: number };
  const save = async (statuses: string[]) => {
    const todos = ["Work CLM-1006", "Work CLM-1007", "Write the summary"].map(
      (content, index) => ({ content, status: statuses[index] }),
    );
    const response = await request.put(`/api/runs/${String(runId)}/todos`, {
      data: { todos },
    });
    expect(response.ok()).toBe(true);
  };
  await save(["in_progress", "pending", "pending"]);
  await page.goto("/");
  const list = page.getByRole("list", { name: "To-do list" });
  await expect(list.getByRole("listitem")).toHaveText([
    "In progressWork CLM-1006",
    "To doWork CLM-1007",
    "To doWrite the summary",
  ]);
  await page.evaluate(() => {
    document.body.dataset.loaded = "once";
  });
  await save(["done", "in_progress", "pending"]);
  await expect(list.getByRole("listitem").first()).toHaveText(
    "DoneWork CLM-1006",
  );
  await expect(page.getByText(/up to 2 claims · 1 of 3 done/)).toBeVisible();
  const finished = await request.post(`/api/runs/${String(runId)}/finish`, {
    data: { summary: "Two claims worked: both declined." },
  });
  expect(finished.ok()).toBe(true);
  await expect(
    page.getByText("Two claims worked: both declined."),
  ).toBeVisible();
  await expect(page.locator("body")).toHaveAttribute("data-loaded", "once");
});
