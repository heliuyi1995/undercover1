import { useCallback, useEffect, useState } from "react";

// What a page gets back: the latest data, the error of the last load if it
// failed, and refresh() to load again at once, such as after a sign-off.
export interface Polled<T> {
  data?: T;
  error?: string;
  refresh: () => void;
}

// Loads the data now, then again `everyMs` after each load answers, for as
// long as the page is open. `load` must stay the same function between renders
// (wrap it in useCallback): a new one each render would restart the polling
// on every render.
export function usePolling<T>(
  load: () => Promise<T>,
  everyMs: number,
): Polled<T> {
  const [state, setState] = useState<{ data?: T; error?: string }>({});
  // refresh() bumps this number, which restarts the polling below at once.
  const [round, setRound] = useState(0);
  useEffect(() => {
    // Set to false when the page closes or the polling restarts, so an answer
    // that arrives after that is ignored.
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = () => {
      void load()
        .then(
          (data) => {
            if (active) setState({ data });
          },
          (error: unknown) => {
            // The last good data stays on screen, with the error beside it.
            if (active) {
              setState((previous) => ({
                data: previous.data,
                error: error instanceof Error ? error.message : String(error),
              }));
            }
          },
        )
        .finally(() => {
          // The next load starts only once this one has answered, so a slow
          // answer can never arrive after a newer one and bring old data back.
          if (active) timer = setTimeout(tick, everyMs);
        });
    };
    tick();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [load, everyMs, round]);
  const refresh = useCallback(() => {
    setRound((n) => n + 1);
  }, []);
  return { ...state, refresh };
}
