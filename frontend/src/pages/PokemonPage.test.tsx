import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import PokemonPage from "./PokemonPage";
import { TeamProvider } from "../team/TeamContext";
import { multiplierLabel, statTier } from "../components/pokemon";

const stats = { hp: 108, atk: 130, def: 95, spa: 80, spd: 85, spe: 102 };
const garchomp = {
  name: "garchomp", id: 445, species: "garchomp", is_default: true, types: ["dragon", "ground"], stats, bst: 600,
  eligible: true, ineligible_reasons: [], season_id: "s1", season: "S1", learnset_version: "scarlet-violet",
  abilities: [{ name: "sand-veil", hidden: false, banned: false }, { name: "rough-skin", hidden: true, banned: false }],
  moves: [
    { name: "earthquake", type: "ground", power: 100, accuracy: 100, priority: 0, damage_class: "physical", banned: false },
    { name: "swords-dance", type: "normal", power: null, accuracy: null, priority: 0, damage_class: "status", banned: false },
  ],
  weaknesses: { ice: 4, dragon: 2, fairy: 2 }, resistances: { electric: 0, fire: 0.5 },
  other_forms: ["garchomp-mega"],
};
const dugtrio = {
  name: "dugtrio", id: 51, species: "dugtrio", is_default: true, types: ["ground"],
  stats: { hp: 35, atk: 100, def: 50, spa: 50, spd: 70, spe: 120 }, bst: 425, eligible: true, ineligible_reasons: [],
  score: 0.7172, type_similarity: 0.5, stat_similarity: 0.93, reason: "shares Ground; +18 Speed",
};

function mockApi() {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    calls.push(url);
    const body = url.includes("/related")
      ? { season_id: "s1", source: "garchomp", but: [], items: [dugtrio] }
      : garchomp;
    return new Response(JSON.stringify(body), { status: 200 });
  }));
  return calls;
}

function Where() {
  const loc = useLocation();
  return <span data-testid="where">{loc.pathname + loc.search}</span>;
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <TeamProvider>
        <Routes>
          <Route path="/pokemon/:name" element={<PokemonPage />} />
        </Routes>
      </TeamProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("helpers", () => {
  it("labels multipliers and stat tiers", () => {
    expect([4, 2, 0.5, 0.25, 0].map(multiplierLabel)).toEqual(["×4", "×2", "×½", "×¼", "×0"]);
    expect([45, 80, 130].map(statTier)).toEqual(["low", "mid", "high"]);
  });
});

describe("PokemonPage", () => {
  it("shows stats, abilities, matchups, moves and forms", async () => {
    mockApi();
    vi.stubGlobal("scrollTo", () => {});
    renderAt("/pokemon/garchomp");
    expect(await screen.findByRole("heading", { level: 1, name: /Garchomp/ })).toBeTruthy();
    expect(screen.getByText("600")).toBeTruthy();
    expect(screen.getByText("hidden")).toBeTruthy();
    expect(screen.getByText("ice ×4")).toBeTruthy();
    expect(screen.getByText("electric ×0")).toBeTruthy();
    expect(screen.getByText("Earthquake")).toBeTruthy();
    expect(screen.queryByText("Swords Dance")).toBeNull(); // damaging only by default
    fireEvent.click(screen.getByRole("checkbox", { name: "Damaging only" }));
    expect(screen.getByText("Swords Dance")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Garchomp Mega" }).getAttribute("href")).toBe("/pokemon/garchomp-mega");
  });

  it("survives leaving the page when scrollTo returns a Promise, as in newer Chrome", async () => {
    mockApi();
    vi.stubGlobal("scrollTo", () => Promise.resolve());
    const { unmount } = renderAt("/pokemon/garchomp");
    expect(await screen.findByRole("heading", { level: 1, name: /Garchomp/ })).toBeTruthy();
    expect(() => unmount()).not.toThrow();      // Back unmounts the page and runs effect cleanups
  });

  it("moves a species-name URL to the default form's name, keeping the chips", async () => {
    const calls = mockApi();
    vi.stubGlobal("scrollTo", () => {});
    render(
      <MemoryRouter initialEntries={["/pokemon/Garchomp?but=faster"]}>
        <TeamProvider>
          <Routes>
            <Route path="/pokemon/:name" element={<><PokemonPage /><Where /></>} />
          </Routes>
        </TeamProvider>
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/pokemon/garchomp?but=faster"));
    expect(calls.some((u) => u.includes("/api/pokemon/garchomp/related") && u.includes("but=faster"))).toBe(true);
  });

  it("asks for related Pokémon with the chosen modifiers and keeps them on the links", async () => {
    const calls = mockApi();
    vi.stubGlobal("scrollTo", () => {});
    renderAt("/pokemon/garchomp?but=faster");
    const card = await screen.findByRole("link", { name: /Dugtrio/ });
    expect(within(card).getByText("shares Ground; +18 Speed")).toBeTruthy();
    expect(within(card).getByText("(+18)")).toBeTruthy();
    expect(card.getAttribute("href")).toBe("/pokemon/dugtrio?but=faster");
    expect(calls.some((c) => c.includes("/related?but=faster"))).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "eligible" }));
    await waitFor(() => expect(calls.some((c) => c.includes("but=faster&but=eligible"))).toBe(true));
    expect(screen.getByRole("button", { name: "eligible" }).getAttribute("aria-pressed")).toBe("true");
  });
});
