// Play PokeLeague teams in the Pokemon Showdown engine (@pkmn/sim), offline.
//
//   node showdown_eval.mjs < input.json > output.json
//
// input:  {format: {level, ivs, evs}, games, seed_base,
//          teams: {name: [{slot, pokemon, ability, moves}]}, opponents: [{name, team}]}
// output: {sim_version, results: {team: {opponent: {wins, draws, losses, turns, capped}}},
//          name_fixes: {...}, unknown: [...]}
//
// Both sides use the same move chooser as our engine's greedy policy (backend/app/battle/policy.py):
// a certain KO first (preferring priority), otherwise the highest expected damage capped at the
// target's HP and weighted by accuracy. After a faint, the next healthy Pokemon in team order comes
// in; no voluntary switching. So the gap to our engine measures mechanics, not bot behaviour.
// Showdown runs everything else: abilities, items (none here), status, secondary effects,
// multi-turn moves, Outrage lock-in, crits, etc.
// Level 50, IVs 31, EVs 0, a neutral nature (Hardy), no items, format gen9customgame.
// Battles past 300 turns are decided like ours: higher remaining HP share wins.

import {Battle, Dex, Teams, toID} from '@pkmn/sim';

const TURN_CAP = 300;
const ABILITY_IMMUNITIES = {
  levitate: 'Ground', eartheater: 'Ground', flashfire: 'Fire', wellbakedbody: 'Fire',
  waterabsorb: 'Water', stormdrain: 'Water', dryskin: 'Water', voltabsorb: 'Electric',
  lightningrod: 'Electric', motordrive: 'Electric', sapsipper: 'Grass',
};

const nameFixes = {};
const unknown = new Set();

// PokeAPI names -> Showdown names. Most map directly through toID; some PokeAPI default forms
// carry a suffix Showdown omits (basculegion-male, squawkabilly-green-plumage).
function lookup(table, name, kind) {
  let id = name;
  for (;;) {
    const entry = table.get(id);
    if (entry && entry.exists) {
      if (id !== name) nameFixes[name] = entry.name;
      return entry.name;
    }
    const cut = id.lastIndexOf('-');
    if (cut < 0) break;
    id = id.slice(0, cut);
  }
  unknown.add(`${kind}:${name}`);
  return name;
}

function packTeam(entries, fmt) {
  const stat = v => ({hp: v, atk: v, def: v, spa: v, spd: v, spe: v});
  return Teams.pack([...entries].sort((a, b) => a.slot - b.slot).map(e => {
    const species = lookup(Dex.species, e.pokemon, 'species');
    return {
      name: species, species, item: '', gender: '', level: fmt.level, nature: 'Hardy',
      ability: e.ability ? lookup(Dex.abilities, e.ability, 'ability') : '',
      moves: e.moves.map(m => lookup(Dex.moves, m, 'move')),
      evs: stat(fmt.evs), ivs: stat(fmt.ivs),
    };
  }));
}

function score(battle, attacker, target, move, i) {
  const md = battle.dex.moves.get(move.id);
  const accuracy = md.accuracy === true ? 1 : md.accuracy / 100;
  let hi = 0;
  if (md.category !== 'Status' && battle.dex.getImmunity(md, target) &&
      ABILITY_IMMUNITIES[target.getAbility().id] !== md.type) {
    if (md.damage === 'level') hi = attacker.level;
    else if (typeof md.damage === 'number') hi = md.damage;
    else {
      const bp = md.basePower || 60;  // variable-power moves: a rough middle value
      const physical = md.category === 'Physical';
      // unmodified = stat stages applied, ability/item modifiers skipped (they need a live move)
      const a = attacker.getStat(physical ? 'atk' : 'spa', false, true);
      const d = target.getStat(physical ? 'def' : 'spd', false, true);
      const base = Math.floor(Math.floor(Math.floor(2 * attacker.level / 5 + 2) * bp * a / d) / 50) + 2;
      const stab = attacker.hasType(md.type) ? 1.5 : 1;
      hi = base * stab * 2 ** battle.dex.getEffectiveness(md, target);
    }
  }
  const lo = md.damage ? hi : hi * 0.85;
  const sure = lo >= target.hp && accuracy >= 1 && hi > 0;
  const expected = Math.min((lo + hi) / 2, target.hp) * accuracy;
  return [sure ? 1 : 0, sure ? md.priority : 0, expected, md.priority, -i];
}

