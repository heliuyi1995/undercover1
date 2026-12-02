import type { DecisionKind, Status } from "./api";

const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

export function money(amount: number): string {
  return usd.format(amount);
}

export const STATUSES: readonly Status[] = [
  "waiting",
  "in_progress",
  "awaiting_sign_off",
  "decided",
  "left_for_handler",
];

export const STATUS_LABEL: Record<Status, string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  awaiting_sign_off: "Waiting for sign-off",
  decided: "Decided",
  left_for_handler: "Left for a handler",
};

export const DECISION_LABEL: Record<DecisionKind, string> = {
  approve: "Approve",
  decline: "Decline",
  refer: "Refer",
};

export function typeLabel(claimType: string): string {
  const words = claimType.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const day = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

export function date(isoDate: string): string {
  return day.format(new Date(isoDate.slice(0, 10)));
}

const moment = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

// A moment in the viewer's own time zone, such as "Dec 2, 10:42 AM".
export function time(isoMoment: string): string {
  return moment.format(new Date(isoMoment));
}
