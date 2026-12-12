import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import SearchPage, { queryFromParams } from "./SearchPage";

const dugtrio = {
  name: "dugtrio", id: 51, species: "dugtrio", is_default: true, types: ["ground"],
  stats: { hp: 35, atk: 100, def: 50, spa: 50, spd: 70, spe: 120 }, bst: 425,
  eligible: true, ineligible_reasons: [],
};
const koraidon = {
  ...dugtrio, name: "koraidon", id: 1007, types: ["fighting", "dragon"], bst: 670,
  eligible: false, ineligible_reasons: ["banned: legendary", "banned: paradox"],
};

function mockApi() {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    calls.push(url);
    const body = url.startsWith("/api/types") ? ["ground", "dragon"]
      : url.startsWith("/api/health") ? { current_season: "s1" }
      : { season_id: "s1", total: 2, offset: 0, limit: 30, items: [dugtrio, koraidon] };
    return new Response(JSON.stringify(body), { status: 200 });
  }));
  return calls;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("queryFromParams", () => {
  it("maps the URL to the API query", () => {
    const q = queryFromParams(new URLSearchParams("q=gar&type=ground&min_speed=90&eligible=1&move=Close%20Combat"));
    expect(q).toMatchObject({ q: "gar", type: ["ground"], min_speed: 90, eligible: true, move: "close-combat", limit: 30 });
    expect(queryFromParams(new URLSearchParams("")).eligible).toBeUndefined();
  });
});

describe("SearchPage", () => {
  it("shows results with eligibility and sends the filters", async () => {
    const calls = mockApi();
    render(<MemoryRouter initialEntries={["/?type=ground&min_speed=90"]}><SearchPage /></MemoryRouter>);
    expect(await screen.findByText("2 Pokémon")).toBeTruthy();
    expect(screen.getByText("Eligible in S1")).toBeTruthy();
    expect(screen.getByText("Not eligible: banned: legendary")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Dugtrio/ }).getAttribute("href")).toBe("/pokemon/dugtrio");

    fireEvent.click(screen.getByRole("checkbox", { name: "Only eligible in S1" }));
    await waitFor(() => {
      const last = calls.filter((c) => c.startsWith("/api/pokemon?")).at(-1)!;
      expect(last).toContain("type=ground");
      expect(last).toContain("min_speed=90");
      expect(last).toContain("eligible=true");
    });
  });
});
