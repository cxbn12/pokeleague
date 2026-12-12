import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, type ReactNode } from "react";
import { api, type Team } from "../api/client";

/** One slot as the user edits it; the slot number is its position (index 0 leads). */
export type Member = { pokemon: string; ability: string; moves: string[] };
export type TeamState = { seasonId: string | null; members: Member[] }; // seasonId null = current season

export const TEAM_SIZE = 6;
const STORAGE_KEY = "pokeleague.team.v1";

export type Action =
  | { type: "set"; members: Member[] }
  | { type: "put"; index: number; member: Member }   // add (index = length) or replace
  | { type: "remove"; index: number }
  | { type: "move"; index: number; to: number }
  | { type: "ability"; index: number; ability: string }
  | { type: "move-slot"; index: number; slot: number; move: string } // "" clears that move
  | { type: "season"; seasonId: string | null };

export function reducer(state: TeamState, a: Action): TeamState {
  const members = [...state.members];
  switch (a.type) {
    case "set":
      return { ...state, members: a.members.slice(0, TEAM_SIZE) };
    case "put":
      if (a.index > members.length || a.index >= TEAM_SIZE) return state;
      members[a.index] = a.member;
      return { ...state, members };
    case "remove":
      members.splice(a.index, 1);
      return { ...state, members };
    case "move": {
      if (a.to < 0 || a.to >= members.length) return state;
      const [m] = members.splice(a.index, 1);
      members.splice(a.to, 0, m);
      return { ...state, members };
    }
    case "ability":
      members[a.index] = { ...members[a.index], ability: a.ability };
      return { ...state, members };
    case "move-slot": {
      const moves = [...members[a.index].moves];
      moves[a.slot] = a.move;
      members[a.index] = { ...members[a.index], moves: moves.filter(Boolean) };
      return { ...state, members };
    }
    case "season":
      return { ...state, seasonId: a.seasonId };
  }
}

/** The submission format: {"season": "S1", "team": [{slot, pokemon, ability, moves}]}. */
export function toTeam(members: Member[], seasonLabel: string): Team {
  return { season: seasonLabel, team: members.map((m, i) => ({ slot: i + 1, ...m })) };
}

/** Accepts the export format (or the API's Team); slots are re-numbered in their given order. */
export function fromTeam(team: Team): Member[] {
  return [...team.team]
    .sort((a, b) => a.slot - b.slot)
    .map(({ pokemon, ability, moves }) => ({ pokemon, ability, moves: moves ?? [] }));
}

function load(): TeamState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const s = JSON.parse(raw) as TeamState;
      if (Array.isArray(s.members)) return { seasonId: s.seasonId ?? null, members: s.members.slice(0, TEAM_SIZE) };
    }
  } catch {
    /* corrupt or unavailable storage: start empty */
  }
  return { seasonId: null, members: [] };
}

type Ctx = {
  state: TeamState;
  dispatch: (a: Action) => void;
  /** Add (index omitted) or replace a slot with the recommender's default ability and moves. */
  putPokemon: (name: string, index?: number) => Promise<void>;
};
const TeamCtx = createContext<Ctx | null>(null);

export function TeamProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, undefined, load);
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch {
      /* private mode: the team just isn't kept across reloads */
    }
  }, [state]);

  const putPokemon = useCallback(
    async (name: string, index?: number) => {
      const d = await api.defaultSet(name, state.seasonId ?? undefined);
      dispatch({
        type: "put",
        index: index ?? state.members.length,
        member: { pokemon: d.pokemon, ability: d.ability, moves: d.moves },
      });
    },
    [state.seasonId, state.members.length],
  );

  const value = useMemo(() => ({ state, dispatch, putPokemon }), [state, putPokemon]);
  return <TeamCtx.Provider value={value}>{children}</TeamCtx.Provider>;
}

export function useTeam(): Ctx {
  const ctx = useContext(TeamCtx);
  if (!ctx) throw new Error("useTeam must be used inside <TeamProvider>");
  return ctx;
}
