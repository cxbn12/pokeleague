/** "iron-treads" -> "Iron Treads"; "mr-mime" -> "Mr Mime". */
export function prettyName(name: string): string {
  return name
    .split("-")
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1))
    .join(" ");
}

export function TypeBadges({ types }: { types: string[] }) {
  return (
    <span className="types">
      {types.map((t) => (
        <span key={t} className={`type type-${t}`}>
          {t}
        </span>
      ))}
    </span>
  );
}

export function EligibilityBadge({
  eligible,
  reasons,
  season,
}: {
  eligible: boolean;
  reasons: string[];
  season: string;
}) {
  return eligible ? (
    <span className="badge ok">Eligible in {season}</span>
  ) : (
    <span className="badge no" title={reasons.join("; ")}>
      Not eligible: {reasons[0] ?? "unknown"}
    </span>
  );
}
