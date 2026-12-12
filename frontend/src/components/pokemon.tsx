import { useState } from "react";
import { Link } from "react-router-dom";
import type { PokemonDetail, Schemas } from "../api/client";
import { EligibilityBadge, TypeBadges, prettyName } from "./badges";

type Stats = Schemas["Stats"];
type Move = Schemas["MoveInfo"];
type Related = Schemas["RelatedPokemon"];

export const STAT_ROWS: { key: keyof Stats; label: string }[] = [
  { key: "hp", label: "HP" },
  { key: "atk", label: "Attack" },
  { key: "def", label: "Defense" },
  { key: "spa", label: "Sp. Atk" },
  { key: "spd", label: "Sp. Def" },
  { key: "spe", label: "Speed" },
];
const STAT_MAX = 200; // bars are full at 200; the few higher values are capped visually

/** Bar colour by value: low, mid, high (same thresholds for every stat). */
export function statTier(value: number): "low" | "mid" | "high" {
  return value < 60 ? "low" : value < 100 ? "mid" : "high";
}

export function StatBars({ stats, bst }: { stats: Stats; bst: number }) {
  return (
    <dl className="stats">
      {STAT_ROWS.map(({ key, label }) => {
        const v = stats[key];
        return (
          <div key={key} className="stat">
            <dt>{label}</dt>
            <dd>
              <span className="stat-num">{v}</span>
              <span className="bar" aria-hidden="true">
                <span className={`fill ${statTier(v)}`} style={{ width: `${Math.min(100, (v / STAT_MAX) * 100)}%` }} />
              </span>
            </dd>
          </div>
        );
      })}
      <div className="stat total">
        <dt>BST</dt>
        <dd>
          <span className="stat-num">{bst}</span>
        </dd>
      </div>
    </dl>
  );
}

/** "×4", "×2", "×½", "×¼", "×0" */
export function multiplierLabel(x: number): string {
  if (x === 0) return "×0";
  if (x === 0.5) return "×½";
  if (x === 0.25) return "×¼";
  return `×${x}`;
}

export function Matchups({ weaknesses, resistances }: Pick<PokemonDetail, "weaknesses" | "resistances">) {
  const group = (m: Record<string, number>) =>
    Object.entries(m).sort((a, b) => Math.abs(Math.log2(b[1] || 1 / 16)) - Math.abs(Math.log2(a[1] || 1 / 16)));
  const row = (title: string, items: [string, number][]) => (
    <div className="matchup">
      <h3>{title}</h3>
      {items.length === 0 ? (
        <span className="muted">none</span>
      ) : (
        <ul className="types wrap">
          {items.map(([t, x]) => (
            <li key={t} className={`type type-${t}`}>
              {t} {multiplierLabel(x)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
  return (
    <>
      {row("Weak to", group(weaknesses))}
      {row("Resists", group(resistances))}
    </>
  );
}

const MOVES_SHOWN = 12;

export function MoveList({ moves, version }: { moves: Move[]; version: string }) {
  const [damagingOnly, setDamagingOnly] = useState(true);
  const [all, setAll] = useState(false);
  const list = damagingOnly ? moves.filter((m) => m.damage_class !== "status") : moves;
  const shown = all ? list : list.slice(0, MOVES_SHOWN);
  return (
    <>
      <div className="row">
        <span className="muted">
          {list.length} moves in {prettyName(version)}
        </span>
        <label className="switch small">
          <input type="checkbox" checked={damagingOnly} onChange={(e) => setDamagingOnly(e.target.checked)} />
          <span>Damaging only</span>
        </label>
      </div>
      <table className="moves">
        <thead>
          <tr>
            <th>Move</th>
            <th>Type</th>
            <th title="Power">Pow</th>
            <th title="Accuracy">Acc</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((m) => (
            <tr key={m.name} className={m.banned ? "banned" : undefined}>
              <td>
                {prettyName(m.name)}
                <span className="muted small">
                  {" "}
                  {m.damage_class}
                  {m.priority > 0 && ` · +${m.priority} priority`}
                  {m.banned && " · banned"}
                </span>
              </td>
              <td>
                <span className={`type type-${m.type}`}>{m.type}</span>
              </td>
              <td>{m.power ?? "–"}</td>
              <td>{m.accuracy ?? "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {list.length > MOVES_SHOWN && (
        <button type="button" className="more" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${list.length}`}
        </button>
      )}
    </>
  );
}

export const MODIFIERS: { value: string; label: string }[] = [
  { value: "faster", label: "faster" },
  { value: "bulkier", label: "bulkier" },
  { value: "stronger", label: "hits harder" },
  { value: "lower_bst", label: "lower BST" },
  { value: "different_type", label: "different type" },
  { value: "eligible", label: "eligible" },
];

/** `search` keeps the page's "but…" chips, so "faster" can be followed from one Pokémon to the next. */
export function RelatedCard({ p, source, season, search = "" }: { p: Related; source: Stats; season: string; search?: string }) {
  const dSpe = p.stats.spe - source.spe;
  return (
    <li>
      <Link to={`/pokemon/${p.name}${search}`} className="card">
        <div className="card-top">
          <strong>{prettyName(p.name)}</strong>
          <TypeBadges types={p.types} />
        </div>
        <p className="reason">{p.reason}</p>
        <div className="card-stats">
          <span>
            Speed <strong>{p.stats.spe}</strong>
            {dSpe !== 0 && <span className={dSpe > 0 ? "up" : "down"}> ({dSpe > 0 ? "+" : ""}{dSpe})</span>}
          </span>
          <span>
            BST <strong>{p.bst}</strong>
          </span>
          <span title="0.5 × type overlap + 0.5 × stat-shape similarity">
            match <strong>{Math.round(p.score * 100)}%</strong>
          </span>
        </div>
        <div className="card-stats">
          <EligibilityBadge eligible={p.eligible} reasons={p.ineligible_reasons} season={season} />
        </div>
      </Link>
    </li>
  );
}
