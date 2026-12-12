import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Recommendation, type Team, type Violation } from "../api/client";
import { useApi, useDebounced } from "../api/useApi";
import { TypeBadges, prettyName } from "../components/badges";
import { PokemonPicker } from "../components/PokemonPicker";
import { TEAM_SIZE, fromTeam, useTeam, type Member } from "../team/TeamContext";
import { useActiveSeason } from "../team/useActiveSeason";

const BUDGETS = [
  { s: 10, label: "Quick (10 s)" },
  { s: 60, label: "Thorough (60 s)" },
];

export function exportFileName(seasonLabel: string): string {
  const digits = seasonLabel.replace(/\D/g, "");
  return `season${digits || seasonLabel.toLowerCase()}-team.json`;
}

export default function TeamPage() {
  const { state, dispatch, putPokemon } = useTeam();
  const { seasons, seasonId, label, team } = useActiveSeason();

  // validate on every change (after a short pause), with the same validator as the export
  const key = useDebounced(JSON.stringify([seasonId, team]), 200);
  const validation = useApi(
    (s) => (state.members.length ? api.validate(JSON.parse(key)[1] as Team, seasonId, s) : Promise.resolve(null)),
    key,
  );
  const v = validation.data;
  const bySlot = (slot: number) => v?.violations.filter((x) => x.slot === slot) ?? [];
  const teamLevel = v?.violations.filter((x) => x.slot === null && x.code !== "TEAM_SIZE") ?? [];

  const [picking, setPicking] = useState<number | null>(null); // slot index being added/replaced
  const [pickError, setPickError] = useState<string>();

  async function pick(name: string) {
    if (picking === null) return;
    setPickError(undefined);
    try {
      await putPokemon(name, picking);
      setPicking(null);
    } catch (e) {
      setPickError((e as Error).message);
    }
  }

  return (
    <section className="team">
      <h1>Team builder</h1>

      <div className="team-grid">
        <div className="team-side">
          <label className="field">
            <span>Season rules</span>
            <select
              value={seasonId}
              onChange={(e) => dispatch({ type: "season", seasonId: e.target.value })}
              aria-label="Season rules"
            >
              {(seasons.data?.seasons ?? []).map((s) => (
                <option key={s.id} value={s.id} disabled={!!s.error}>
                  {s.id}
                  {s.id === seasons.data?.current ? " (current)" : ""}
                  {s.error ? " — invalid file" : ""}
                </option>
              ))}
            </select>
          </label>

          <CapBar v={v} count={state.members.length} loading={validation.loading} />
          {teamLevel.length > 0 && <Violations items={teamLevel} />}

          <Recommend seasonId={seasonId} onApply={(t) => dispatch({ type: "set", members: fromTeam(t) })} current={state.members} />
        </div>

        <ol className="slots">
          {state.members.map((m, i) => (
            <li key={`${i}-${m.pokemon}`}>
              <SlotCard
                index={i}
                member={m}
                seasonId={seasonId}
                violations={bySlot(i + 1)}
                last={i === state.members.length - 1}
                onReplace={() => setPicking(i)}
              />
              {picking === i && (
                <PokemonPicker seasonId={seasonId} onPick={pick} onCancel={() => setPicking(null)} error={pickError}
                  exclude={state.members.map((x) => x.pokemon)} title={`Replace ${prettyName(m.pokemon)}`} />
              )}
            </li>
          ))}
          {state.members.length < TEAM_SIZE && (
            <li>
              {picking === state.members.length ? (
                <PokemonPicker seasonId={seasonId} onPick={pick} onCancel={() => setPicking(null)} error={pickError}
                  exclude={state.members.map((x) => x.pokemon)} title={`Add to slot ${state.members.length + 1}`} />
              ) : (
                <button type="button" className="slot-empty" onClick={() => setPicking(state.members.length)}>
                  + Add Pokémon <span className="muted">(slot {state.members.length + 1} of {TEAM_SIZE})</span>
                </button>
              )}
            </li>
          )}
        </ol>

        <ExportImport team={team} legal={!!v?.legal && state.members.length === TEAM_SIZE} label={label}
          onImport={(members) => dispatch({ type: "set", members })} onClear={() => dispatch({ type: "set", members: [] })} />
      </div>
    </section>
  );
}

