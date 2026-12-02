import { act, renderHook, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { usePolling } from "./polling";

function pause(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

it("keeps the last data through a failed load, and clears the error once a load works", async () => {
  const load = vi
    .fn<() => Promise<string>>()
    .mockResolvedValueOnce("first")
    .mockRejectedValueOnce(new Error("Backend down"))
    .mockResolvedValue("back");
  // Long enough between loads for the test to see each state.
  const { result, unmount } = renderHook(() => usePolling(load, 300));
  await waitFor(() => {
    expect(result.current.error).toBe("Backend down");
  });
  expect(result.current.data).toBe("first");
  await waitFor(() => {
    expect(result.current.data).toBe("back");
  });
  expect(result.current.error).toBeUndefined();
  unmount();
});

it("waits for each load to answer before the next, and stops when the page closes", async () => {
  // Each load waits until the test answers it.
  const answers: ((value: string) => void)[] = [];
  const load = vi.fn(
    () =>
      new Promise<string>((resolve) => {
        answers.push(resolve);
      }),
  );
  const { unmount } = renderHook(() => usePolling(load, 10));
  await pause(50);
  // The first load has not answered, so no second load has started.
  expect(load).toHaveBeenCalledTimes(1);
  await act(async () => {
    answers[0]?.("first");
    await pause(50);
  });
  expect(load).toHaveBeenCalledTimes(2);
  unmount();
  answers[1]?.("late");
  await pause(50);
  expect(load).toHaveBeenCalledTimes(2);
});
