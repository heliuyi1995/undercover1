import { getQueue, type QueueItem } from "./api";
import {
  DECISION_LABEL,
  money,
  STATUS_LABEL,
  STATUSES,
  typeLabel,
} from "./format";
import { usePolling } from "./polling";
import { StatusBadge } from "./StatusBadge";

export function QueuePage({
  refreshMs = 5000,
}: Readonly<{ refreshMs?: number }>) {
  const { data, error } = usePolling(getQueue, refreshMs);
  return (
    <section>
      <h1>Claims queue</h1>
      {error && (
        <p className="alert" role="alert">
          Cannot reach the backend. The queue refreshes on its own once it is
          back.
        </p>
      )}
      {data ? (
        <>
          <Counts claims={data} />
          <QueueTable claims={data} />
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