function CapBar({ v, count, loading }: { v?: { legal: boolean; cap_counts: { gt: number; max: number; count: number; ok: boolean; members: string[] }[] } | null; count: number; loading: boolean }) {
  return (
    <div className="capbar" aria-live="polite">
      <div className="row">
        <strong>
          {count}/{TEAM_SIZE} members
        </strong>
        {count === 0 ? (
          <span className="muted">add Pokémon or get a recommendation</span>
        ) : v ? (
          <span className={`badge ${v.legal ? "ok" : "no"}`}>
            {v.legal ? "Legal" : count < TEAM_SIZE ? "Incomplete" : "Not legal"}
          </span>
        ) : (
          <span className="muted">{loading ? "checking…" : ""}</span>
        )}
      </div>
      {v && v.cap_counts.length > 0 && (
        <ul className="caps">
          {v.cap_counts.map((c) => (
            <li key={c.gt} className={c.ok ? "ok" : "over"} title={c.members.map(prettyName).join(", ")}>
              BST &gt; {c.gt}
              <strong>
                {c.count}/{c.max}
              </strong>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Violations({ items }: { items: Violation[] }) {
  return (
    <ul className="violations" role="alert">
      {items.map((x, i) => (
        <li key={i}>{x.message}</li>
      ))}
    </ul>
  );
}

function SlotCard({ index, member, seasonId, violations, last, onReplace }: {
  index: number; member: Member; seasonId: string; violations: Violation[]; last: boolean; onReplace: () => void;
}) {
  const { dispatch } = useTeam();
  const d = useApi((s) => api.pokemon(member.pokemon, seasonId, s), `${member.pokemon}|${seasonId}`).data;
  const moveOptions = d ? d.moves.filter((m) => !m.banned || member.moves.includes(m.name)) : [];
  const slots = [0, 1, 2, 3];
  return (
    <article className={`slot${violations.length ? " has-errors" : ""}`}>
      <header className="slot-head">
        <span className="slot-num">{index + 1}</span>
        {index === 0 && <span className="tag lead">Lead</span>}
        <Link to={`/pokemon/${member.pokemon}`} className="slot-name">
          {prettyName(member.pokemon)}
        </Link>
        {d && <TypeBadges types={d.types} />}
        {d && <span className="muted small">BST {d.bst}</span>}
      </header>

      <label className="field compact">
        <span>Ability</span>
        <select value={member.ability} onChange={(e) => dispatch({ type: "ability", index, ability: e.target.value })}>
          {!d?.abilities.some((a) => a.name === member.ability) && <option value={member.ability}>{prettyName(member.ability)}</option>}
          {d?.abilities.map((a) => (
            <option key={a.name} value={a.name}>
              {prettyName(a.name)}
              {a.hidden ? " (hidden)" : ""}
              {a.banned ? " — banned" : ""}
            </option>
          ))}
        </select>
      </label>

      <div className="moves-pick">
        {slots.map((k) => {
          const current = member.moves[k] ?? "";
          if (k > member.moves.length) return null; // fill moves in order
          return (
            <select
              key={k}
              aria-label={`Move ${k + 1}`}
              value={current}
              onChange={(e) => dispatch({ type: "move-slot", index, slot: k, move: e.target.value })}
            >
              <option value="">{current ? "— remove move —" : "+ add move"}</option>
              {current && !moveOptions.some((m) => m.name === current) && <option value={current}>{prettyName(current)}</option>}
              {moveOptions
                .filter((m) => m.name === current || !member.moves.includes(m.name))
                .map((m) => (
                  <option key={m.name} value={m.name}>
                    {prettyName(m.name)} · {m.type}
                    {m.power ? ` ${m.power}` : ""}
                    {m.banned ? " — banned" : ""}
                  </option>
                ))}
            </select>
          );
        })}
      </div>

      {violations.length > 0 && <Violations items={violations} />}

      <div className="slot-actions">
        <button type="button" onClick={() => dispatch({ type: "move", index, to: index - 1 })} disabled={index === 0}
          aria-label={`Move ${prettyName(member.pokemon)} up`}>↑</button>
        <button type="button" onClick={() => dispatch({ type: "move", index, to: index + 1 })} disabled={last}
          aria-label={`Move ${prettyName(member.pokemon)} down`}>↓</button>
        {index !== 0 && (
          <button type="button" onClick={() => dispatch({ type: "move", index, to: 0 })}>Make lead</button>
        )}
        <button type="button" onClick={onReplace}>Replace</button>
        <button type="button" className="danger" onClick={() => dispatch({ type: "remove", index })}>Remove</button>
      </div>
    </article>
  );
}

function Recommend({ seasonId, onApply, current }: { seasonId: string; onApply: (t: Team) => void; current: Member[] }) {
  const { dispatch } = useTeam();
  const [budget, setBudget] = useState(BUDGETS[0].s);
  const [running, setRunning] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [result, setResult] = useState<Recommendation>();
  const [error, setError] = useState<string>();
  const [previous, setPrevious] = useState<Member[] | null>(null);
  const timer = useRef<ReturnType<typeof setInterval>>(undefined);

  useEffect(() => () => clearInterval(timer.current), []);

  async function run() {
    setRunning(true);
    setError(undefined);
    setResult(undefined);
    const t0 = Date.now();
    timer.current = setInterval(() => setElapsed((Date.now() - t0) / 1000), 200);
    try {
      const r = await api.recommend(seasonId, budget);
      setResult(r);
      if (r.status === "ok" && r.team) {
        setPrevious(current);
        onApply(r.team);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      clearInterval(timer.current);
      setRunning(false);
    }
  }

  return (
    <div className="panel recommend">
      <div className="row">
        <select value={budget} onChange={(e) => setBudget(Number(e.target.value))} aria-label="Search time" disabled={running}>
          {BUDGETS.map((b) => (
            <option key={b.s} value={b.s}>{b.label}</option>
          ))}
        </select>
        <button type="button" className="primary" onClick={run} disabled={running}>
          {running ? `Searching… ${elapsed.toFixed(0)} s` : "Recommend a team"}
        </button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {result && <RecommendSummary r={result} />}
      {previous && result?.status === "ok" && (
        <button type="button" className="link" onClick={() => { dispatch({ type: "set", members: previous }); setPrevious(null); }}>
          Undo: restore my previous team
        </button>
      )}
    </div>
  );
}

function RecommendSummary({ r }: { r: Recommendation }) {
  if (r.status === "infeasible") return <p className="error">No legal team exists under {r.season_id}: {r.reason}</p>;
  if (r.status !== "ok") return <p className="error">No legal team found in time: {r.reason}</p>;
  const how =
    r.source === "precomputed"
      ? "the season's precomputed team (built offline with a longer search)"
      : r.source === "cache"
        ? "a recent search with the same rules (cached)"
        : `searched in ${r.runtime_s.toFixed(1)} s (${r.evals} teams, ${r.battles.toLocaleString()} battles)`;
  return (
    <p className="muted small">
      Legal team for {r.season_id}: {how}.
      {r.evaluation && ` Win rate ${(r.evaluation.win_rate * 100).toFixed(0)}% against the tuning opponents in our simulator.`}
      {" "}Edit any slot below; legality updates as you go.
    </p>
  );
}

function ExportImport({ team, legal, label, onImport, onClear }: {
  team: Team; legal: boolean; label: string; onImport: (m: Member[]) => void; onClear: () => void;
}) {
  const [error, setError] = useState<string>();
  const json = JSON.stringify(team, null, 2);

  function download() {
    const url = URL.createObjectURL(new Blob([json + "\n"], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = exportFileName(label);
    a.click();
    URL.revokeObjectURL(url);
  }

  async function importFile(file: File) {
    try {
      const parsed = JSON.parse(await file.text()) as Team;
      if (!Array.isArray(parsed?.team)) throw new Error("expected {\"season\", \"team\": [...]}");
      onImport(fromTeam(parsed));
      setError(undefined);
    } catch (e) {
      setError(`Could not import: ${(e as Error).message}`);
    }
  }

  return (
    <div className="panel export">
      <h2>Export</h2>
      <div className="row wrap">
        <button type="button" className="primary" onClick={download} disabled={!legal}>
          Download {exportFileName(label)}
        </button>
        <label className="button">
          Import JSON
          <input type="file" accept="application/json,.json" hidden onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} />
        </label>
        <button type="button" className="danger" onClick={onClear} disabled={team.team.length === 0}>Clear</button>
      </div>
      {!legal && team.team.length > 0 && <p className="muted small">Export is enabled once the team has six members and is legal.</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <details>
        <summary>Show JSON</summary>
        <pre className="json">{json}</pre>
      </details>
    </div>
  );
}
