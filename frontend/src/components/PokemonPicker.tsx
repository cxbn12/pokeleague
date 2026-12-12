import { useState } from "react";
import { api } from "../api/client";
import { useApi, useDebounced } from "../api/useApi";
import { TypeBadges, prettyName } from "./badges";

/** Inline search for filling a team slot. Eligible-only by default (it's a team for this
 *  season); turning that off lets a user see why a favourite is not allowed. */
export function PokemonPicker({ seasonId, onPick, onCancel, exclude, title, error }: {
  seasonId: string;
  onPick: (name: string) => void;
  onCancel: () => void;
  exclude: string[];
  title: string;
  error?: string;
}) {
  const [q, setQ] = useState("");
  const [eligibleOnly, setEligibleOnly] = useState(true);
  const key = useDebounced(`${q}|${eligibleOnly}|${seasonId}`, 200);
  const results = useApi(
    (s) => api.search({ q, season: seasonId, eligible: eligibleOnly || undefined, limit: 8, sort: q ? "relevance" : "bst" }, s),
    key,
  );
  return (
    <div className="picker panel">
      <div className="row">
        <h2>{title}</h2>
        <button type="button" className="link" onClick={onCancel}>Cancel</button>
      </div>
      <input type="search" className="search-box" placeholder="Name, e.g. dugtrio" aria-label="Find a Pokémon to add"
        value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
      <label className="switch small">
        <input type="checkbox" checked={eligibleOnly} onChange={(e) => setEligibleOnly(e.target.checked)} />
        <span>Only eligible in {seasonId}</span>
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <ul className="pick-list">
        {results.data?.items.map((p) => {
          const taken = exclude.includes(p.name);
          return (
            <li key={p.name}>
              <button type="button" onClick={() => onPick(p.name)} disabled={taken}>
                <strong>{prettyName(p.name)}</strong>
                <TypeBadges types={p.types} />
                <span className="muted small">
                  BST {p.bst} · Spe {p.stats.spe}
                  {taken ? " · on your team" : !p.eligible ? ` · ${p.ineligible_reasons[0]}` : ""}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
