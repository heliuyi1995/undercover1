import type { Step } from "./api";

const KIND_LABEL: Record<Step["kind"], string> = {
  tool_call: "Called",
  tool_result: "Got back",
  read: "Read",
  answer: "Answered",
  problem: "Problem",
};

function firstLine(text: string): string {
  return text.split("\n")[0] ?? "";
}

function summary(text: string): string {
  const line = firstLine(text);
  return line.length > 90 ? `${line.slice(0, 90)}…` : line;
}

export function Steps({ steps }: Readonly<{ steps: Step[] }>) {
  if (steps.length === 0) {
    return <p className="muted">The agent has not worked this claim yet.</p>;
  }
  return (
    <ol className="steps">
      {steps.map((step, index) => (
        <li key={`${step.at}-${String(index)}`}>
          <details>
            <summary>
              <span className="step-kind">{KIND_LABEL[step.kind]}</span>{" "}
              <span className="mono">{summary(step.text)}</span>
            </summary>
            <pre className="step-detail">{step.text}</pre>
          </details>
        </li>
      ))}
    </ol>
  );
}

// The sections the agent read, in the order it read them. Each read step
// starts with a line that names the section, such as
// "Claims manual, 9. Repeat claims", so that line is all this list shows.
export function Reads({ steps }: Readonly<{ steps: Step[] }>) {
  const reads = steps.filter((step) => step.kind === "read");
  if (reads.length === 0) {
    return <p className="muted">The agent has not read any sections yet.</p>;
  }
  return (
    <ol className="reads">
      {reads.map((step, index) => (
        <li key={`${step.at}-${String(index)}`}>{firstLine(step.text)}</li>
      ))}
    </ol>
  );
}
