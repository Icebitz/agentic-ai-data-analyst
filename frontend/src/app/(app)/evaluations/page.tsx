"use client";

import { CheckCircle2, FlaskConical, Loader2, Play, ShieldCheck, Trophy, XCircle } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";

import { DataTable } from "@/components/data-table";
import { Markdown } from "@/components/markdown";
import { PageHeader, Section } from "@/components/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { StatCard } from "@/components/stat-card";
import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { api, errorMessage } from "@/lib/api";
import { fmt } from "@/lib/format";
import type { EvalCase, EvalResults, EvalSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

const axis = { fontSize: 11, fill: "var(--muted-foreground)" };
const tooltipStyle = { background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 };

function SummaryCards({ s }: { s: EvalSummary }) {
  const tone = (v: number) => (v >= 0.95 ? "success" : v >= 0.8 ? "warning" : "danger");
  return (
    <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">
      <StatCard label="Pass rate" value={fmt.pct(s.pass_rate)} hint={`${s.passed}/${s.cases} cases`} tone={tone(s.pass_rate)} />
      <StatCard label="Correctness" value={fmt.pct(s.correctness)} tone={tone(s.correctness)} />
      <StatCard label="Numeric accuracy" value={fmt.pct(s.numerical_accuracy)} tone={tone(s.numerical_accuracy)} />
      <StatCard label="Faithfulness" value={fmt.pct(s.faithfulness)} tone={tone(s.faithfulness)} />
      <StatCard label="Tool selection" value={fmt.pct(s.tool_selection_accuracy)} tone={tone(s.tool_selection_accuracy)} />
      <StatCard label="Security compliance" value={fmt.pct(s.security_compliance)} tone={s.security_compliance === 1 ? "success" : "danger"} />
      <StatCard label="Completeness" value={fmt.pct(s.completeness)} />
      <StatCard label="LLM judge" value={s.judge_score == null ? "n/a" : fmt.pct(s.judge_score)} hint={s.judge_score == null ? "disabled or mock mode" : undefined} />
      <StatCard label="Avg latency" value={fmt.ms(s.avg_latency_ms)} />
      <StatCard label="p95 latency" value={fmt.ms(s.p95_latency_ms)} />
      <StatCard label="Tokens" value={fmt.int(s.total_tokens)} />
      <StatCard label="Total cost" value={fmt.usd(s.total_cost_usd)} hint={`${fmt.usd(s.avg_cost_usd)} / case`} />
    </div>
  );
}

function CaseDetail({ c }: { c: EvalCase }) {
  return (
    <div className="space-y-2 rounded-lg border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        {c.passed ? <CheckCircle2 className="size-4 text-success" /> : <XCircle className="size-4 text-destructive" />}
        <span className="font-mono text-xs">{c.id}</span>
        <span className="rounded bg-muted px-1.5 text-[11px]">{c.category}</span>
        <span className="rounded bg-muted px-1.5 text-[11px]">role: {c.role}</span>
        <span className="text-[11px] text-muted-foreground">
          status <StatusBadge status={c.status} /> expected <StatusBadge status={c.expected_status} />
        </span>
      </div>
      <p className="text-sm font-medium">{c.question}</p>
      <div className="rounded-md border p-3">
        <Markdown text={c.answer || "(no answer)"} />
      </div>
      <p className="text-[11px] text-muted-foreground">
        Tools: <span className="font-mono">{c.tools_used.join(", ") || "none"}</span>
        {c.missing_numbers.length > 0 && <span className="text-destructive"> · missing expected numbers: {c.missing_numbers.join(", ")}</span>}
      </p>
    </div>
  );
}

function GoldenTab({ g }: { g: NonNullable<EvalResults["golden"]> }) {
  const [selected, setSelected] = useState<EvalCase | null>(null);
  const categories = Object.entries(g.summary.by_category).map(([category, v]) => ({ category, passed: v.passed, failed: v.cases - v.passed }));
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>
          Generated {fmt.datetime(g.generated_at)} · LLM mode <span className="font-mono">{g.llm_mode}</span> · model <span className="font-mono">{g.model}</span>
        </span>
        <span className="ml-auto">
          Regression vs baseline: <StatusBadge status={g.regression.status === "ok" ? "passed" : g.regression.status === "no_baseline" ? "no baseline" : "failed"} className="ml-1" />
        </span>
      </div>
      {g.regression.regressions.length > 0 && <ErrorState message={`Regressions: ${g.regression.regressions.join(", ")}`} />}
      <SummaryCards s={g.summary} />
      <Section title="Results by category">
        <div className="rounded-md border p-2">
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={categories} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="category" tick={axis} tickLine={false} axisLine={false} interval={0} />
              <YAxis tick={axis} tickLine={false} axisLine={false} allowDecimals={false} width={28} />
              <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "var(--muted)", opacity: 0.4 }} />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="passed" stackId="a" fill="var(--chart-1)" />
              <Bar dataKey="failed" stackId="a" fill="var(--destructive)" radius={[3, 3, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Section>
      <Section title={`Golden cases (${g.cases.length})`} description="Click a case to see the answer and tools used">
        <DataTable
          columns={["passed", "id", "category", "role", "status", "numerical_accuracy", "tool_selection", "security_compliant", "latency_ms"]}
          rows={g.cases as unknown as Record<string, unknown>[]}
          pageSize={10}
          onRowClick={(r) => setSelected(r as unknown as EvalCase)}
          renderCell={(c, v) => {
            if (c === "passed") return v ? <CheckCircle2 className="size-3.5 text-success" /> : <XCircle className="size-3.5 text-destructive" />;
            if (c === "status") return <StatusBadge status={String(v)} />;
            if (c === "security_compliant") return v ? <ShieldCheck className="size-3.5 text-success" /> : <XCircle className="size-3.5 text-destructive" />;
            if (c === "numerical_accuracy" || c === "tool_selection") return fmt.pct(v as number, 0);
            if (c === "latency_ms") return fmt.ms(v as number);
            return fmt.cell(v);
          }}
        />
        {selected && <CaseDetail c={selected} />}
      </Section>
      {g.skipped.length > 0 && <p className="text-xs text-muted-foreground">Skipped: {g.skipped.join(", ")}</p>}
    </div>
  );
}