function better(a, b) {
  for (let k = 0; k < a.length; k++) if (a[k] !== b[k]) return a[k] > b[k];
  return false;
}

function chooseMove(battle, side) {
  const req = side.activeRequest.active[0];
  const me = side.active[0];
  const foe = side.foe.active[0];
  let best = null;
  let bestKey = null;
  req.moves.forEach((m, i) => {
    if (m.disabled || m.pp === 0) return;
    const key = score(battle, me, foe, m, i);
    if (best === null || better(key, bestKey)) { best = i + 1; bestKey = key; }
  });
  return best === null ? 'move 1' : `move ${best}`;  // no usable move: Showdown uses Struggle
}

function chooseSwitch(side, order) {
  const next = order.find(p => !p.fainted && !p.isActive);
  return next ? `switch ${side.pokemon.indexOf(next) + 1}` : 'pass';
}

function hpShare(side) {
  let hp = 0, max = 0;
  for (const p of side.pokemon) { hp += Math.max(p.hp, 0); max += p.maxhp; }
  return hp / max;
}

export function play(team1, team2, seed, keepLog = false) {
  const battle = new Battle({formatid: 'gen9customgame', seed});
  battle.setPlayer('p1', {name: 'p1', team: team1});
  battle.setPlayer('p2', {name: 'p2', team: team2});
  const order = {};
  for (let guard = 0; !battle.ended && guard < 5000; guard++) {
    if (battle.turn > TURN_CAP) break;
    for (const side of [battle.p1, battle.p2]) {
      const state = side.requestState;
      if (state === 'teampreview') {
        battle.choose(side.id, `team ${side.pokemon.map((_, i) => i + 1).join('')}`);
        order[side.id] = [...side.pokemon];
      } else if (state === 'move') {
        if (!battle.choose(side.id, chooseMove(battle, side))) battle.choose(side.id, 'default');
      } else if (state === 'switch') {
        if (!battle.choose(side.id, chooseSwitch(side, order[side.id] ?? side.pokemon))) battle.choose(side.id, 'default');
      }
    }
    if (!battle.ended && battle.allChoicesDone()) battle.commitChoices();
  }
  if (battle.ended) {
    const w = battle.winner === 'p1' ? 'p1' : battle.winner === 'p2' ? 'p2' : null;
    return {winner: w, turns: battle.turn, capped: false, log: keepLog ? battle.log : undefined};
  }
  if (battle.turn <= TURN_CAP) throw new Error(`battle stalled at turn ${battle.turn} (seed ${seed})`);
  const h1 = hpShare(battle.p1), h2 = hpShare(battle.p2);
  return {winner: h1 > h2 ? 'p1' : h2 > h1 ? 'p2' : null, turns: battle.turn, capped: true};
}

async function main() {
  let raw = '';
  for await (const chunk of process.stdin) raw += chunk;
  const input = JSON.parse(raw);
  const packedOpp = input.opponents.map(o => ({name: o.name, team: packTeam(o.team, input.format)}));
  const results = {};
  for (const [name, entries] of Object.entries(input.teams)) {
    const ours = packTeam(entries, input.format);
    results[name] = {};
    packedOpp.forEach((opp, j) => {
      const r = {wins: 0, draws: 0, losses: 0, turns: 0, capped: 0};
      for (let g = 0; g < input.games; g++) {
        const out = play(ours, opp.team, [input.seed_base + j, g, 7, 11]);
        if (out.winner === 'p1') r.wins++; else if (out.winner === null) r.draws++; else r.losses++;
        r.turns += out.turns;
        r.capped += out.capped ? 1 : 0;
      }
      r.turns = Math.round(r.turns / input.games * 10) / 10;
      results[name][opp.name] = r;
    });
  }
  const version = JSON.parse(await (await import('node:fs/promises'))
    .readFile(new URL('./node_modules/@pkmn/sim/package.json', import.meta.url), 'utf8')).version;
  process.stdout.write(JSON.stringify({sim_version: version, results, name_fixes: nameFixes,
                                       unknown: [...unknown]}, null, 1) + '\n');
}

if (import.meta.url === `file://${process.argv[1]}`) main();
export {packTeam};
