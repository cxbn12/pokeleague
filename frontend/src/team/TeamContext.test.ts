import { describe, expect, it } from "vitest";
import { fromTeam, reducer, toTeam, type Member, type TeamState } from "./TeamContext";

const m = (pokemon: string): Member => ({ pokemon, ability: "a", moves: ["tackle"] });
const start: TeamState = { seasonId: null, members: [m("a"), m("b"), m("c")] };
const names = (s: TeamState) => s.members.map((x) => x.pokemon);

describe("team reducer", () => {
  it("adds, replaces, removes and reorders", () => {
    expect(names(reducer(start, { type: "put", index: 3, member: m("d") }))).toEqual(["a", "b", "c", "d"]);
    expect(names(reducer(start, { type: "put", index: 1, member: m("x") }))).toEqual(["a", "x", "c"]);
    expect(names(reducer(start, { type: "put", index: 5, member: m("x") }))).toEqual(["a", "b", "c"]); // no gaps
    expect(names(reducer(start, { type: "remove", index: 0 }))).toEqual(["b", "c"]);
    expect(names(reducer(start, { type: "move", index: 2, to: 0 }))).toEqual(["c", "a", "b"]); // make lead
    expect(names(reducer(start, { type: "move", index: 0, to: -1 }))).toEqual(["a", "b", "c"]);
  });
  it("never holds more than six", () => {
    const full = { seasonId: null, members: "abcdef".split("").map(m) };
    expect(reducer(full, { type: "put", index: 6, member: m("g") }).members).toHaveLength(6);
    expect(reducer(start, { type: "set", members: "abcdefgh".split("").map(m) }).members).toHaveLength(6);
  });
  it("edits moves in place and drops cleared ones", () => {
    const s = reducer(start, { type: "move-slot", index: 0, slot: 1, move: "ember" });
    expect(s.members[0].moves).toEqual(["tackle", "ember"]);
    expect(reducer(s, { type: "move-slot", index: 0, slot: 0, move: "" }).members[0].moves).toEqual(["ember"]);
  });
});

describe("team JSON", () => {
  it("numbers slots by position and reads them back in slot order", () => {
    const t = toTeam(start.members, "S1");
    expect(t.season).toBe("S1");
    expect(t.team.map((x) => x.slot)).toEqual([1, 2, 3]);
    const shuffled = { ...t, team: [t.team[2], t.team[0], t.team[1]] };
    expect(fromTeam(shuffled).map((x) => x.pokemon)).toEqual(["a", "b", "c"]);
  });
});
