import { NavLink, Route, Routes } from "react-router-dom";
import SearchPage from "./pages/SearchPage";
import PokemonPage from "./pages/PokemonPage";
import Placeholder from "./pages/Placeholder";
import TeamPage from "./pages/TeamPage";
import BattlePage from "./pages/BattlePage";

export default function App() {
  return (
    <div className="app">
      <main className="page">
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/pokemon/:name" element={<PokemonPage />} />
          <Route path="/team" element={<TeamPage />} />
          <Route path="/battle" element={<BattlePage />} />
          <Route path="*" element={<Placeholder title="Page not found" />} />
        </Routes>
      </main>
      <nav className="tabbar" aria-label="Main">
        <span className="brand" aria-hidden="true">PokéLeague</span>
        <NavLink to="/" end>Search</NavLink>
        <NavLink to="/team">Team</NavLink>
        <NavLink to="/battle">Battle</NavLink>
      </nav>
    </div>
  );
}