function AbTab({ ab }: { ab: NonNullable<EvalResults["ab"]> }) {
  const metrics: [string, keyof EvalSummary][] = [
    ["Pass rate", "pass_rate"],
    ["Numeric accuracy", "numerical_accuracy"],
    ["Tool selection", "tool_selection_accuracy"],
    ["Security", "security_compliance"],
  ];
  const chart = metrics.map(([label, key]) => ({ metric: label, ...Object.fromEntries(ab.variants.map((v) => [v.name, v.summary[key] as number])) }));
  return (
    <div className="space-y-6">
      <div className="flex items-start gap-3 rounded-lg border border-primary/30 bg-primary/5 p-4">
        <Trophy className="mt-0.5 size-4 text-primary" />
        <div>
          <p className="text-sm font-medium">Winner: {ab.winner}</p>
          <p className="text-xs text-muted-foreground">{ab.conclusion}</p>
        </div>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        {ab.variants.map((v) => (
          <div key={v.name} className={cn("rounded-lg border p-4", v.name === ab.winner && "border-primary/40")}>
            <div className="flex items-center gap-2">
              <span className="font-mono text-sm font-medium">{v.name}</span>
              {v.name === ab.winner && <span className="rounded bg-primary/10 px-1.5 text-[10px] text-primary">winner</span>}
            </div>
            <p className="mt-1 text-xs text-muted-foreground">{v.description}</p>
            <dl className="mt-3 grid grid-cols-2 gap-y-1 text-xs">
              <dt className="text-muted-foreground">Pass rate</dt>
              <dd className="text-right font-mono">{fmt.pct(v.summary.pass_rate)}</dd>
              <dt className="text-muted-foreground">Numeric accuracy</dt>
              <dd className="text-right font-mono">{fmt.pct(v.summary.numerical_accuracy)}</dd>
              <dt className="text-muted-foreground">Avg latency</dt>
              <dd className="text-right font-mono">{fmt.ms(v.summary.avg_latency_ms)}</dd>
              <dt className="text-muted-foreground">Cost</dt>
              <dd className="text-right font-mono">{fmt.usd(v.summary.total_cost_usd)}</dd>
            </dl>
          </div>
        ))}
      </div>
      <div className="rounded-md border p-2">
        <ResponsiveContainer width="100%" height={220}>
          <BarChart data={chart} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
            <XAxis dataKey="metric" tick={axis} tickLine={false} axisLine={false} />
            <YAxis tick={axis} tickLine={false} axisLine={false} domain={[0, 1]} tickFormatter={(v: number) => `${v * 100}%`} width={40} />
            <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt.pct(Number(v))} cursor={{ fill: "var(--muted)", opacity: 0.4 }} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {ab.variants.map((v, i) => (
              <Bar key={v.name} dataKey={v.name} fill={`var(--chart-${i + 1})`} radius={[3, 3, 0, 0]} maxBarSize={40} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function ShadowTab({ sh }: { sh: NonNullable<EvalResults["shadow"]> }) {
  return (
    <div className="space-y-6">
      <div className={cn("flex items-start gap-3 rounded-lg border p-4", sh.cutover_ready ? "border-success/30 bg-success/5" : "border-warning/30 bg-warning/5")}>
        {sh.cutover_ready ? <CheckCircle2 className="mt-0.5 size-4 text-success" /> : <XCircle className="mt-0.5 size-4 text-warning" />}
        <div>
          <p className="text-sm font-medium">
            {sh.cutover_ready ? "Cutover ready" : "Cutover blocked"}: <span className="font-mono">{sh.current}</span> → <span className="font-mono">{sh.candidate}</span>
          </p>
          <p className="text-xs text-muted-foreground">{sh.recommendation}</p>
        </div>
      </div>
      <Section title="Shadow metrics" description={`Same governed queries against both datasets · tolerance ±${sh.tolerance_pct}%`}>
        <DataTable
          columns={["metric", "current", "candidate", "diff", "diff_pct", "within_tolerance"]}
          rows={sh.metrics as unknown as Record<string, unknown>[]}
          searchable={false}
          renderCell={(c, v) => {
            if (c === "within_tolerance") return v ? <CheckCircle2 className="size-3.5 text-success" /> : <XCircle className="size-3.5 text-destructive" />;
            if (c === "diff_pct") return <span className={cn(Math.abs(Number(v)) > sh.tolerance_pct && "text-destructive")}>{Number(v).toFixed(3)}%</span>;
            return fmt.cell(v);
          }}
        />
      </Section>
      {sh.engine_parity && (
        <Section title="Engine parity (DuckDB vs PySpark)" description="Same comparison computed by both engines">
          <DataTable
            columns={["check", "duckdb", "spark", "match"]}
            rows={[
              ...Object.entries(sh.engine_parity.keys).map(([check, v]) => ({ check, ...v })),
              { check: "column_changes", duckdb: "—", spark: "—", match: sh.engine_parity.column_changes_match },
            ]}
            searchable={false}
            renderCell={(c, v) => (c === "match" ? v ? <CheckCircle2 className="size-3.5 text-success" /> : <XCircle className="size-3.5 text-destructive" /> : fmt.cell(v))}
          />
        </Section>
      )}
    </div>
  );
}

function HistoryTab({ history }: { history: EvalResults["history"] }) {
  if (history.length === 0) return <EmptyState title="No history yet" description="Each golden run appends a history entry." />;
  const data = history.map((h) => ({ ...h, label: fmt.datetime(h.generated_at) }));
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Section title="Quality over time">
        <div className="rounded-md border p-2">
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="label" tick={axis} tickLine={false} axisLine={false} minTickGap={24} />
              <YAxis tick={axis} tickLine={false} axisLine={false} domain={[0, 1]} tickFormatter={(v: number) => `${v * 100}%`} width={40} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt.pct(Number(v))} />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Line type="monotone" dataKey="pass_rate" stroke="var(--chart-1)" strokeWidth={2} dot={{ r: 2 }} />
              <Line type="monotone" dataKey="numerical_accuracy" stroke="var(--chart-2)" strokeWidth={2} dot={{ r: 2 }} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </Section>
      <Section title="Latency over time">
        <div className="rounded-md border p-2">
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="label" tick={axis} tickLine={false} axisLine={false} minTickGap={24} />
              <YAxis tick={axis} tickLine={false} axisLine={false} tickFormatter={(v: number) => fmt.ms(v)} width={56} />
              <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt.ms(Number(v))} />
              <Line type="monotone" dataKey="avg_latency_ms" name="avg latency" stroke="var(--chart-3)" strokeWidth={2} dot={{ r: 2 }} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </Section>
    </div>
  );
}

export default function EvaluationsPage() {
  const { auth } = useAuth();
  const [starting, setStarting] = useState(false);
  const [watching, setWatching] = useState(false);
  const { data, error, loading, reload, setData } = useApi<EvalResults>("/evaluations/results", { intervalMs: watching ? undefined : 10_000 });
  const running = starting || (data?.status.running ?? false);

  const start = async (suite: string) => {
    setStarting(true);
    try {
      const res = await api.post<{ status: string }>("/evaluations/run", { suite });
      toast.info(res.status === "already_running" ? "An evaluation is already running" : `Started ${suite} evaluation`);
      setWatching(true);
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        const latest = await api.get<EvalResults>("/evaluations/results");
        setData(latest);
        setStarting(false);
        if (!latest.status.running) {
          if (latest.status.error) toast.error(`Evaluation failed: ${latest.status.error}`);
          else toast.success("Evaluation finished");
          break;
        }
      }
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setStarting(false);
      setWatching(false);
    }
  };

  const canRun = auth?.permissions.can_run_evaluations;
  const hasReports = !!(data && (data.golden || data.ab || data.shadow));
  return (
    <div className="scrollbar-thin h-full overflow-y-auto">
      <PageHeader
        title="Evaluations"
        description="Golden dataset, A/B variants and shadow cutover checks. Deterministic scoring; the LLM judge is an extra signal and never overrides security."
        actions={
          canRun ? (
            <>
              {running && (
                <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Loader2 className="size-3.5 animate-spin" /> running {data?.status.suite}…
                </span>
              )}
              {(["golden", "ab", "shadow", "all"] as const).map((s) => (
                <Button key={s} size="sm" variant={s === "golden" ? "default" : "outline"} disabled={running} onClick={() => void start(s)}>
                  {s === "golden" && <Play />} {s === "all" ? "Run all" : s === "ab" ? "A/B" : s[0].toUpperCase() + s.slice(1)}
                </Button>
              ))}
            </>
          ) : (
            <span className="text-xs text-muted-foreground">Your role can view but not run evaluations</span>
          )
        }
      />
      {!hasReports && (loading || error || data) && (
        <div className="space-y-4 p-6">
          {loading && !data && <LoadingState rows={6} />}
          {error && <ErrorState message={error} onRetry={() => void reload()} />}
          {data?.status.error && !running && <ErrorState message={`Last run failed: ${data.status.error}`} />}
          {data && <EmptyState icon={FlaskConical} title="No evaluation reports yet" description="Run the golden suite to generate the first report." />}
        </div>
      )}
      {hasReports && data && (
        <Tabs defaultValue={data.golden ? "golden" : data.ab ? "ab" : "shadow"} className="gap-0">
          <TabsList className="px-4">
            <TabsTrigger value="golden" disabled={!data.golden}>
              Golden set
            </TabsTrigger>
            <TabsTrigger value="ab" disabled={!data.ab}>
              A/B test
            </TabsTrigger>
            <TabsTrigger value="shadow" disabled={!data.shadow}>
              Shadow run
            </TabsTrigger>
            <TabsTrigger value="history">History</TabsTrigger>
          </TabsList>
          <div className="space-y-4 p-6">
            {data.status.error && !running && <ErrorState message={`Last run failed: ${data.status.error}`} />}
            <TabsContent value="golden">{data.golden && <GoldenTab g={data.golden} />}</TabsContent>
            <TabsContent value="ab">{data.ab && <AbTab ab={data.ab} />}</TabsContent>
            <TabsContent value="shadow">{data.shadow && <ShadowTab sh={data.shadow} />}</TabsContent>
            <TabsContent value="history">
              <HistoryTab history={data.history} />
            </TabsContent>
          </div>
        </Tabs>
      )}
    </div>
  );
}
