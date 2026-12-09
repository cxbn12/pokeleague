"""Moves our simplified simulator cannot represent faithfully.

The simulator models a move as type + power + accuracy + priority + damage class. Moves whose
value depends on something else (a recharge turn, a charge turn, fainting the user, a condition
that often makes them fail) would be overrated by it, so the recommender never selects them.
Moves with no fixed power (Seismic Toss, Low Kick, OHKO moves, ...) are skipped separately because
`power` is NULL in PokeAPI.

They stay legal: a trainer may still pick them manually, and the validator accepts them.
Listed in the README under "mechanics we do not model".
"""

UNMODELED_MOVES: dict[str, str] = {
    # User must recharge next turn
    **dict.fromkeys(["hyper-beam", "giga-impact", "blast-burn", "frenzy-plant", "hydro-cannon",
                     "rock-wrecker", "roar-of-time", "prismatic-laser", "eternabeam", "meteor-assault"],
                    "recharge turn not modelled"),
    # Charge or semi-invulnerable turn first
    **dict.fromkeys(["solar-beam", "solar-blade", "sky-attack", "skull-bash", "razor-wind", "meteor-beam",
                     "electro-shot", "freeze-shock", "ice-burn", "fly", "dig", "dive", "bounce",
                     "phantom-force", "shadow-force", "sky-drop"],
                    "two-turn move not modelled"),
    # User faints or loses half its HP
    **dict.fromkeys(["explosion", "self-destruct", "misty-explosion", "mind-blown", "chloroblast",
                     "steel-beam"],
                    "self-KO or 50% HP cost not modelled"),
    # Only works under a condition we do not track
    **dict.fromkeys(["fake-out", "first-impression"], "only works on the first turn out"),
    "dream-eater": "target must be asleep",
    "snore": "user must be asleep",
    "focus-punch": "fails if the user is hit first",
    "shell-trap": "only works if hit by a physical move",
    "belch": "requires having eaten a berry",
    "last-resort": "requires using every other move first",
    "synchronoise": "only hits targets sharing a type",
    "spit-up": "requires Stockpile",
    "poltergeist": "fails if the target holds no item",
    "burn-up": "user loses its Fire type",
    "double-shock": "user loses its Electric type",
    **dict.fromkeys(["future-sight", "doom-desire"], "damage lands two turns later"),
    **dict.fromkeys(["eruption", "water-spout", "dragon-energy"], "power falls with the user's HP"),
    **dict.fromkeys(["dynamax-cannon"], "Dynamax-only behaviour"),
    "hidden-power": "type depends on IVs",
    **dict.fromkeys(["rage-fist", "last-respects", "stored-power"], "power depends on battle history"),
}
