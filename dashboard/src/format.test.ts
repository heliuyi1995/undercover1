import { expect, it } from "vitest";
import { money, typeLabel } from "./format";

it("formats money in US dollars", () => {
  expect(money(1250)).toBe("$1,250.00");
  expect(money(0)).toBe("$0.00");
  expect(money(420.5)).toBe("$420.50");
});

it("turns claim types into labels", () => {
  expect(typeLabel("trip_delay")).toBe("Trip delay");
  expect(typeLabel("baggage")).toBe("Baggage");
  expect(typeLabel("emergency_medical")).toBe("Emergency medical");
});
