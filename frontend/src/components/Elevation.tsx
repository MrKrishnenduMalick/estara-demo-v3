// The ESTARA signature: every property is drawn as an architect's front elevation, generated
// from its own data (type, floors, the unit's floor). No stock photos: these are fictional homes.

type Props = {
  code: string;
  type: string;
  floors?: number | null;
  floor?: number | null;
  height?: number;
  label?: string;
};

function seed(s: string): () => number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return () => {
    h = Math.imul(h ^ (h >>> 15), 2246822507);
    h = Math.imul(h ^ (h >>> 13), 3266489909);
    return ((h ^= h >>> 16) >>> 0) / 4294967296;
  };
}

const TOWER = new Set(["apartment", "flat", "luxury_apartment", "penthouse", "studio",
  "office", "mixed_use", "investment_unit"]);
const HOUSE = new Set(["villa", "independent_house", "townhouse", "duplex"]);

const W = 320;
const H = 200;
const GROUND = 178;

export function Drawing({ code, type, floors, floor }: Omit<Props, "height" | "label">) {
  const r = seed(code);
  const kind = TOWER.has(type) ? "tower" : HOUSE.has(type) ? "house" : type === "plot" ? "plot" : "shop";
  return (
    <g fill="none" stroke="var(--ink-3)" strokeWidth="1" strokeLinejoin="round">
      {kind === "tower" && <Tower r={r} floors={floors} floor={floor} commercial={type === "office"} />}
      {kind === "house" && <House r={r} type={type} />}
      {kind === "plot" && <Plot r={r} />}
      {kind === "shop" && <Shop r={r} />}
      <line x1="8" y1={GROUND} x2={W - 8} y2={GROUND} stroke="var(--ink-2)" strokeWidth="1.4" />
      {[...Array(22)].map((_, i) => (
        <line key={i} x1={14 + i * 14} y1={GROUND + 2} x2={8 + i * 14} y2={GROUND + 8}
          strokeWidth="0.6" opacity="0.6" />
      ))}
    </g>
  );
}

