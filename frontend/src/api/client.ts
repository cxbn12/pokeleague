// Typed API client. Types come from the backend's OpenAPI schema (npm run gen:api), so a
// renamed field breaks the build here instead of at runtime.
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type PokemonSummary = Schemas["PokemonSummary"];
export type SearchResponse = Schemas["SearchResponse"];
export type PokemonDetail = Schemas["PokemonDetail"];
export type RelatedResponse = Schemas["RelatedResponse"];
export type SeasonsResponse = Schemas["SeasonsResponse"];
export type Health = Schemas["Health"];
export type TeamMember = Schemas["TeamMember"];
export type Team = Schemas["Team"];
export type ValidateResponse = Schemas["ValidateResponse"];
export type DefaultSet = Schemas["DefaultSet"];
export type Violation = Schemas["Violation"];
export type CapCount = Schemas["CapCount"];

export type Recommendation = Schemas["RecommendResponse"];
export type Opponent = Schemas["OpponentInfo"];
export type BattleResult = Schemas["BattleResponse"];
export type BattleEvent = Schemas["BattleEvent"];
export type LeagueRun = Schemas["LeagueRunJob"];
export type SearchQuery = NonNullable<paths["/api/pokemon"]["get"]["parameters"]["query"]>;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

type QueryValue = string | number | boolean | null | undefined | (string | number)[];

/** {a: 1, type: ["x", "y"], b: undefined} -> "a=1&type=x&type=y" (empty values dropped). */
export function toQueryString(params: Record<string, QueryValue>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    for (const v of Array.isArray(value) ? value : [value]) qs.append(key, String(v));
  }
  return qs.toString();
}

/** What users type -> PokeAPI slugs: "Close Combat" -> "close-combat". */
export function slug(text: string): string {
  return text.trim().toLowerCase().replace(/['’.]/g, "").replace(/\s+/g, "-");
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "content-type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      const detail = body?.detail;
      message = typeof detail === "string" ? detail : detail?.message ?? JSON.stringify(detail ?? body);
    } catch {
      /* not JSON: keep the status line */
    }
    throw new ApiError(res.status, message);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: (signal?: AbortSignal) => request<Health>("/api/health", { signal }),
  types: (signal?: AbortSignal) => request<string[]>("/api/types", { signal }),
  seasons: (signal?: AbortSignal) => request<SeasonsResponse>("/api/seasons", { signal }),
  search: (q: SearchQuery, signal?: AbortSignal) =>
    request<SearchResponse>(`/api/pokemon?${toQueryString(q as Record<string, QueryValue>)}`, { signal }),
  pokemon: (name: string, season?: string, signal?: AbortSignal) =>
    request<PokemonDetail>(`/api/pokemon/${encodeURIComponent(name)}?${toQueryString({ season })}`, { signal }),
  defaultSet: (name: string, season?: string, signal?: AbortSignal) =>
    request<DefaultSet>(`/api/pokemon/${encodeURIComponent(name)}/default-set?${toQueryString({ season })}`, {
      signal,
    }),
  validate: (team: Team, season_id: string, signal?: AbortSignal) =>
    request<ValidateResponse>("/api/teams/validate", {
      method: "POST",
      body: JSON.stringify({ team, season_id }),
      signal,
    }),
  recommend: (season_id: string, budget_s: number, signal?: AbortSignal) =>
    request<Recommendation>("/api/recommend", {
      method: "POST",
      body: JSON.stringify({ season_id, budget_s }),
      signal,
    }),
  opponents: (signal?: AbortSignal) => request<Opponent[]>("/api/opponents", { signal }),
  battle: (team: Team, season_id: string, opponent_id: string, seed: number, signal?: AbortSignal) =>
    request<BattleResult>("/api/battles", {
      method: "POST",
      body: JSON.stringify({ team, season_id, opponent_id, seed }),
      signal,
    }),
  startLeagueRun: (team: Team, season_id: string, pool: string, games: number) =>
    request<LeagueRun>("/api/league-runs", {
      method: "POST",
      body: JSON.stringify({ team, season_id, pool, games }),
    }),
  leagueRun: (job_id: string, signal?: AbortSignal) =>
    request<LeagueRun>(`/api/league-runs/${encodeURIComponent(job_id)}`, { signal }),
  related: (name: string, but: string[], season?: string, signal?: AbortSignal) =>
    request<RelatedResponse>(
      `/api/pokemon/${encodeURIComponent(name)}/related?${toQueryString({ but, season })}`,
      { signal },
    ),
};
