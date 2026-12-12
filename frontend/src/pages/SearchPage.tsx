import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, slug, type PokemonSummary, type SearchQuery } from "../api/client";
import { useApi, useDebounced } from "../api/useApi";
import { EligibilityBadge, TypeBadges, prettyName } from "../components/badges";

const PAGE = 30;
const MAX_TYPES = 2;
const SORTS: { value: NonNullable<SearchQuery["sort"]>; label: string }[] = [
  { value: "relevance", label: "Best match" },
  { value: "speed", label: "Fastest" },
  { value: "bst", label: "Highest BST" },
  { value: "name", label: "Name" },
];

/** URL params -> API query. Everything the page shows is in the URL, so a search can be
 *  shared and the back button returns to it. */
export function queryFromParams(p: URLSearchParams): SearchQuery {
  const num = (k: string) => (p.get(k) ? Number(p.get(k)) : undefined);
  return {
    q: p.get("q") ?? undefined,
    type: p.getAll("type"),
    min_speed: num("min_speed"),
    bst_min: num("bst_min"),
    bst_max: num("bst_max"),
    eligible: p.get("eligible") === "1" ? true : undefined,
    move: p.get("move") ? slug(p.get("move")!) : undefined,
    ability: p.get("ability") ? slug(p.get("ability")!) : undefined,
    sort: (p.get("sort") as SearchQuery["sort"]) ?? undefined,
    limit: num("limit") ?? PAGE,
  };
}

export default function SearchPage() {
  const [params, setParams] = useSearchParams();
  const types = useApi((s) => api.types(s), "types");
  const health = useApi((s) => api.health(s), "health");

  // the text boxes update the URL at once but only query the API after a pause
  const debouncedKey = useDebounced(params.toString(), 250);
  const query = queryFromParams(new URLSearchParams(debouncedKey));
  const results = useApi((s) => api.search(query, s), debouncedKey);

  const season = (health.data?.current_season ?? "s1").toUpperCase();
  const selected = params.getAll("type");
  const minSpeed = Number(params.get("min_speed") ?? 0);
  // open the advanced section on load if a shared link uses it; after that the user decides
  const [advancedOpen, setAdvancedOpen] = useState(() =>
    ["move", "ability", "bst_min", "bst_max"].some((k) => params.get(k)),
  );

  function update(changes: Record<string, string | string[] | null>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      next.delete(k);
      for (const item of Array.isArray(v) ? v : v ? [v] : []) next.append(k, item);
    }
    if (!("limit" in changes)) next.delete("limit"); // a new search starts at the first page
    setParams(next, { replace: true });
  }

  function toggleType(t: string) {
    const on = selected.includes(t);
    const next = on ? selected.filter((x) => x !== t) : [...selected, t].slice(-MAX_TYPES);
    update({ type: next });
  }

  const data = results.data;
  return (
    <section className="search">
      <header className="search-head">
        <h1>Find Pokémon</h1>
        <input
          type="search"
          className="search-box"
          placeholder="Name, e.g. gar"
          aria-label="Search by name"
          value={params.get("q") ?? ""}
          onChange={(e) => update({ q: e.target.value })}
        />
      </header>

      <div className="filters">
        <fieldset className="chips" aria-label="Types">
          <legend>
            Type <span className="muted">(up to {MAX_TYPES})</span>
          </legend>
          {(types.data ?? []).map((t) => (
            <button
              key={t}
              type="button"
              className={`chip type-${t}${selected.includes(t) ? " on" : ""}`}
              aria-pressed={selected.includes(t)}
              onClick={() => toggleType(t)}
            >
              {t}
            </button>
          ))}
        </fieldset>

        <label className="field">
          <span>
            Min Speed <strong>{minSpeed > 0 ? minSpeed : "any"}</strong>
          </span>
          <input
            type="range"
            min={0}
            max={200}
            step={5}
            value={minSpeed}
            aria-label="Minimum Speed"
            onChange={(e) => update({ min_speed: e.target.value === "0" ? null : e.target.value })}
          />
        </label>

        <div className="row">
          <label className="switch">
            <input
              type="checkbox"
              checked={params.get("eligible") === "1"}
              onChange={(e) => update({ eligible: e.target.checked ? "1" : null })}
            />
            <span>Only eligible in {season}</span>
          </label>
          <select
            aria-label="Sort"
            value={params.get("sort") ?? "relevance"}
            onChange={(e) => update({ sort: e.target.value === "relevance" ? null : e.target.value })}
          >
            {SORTS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </div>

        <details
          className="advanced"
          open={advancedOpen}
          onToggle={(e) => setAdvancedOpen((e.target as HTMLDetailsElement).open)}
        >
          <summary>Advanced</summary>
          <label className="field">
            <span>Learns move</span>
            <input
              placeholder="e.g. Earthquake"
              value={params.get("move") ?? ""}
              onChange={(e) => update({ move: e.target.value })}
            />
          </label>
          <label className="field">
            <span>Has ability</span>
            <input
              placeholder="e.g. Intimidate"
              value={params.get("ability") ?? ""}
              onChange={(e) => update({ ability: e.target.value })}
            />
          </label>
          <div className="row">
            <label className="field">
              <span>BST from</span>
              <input
                type="number"
                inputMode="numeric"
                min={0}
                value={params.get("bst_min") ?? ""}
                onChange={(e) => update({ bst_min: e.target.value })}
              />
            </label>
            <label className="field">
              <span>to</span>
              <input
                type="number"
                inputMode="numeric"
                min={0}
                value={params.get("bst_max") ?? ""}
                onChange={(e) => update({ bst_max: e.target.value })}
              />
            </label>
          </div>
        </details>
      </div>

      <div className="search-results">
        {results.error && (
          <p className="error" role="alert">
            {results.error.message}
          </p>
        )}
        <p className="count" aria-live="polite">
          {data ? `${data.total} Pokémon` : "Searching…"}
          {results.loading && data && <span className="muted"> · updating</span>}
        </p>
        <ul className="results">
          {data?.items.map((p) => (
            <ResultCard key={p.name} p={p} season={season} />
          ))}
        </ul>
        {data && data.items.length < data.total && (
          <button
            type="button"
            className="more"
            onClick={() => update({ limit: String(Math.min((query.limit ?? PAGE) + PAGE, 200)) })}
            disabled={(query.limit ?? PAGE) >= 200}
          >
            Show more
          </button>
        )}
      </div>
    </section>
  );
}

function ResultCard({ p, season }: { p: PokemonSummary; season: string }) {
  return (
    <li>
      <Link to={`/pokemon/${p.name}`} className="card">
        <div className="card-top">
          <strong>{prettyName(p.name)}</strong>
          <TypeBadges types={p.types} />
        </div>
        <div className="card-stats">
          <span>
            Speed <strong>{p.stats.spe}</strong>
          </span>
          <span>
            BST <strong>{p.bst}</strong>
          </span>
          <EligibilityBadge eligible={p.eligible} reasons={p.ineligible_reasons} season={season} />
        </div>
      </Link>
    </li>
  );
}
