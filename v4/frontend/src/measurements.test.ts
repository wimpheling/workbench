import { describe, expect, it } from "vitest";
import { limitText, parseMeasurements } from "./measurements";

describe("order gate inputs", () => {
  it("ignores blanks and junk, accepts decimal commas", () => {
    expect(parseMeasurements({ a: "612,5", b: " ", c: "abc", d: "40" })).toEqual({ a: 612.5, d: 40 });
  });
  it("describes one-sided limits", () => {
    expect(limitText({ accept_min: null, accept_max: 794.1, unit: "mm" })).toBe("at most 794.1 mm");
    expect(limitText({ accept_min: 150, accept_max: null, unit: "mm" })).toBe("at least 150 mm");
  });
});
