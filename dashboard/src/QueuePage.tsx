import { getLatestRun, getQueue, type QueueItem, type Run } from "./api";
import {
  DECISION_LABEL,
  money,
  STATUS_LABEL,
  STATUSES,
  typeLabel,
} from "./format";
import { usePolling } from "./polling";
import { RunPanel } from "./RunPanel";
import { StatusBadge } from "./StatusBadge";

interface QueueView {
  claims: QueueItem[];
  run: Run | null;
}

// The queue and the latest run, fetched together on every refresh.
async function loadQueueView(): Promise<QueueView> {
  const [claims, run] = await Promise.all([getQueue(), getLatestRun()]);
  return { claims, run };
}

// Every two seconds, so the to-do list moves as the agent works.
export function QueuePage({
  refreshMs = 2000,
}: Readonly<{ refreshMs?: number }>) {
  const { data, error } = usePolling(loadQueueView, refreshMs);
  return (
    <section>
      <h1>Claims queue</h1>
      {error && (
        <p className="alert" role="alert">
          Cannot load the queue from the backend. It refreshes on its own once
          the backend answers.
        </p>
      )}
      {data ? (
        <>
          <RunPanel run={data.run} />
          <Counts claims={data.claims} />
          <QueueTable claims={data.claims} />
        </>
      ) : (
        !error && <p className="muted">Loading the queue.</p>
      )}
    </section>
  );
}

function Counts({ claims }: Readonly<{ claims: QueueItem[] }>) {
  return (
    <ul className="counts" aria-label="Claims by state">
      {STATUSES.map((status) => (
        <li key={status} className="panel count">
          <StatusBadge status={status} />
          <span
            className="count-number"
            aria-label={`${STATUS_LABEL[status]} count`}
          >
            {claims.filter((claim) => claim.status === status).length}
          </span>
        </li>
      ))}
    </ul>
  );
}

function QueueTable({ claims }: Readonly<{ claims: QueueItem[] }>) {
  return (
    <div className="panel table-wrap">
      <table>
        <caption className="sr-only">Claims in queue order</caption>
        <thead>
          <tr>
            <th scope="col">Claim</th>
            <th scope="col">Customer</th>
            <th scope="col">Type</th>
            <th scope="col" className="num">
              Claimed
            </th>
            <th scope="col">Status</th>
            <th scope="col">Decision</th>
            <th scope="col" className="num">
              Payout
            </th>
          </tr>
        </thead>
        <tbody>
          {claims.map((claim) => (
            <tr key={claim.claim_id}>
              <td>
                <a className="mono" href={`#/claims/${claim.claim_id}`}>
                  {claim.claim_id}
                </a>
              </td>
              <td>{claim.customer_name}</td>
              <td>{typeLabel(claim.claim_type)}</td>
              <td className="num">{money(claim.amount_claimed)}</td>
              <td>
                <StatusBadge status={claim.status} />
              </td>
              <td>{claim.decision ? DECISION_LABEL[claim.decision] : ""}</td>
              <td className="num">
                {claim.payout === null ? "" : money(claim.payout)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
