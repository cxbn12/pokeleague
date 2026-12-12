import { describe, expect, it } from "vitest";
import { slug, toQueryString } from "./client";

describe("toQueryString", () => {
  it("repeats arrays and drops empty values", () => {
    expect(toQueryString({ q: "gar", type: ["ground", "dragon"], min_speed: 90, move: "", x: undefined }))
      .toBe("q=gar&type=ground&type=dragon&min_speed=90");
  });
  it("keeps false and zero", () => {
    expect(toQueryString({ eligible: false, offset: 0 })).toBe("eligible=false&offset=0");
  });
});

describe("slug", () => {
  it("turns display names into PokeAPI names", () => {
    expect(slug(" Close Combat ")).toBe("close-combat");
    expect(slug("King's Rock")).toBe("kings-rock");
    expect(slug("earthquake")).toBe("earthquake");
  });
});
