import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { getInstructions } from "./api";
import { usePolling } from "./polling";

export function InstructionsPage() {
  const { data, error } = usePolling(getInstructions, 60_000);
  return (
    <section>
      <p className="lead">
        What the UnderCover Agent is told before it works a claim. Read only.
      </p>
      {error && (
        <p className="alert" role="alert">
          Cannot reach the backend.
        </p>
      )}
      {data ? (
        <article className="panel prose">
          <Markdown remarkPlugins={[remarkGfm]}>{data}</Markdown>
        </article>
      ) : (
        !error && <p className="muted">Loading the instructions.</p>
      )}
    </section>
  );
}
