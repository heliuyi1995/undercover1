import { useCallback, useEffect, useState } from "react";

export interface Polled<T> {
  data?: T;
  error?: string;
  refresh: () => void;
}

export function usePolling<T>(
  load: () => Promise<T>,
  everyMs: number,
): Polled<T> {
  const [state, setState] = useState<{ data?: T; error?: string }>({});
  const [round, setRound] = useState(0);
  useEffect(() => {
    let active = true;
    const tick = () => {
      load().then(
        (data) => {
          if (active) setState({ data });
        },
        (error: unknown) => {
          if (active) {
            setState((previous) => ({
              data: previous.data,
              error: error instanceof Error ? error.message : String(error),
            }));
          }
        },
      );
    };
    tick();
    const timer = setInterval(tick, everyMs);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [load, everyMs, round]);
  const refresh = useCallback(() => {
    setRound((n) => n + 1);
  }, []);
  return { ...state, refresh };
}
