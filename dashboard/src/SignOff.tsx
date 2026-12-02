import { useState } from "react";
import { type Claim, type Handler, postJson } from "./api";
import { money } from "./format";

export function SignOff({
  claimId,
  payout,
  handlers,
  onSigned,
}: Readonly<{
  claimId: string;
  payout: number;
  handlers: Handler[];
  onSigned: () => void;
}>) {
  const [handlerId, setHandlerId] = useState("");
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState<string>();
  const allowed = handlers.filter((handler) => handler.can_approve_over_limit);

  // The button stays disabled once a sign-off has gone through: the form
  // disappears when the page refreshes and shows the claim paid, and a second
  // click in between must not send it again. Only a refusal enables it again.
  const signOff = () => {
    setSending(true);
    setRefusal(undefined);
    postJson<Claim>(`/api/claims/${claimId}/sign-off`, {
      handler_id: handlerId,
    }).then(onSigned, (error: unknown) => {
      setRefusal(error instanceof Error ? error.message : String(error));
      setSending(false);
    });
  };

  return (
    <form
      className="sign-off"
      onSubmit={(event) => {
        event.preventDefault();
        signOff();
      }}
    >
      <p>
        This payout is over the approval limit, so it waits for a handler to
        sign it off.
      </p>
      <label>
        Handler{" "}
        <select
          value={handlerId}
          onChange={(event) => {
            setHandlerId(event.target.value);
          }}
        >
          <option value="">Choose a handler</option>
          {allowed.map((handler) => (
            <option key={handler.handler_id} value={handler.handler_id}>
              {handler.name}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" disabled={handlerId === "" || sending}>
        Sign off {money(payout)}
      </button>
      {refusal && (
        <p className="alert" role="alert">
          {refusal}
        </p>
      )}
    </form>
  );
}
