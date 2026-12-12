import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import BattlePage from "./BattlePage";
import { TeamProvider } from "../team/TeamContext";
import fixture from "../battle/fixture-battle.json";

const S1 = ["pawmot", "mimikyu-disguised", "metang", "hydreigon", "haunter", "rillaboom"];
const members = S1.map((pokemon) => ({ pokemon, ability: "x", moves: ["tackle"] }));
const opponents = [
  { id: "optimization/gen-balanced-1", pool: "optimization", name: "gen-balanced-1", style: "balanced", team: [{ pokemon: "tauros" }] },
  { id: "holdout/gen-bulky-2", pool: "holdout", name: "gen-bulky-2", style: "bulky", team: [{ pokemon: "lapras" }] },
];
const result = { win_rate: 0.355, ci95: [0.318, 0.394], games: 600, engine_version: "0.4.0", seed_base: 1000000, worker_s: 0.4,
  per_opponent: [{ opponent: "gen-fast-2", style: "fast", win_rate: 0, ci95: [0, 0.04], games: 100 },
                 { opponent: "gen-bulky-2", style: "bulky", win_rate: 1, ci95: [0.96, 1], games: 100 }] };

let calls: { url: string; body?: Record<string, unknown> }[];
let polls: number;
beforeEach(() => {
  localStorage.setItem("pokeleague.team.v1", JSON.stringify({ seasonId: null, members }));
  calls = [];
  polls = 0;
  vi.stubGlobal("scrollTo", () => {});
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ url, body });
    const job = (status: string, res: unknown = null) =>
      ({ job_id: "j1", status, cached: false, season_id: "s1", pool: "holdout", games: 50, opponents: 6, queued_s: 0.01, result: res, error: null });
    const out =
      url.startsWith("/api/seasons") ? { current: "s1", seasons: [{ id: "s1", season: "S1" }] }
      : url.startsWith("/api/opponents") ? opponents
      : url.startsWith("/api/battles") ? fixture
      : url === "/api/league-runs" ? job("queued")
      : url.startsWith("/api/league-runs/") ? (++polls < 2 ? job("running") : job("done", result))
      : {};
    return new Response(JSON.stringify(out), { status: url === "/api/league-runs" ? 202 : 200 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const renderPage = () => render(<MemoryRouter><TeamProvider><BattlePage /></TeamProvider></MemoryRouter>);

describe("BattlePage", () => {
  it("asks for a team when there is none", () => {
    localStorage.clear();
    renderPage();
    expect(screen.getByRole("link", { name: "Go to the team builder" })).toBeTruthy();
  });

  it("runs a battle, explains it, and links each reason to its turn in the log", async () => {
    renderPage();
    const select = await screen.findByRole("combobox", { name: "Opponent" });
    await waitFor(() => expect((select as HTMLSelectElement).value).toBe("holdout/gen-bulky-2")); // held-out first
    fireEvent.change(select, { target: { value: "optimization/gen-balanced-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Run battle" }));

    expect(await screen.findByText(/Win in 13 turns/)).toBeTruthy();
    const battleCall = calls.find((c) => c.url === "/api/battles")!;
    expect(battleCall.body).toMatchObject({ opponent_id: "optimization/gen-balanced-1", seed: 7, season_id: "s1",
      team: { season: "S1" } });
    for (const line of fixture.summary) expect(screen.getByText(line.text, { exact: false })).toBeTruthy();

    const log = screen.getByText(/Full battle log/).closest("details")!;
    expect(log.open).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Show turn 2 in the log" })[0]);
    await waitFor(() => expect(log.open).toBe(true));
    const turn2 = document.getElementById("turn-2")!;
    expect(turn2.className).toContain("hl");
    expect(within(turn2).getByText("Our Pawmot fainted (Double Edge from Tauros)")).toBeTruthy();
  });

  it("starts a league run and shows queued, running, then the result per opponent", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Start league run" }));
    expect(await screen.findByText("queued")).toBeTruthy();
    expect(await screen.findByText("35.5% win rate", {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.getByText(/95% interval 32–39%, 600 games/)).toBeTruthy();
    const rows = screen.getAllByRole("row").slice(1).map((r) => r.textContent);
    expect(rows[0]).toContain("gen-fast-2"); // weakest matchup first
    expect(calls.filter((c) => c.url.startsWith("/api/league-runs/")).length).toBe(2);
    expect(calls.find((c) => c.url === "/api/league-runs")!.body).toMatchObject({ pool: "holdout", games: 50 });
  });
});
