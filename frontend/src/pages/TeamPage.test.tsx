import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import TeamPage, { exportFileName } from "./TeamPage";
import { TeamProvider } from "../team/TeamContext";

const S1 = ["pawmot", "mimikyu-disguised", "metang", "hydreigon", "haunter", "rillaboom"];
const s1Team = { season: "S1", team: S1.map((p, i) => ({ slot: i + 1, pokemon: p, ability: "x", moves: ["tackle"] })) };
const caps = (over550: number, max550: number) => [
  { gt: 550, max: max550, count: over550, members: over550 ? ["hydreigon"] : [], ok: over550 <= max550 },
  { gt: 500, max: 2, count: 2, members: [], ok: true },
  { gt: 450, max: 4, count: 4, members: [], ok: true },
];

let calls: { url: string; body?: unknown }[];
beforeEach(() => {
  localStorage.clear();
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ url, body });
    let out: unknown;
    if (url.startsWith("/api/seasons")) {
      out = { current: "s1", seasons: [{ id: "s1", season: "S1" }, { id: "s2-cap0", season: "S2" }] };
    } else if (url.startsWith("/api/teams/validate")) {
      const cap0 = body.season_id === "s2-cap0";
      out = cap0
        ? { season_id: "s2-cap0", rules_hash: "h", legal: false, cap_counts: caps(1, 0),
            violations: [{ code: "BST_CAP", slot: null, message: "1 member has BST over 550 (max 0): hydreigon" }] }
        : { season_id: "s1", rules_hash: "h", legal: body.team.team.length === 6, cap_counts: caps(1, 1),
            violations: body.team.team.length === 6 ? [] : [{ code: "TEAM_SIZE", slot: null, message: "size" }] };
    } else if (url.startsWith("/api/recommend")) {
      out = body.season_id === "s2-cap0"
        ? { status: "ok", source: "search", season_id: "s2-cap0", season: "S2", runtime_s: 9.8, evals: 40, battles: 9000,
            evaluation: { win_rate: 0.8, fitness: 0.8, games: 100, start_fitness: 0.4, per_opponent: {} },
            team: { season: "S2", team: s1Team.team.map((m) => (m.pokemon === "hydreigon" ? { ...m, pokemon: "dugtrio" } : m)) } }
        : { status: "ok", source: "precomputed", season_id: "s1", season: "S1", runtime_s: 0, team: s1Team, evals: 0, battles: 0, evaluation: null };
    } else if (url.includes("/default-set")) {
      out = { season_id: "s1", pokemon: "dugtrio", ability: "arena-trap", moves: ["earthquake"] };
    } else if (url.startsWith("/api/pokemon?")) {
      out = { season_id: "s1", total: 1, offset: 0, limit: 8, items: [{ name: "dugtrio", id: 51, species: "dugtrio",
        is_default: true, types: ["ground"], stats: { hp: 35, atk: 100, def: 50, spa: 50, spd: 70, spe: 120 }, bst: 425,
        eligible: true, ineligible_reasons: [] }] };
    } else {
      out = { name: "x", types: ["normal"], bst: 500, abilities: [{ name: "x", hidden: false, banned: false }], moves: [] };
    }
    return new Response(JSON.stringify(out), { status: 200 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const renderPage = () =>
  render(<MemoryRouter><TeamProvider><TeamPage /></TeamProvider></MemoryRouter>);

describe("TeamPage", () => {
  it("names the export file after the season", () => {
    expect(exportFileName("S1")).toBe("season1-team.json");
    expect(exportFileName("S2")).toBe("season2-team.json");
  });

  it("recommends, then shows the legal team with its cap counters and the lead", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Recommend a team" }));
    expect(await screen.findByText(/precomputed team/)).toBeTruthy();
    expect(await screen.findByText("Legal")).toBeTruthy();
    expect(screen.getByText("6/6 members")).toBeTruthy();
    expect(screen.getByText("Lead")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Pawmot" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Download season1-team.json" })).toHaveProperty("disabled", false);
  });

  it("live rule change: the same team breaks the new cap, then a new recommendation fixes it", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Recommend a team" }));
    await screen.findByText("Legal");

    fireEvent.change(screen.getByRole("combobox", { name: "Season rules" }), { target: { value: "s2-cap0" } });
    expect(await screen.findByText("1 member has BST over 550 (max 0): hydreigon")).toBeTruthy();
    expect(screen.getByText("Not legal")).toBeTruthy();
    const lastValidate = calls.filter((c) => c.url.startsWith("/api/teams/validate")).at(-1)!;
    expect(lastValidate.body).toMatchObject({ season_id: "s2-cap0", team: { season: "S2" } });
    expect(screen.getByRole("button", { name: "Download season2-team.json" })).toHaveProperty("disabled", true);

    fireEvent.click(screen.getByRole("button", { name: "Recommend a team" }));
    expect(await screen.findByText(/searched in 9.8 s/)).toBeTruthy();
    expect(await screen.findByRole("link", { name: "Dugtrio" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo: restore my previous team" }));
    expect(await screen.findByRole("link", { name: "Hydreigon" })).toBeTruthy();
  });

  it("adds a Pokémon with the default set through the picker", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: /Add Pokémon/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Dugtrio/ }));
    expect(await screen.findByRole("link", { name: "Dugtrio" })).toBeTruthy();
    expect(screen.getByText("1/6 members")).toBeTruthy();
    expect(calls.some((c) => c.url.includes("/api/pokemon/dugtrio/default-set"))).toBe(true);
  });
});
