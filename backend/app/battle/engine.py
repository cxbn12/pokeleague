"""Seeded 6v6 singles turn engine.

One active Pokémon per side. Each turn both sides pick a move (via a policy), then:
  order:     higher priority first, then higher Speed, then a seeded coin flip;
  accuracy:  moves with accuracy None always hit, others hit if 1..100 roll <= accuracy;
  damage:    damage.roll_damage (crit chance, 85-100 roll, STAB, type, ability immunities);
  KO:        a fainted Pokémon does not act later that turn; at end of turn its side sends in
             the next healthy slot in team order (no voluntary switching);
  end:       a side with no healthy Pokémon loses; after TURN_CAP turns the side with more
             remaining HP (as a share of the team's max HP) wins, equal shares draw. If neither
             active Pokémon can damage the other (e.g. Normal-only vs Ghost), the battle is
             decided the same way at once ("stalemate"), instead of running out the cap.

Recoil moves (Double-Edge, Brave Bird, ...) cost the user a share of the damage dealt, and
moves with a guaranteed self stat drop (Draco Meteor, Close Combat, ...) lower the user's stat
stages; stages change damage and turn order, and a critical hit ignores the attacker's drops.
A Pokémon with no usable damaging move uses Struggle (typeless, 50 power, never misses,
recoil of 1/4 of its max HP), as in the games.
Intimidate (and the abilities that block, reflect or answer it) acts on entry; see
abilities.py. Not modelled: switching, status conditions, chance-based stat changes, PP, items,
weather, other abilities.

All randomness comes from one random.Random(seed), drawn in a fixed order, so the same teams,
policies and seed always give the same events.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping

from app.battle import abilities as ab
from app.battle.damage import MAX_ROLL, MIN_ROLL, Side, calc, is_immune
from app.battle.events import BattleResult, Event, SideId
from app.battle.moves import RECOIL, SELF_DROPS
from app.battle.stats import Stats, apply_stages, battle_stats
from app.rules.config import BattleFormat
from app.rules.dex import Dex, Mon, Move

ENGINE_VERSION = "0.4.0"  # 0.4.0: Intimidate; 0.3.0: recoil and self stat drops; 0.2.0: order reason, immune type
TURN_CAP = 300
CRIT_CHANCE = 1 / 24
STRUGGLE = Move(id=0, name="struggle", type="typeless", power=50, accuracy=None, priority=0,
                damage_class="physical", pp=None)


@dataclass
class Battler:
    side: SideId
    slot: int
    mon: Mon
    ability: str | None
    moves: tuple[Move, ...]
    stats: Stats                                   # level-adjusted, before stat stages
    hp: int = field(init=False)
    stages: dict[str, int] = field(default_factory=dict)   # atk/def/spa/spd/spe, -6..+6

    def __post_init__(self) -> None:
        self.hp = self.stats.hp

    @property
    def current(self) -> Stats:
        """Stats with stat stages applied: what damage and turn order use."""
        return apply_stages(self.stats, self.stages)

    @property
    def name(self) -> str:
        return self.mon.name

    @property
    def fainted(self) -> bool:
        return self.hp <= 0

    @property
    def view(self) -> Side:
        return Side(self.mon.types, self.current, self.ability)

    @property
    def attacks(self) -> tuple[Move, ...]:
        """Moves that deal damage. Status moves do nothing in this engine."""
        usable = tuple(m for m in self.moves if m.is_damaging and m.power)
        return usable or (STRUGGLE,)


@dataclass(frozen=True)
class BattleContext:
    level: int
    chart: Mapping[str, Mapping[str, float]]
    turn: int


# policy(me, foe, ctx, rng) -> the move to use; must return one of me.attacks.
Policy = Callable[[Battler, Battler, BattleContext, random.Random], Move]


def first_attack(me: Battler, foe: Battler, ctx: BattleContext, rng: random.Random) -> Move:
    """Simplest policy: the first damaging move in the listed order."""
    return me.attacks[0]


def build_team(side: SideId, entries: Iterable[Mapping], dex: Dex, fmt: BattleFormat) -> list[Battler]:
    """entries: team JSON members ({slot, pokemon, ability, moves}). Legality is the validator's
    job; the engine only needs known names, so opponents may use banned Pokémon."""
    team = []
    for i, e in enumerate(sorted(entries, key=lambda e: e.get("slot", 0)), start=1):
        mon = dex.mon(e["pokemon"])
        if mon is None:
            raise ValueError(f"{side} slot {i}: unknown Pokémon {e['pokemon']!r}")
        moves = []
        for name in e.get("moves", ()):
            if name not in dex.moves:
                raise ValueError(f"{side} slot {i}: unknown move {name!r}")
            moves.append(dex.moves[name])
        team.append(Battler(side, i, mon, e.get("ability"), tuple(moves), battle_stats(mon, fmt)))
    if not team:
        raise ValueError(f"{side}: empty team")
    return team


class Battle:
    def __init__(self, p1: list[Battler], p2: list[Battler], dex: Dex, fmt: BattleFormat, seed: int,
                 policies: tuple[Policy, Policy] | None = None,
                 turn_cap: int = TURN_CAP, crit_chance: float = CRIT_CHANCE):
        self.teams: dict[SideId, list[Battler]] = {"p1": p1, "p2": p2}
        self.active: dict[SideId, Battler] = {"p1": p1[0], "p2": p2[0]}
        if policies is None:
            from app.battle.policy import greedy  # policy imports this module
            policies = (greedy, greedy)
        self.policies: dict[SideId, Policy] = {"p1": policies[0], "p2": policies[1]}
        self.dex, self.fmt, self.seed = dex, fmt, seed
        self.rng = random.Random(seed)
        self.turn_cap, self.crit_chance = turn_cap, crit_chance
        self.turn = 0
        self.events: list[Event] = []

    # ------------------------------------------------------------------ helpers
    def _emit(self, kind, **kw) -> None:
        self.events.append(Event(turn=self.turn, kind=kind, **kw))

    def _send_out(self, b: Battler) -> None:
        self.active[b.side] = b
        self._emit("SEND_OUT", side=b.side, actor=b.name, hp_after=b.hp, max_hp=b.stats.hp,
                   detail=f"slot {b.slot}")

    @staticmethod
    def _foe(side: SideId) -> SideId:
        return "p2" if side == "p1" else "p1"

    def _hp_share(self, side: SideId) -> float:
        team = self.teams[side]
        return sum(max(b.hp, 0) for b in team) / sum(b.stats.hp for b in team)

    def _alive(self, side: SideId) -> bool:
        return any(not b.fainted for b in self.teams[side])

    # ------------------------------------------------------------------ turn steps
    def _order(self, chosen: dict[SideId, Move]) -> tuple[list[SideId], str]:
        """Action order and why: "priority", "speed" or "speed tie" (seeded coin flip)."""
        def key(s: SideId):
            return (chosen[s].priority, self.active[s].current.spe)
        k1, k2 = key("p1"), key("p2")
        if k1 == k2:
            return (["p1", "p2"] if self.rng.random() < 0.5 else ["p2", "p1"]), "speed tie"
        reason = "priority" if k1[0] != k2[0] else "speed"
        return (["p1", "p2"] if k1 > k2 else ["p2", "p1"]), reason

    def _use_move(self, side: SideId, move: Move, order: str | None = None) -> None:
        me, foe = self.active[side], self.active[self._foe(side)]
        self._emit("MOVE", side=side, actor=me.name, target=foe.name, move=move.name,
                   detail=f"first:{order}" if order else None)
        if move.accuracy is not None and self.rng.randint(1, 100) > move.accuracy:
            self._emit("MISS", side=side, actor=me.name, target=foe.name, move=move.name)
            return
        immune, by_ability = is_immune(move, foe.view, self.dex.type_chart)
        if immune:
            self._emit("IMMUNE", side=side, actor=me.name, target=foe.name, move=move.name,
                       effectiveness=0.0, detail=f"ability:{foe.ability}" if by_ability else
                       "type:" + next(t for t in foe.mon.types
                                      if self.dex.type_chart.get(move.type, {}).get(t, 1.0) == 0))
            return
        crit = self.crit_chance > 0 and self.rng.random() < self.crit_chance
        attacker = me.view
        if crit:  # a critical hit ignores the attacker's lowered Attack / Sp. Atk
            s = attacker.stats
            attacker = Side(me.mon.types, Stats(s.hp, max(s.atk, me.stats.atk), s.def_,
                                                max(s.spa, me.stats.spa), s.spd, s.spe), me.ability)
        hit = calc(move, attacker, foe.view, self.fmt.level, self.dex.type_chart,
                   roll=self.rng.randint(MIN_ROLL, MAX_ROLL), crit=crit)
        dealt = min(hit.damage, foe.hp)
        foe.hp -= dealt
        self._emit("DAMAGE", side=side, actor=me.name, target=foe.name, move=move.name, damage=dealt,
                   hp_after=foe.hp, max_hp=foe.stats.hp, effectiveness=hit.effectiveness,
                   detail="crit" if hit.crit else None)
        if foe.fainted:
            self._emit("FAINT", side=foe.side, actor=foe.name, detail=f"by {me.name} {move.name}")
        if move.name in RECOIL:
            num, den = RECOIL[move.name]
            self._recoil(me, side, move, max(1, int(dealt * num / den + 0.5)))
        for stat, change in SELF_DROPS.get(move.name, {}).items():
            self._change_stage(me, stat, change, move=move.name)
        if move is STRUGGLE:
            self._recoil(me, side, move, max(me.stats.hp // 4, 1))

    def _recoil(self, me: Battler, side: SideId, move: Move, amount: int) -> None:
        if me.fainted:
            return
        recoil = min(amount, me.hp)
        me.hp -= recoil
        self._emit("DAMAGE", side=side, actor=me.name, target=me.name, move=move.name,
                   damage=recoil, hp_after=me.hp, max_hp=me.stats.hp, detail="recoil")
        if me.fainted:
            self._emit("FAINT", side=side, actor=me.name, detail="recoil")

    def _change_stage(self, b: Battler, stat: str, change: int, *, move: str | None = None,
                      source: Battler | None = None, ability: str | None = None) -> bool:
        """Apply a stage change; emits STAT unless the stage is already at its limit."""
        before = b.stages.get(stat, 0)
        after = max(-6, min(6, before + change))
        if after == before:
            return False
        b.stages[stat] = after
        tail = f"; ability:{ability}" if ability else ""
        self._emit("STAT", side=b.side, actor=b.name, move=move,
                   target=source.name if source else None, detail=f"{stat}:{change:+d} -> {after:+d}{tail}")
        return True

    def _on_entry(self, entered: list[Battler]) -> None:
        """Entry abilities, fastest first (ties: p1 first). Only Intimidate is modelled."""
        for b in sorted(entered, key=lambda b: (-b.current.spe, b.side)):
            if b.fainted or b.ability != ab.INTIMIDATE:
                continue
            foe = self.active[self._foe(b.side)]
            if foe.fainted:
                continue
            if foe.ability in ab.INTIMIDATE_BLOCKERS:
                self._emit("STAT", side=foe.side, actor=foe.name, target=b.name,
                           detail=f"atk:blocked; ability:{foe.ability}")
            elif foe.ability == ab.INTIMIDATE_REFLECT:
                self._change_stage(b, "atk", -1, source=foe, ability=foe.ability)
            elif foe.ability == ab.INTIMIDATE_INVERT:
                self._change_stage(foe, "atk", +1, source=b, ability=foe.ability)
            elif self._change_stage(foe, "atk", -1, source=b, ability=ab.INTIMIDATE) and foe.ability in ab.AFTER_DROP:
                stat, change = ab.AFTER_DROP[foe.ability]
                self._change_stage(foe, stat, change, source=b, ability=foe.ability)

    def _replace_fainted(self) -> None:
        entered = []
        for side in ("p1", "p2"):
            if self.active[side].fainted:
                nxt = next((b for b in self.teams[side] if not b.fainted), None)
                if nxt:
                    self._send_out(nxt)
                    entered.append(nxt)
        self._on_entry(entered)

    def _stalemate(self) -> bool:
        """Neither active Pokémon has any attack that can hurt the other: nothing can ever change
        (no switching, no status), so the battle would only run out the turn cap."""
        chart = self.dex.type_chart
        return all(
            all(is_immune(mv, self.active[self._foe(s)].view, chart)[0] for mv in self.active[s].attacks)
            for s in ("p1", "p2"))

    def _end_by_hp(self, reason: str) -> SideId | None:
        h1, h2 = self._hp_share("p1"), self._hp_share("p2")
        self._emit("TURN_CAP", detail=f"{reason}; hp_share p1={h1:.3f} p2={h2:.3f}")
        return "p1" if h1 > h2 else "p2" if h2 > h1 else None

    def _winner(self) -> tuple[bool, SideId | None]:
        a1, a2 = self._alive("p1"), self._alive("p2")
        if a1 and a2:
            return False, None
        return True, ("p1" if a1 else "p2" if a2 else None)

    # ------------------------------------------------------------------ run
    def run(self) -> BattleResult:
        self._send_out(self.active["p1"])
        self._send_out(self.active["p2"])
        self._on_entry([self.active["p1"], self.active["p2"]])
        winner: SideId | None = None
        while True:
            if self._stalemate():
                winner = self._end_by_hp("stalemate")
                break
            self.turn += 1
            ctx = BattleContext(self.fmt.level, self.dex.type_chart, self.turn)
            chosen: dict[SideId, Move] = {}
            for side in ("p1", "p2"):
                me, foe = self.active[side], self.active[self._foe(side)]
                move = self.policies[side](me, foe, ctx, self.rng)
                if move not in me.attacks:
                    raise ValueError(f"policy chose {move.name!r}, not an attack of {me.name}")
                chosen[side] = move
            order, reason = self._order(chosen)
            for i, side in enumerate(order):
                if self.active[side].fainted or self.active[self._foe(side)].fainted:
                    continue  # KO'd before acting, or its target already fainted this turn
                self._use_move(side, chosen[side], reason if i == 0 else None)
            done, winner = self._winner()
            if done:
                break
            self._replace_fainted()
            if self.turn >= self.turn_cap:
                winner = self._end_by_hp("turn cap")
                break
        self._emit("WIN", side=winner, detail=None if winner else "draw")
        return BattleResult(winner, self.turn, self.seed, ENGINE_VERSION, self.events,
                            team_sizes={s: len(t) for s, t in self.teams.items()})


def simulate(team1: Iterable[Mapping], team2: Iterable[Mapping], dex: Dex, fmt: BattleFormat, seed: int,
             policies: tuple[Policy, Policy] | None = None, **kw) -> BattleResult:
    """Run one battle. team1 is the trainer (p1), team2 the opponent (p2); slot 1 leads.
    Both sides use policy.greedy unless policies are given."""
    p1 = build_team("p1", team1, dex, fmt)
    p2 = build_team("p2", team2, dex, fmt)
    return Battle(p1, p2, dex, fmt, seed, policies, **kw).run()