export default function Elevation({ code, type, floors, floor, height = 180, label }: Props) {
  const title = label || `Elevation drawing of ${code}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={height} role="img" aria-label={title}
      preserveAspectRatio="xMidYMax meet" style={{ display: "block" }}>
      <title>{title}</title>
      <Drawing code={code} type={type} floors={floors} floor={floor} />
    </svg>
  );
}

/** A street of drawings side by side, sharing one ground line. */
export function Street({ items, height = 340 }: { items: Omit<Props, "height" | "label">[]; height?: number }) {
  const step = 230;
  const width = step * (items.length - 1) + W;
  return (
    <svg viewBox={`0 0 ${width} ${H}`} width="100%" height={height} preserveAspectRatio="xMidYMax meet"
      style={{ display: "block", overflow: "visible" }} aria-hidden="true">
      {items.map((it, i) => (
        <svg key={i} x={i * step} y={0} width={W} height={H} viewBox={`0 0 ${W} ${H}`} overflow="visible">
          <Drawing {...it} />
        </svg>
      ))}
    </svg>
  );
}

function Tower({ r, floors, floor, commercial }: { r: () => number; floors?: number | null;
  floor?: number | null; commercial: boolean }) {
  const total = Math.max(4, Math.min(floors || 6 + Math.floor(r() * 30), 60));
  const shown = Math.min(total, 22);
  const bw = 96 + Math.floor(r() * 56);
  const x0 = (W - bw) / 2 + (r() - 0.5) * 30;
  const top = 26 + (22 - shown) * 5.4;
  const fh = (GROUND - top - 14) / shown;
  const cols = Math.max(3, Math.floor(bw / 22));
  const cw = bw / cols;
  const unitRow = floor != null && floor > 0 ? Math.min(shown - 1, Math.round((floor / total) * shown)) : -1;
  const setback = r() > 0.5;
  const neighbour = 40 + r() * 60;
  return (
    <>
      <rect x={x0 - 58} y={GROUND - neighbour} width="44" height={neighbour} opacity="0.35" />
      <rect x={x0 + bw + 16} y={GROUND - neighbour * 0.7} width="38" height={neighbour * 0.7} opacity="0.35" />
      <rect x={x0} y={top} width={bw} height={GROUND - top} strokeWidth="1.3" stroke="var(--ink-2)" />
      {setback && <rect x={x0 + bw * 0.2} y={top - 12} width={bw * 0.6} height="12" />}
      <line x1={x0 + bw / 2} y1={setback ? top - 12 : top} x2={x0 + bw / 2} y2={(setback ? top - 12 : top) - 10} />
      <rect x={x0 + bw / 2 - 12} y={GROUND - 14} width="24" height="14" />
      {[...Array(shown)].map((_, row) => {
        const y = GROUND - 14 - (row + 1) * fh;
        const hit = row === unitRow;
        return (
          <g key={row}>
            <line x1={x0} y1={y} x2={x0 + bw} y2={y} opacity="0.45" />
            {[...Array(cols)].map((__, c) =>
              commercial ? (
                <rect key={c} x={x0 + c * cw + 1.5} y={y + 1.5} width={cw - 3} height={fh - 3} opacity="0.55" />
              ) : (
                <rect key={c} x={x0 + c * cw + cw * 0.25} y={y + fh * 0.22} width={cw * 0.5}
                  height={fh * 0.56} opacity={hit ? 1 : 0.7}
                  stroke={hit ? "var(--brass)" : undefined} fill={hit ? "var(--brass-tint)" : "none"}
                  strokeWidth={hit ? 1.3 : 1} />
              )
            )}
          </g>
        );
      })}
      {total > shown && (
        <text x={x0 + bw + 6} y={top + 10} fontSize="9" fill="var(--ink-3)" stroke="none">{total} fl</text>
      )}
    </>
  );
}

function House({ r, type }: { r: () => number; type: string }) {
  const units = type === "townhouse" ? 3 : 1;
  const storeys = type === "duplex" || type === "townhouse" ? 2 : 1 + Math.floor(r() * 2);
  const uw = units > 1 ? 70 : 130 + r() * 40;
  const x0 = (W - uw * units) / 2;
  const sh = 34;
  const pitched = r() > 0.4;
  const tree = 30 + r() * 20;
  return (
    <>
      <line x1={x0 - 30} y1={GROUND} x2={x0 - 30} y2={GROUND - tree * 0.5} />
      <circle cx={x0 - 30} cy={GROUND - tree * 0.5 - 12} r="13" opacity="0.6" />
      {[...Array(units)].map((_, u) => {
        const x = x0 + u * uw;
        const top = GROUND - storeys * sh;
        return (
          <g key={u}>
            <rect x={x} y={top} width={uw} height={storeys * sh} strokeWidth="1.3" stroke="var(--ink-2)" />
            {pitched ? (
              <polyline points={`${x - 6},${top} ${x + uw / 2},${top - 30} ${x + uw + 6},${top}`}
                strokeWidth="1.3" stroke="var(--ink-2)" />
            ) : (
              <rect x={x - 4} y={top - 6} width={uw + 8} height="6" />
            )}
            {[...Array(storeys)].map((__, s) => {
              const y = GROUND - (s + 1) * sh;
              const n = Math.max(2, Math.floor(uw / 34));
              return [...Array(n)].map((___, i) => {
                const wx = x + (uw / n) * i + (uw / n) * 0.28;
                if (s === 0 && i === Math.floor(n / 2)) {
                  return <rect key={`${s}-${i}`} x={wx} y={y + 8} width={(uw / n) * 0.44} height={sh - 8}
                    stroke="var(--verdigris)" />;
                }
                return <rect key={`${s}-${i}`} x={wx} y={y + 9} width={(uw / n) * 0.44} height={sh * 0.45} />;
              });
            })}
          </g>
        );
      })}
    </>
  );
}

function Plot({ r }: { r: () => number }) {
  const x0 = 60 + r() * 20;
  const w = 180 + r() * 30;
  return (
    <>
      <polygon points={`${x0},${GROUND} ${x0 + 30},${GROUND - 44} ${x0 + w + 20},${GROUND - 44} ${x0 + w},${GROUND}`}
        strokeDasharray="5 4" stroke="var(--verdigris)" />
      {[0, 1, 2, 3].map((i) => (
        <line key={i} x1={x0 + 12 + i * (w / 4)} y1={GROUND - 4} x2={x0 + 12 + i * (w / 4)} y2={GROUND - 16} strokeWidth="1.3" />
      ))}
      <text x={x0 + w / 2 - 14} y={GROUND - 20} fontSize="10" fill="var(--ink-3)" stroke="none">plot</text>
    </>
  );
}

function Shop({ r }: { r: () => number }) {
  const bw = 150 + r() * 40;
  const x0 = (W - bw) / 2;
  const top = GROUND - 92;
  return (
    <>
      <rect x={x0} y={top} width={bw} height={92} strokeWidth="1.3" stroke="var(--ink-2)" />
      <rect x={x0 + 8} y={top + 12} width={bw - 16} height="14" />
      <rect x={x0 + 8} y={GROUND - 50} width={bw - 16} height="50" stroke="var(--verdigris)" />
      <line x1={x0 + bw / 2} y1={GROUND - 50} x2={x0 + bw / 2} y2={GROUND} stroke="var(--verdigris)" />
      {[0, 1, 2].map((i) => (
        <rect key={i} x={x0 + 14 + i * ((bw - 28) / 3)} y={top + 34} width={(bw - 28) / 3 - 8} height="12" />
      ))}
    </>
  );
}
