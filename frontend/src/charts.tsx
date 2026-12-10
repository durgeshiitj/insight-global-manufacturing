/** Dependency-free SVG/CSS charts. Colours come from CSS variables so light/dark both work. */

export function HBars({
  data,
  format = (n) => String(n),
}: {
  data: { label: string; value: number; color: string }[];
  format?: (n: number) => string;
}) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <ul className="hbars" role="list">
      {data.map((d) => (
        <li key={d.label}>
          <span className="hbars-label">{d.label}</span>
          <span className="hbars-track" aria-hidden>
            <span className="hbars-fill" style={{ width: `${(d.value / max) * 100}%`, background: d.color }} />
          </span>
          <span className="hbars-val">{format(d.value)}</span>
        </li>
      ))}
    </ul>
  );
}

export function Columns({ data, color = "var(--accent)" }: { data: { label: string; count: number }[]; color?: string }) {
  const max = Math.max(1, ...data.map((d) => d.count));
  return (
    <div className="cols" role="img" aria-label={data.map((d) => `${d.label}: ${d.count}`).join(", ")}>
      {data.map((d) => (
        <div className="col" key={d.label}>
          <span className="col-val">{d.count}</span>
          <span className="col-bar" style={{ height: `${(d.count / max) * 100}%`, background: color }} />
          <span className="col-label">{d.label}</span>
        </div>
      ))}
    </div>
  );
}

export function AreaTrend({ data }: { data: { label: string; count: number }[] }) {
  const W = 560, H = 160, P = { l: 28, r: 8, t: 10, b: 22 };
  const max = Math.max(4, ...data.map((d) => d.count));
  const x = (i: number) => P.l + (i / Math.max(1, data.length - 1)) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - v / max) * (H - P.t - P.b);
  const line = data.map((d, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(d.count).toFixed(1)}`).join(" ");
  const area = `${line} L${x(data.length - 1)},${H - P.b} L${x(0)},${H - P.b} Z`;
  const ticks = [0, Math.round(max / 2), max];
  return (
    <svg
      className="trend"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`Questions per day: ${data.map((d) => `${d.label} ${d.count}`).join(", ")}`}
    >
      {ticks.map((t) => (
        <g key={t}>
          <line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} className="grid" />
          <text x={P.l - 6} y={y(t) + 3} textAnchor="end" className="axis">{t}</text>
        </g>
      ))}
      <path d={area} fill="var(--accent)" opacity={0.14} />
      <path d={line} fill="none" stroke="var(--accent)" strokeWidth={2} strokeLinejoin="round" />
      {data.map((d, i) => (
        <circle key={i} cx={x(i)} cy={y(d.count)} r={2.5} fill="var(--accent)">
          <title>{`${d.label}: ${d.count}`}</title>
        </circle>
      ))}
      {[0, Math.floor((data.length - 1) / 2), data.length - 1].map((i) => (
        <text key={i} x={x(i)} y={H - 6} textAnchor={i === 0 ? "start" : i === data.length - 1 ? "end" : "middle"} className="axis">
          {data[i]?.label}
        </text>
      ))}
    </svg>
  );
}
