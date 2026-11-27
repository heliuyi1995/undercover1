import type { Step } from "./api";

const KIND_LABEL: Record<Step["kind"], string> = {
  tool_call: "Called",
  tool_result: "Got back",
  answer: "Answered",
};

function summary(text: string): string {
  const line = text.split("\n")[0] ?? "";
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
