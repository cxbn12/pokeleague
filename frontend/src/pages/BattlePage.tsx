import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, type BattleResult, type LeagueRun, type Opponent } from "../api/client";
import { useApi } from "../api/useApi";
import { prettyName } from "../components/badges";
import { byTurn, firstMover, formatEvent } from "../battle/format";
import { TEAM_SIZE } from "../team/TeamContext";
import { useActiveSeason } from "../team/useActiveSeason";

const POOL_LABELS: Record<string, string> = {
  holdout: "Held-out (not used to tune the recommender)",
  optimization: "Tuning (used by the recommender)",
  sample: "Sample",
};
const POLL_MS = 500;

export default function BattlePage() {
  const { seasonId, label, team, members } = useActiveSeason();
  const opponents = useApi((s) => api.opponents(s), "opponents");

  if (members.length === 0) {
    return (
      <section>
        <h1>Battle</h1>
        <p>Build a team first, or get a recommended one.</p>
        <Link to="/team" className="button-link">Go to the team builder</Link>
      </section>
    );
  }
  return (
    <section className="battle">
      <h1>Battle</h1>
      <p className="muted small">
        Your team ({members.map((m) => prettyName(m.pokemon)).join(", ")}) under {seasonId} rules.{" "}
        <Link to="/team">Edit</Link>
      </p>
      {members.length < TEAM_SIZE && (
        <p className="notice">Your team has {members.length} of {TEAM_SIZE} members; battles still run, league runs need a legal team.</p>
      )}
      <div className="battle-grid">
        <SingleBattle opponents={opponents.data ?? []} team={team} seasonId={seasonId} />
        <LeagueRunPanel team={team} seasonId={seasonId} label={label} />
      </div>
    </section>
  );
}

