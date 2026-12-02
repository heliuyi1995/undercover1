import { useCallback } from "react";
import {
  ApiError,
  type Claim,
  getJson,
  type Handler,
  type History,
  type Policy,
  type Step,
} from "./api";
import { DECISION_LABEL, date, money, typeLabel } from "./format";
import { usePolling } from "./polling";
import { SignOff } from "./SignOff";
import { StatusBadge } from "./StatusBadge";
import { Reads, Steps } from "./Steps";

interface ClaimView {
  claim: Claim;
  policy: Policy;
  history: History;
  steps: Step[];
  handlers: Handler[];
}

async function loadClaimView(claimId: string): Promise<ClaimView | null> {
  const path = `/api/claims/${encodeURIComponent(claimId)}`;
  let claim: Claim;
  try {
    claim = await getJson<Claim>(path);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
  // Everything is loaded again on each refresh, even what never changes, such
  // as the policy. That keeps the page simple, and the backend is local.
  const [policy, history, steps, handlers] = await Promise.all([
    getJson<Policy>(`/api/policies/${claim.policy_id}`),
    getJson<History>(`/api/customers/${claim.customer_id}/history`),
    getJson<Step[]>(`${path}/steps`),
    getJson<Handler[]>("/api/handlers"),
  ]);
  return { claim, policy, history, steps, handlers };
}

export function ClaimPage({
  claimId,
  refreshMs = 2000,
}: Readonly<{ claimId: string; refreshMs?: number }>) {
  const load = useCallback(() => loadClaimView(claimId), [claimId]);
  const { data, error, refresh } = usePolling(load, refreshMs);

  if (data === null) {
    return (
      <section>
        <h1>Claim not found</h1>
        <p>
          There is no claim <span className="mono">{claimId}</span>.{" "}
          <a href="#/">Back to the queue</a>
        </p>
      </section>
    );
  }
  return (
    <section>
      <p>
        <a href="#/">Back to the queue</a>
      </p>
      {error && (
        <p className="alert" role="alert">
          Cannot load the claim from the backend. This page refreshes on its own
          once the backend answers.
        </p>
      )}
      {data ? (
        <ClaimDetail view={data} onSigned={refresh} />
      ) : (
        !error && <p className="muted">Loading the claim.</p>
      )}
    </section>
  );
}

function ClaimDetail({
  view,
  onSigned,
}: Readonly<{ view: ClaimView; onSigned: () => void }>) {
  const { claim, policy, history, steps, handlers } = view;
  return (
    <>
      <div className="claim-title">
        <h1 className="mono">{claim.claim_id}</h1>
        <StatusBadge status={claim.status} />
      </div>
      <p className="lead">
        {typeLabel(claim.claim_type)} · {claim.summary}
      </p>
      <div className="panel">
        <h2>Decision</h2>
        <DecisionPanel claim={claim} handlers={handlers} onSigned={onSigned} />
      </div>
      <div className="columns">
        <div>
          <ClaimPanel claim={claim} />
        </div>
        <div>
          <PolicyPanel policy={policy} />
          <HistoryPanel history={history} />
          <div className="panel">
            <h2>What the agent read</h2>
            <Reads steps={steps} />
          </div>
          <div className="panel">
            <h2>What the agent did</h2>
            <Steps steps={steps} />
          </div>
        </div>
      </div>
    </>
  );
}

function DecisionPanel({
  claim,
  handlers,
  onSigned,
}: Readonly<{ claim: Claim; handlers: Handler[]; onSigned: () => void }>) {
  const { decision, payment } = claim;
  // The agent tried this claim twice and could not finish it, so a person
  // has to pick it up. What went wrong is in the steps, as Problem.
  const leftNote = claim.status === "left_for_handler" && (
    <p className="alert" role="status">
      Left for a handler after {claim.attempts} attempts. The problems are in
      the agent's steps.
    </p>
  );
  if (!decision) {
    return (
      <>
        {leftNote}
        <p className="muted">No decision yet.</p>
      </>
    );
  }
  return (
    <>
      {leftNote}
      <p className="decision-line">
        <strong>{DECISION_LABEL[decision.decision]}</strong> ·{" "}
        <span className="mono">{money(decision.payout)}</span> ·{" "}
        {decision.policy_section}
      </p>
      <p>{decision.reason}</p>
      {payment && (
        <p className="muted">
          Paid {money(payment.amount)} on {date(payment.paid_at)}
          {payment.signed_off_by
            ? `, signed off by ${payment.signed_off_by}`
            : ""}
          .
        </p>
      )}
      {claim.status === "awaiting_sign_off" && (
        <SignOff
          claimId={claim.claim_id}
          payout={decision.payout}
          handlers={handlers}
          onSigned={onSigned}
        />
      )}
    </>
  );
}

function ClaimPanel({ claim }: Readonly<{ claim: Claim }>) {
  return (
    <div className="panel">
      <h2>The claim</h2>
      <p className="muted">
        {claim.incident_location} · incident on {date(claim.incident_date)} ·
        submitted on {date(claim.submitted_on)}
      </p>
      <p>{claim.story}</p>
      <table>
        <caption className="sr-only">Items claimed</caption>
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Category</th>
            <th scope="col" className="num">
              Amount
            </th>
          </tr>
        </thead>
        <tbody>
          {claim.items.map((item) => (
            <tr key={item.description}>
              <td>{item.description}</td>
              <td>{typeLabel(item.category)}</td>
              <td className="num">{money(item.amount)}</td>
            </tr>
          ))}
          <tr>
            <td>Total claimed</td>
            <td />
            <td className="num">{money(claim.amount_claimed)}</td>
          </tr>
        </tbody>
      </table>
      <h3>Documents</h3>
      {claim.documents.map((document) => (
        <div key={document.name} className="document">
          <p className="document-name">{document.name}</p>
          <p>{document.content}</p>
        </div>
      ))}
    </div>
  );
}

function PolicyPanel({ policy }: Readonly<{ policy: Policy }>) {
  const addOns = policy.add_ons.map(typeLabel).join(", ") || "None";
  return (
    <div className="panel">
      <h2>The policy</h2>
      <dl className="facts">
        <dt>Policy</dt>
        <dd className="mono">{policy.policy_id}</dd>
        <dt>Plan</dt>
        <dd>{typeLabel(policy.plan)}</dd>
        <dt>Add-ons</dt>
        <dd>{addOns}</dd>
        <dt>Trip</dt>
        <dd>
          {policy.trip.destination}, {date(policy.trip.departs_on)} to{" "}
          {date(policy.trip.returns_on)}
        </dd>
        <dt>Trip cost</dt>
        <dd className="mono">{money(policy.trip.trip_cost)}</dd>
        <dt>Travelers</dt>
        <dd>{policy.travelers.join(", ")}</dd>
        <dt>Bought</dt>
        <dd>{date(policy.purchased_on)}</dd>
      </dl>
    </div>
  );
}

function HistoryPanel({ history }: Readonly<{ history: History }>) {
  return (
    <div className="panel">
      <h2>Earlier claims</h2>
      {history.previous_claims.length === 0 ? (
        <p className="muted">No earlier claims.</p>
      ) : (
        <ul className="history">
          {history.previous_claims.map((previous) => (
            <li key={previous.claim_id}>
              <span className="mono">{previous.claim_id}</span>,{" "}
              {date(previous.filed_on)}: {previous.summary}.{" "}
              {typeLabel(previous.outcome)},{" "}
              <span className="mono">{money(previous.amount_paid)}</span> paid.
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
