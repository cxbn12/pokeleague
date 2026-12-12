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
    # Locks the user into the move for 2-3 turns, then confuses it; we would treat it as a free
    # 120-power hit every turn (seen in the battle demo: Outrage used into Fairy types)
    **dict.fromkeys(["outrage", "thrash", "petal-dance", "raging-fury"],
                    "locks the user in for 2-3 turns, then confuses it"),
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
    **dict.fromkeys(["gigaton-hammer", "blood-moon"], "cannot be used twice in a row"),
    # Damage uses a different stat than our formula assumes
    "body-press": "uses the user's Defense instead of Attack",
    "foul-play": "uses the target's Attack",
    **dict.fromkeys(["rage-fist", "last-respects", "stored-power"], "power depends on battle history"),
}


# Abilities that only hurt their holder in ways our engine does not simulate. The recommender
# never picks them (another of the Pokémon's abilities is used, or the Pokémon is skipped when it
# has no other). They stay legal for manual teams and opponents. Listed in the README.
HARMFUL_ABILITIES: dict[str, str] = {
    "truant": "acts only every other turn",
    "slow-start": "halves Attack and Speed for the first five turns",
    "defeatist": "halves Attack and Sp. Atk below half HP",
    "stall": "always moves last",
    "normalize": "turns every move Normal-type",
}


# Recoil: the user loses this share of the damage it dealt (rounded, at least 1), as in the games.
RECOIL: dict[str, tuple[int, int]] = {
    **dict.fromkeys(["double-edge", "brave-bird", "flare-blitz", "wood-hammer", "volt-tackle",
                     "wave-crash"], (1, 3)),
    **dict.fromkeys(["take-down", "submission", "wild-charge", "head-charge"], (1, 4)),
    **dict.fromkeys(["head-smash", "light-of-ruin"], (1, 2)),
}

# Guaranteed stat drops on the user after a hit (chance-based side effects are not modelled).
SELF_DROPS: dict[str, dict[str, int]] = {
    **dict.fromkeys(["draco-meteor", "overheat", "leaf-storm", "psycho-boost", "fleur-cannon"], {"spa": -2}),
    "make-it-rain": {"spa": -1},
    **dict.fromkeys(["close-combat", "dragon-ascent", "headlong-rush", "armor-cannon"], {"def": -1, "spd": -1}),
    "superpower": {"atk": -1, "def": -1},
    **dict.fromkeys(["hammer-arm", "ice-hammer"], {"spe": -1}),
    "spin-out": {"spe": -2},
    "v-create": {"def": -1, "spd": -1, "spe": -1},
    **dict.fromkeys(["clanging-scales", "hyperspace-fury"], {"def": -1}),
}
