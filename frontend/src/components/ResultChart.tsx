"use client";

import { useState } from "react";
import { AggregateResult } from "@/lib/api";

// Default validated palette (dataviz reference), first four slots in fixed order: adjacent pairs pass CVD checks.
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"];
const MAX_SERIES = SERIES.length;

function niceTicks(max: number): number[] {
  if (max <= 0) return [0];
  const raw = max / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const ticks = [];
  for (let v = 0; v <= max + step * 0.001; v += step) ticks.push(Number(v.toPrecision(12)));
  if (ticks[ticks.length - 1] < max) ticks.push(Number((ticks[ticks.length - 1] + step).toPrecision(12)));
  return ticks;
}

const fmt = (v: number) =>
  Math.abs(v) >= 10000 ? `${Number((v / 1000).toPrecision(3))}K` : v.toLocaleString("ko-KR", { maximumFractionDigits: 2 });

/** Column or line chart of an aggregate result: one category per result row, one series per chosen measure.
 *  The result table above it is the table view. */
export default function ResultChart({ res }: { res: AggregateResult }) {
  const [hover, setHover] = useState<{ x: number; y: number; text: string } | null>(null);
  if (!res.chart || !res.rows.length) return null;
  const series = res.chart.measures.slice(0, MAX_SERIES);
  const cats = res.rows.map((r) => [r.district ?? "(분구 없음)", ...r.groups].filter((v) => v !== null && v !== "").join(" "));
  const values = res.rows.map((r) => series.map((m) => r.values[m] ?? 0));
  const min = Math.min(0, ...values.flat());
  const ticks = niceTicks(Math.max(0, ...values.flat()));
  const top = ticks[ticks.length - 1] || 1;
  const bottom = min < 0 ? -niceTicks(-min).slice(-1)[0] : 0;

  const pad = { l: 48, r: 12, t: 12, b: 40 };
  const band = Math.max(36, Math.min(80, 640 / cats.length));
  const width = pad.l + pad.r + band * cats.length;
  const height = 220;
  const plotH = height - pad.t - pad.b;
  const y = (v: number) => pad.t + ((top - v) / (top - bottom)) * plotH;
  const cx = (i: number) => pad.l + band * i + band / 2;
  const barW = Math.min(24, (band * 0.7) / series.length - 2);
  const isBar = res.chart.type === "bar";
  const label = (m: number) => res.measure_labels[m];

  return (
    <figure className="relative mt-3">
      {series.length > 1 && (
        <figcaption className="mb-1 flex flex-wrap gap-3 text-[11px] text-slate-600">
          {series.map((m, k) => (
            <span key={m} className="flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: SERIES[k] }} />
              {label(m)}
            </span>
          ))}
        </figcaption>
      )}
      {res.chart.measures.length > MAX_SERIES && (
        <p className="text-[11px] text-slate-500">화면에는 앞의 {MAX_SERIES}개 계열만 그려요. 엑셀에는 모두 들어가요.</p>
      )}
      <div className="overflow-x-auto">
        <svg width={width} height={height} role="img" className="block"
          aria-label={`${res.title} ${isBar ? "막대" : "선"} 차트: ${series.map(label).join(", ")}`}
          onMouseLeave={() => setHover(null)}>
          {ticks.concat(bottom < 0 ? [bottom] : []).map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="#e5e7eb" strokeWidth={1} />
              <text x={pad.l - 6} y={y(t)} dy="0.32em" textAnchor="end" className="fill-slate-500 text-[10px] tabular-nums">{fmt(t)}</text>
            </g>
          ))}
          <line x1={pad.l} x2={width - pad.r} y1={y(0)} y2={y(0)} stroke="#9ca3af" strokeWidth={1} />
          {cats.map((c, i) => (
            <text key={c + i} x={cx(i)} y={height - pad.b + 14} textAnchor="middle" className="fill-slate-600 text-[10px]">{c}</text>
          ))}
          {series.length === 1 && <text x={pad.l} y={height - 6} className="fill-slate-500 text-[10px]">{label(series[0])}</text>}
          {isBar
            ? values.map((vals, i) =>
                vals.map((v, k) => {
                  const x = cx(i) - (series.length * (barW + 2) - 2) / 2 + k * (barW + 2);
                  const y0 = y(Math.max(v, 0));
                  const h = Math.max(Math.abs(y(v) - y(0)), v === 0 ? 0 : 1);
                  const r = Math.min(4, h, barW / 2);
                  // 4px rounded data end, square at the baseline
                  const d = v >= 0
                    ? `M${x},${y0 + h} V${y0 + r} Q${x},${y0} ${x + r},${y0} H${x + barW - r} Q${x + barW},${y0} ${x + barW},${y0 + r} V${y0 + h} Z`
                    : `M${x},${y(0)} V${y(0) + h - r} Q${x},${y(0) + h} ${x + r},${y(0) + h} H${x + barW - r} Q${x + barW},${y(0) + h} ${x + barW},${y(0) + h - r} V${y(0)} Z`;
                  return (
                    <g key={`${i}-${k}`}>
                      <path d={d} fill={SERIES[k]} />
                      <rect x={x - 1} y={pad.t} width={barW + 2} height={plotH} fill="transparent"
                        onMouseEnter={() => setHover({ x: x + barW / 2, y: y0, text: `${cats[i]} · ${label(series[k])}: ${v.toLocaleString("ko-KR")}` })} />
                    </g>
                  );
                }),
              )
            : series.map((m, k) => (
                <g key={m}>
                  <polyline fill="none" stroke={SERIES[k]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
                    points={values.map((vals, i) => `${cx(i)},${y(vals[k])}`).join(" ")} />
                  {values.map((vals, i) => (
                    <circle key={i} cx={cx(i)} cy={y(vals[k])} r={4} fill={SERIES[k]} stroke="#fff" strokeWidth={2}
                      onMouseEnter={() => setHover({ x: cx(i), y: y(vals[k]), text: `${cats[i]} · ${label(m)}: ${vals[k].toLocaleString("ko-KR")}` })} />
                  ))}
                  {values.map((vals, i) => (
                    <rect key={`hit-${i}`} x={cx(i) - band / 2} y={pad.t} width={band} height={plotH} fill="transparent"
                      onMouseEnter={() => setHover({ x: cx(i), y: y(vals[k]), text: `${cats[i]} · ${series.map((s, j) => `${label(s)} ${vals[j].toLocaleString("ko-KR")}`).join(" · ")}` })} />
                  ))}
                </g>
              ))}
        </svg>
      </div>
      {hover && (
        <div className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full whitespace-nowrap rounded bg-slate-800 px-2 py-1 text-[11px] text-white shadow"
          style={{ left: hover.x, top: hover.y + (series.length > 1 ? 18 : 0) - 6 }}>
          {hover.text}
        </div>
      )}
    </figure>
  );
}
