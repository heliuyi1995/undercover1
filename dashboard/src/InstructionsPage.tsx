import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { getInstructions } from "./api";
import { usePolling } from "./polling";

export function InstructionsPage() {
  const { data, error } = usePolling(getInstructions, 60_000);
  return (
    <section>
      <p className="lead">
        What the UnderCover Agent is told: how to run the queue, and how to work
        each claim. Read only.
      </p>
      {error && (
        <p className="alert" role="alert">
          Cannot load the instructions from the backend.
        </p>
      )}
      {data ? (
        <>
          <article className="panel prose">
            <Markdown remarkPlugins={[remarkGfm]}>{data.queue}</Markdown>
          </article>
          <article className="panel prose">
            <Markdown remarkPlugins={[remarkGfm]}>{data.claim}</Markdown>
          </article>
        </>
      ) : (
        !error && <p className="muted">Loading the instructions.</p>
      )}
    </section>
  );
}
