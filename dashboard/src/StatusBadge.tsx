import type { Status } from "./api";
import { STATUS_LABEL } from "./format";

export function StatusBadge({ status }: Readonly<{ status: Status }>) {
  return (
    <span className={`status status-${status}`}>{STATUS_LABEL[status]}</span>
  );
}
