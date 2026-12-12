import { useEffect } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useApi } from "../api/useApi";
import { EligibilityBadge, TypeBadges, prettyName } from "../components/badges";
import { Matchups, MODIFIERS, MoveList, RelatedCard, StatBars } from "../components/pokemon";
import { AddToTeam } from "../team/AddToTeam";

export default function PokemonPage() {
  const { name = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { search } = useLocation();
  const but = params.getAll("but");

  // A block body on purpose: newer Chrome returns a Promise from scrollTo, and an effect that
  // returns it hands React a "cleanup" it cannot call, which blanked the page on Back.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [name]);

  const detail = useApi((s) => api.pokemon(name, undefined, s), name);
  const related = useApi((s) => api.related(name, but, undefined, s), `${name}|${but.join(",")}`);

  // A species name ("/pokemon/mimikyu") loads its default form ("mimikyu-disguised"); show the
  // canonical URL. Only once this name's request has finished: while it loads, `data` is still
  // the previous Pokémon's.
  const canonical = !detail.loading ? detail.data?.name : undefined;
  useEffect(() => {
    if (canonical && canonical !== name) navigate(`/pokemon/${canonical}${search}`, { replace: true });
  }, [canonical, name, search, navigate]);

  function toggle(mod: string) {
    const next = but.includes(mod) ? but.filter((m) => m !== mod) : [...but, mod];
    setParams(next.map((m): [string, string] => ["but", m]), { replace: true });
  }

  function back() {
    // back to the search (with its filters) if we came from inside the app, else to the start
    if (window.history.state?.idx > 0) navigate(-1);
    else navigate("/");
  }

  if (detail.error) {
    return (
      <section>
        <button type="button" className="back" onClick={back}>← Back</button>
        <p className="error" role="alert">{detail.error.message}</p>
      </section>
    );
  }
  const d = detail.data;
  if (!d) return <p className="muted">Loading…</p>;
  const season = d.season;

  return (
    <article className="detail">
      <button type="button" className="back" onClick={back}>← Back</button>
      <div className="detail-grid">
        <div className="detail-main">
          <header className="detail-head">
            <h1>
              {prettyName(d.name)} <span className="muted small">#{d.id}</span>
            </h1>
            <TypeBadges types={d.types} />
            <div className="eligibility">
              <EligibilityBadge eligible={d.eligible} reasons={d.ineligible_reasons} season={season} />
              {!d.eligible && d.ineligible_reasons.length > 1 && (
                <ul className="reasons">
                  {d.ineligible_reasons.map((r) => <li key={r}>{r}</li>)}
                </ul>
              )}
            </div>
            <AddToTeam name={d.name} />
          </header>

          <section className="panel">
            <h2>Base stats</h2>
            <StatBars stats={d.stats} bst={d.bst} />
          </section>

          <section className="panel">
            <h2>Abilities</h2>
            <ul className="abilities">
              {d.abilities.map((a) => (
                <li key={a.name}>
                  {prettyName(a.name)}
                  {a.hidden && <span className="tag">hidden</span>}
                  {a.banned && <span className="tag no">banned</span>}
                </li>
              ))}
            </ul>
          </section>

          <section className="panel">
            <h2>Type matchups</h2>
            <Matchups weaknesses={d.weaknesses} resistances={d.resistances} />
          </section>
        </div>

        <div className="detail-side">

          <section className="panel related">
            <h2>Like {prettyName(d.name)}, but…</h2>
            <div className="chips" role="group" aria-label="Like this one, but">
              {MODIFIERS.map((m) => (
                <button
                  key={m.value}
                  type="button"
                  className={`chip${but.includes(m.value) ? " on" : ""}`}
                  aria-pressed={but.includes(m.value)}
                  onClick={() => toggle(m.value)}
                >
                  {m.label}
                </button>
              ))}
            </div>
            {related.error && <p className="error" role="alert">{related.error.message}</p>}
            {related.data && related.data.items.length === 0 && (
              <p className="muted">No Pokémon match all of these. Try removing a filter.</p>
            )}
            <ul className="results" aria-busy={related.loading}>
              {related.data?.items.map((p) => (
                <RelatedCard key={p.name} p={p} source={d.stats} season={season} search={search} />
              ))}
            </ul>
            <p className="muted small">Ranked by shared types and similar stat shape; the reason says what differs.</p>
          </section>

          <section className="panel">
            <h2>Moves</h2>
            <MoveList moves={d.moves} version={d.learnset_version} />
          </section>

          {d.other_forms.length > 0 && (
            <section className="panel">
              <h2>Other forms</h2>
              <ul className="forms">
                {d.other_forms.map((f) => (
                  <li key={f}>
                    <Link to={`/pokemon/${f}`}>{prettyName(f)}</Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </article>
  );
}
