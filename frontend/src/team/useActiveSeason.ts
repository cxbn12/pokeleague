import { api } from "../api/client";
import { useApi } from "../api/useApi";
import { toTeam, useTeam } from "./TeamContext";

/** The season the team is built for (the team's choice, else the current season), its label
 *  ("S1", "S2") and the team in submission format. Shared by the Team and Battle pages. */
export function useActiveSeason() {
  const { state } = useTeam();
  const seasons = useApi((s) => api.seasons(s), "seasons");
  const seasonId = state.seasonId ?? seasons.data?.current ?? "s1";
  const label = seasons.data?.seasons.find((x) => x.id === seasonId)?.season ?? seasonId.toUpperCase();
  return { seasons, seasonId, label, team: toTeam(state.members, label), members: state.members };
}
