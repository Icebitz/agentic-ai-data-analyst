"use client";

import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { fmt } from "@/lib/format";

const isNum = (v: unknown) => typeof v === "number" && Number.isFinite(v);

/** Picks a sensible chart for a query result: line for year/month series, bar for categories. */
export function inferChart(columns: string[], rows: unknown[][]) {
  if (rows.length < 2 || rows.length > 60) return null;
  const numericIdx = columns.map((_, i) => i).filter((i) => rows.every((r) => r[i] == null || isNum(r[i])));
  const valueIdx =
    numericIdx.find((i) => /revenue|amount|value|total/i.test(columns[i])) ??
    numericIdx.find((i) => !/^(year|month|.*_id)$/i.test(columns[i]));
  if (valueIdx == null) return null;
  const yi = columns.indexOf("year");
  const mi = columns.indexOf("month");
  if (yi >= 0 && mi >= 0) {
    return {
      kind: "line" as const,
      metric: columns[valueIdx],
      data: rows.map((r) => ({ label: `${r[yi]}-${String(r[mi]).padStart(2, "0")}`, value: r[valueIdx] as number })),
    };
  }
  const labelIdx = columns.findIndex((_, i) => !numericIdx.includes(i));
  if (labelIdx < 0) return null;
  return {
    kind: "bar" as const,
    metric: columns[valueIdx],
    data: rows.map((r) => ({ label: String(r[labelIdx]), value: r[valueIdx] as number })),
  };
}

const axis = { fontSize: 11, fill: "var(--muted-foreground)" };

export function ResultChart({ columns, rows, height = 220 }: { columns: string[]; rows: unknown[][]; height?: number }) {
  const chart = inferChart(columns, rows);
  if (!chart) return null;
  const money = /revenue|amount|value/i.test(chart.metric);
  const tick = (v: number) => (money ? `$${Intl.NumberFormat("en-US", { notation: "compact" }).format(v)}` : fmt.num(v));
  const tooltip = (
    <Tooltip
      cursor={{ fill: "var(--muted)", opacity: 0.4 }}
      contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
      labelStyle={{ color: "var(--muted-foreground)" }}
      formatter={(v) => [money ? fmt.usd(Number(v), 2) : fmt.num(Number(v)), chart.metric]}
    />
  );
  return (
    <div className="rounded-md border p-2" role="img" aria-label={`${chart.kind} chart of ${chart.metric}`}>
      <ResponsiveContainer width="100%" height={height}>
        {chart.kind === "line" ? (
          <LineChart data={chart.data} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
            <XAxis dataKey="label" tick={axis} tickLine={false} axisLine={false} minTickGap={16} />
            <YAxis tick={axis} tickLine={false} axisLine={false} tickFormatter={tick} width={56} />
            {tooltip}
            <Line type="monotone" dataKey="value" stroke="var(--chart-1)" strokeWidth={2} dot={false} />
          </LineChart>
        ) : (
          <BarChart data={chart.data} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
            <XAxis dataKey="label" tick={axis} tickLine={false} axisLine={false} interval={0} tickFormatter={(v: string) => (v.length > 14 ? `${v.slice(0, 13)}…` : v)} />
            <YAxis tick={axis} tickLine={false} axisLine={false} tickFormatter={tick} width={56} />
            {tooltip}
            <Bar dataKey="value" fill="var(--chart-1)" radius={[3, 3, 0, 0]} maxBarSize={44} />
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
