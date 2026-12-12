import { describe, expect, it } from "vitest";
import type { BattleEvent } from "../api/client";
import fixture from "./fixture-battle.json";
import { byTurn, firstMover, formatEvent } from "./format";

// fixture-battle.json: a real /api/battles response (S1 team vs gen-balanced-1, seed 3,
// engine 0.4.0) with two Intimidate users, recoil, a crit and stat drops.
const events = fixture.events as BattleEvent[];
const lines = events.map(formatEvent).filter(Boolean) as string[];

describe("formatEvent on a real battle", () => {
  it("tells every event kind in plain words", () => {
    expect(lines[0]).toBe("We send out Pawmot (145/145 HP)");
    expect(lines).toContain("Our Pawmot's Attack -1 — Intimidate from Tauros");
    expect(lines).toContain("Their Tauros's Earthquake hits Pawmot for 106 — super effective (39/145 HP left)");
    expect(lines).toContain("Our Pawmot's Defense -1 — Close Combat");
    expect(lines).toContain("Our Pawmot fainted (Double Edge from Tauros)");
    expect(lines.some((l) => l.startsWith("Their Tauros is hurt by recoil: 13"))).toBe(true);
    expect(lines.some((l) => l.includes("— critical hit"))).toBe(true);
    expect(lines.at(-1)).toBe("We win");
  });
  it("hides MOVE events, whose DAMAGE/MISS line already names the move", () => {
    expect(events.filter((e) => e.kind !== "MOVE").length).toBe(lines.length);
  });
  it("groups by turn and says who moved first", () => {
    const turns = byTurn(events);
    expect(turns[0][0]).toBe(0);
    expect(turns.at(-1)![0]).toBe(fixture.turns);
    expect(firstMover(turns[1][1])).toBe("Their Tauros moved first (speed)");
  });
});