function SingleBattle({ opponents, team, seasonId }: { opponents: Opponent[]; team: ReturnType<typeof useActiveSeason>["team"]; seasonId: string }) {
  const [opponentId, setOpponentId] = useState("");
  const [seed, setSeed] = useState(7);
  const [result, setResult] = useState<BattleResult>();
  const [error, setError] = useState<string>();
  const [running, setRunning] = useState(false);
  const pools = useMemo(() => {
    const order = ["holdout", "optimization", "sample"];
    const sorted = [...opponents].sort((a, b) => order.indexOf(a.pool) - order.indexOf(b.pool));
    return groupBy(sorted, (o) => o.pool);
  }, [opponents]);
  const chosen = opponents.find((o) => o.id === opponentId) ?? opponents.find((o) => o.pool === "holdout") ?? opponents[0];

  async function run(nextSeed = seed) {
    if (!chosen) return;
    setRunning(true);
    setError(undefined);
    try {
      setResult(await api.battle(team, seasonId, chosen.id, nextSeed));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="panel">
      <h2>One battle</h2>
      <label className="field">
        <span>Opponent</span>
        <select value={chosen?.id ?? ""} onChange={(e) => setOpponentId(e.target.value)} aria-label="Opponent">
          {Object.entries(pools).map(([pool, list]) => (
            <optgroup key={pool} label={POOL_LABELS[pool] ?? pool}>
              {list.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                  {o.style ? ` · ${o.style}` : ""}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      {chosen && (
        <p className="muted small">
          {chosen.team.map((m) => prettyName(String(m.pokemon))).join(", ")}
        </p>
      )}
      <div className="row">
        <label className="field seed">
          <span>Seed</span>
          <input type="number" inputMode="numeric" value={seed} onChange={(e) => setSeed(Number(e.target.value) || 0)} />
        </label>
        <button type="button" className="primary" onClick={() => run()} disabled={running || !chosen}>
          {running ? "Battling…" : "Run battle"}
        </button>
        <button type="button" onClick={() => { const s = Math.floor(Math.random() * 100000); setSeed(s); run(s); }}
          disabled={running || !chosen}>
          New seed
        </button>
      </div>
      <p className="muted small">Same team, opponent and seed always replay the same battle.</p>
      {error && <p className="error" role="alert">{error}</p>}
      {result && <BattleReport r={result} />}
    </div>
  );
}

export function BattleReport({ r }: { r: BattleResult }) {
  const [logOpen, setLogOpen] = useState(false);
  const [highlight, setHighlight] = useState<number | null>(null);
  const turns = useMemo(() => byTurn(r.events), [r.events]);
  const outcome = r.winner === "p1" ? "win" : r.winner === "p2" ? "loss" : "draw";

  useEffect(() => {
    if (highlight === null) return;
    document.getElementById(`turn-${highlight}`)?.scrollIntoView?.({ behavior: "smooth", block: "center" });
  }, [highlight, logOpen]);

  function goTo(turn: number) {
    setLogOpen(true);
    setHighlight(turn);
  }

  return (
    <div className="report">
      <p className={`outcome ${outcome}`}>
        {outcome === "win" ? "Win" : outcome === "loss" ? "Loss" : "Draw"} in {r.turns} turns
        <span className="muted small"> · seed {r.seed} · engine {r.engine_version}</span>
      </p>
      {!r.validation.legal && (
        <p className="notice">Your team is not legal in {r.season_id} ({r.validation.violations.map((v) => v.code).join(", ")}); the battle ran anyway.</p>
      )}
      <h3>Why</h3>
      <ul className="summary">
        {r.summary.map((line, i) => (
          <li key={i}>
            {line.text}
            {line.turns.length > 0 && (
              <span className="turn-links">
                {line.turns.map((t) => (
                  <button key={t} type="button" className="turn-link" onClick={() => goTo(t)}
                    aria-label={`Show turn ${t} in the log`}>
                    {t === 0 ? "start" : `T${t}`}
                  </button>
                ))}
              </span>
            )}
          </li>
        ))}
      </ul>
      {r.abilities_not_simulated.length > 0 && (
        <p className="muted small">
          Not simulated: {r.abilities_not_simulated.map(prettyName).join(", ")}. Our engine models type, STAB, physical/special,
          speed and priority, accuracy, crits, damage rolls, recoil, stat drops and Intimidate.
        </p>
      )}
      <details className="log" open={logOpen} onToggle={(e) => setLogOpen((e.target as HTMLDetailsElement).open)}>
        <summary>Full battle log ({r.events.length} events)</summary>
        {turns.map(([turn, events]) => {
          const lines = events.map(formatEvent).filter((x): x is string => !!x);
          const first = firstMover(events);
          return (
            <section key={turn} id={`turn-${turn}`} className={`turn${highlight === turn ? " hl" : ""}`}>
              <h4>{turn === 0 ? "Start" : `Turn ${turn}`}</h4>
              {first && <p className="muted small">{first}</p>}
              <ul>
                {lines.map((l, i) => (
                  <li key={i} className={l.startsWith("Our") || l.startsWith("We") ? "us" : "them"}>{l}</li>
                ))}
              </ul>
            </section>
          );
        })}
      </details>
    </div>
  );
}

function LeagueRunPanel({ team, seasonId, label }: { team: ReturnType<typeof useActiveSeason>["team"]; seasonId: string; label: string }) {
  const [pool, setPool] = useState("holdout");
  const [games, setGames] = useState(50);
  const [job, setJob] = useState<LeagueRun>();
  const [error, setError] = useState<string>();
  const active = job && (job.status === "queued" || job.status === "running");

  useEffect(() => {
    if (!job || !active) return;
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      api.leagueRun(job.job_id, ctrl.signal).then(setJob, (e: Error) => e.name !== "AbortError" && setError(e.message));
    }, POLL_MS);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [job, active]);

  async function start() {
    setError(undefined);
    setJob(undefined);
    try {
      setJob(await api.startLeagueRun(team, seasonId, pool, games));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const r = job?.result;
  return (
    <div className="panel league">
      <h2>League run</h2>
      <p className="muted small">Your team plays every opponent in a pool many times, in the background. This is how the season ladder scores teams.</p>
      <div className="row wrap">
        <select value={pool} onChange={(e) => setPool(e.target.value)} aria-label="Opponent pool" disabled={active}>
          <option value="holdout">Held-out pool</option>
          <option value="optimization">Tuning pool</option>
        </select>
        <select value={games} onChange={(e) => setGames(Number(e.target.value))} aria-label="Games per opponent" disabled={active}>
          {[20, 50, 100].map((g) => (
            <option key={g} value={g}>{g} games each</option>
          ))}
        </select>
        <button type="button" className="primary" onClick={start} disabled={active}>
          {active ? "Running…" : "Start league run"}
        </button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {job && (
        <p className={`job ${job.status}`} aria-live="polite">
          <span className="badge">{job.status}</span>
          {job.cached && " · same team and rules as an earlier run, so the result is reused"}
          {job.status === "failed" && ` · ${job.error}`}
        </p>
      )}
      {r && (
        <>
          <p className="big">
            {(r.win_rate * 100).toFixed(1)}% win rate
            <span className="muted small"> (95% interval {(r.ci95[0] * 100).toFixed(0)}–{(r.ci95[1] * 100).toFixed(0)}%, {r.games} games, {label})</span>
          </p>
          <table className="rates">
            <thead>
              <tr><th>Opponent</th><th>Win rate</th></tr>
            </thead>
            <tbody>
              {[...r.per_opponent].sort((a, b) => a.win_rate - b.win_rate).map((o) => (
                <tr key={o.opponent}>
                  <td>
                    {o.opponent}
                    {o.style && <span className="muted small"> · {o.style}</span>}
                  </td>
                  <td>
                    <span className="rate-bar" aria-hidden="true"><span style={{ width: `${o.win_rate * 100}%` }} /></span>
                    {(o.win_rate * 100).toFixed(0)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">
            Measured in our simulator.
            {label === "S1" &&
              " In Pokémon Showdown's engine, which models every ability, the recommended S1 team scored 42% [38–46%] on the held-out pool against 35.5% here (see the README)."}
          </p>
        </>
      )}
    </div>
  );
}

function groupBy<T>(items: T[], key: (t: T) => string): Record<string, T[]> {
  const out: Record<string, T[]> = {};
  for (const it of items) (out[key(it)] ??= []).push(it);
  return out;
}
