"use client";

import { Activity, CheckCircle2, Clock, Coins, Gauge, Hash, RefreshCw, X } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { DataTable } from "@/components/data-table";
import { Markdown } from "@/components/markdown";
import { PageHeader, Section } from "@/components/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { StatCard } from "@/components/stat-card";
import { StatusBadge } from "@/components/status-badge";
import { TracePanel } from "@/components/trace-panel";
import { Button } from "@/components/ui/button";
import { useApi } from "@/hooks/use-api";
import { fmt } from "@/lib/format";
import type { MetricsSummary, Run, RunSummary } from "@/lib/types";

const axis = { fontSize: 11, fill: "var(--muted-foreground)" };

function RunDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { data: run, error, loading } = useApi<Run>(`/runs/${id}`);
  return (
    <aside className="scrollbar-thin flex w-[420px] shrink-0 flex-col overflow-y-auto border-l bg-sidebar/40" aria-label="Run detail">
      <div className="flex h-12 shrink-0 items-center justify-between border-b px-4">
        <span className="text-sm font-medium">Run detail</span>
        <Button variant="ghost" size="icon-sm" aria-label="Close run detail" onClick={onClose}>
          <X />
        </Button>
      </div>
      {loading && <LoadingState rows={6} className="p-4" />}
      {error && (
        <div className="p-4">
          <ErrorState message={error} />
        </div>
      )}
      {run && (
        <>
          <div className="space-y-2 border-b p-4">
            <p className="text-sm font-medium">{run.question}</p>
            <p className="text-[11px] text-muted-foreground">
              {run.user_id} · {run.role} · {fmt.datetime(run.ts)}
            </p>
            <div className="rounded-md border bg-card p-3">
              {run.answer ? <Markdown text={run.answer} /> : <p className="text-xs text-muted-foreground">{run.error?.message ?? "No answer"}</p>}
            </div>
          </div>
          <TracePanel run={run} events={run.events} toolCalls={run.tool_calls} live={false} />
        </>
      )}
    </aside>
  );
}

export default function RunsPage() {
  const runs = useApi<RunSummary[]>("/runs?limit=200", { intervalMs: 15_000 });
  const metrics = useApi<MetricsSummary>("/metrics/summary", { intervalMs: 15_000 });
  const [selected, setSelected] = useState<string | null>(null);
  const m = metrics.data;
  const tools = Object.entries(m?.tools ?? {}).map(([tool, t]) => ({ tool, ...t }));

  return (
    <div className="flex h-full min-h-0">
      <div className="scrollbar-thin min-w-0 flex-1 overflow-y-auto">
        <PageHeader
          title="Agent Runs"
          description="Every chat request is persisted with its plan, tool calls, evaluation, latency, tokens and cost."
          actions={
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                void runs.reload();
                void metrics.reload();
              }}
            >
              <RefreshCw /> Refresh
            </Button>
          }
        />
        <div className="space-y-6 p-6">
          {metrics.error && <ErrorState message={metrics.error} onRetry={() => void metrics.reload()} />}
          {metrics.loading && !m && <LoadingState rows={2} />}
          {m && m.runs > 0 && (
            <>
              <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
                <StatCard label="Runs" value={fmt.int(m.runs)} icon={Activity} hint="last 200" />
                <StatCard label="Eval pass rate" value={fmt.pct(m.eval_pass_rate)} icon={CheckCircle2} tone={(m.eval_pass_rate ?? 0) >= 0.9 ? "success" : "warning"} />
                <StatCard label="Avg latency" value={fmt.ms(m.avg_latency_ms)} icon={Clock} />
                <StatCard label="p95 latency" value={fmt.ms(m.p95_latency_ms)} icon={Gauge} />
                <StatCard label="Tokens" value={fmt.int(m.total_tokens)} icon={Hash} />
                <StatCard label="LLM cost" value={fmt.usd(m.total_cost_usd)} icon={Coins} />
              </div>
              <div className="grid gap-4 lg:grid-cols-3">
                <Section title="Tool calls by outcome" description="Denied = blocked by deterministic policy">
                  <div className="rounded-md border p-2">
                    <ResponsiveContainer width="100%" height={220}>
                      <BarChart data={tools} layout="vertical" margin={{ left: 40, right: 12 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
                        <XAxis type="number" tick={axis} tickLine={false} axisLine={false} allowDecimals={false} />
                        <YAxis type="category" dataKey="tool" tick={axis} tickLine={false} axisLine={false} width={120} />
                        <Tooltip contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }} cursor={{ fill: "var(--muted)", opacity: 0.4 }} />
                        <Legend wrapperStyle={{ fontSize: 11 }} />
                        <Bar dataKey="ok" stackId="a" fill="var(--chart-1)" name="ok" maxBarSize={28} />
                        <Bar dataKey="denied" stackId="a" fill="var(--warning)" name="denied" />
                        <Bar dataKey="error" stackId="a" fill="var(--destructive)" name="error" radius={[0, 3, 3, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </Section>
                <Section title="Tool latency">
                  <DataTable columns={["tool", "calls", "avg_ms"]} rows={tools} searchable={false} pageSize={8} renderCell={(c, v) => (c === "avg_ms" ? fmt.ms(v as number) : fmt.cell(v))} />
                </Section>
                <Section title="Run outcomes">
                  <div className="space-y-1.5 rounded-md border p-3">
                    {Object.entries(m.by_status ?? {}).map(([s, n]) => (
                      <div key={s} className="flex items-center justify-between text-xs">
                        <StatusBadge status={s} />
                        <span className="font-mono tabular-nums">{n}</span>
                      </div>
                    ))}
                  </div>
                </Section>
              </div>
            </>
          )}

          <Section title="Recent runs" description="Click a run to inspect its trace">
            {runs.loading && !runs.data && <LoadingState rows={6} />}
            {runs.error && <ErrorState message={runs.error} onRetry={() => void runs.reload()} />}
            {runs.data?.length === 0 && <EmptyState icon={Activity} title="No runs yet" description="Ask the AI Analyst a question to create the first run." />}
            {runs.data && runs.data.length > 0 && (
              <DataTable
                columns={["ts", "question", "user_id", "status", "duration_ms", "total_tokens", "cost_usd"]}
                rows={runs.data as unknown as Record<string, unknown>[]}
                pageSize={15}
                onRowClick={(r) => setSelected(String(r.id))}
                renderCell={(c, v) => {
                  if (c === "ts") return fmt.datetime(String(v));
                  if (c === "status") return <StatusBadge status={String(v)} />;
                  if (c === "duration_ms") return fmt.ms(v as number);
                  if (c === "cost_usd") return fmt.usd(v as number);
                  if (c === "question") return <span className="font-sans">{String(v)}</span>;
                  return fmt.cell(v);
                }}
              />
            )}
          </Section>
        </div>
      </div>
      {selected && <RunDetail key={selected} id={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}
