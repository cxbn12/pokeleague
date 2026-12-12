import { useState } from "react";
import { Link } from "react-router-dom";
import { TEAM_SIZE, useTeam } from "./TeamContext";

export function AddToTeam({ name }: { name: string }) {
  const { state, putPokemon } = useTeam();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const slot = state.members.findIndex((m) => m.pokemon === name);
  if (slot >= 0) {
    return (
      <p className="add-team">
        On your team (slot {slot + 1}) · <Link to="/team">Open team</Link>
      </p>
    );
  }
  if (state.members.length >= TEAM_SIZE) {
    return (
      <p className="add-team muted">
        Your team is full · <Link to="/team">replace a member</Link>
      </p>
    );
  }
  return (
    <p className="add-team">
      <button type="button" className="primary" disabled={busy}
        onClick={async () => {
          setBusy(true);
          try { await putPokemon(name); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
        }}>
        {busy ? "Adding…" : `Add to team (slot ${state.members.length + 1})`}
      </button>
      {error && <span className="error">{error}</span>}
    </p>
  );
}
