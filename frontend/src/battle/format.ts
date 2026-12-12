// Battle events -> readable lines; mirrors backend/scripts/battle_demo.py so the app and the
// CLI tell the same story about the same seeded battle.
import type { BattleEvent } from "../api/client";
import { prettyName } from "../components/badges";

const STAT_NAMES: Record<string, string> = { atk: "Attack", def: "Defense", spa: "Sp. Atk", spd: "Sp. Def", spe: "Speed" };
export const who = (side?: string | null) => (side === "p1" ? "Our" : side === "p2" ? "Their" : "");
const name = (n?: string | null) => prettyName(n ?? "");

/** One line per event; null for MOVE events (the DAMAGE/MISS/IMMUNE line names the move). */
export function formatEvent(e: BattleEvent): string | null {
  const a = `${who(e.side)} ${name(e.actor)}`.trim();
  const t = name(e.target);
  const m = name(e.move);
  switch (e.kind) {
    case "SEND_OUT":
      return `${e.side === "p1" ? "We send" : "They send"} out ${name(e.actor)} (${e.hp_after}/${e.max_hp} HP)`;
    case "MOVE":
      return null;
    case "MISS":
      return `${a}'s ${m} missed ${t}`;
    case "IMMUNE":
      return `${a}'s ${m} had no effect on ${t} (${(e.detail ?? "").replace(":", " ")})`;
    case "DAMAGE": {
      if (e.detail === "recoil") return `${a} is hurt by recoil: ${e.damage} (${e.hp_after}/${e.max_hp} HP left)`;
      const eff =
        e.effectiveness == null || e.effectiveness === 1
          ? ""
          : e.effectiveness > 1
            ? " — super effective"
            : " — not very effective";
      const crit = e.detail === "crit" ? " — critical hit" : "";
      return `${a}'s ${m} hits ${t} for ${e.damage}${eff}${crit} (${e.hp_after}/${e.max_hp} HP left)`;
    }
    case "STAT": {
      const [change, cause = ""] = (e.detail ?? "").split("; ability:");
      const [stat, delta = ""] = change.split(":");
      if (delta === "blocked") return `${a}'s ${name(cause)} blocks ${t}'s Intimidate`;
      const [by, now] = delta.split(" -> "); // "-1 -> -2": changed by -1, now at stage -2
      const why = cause ? `${name(cause)} from ${t}` : m;
      return `${a}'s ${STAT_NAMES[stat] ?? stat} ${by}${now !== undefined && now !== by ? ` (now ${now})` : ""} — ${why}`;
    }
    case "FAINT": {
      const [, attacker, move] = /^by (\S+) (\S+)$/.exec(e.detail ?? "") ?? [];
      return attacker ? `${a} fainted (${name(move)} from ${name(attacker)})` : `${a} fainted`;
    }
    case "TURN_CAP":
      return `Battle ended early: ${e.detail}`;
    case "WIN":
      return e.side == null ? "Draw" : e.side === "p1" ? "We win" : "They win";
  }
}

/** Events grouped by turn (0 = before turn 1), in order. */
export function byTurn(events: BattleEvent[]): [number, BattleEvent[]][] {
  const out: [number, BattleEvent[]][] = [];
  for (const e of events) {
    const last = out.at(-1);
    if (last && last[0] === e.turn) last[1].push(e);
    else out.push([e.turn, [e]]);
  }
  return out;
}

/** Who moved first on a turn and why, from the first MOVE event's detail ("first:speed"). */
export function firstMover(events: BattleEvent[]): string | null {
  const first = events.find((e) => e.kind === "MOVE" && e.detail?.startsWith("first:"));
  if (!first) return null;
  return `${who(first.side)} ${name(first.actor)} moved first (${first.detail!.slice(6)})`;
}
