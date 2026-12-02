import type { Run, TodoStatus } from "./api";
import { time } from "./format";

const TODO_LABEL: Record<TodoStatus, string> = {
  pending: "To do",
  in_progress: "In progress",
  done: "Done",
  left_for_handler: "Left for a handler",
};

// Each to-do status takes the color of the matching claim state, and always
// shows its label too, so color is never the only cue.
const TODO_CLASS: Record<TodoStatus, string> = {
  pending: "status-waiting",
  in_progress: "status-in_progress",
  done: "status-decided",
  left_for_handler: "status-left_for_handler",
};

// The agent's latest run of the queue: its plan as a to-do list, how far it
// has got, and its summary for the handlers once it finishes.
export function RunPanel({ run }: Readonly<{ run: Run | null }>) {
  return (
    <div className="panel">
      <h2>Current run</h2>
      {run ? (
        <RunDetail run={run} />
      ) : (
        <p className="muted">The agent has not run yet.</p>
      )}
    </div>
  );
}

function RunDetail({ run }: Readonly<{ run: Run }>) {
  const done = run.todos.filter((todo) => todo.status === "done").length;
  const claims = run.cap === 1 ? "claim" : "claims";
  const finished = run.finished_at ? `, finished ${time(run.finished_at)}` : "";
  return (
    <>
      <p className="muted run-facts">
        Started {time(run.started_at)}
        {finished} · up to {run.cap} {claims} · {done} of {run.todos.length}{" "}
        done
      </p>
      {run.todos.length === 0 ? (
        <p className="muted">The agent has not written its to-do list yet.</p>
      ) : (
        <ol className="todos" aria-label="To-do list">
          {run.todos.map((todo, index) => (
            <li key={`${String(index)}-${todo.content}`}>
              <span className={`status ${TODO_CLASS[todo.status]}`}>
                {TODO_LABEL[todo.status]}
              </span>
              <span>{todo.content}</span>
            </li>
          ))}
        </ol>
      )}
      {run.summary && (
        <>
          <h3>Summary for the handlers</h3>
          <p className="run-summary">{run.summary}</p>
        </>
      )}
    </>
  );
}
