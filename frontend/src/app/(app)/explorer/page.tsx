"use client";

import { Database, EyeOff, GitCompare, KeyRound, Layers, Loader2, Lock, Play, ShieldCheck, TableProperties } from "lucide-react";
import { useState } from "react";

import { CodeBlock } from "@/components/code-block";
import { DataTable } from "@/components/data-table";
import { ExportDialog } from "@/components/export-dialog";
import { Section } from "@/components/page-header";
import { inferChart, ResultChart } from "@/components/result-chart";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { StatCard } from "@/components/stat-card";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { api, ApiError, errorMessage } from "@/lib/api";
import { fmt } from "@/lib/format";
import type { Comparison, Dataset, DatasetSchema, QualityReport, QueryResult } from "@/lib/types";
import { cn } from "@/lib/utils";

function AccessBadge({ access, sensitivity }: { access: string; sensitivity: string | null }) {
  if (!sensitivity) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="inline-flex items-center gap-1">
      <span className="rounded bg-muted px-1 font-mono text-[10px]">{sensitivity}</span>
      {access === "mask" ? (
        <span className="inline-flex items-center gap-0.5 text-[10px] text-warning">
          <EyeOff className="size-3" />
          masked
        </span>
      ) : (
        <span className="inline-flex items-center gap-0.5 text-[10px] text-success">
          <ShieldCheck className="size-3" />
          visible
        </span>
      )}
    </span>
  );
}

function SchemaTab({ schema }: { schema: DatasetSchema }) {
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
        <StatCard label="Rows" value={fmt.int(schema.row_count)} icon={Layers} />
        <StatCard label="Columns visible" value={schema.columns.length} hint={schema.hidden_columns ? `${schema.hidden_columns} hidden by policy` : undefined} icon={TableProperties} />
        <StatCard label="Primary key" value={<span className="font-mono text-sm">{schema.primary_key}</span>} icon={KeyRound} />
        <StatCard label="Format" value={<span className="text-sm">{schema.format}</span>} hint={`${schema.file_count} file(s) · ${fmt.bytes(schema.size_bytes)}`} icon={Database} />
        <StatCard label="Partitions" value={<span className="font-mono text-sm">{schema.partition_keys.join(", ") || "none"}</span>} />
      </div>
      <DataTable
        columns={["name", "type", "nullable", "sensitivity", "description"]}
        rows={schema.columns.map((c) => ({ ...c, nullable: c.nullable ? "yes" : "no" }))}
        pageSize={25}
        searchable={false}
        dense={false}
        renderCell={(col, v, row) => {
          if (col === "name")
            return (
              <span className="font-medium">
                {String(v)}
                {row.partition_key ? <span className="ml-1.5 rounded bg-primary/10 px-1 text-[10px] text-primary">partition</span> : null}
              </span>
            );
          if (col === "sensitivity") return <AccessBadge access={String(row.access)} sensitivity={v as string | null} />;
          if (col === "description") return <span className="font-sans text-muted-foreground">{(v as string) ?? ""}</span>;
          return fmt.cell(v);
        }}
      />
      <p className="text-[11px] text-muted-foreground">
        Location: <span className="font-mono">{schema.location}</span>
      </p>
    </div>
  );
}

function PreviewTab({ name }: { name: string }) {
  const { data, error, loading, reload } = useApi<QueryResult>(`/datasets/${name}/preview?limit=50`);
  if (loading) return <LoadingState rows={6} />;
  if (error) return <ErrorState message={error} onRetry={() => void reload()} />;
  if (!data) return null;
  return (
    <div className="space-y-2">
      <DataTable columns={data.columns} rows={data.rows} masked={data.masked_columns} pageSize={15} />
      <p className="text-[11px] text-muted-foreground">
        First {data.row_count} rows · {fmt.ms(data.elapsed_ms)} · executed in your role&apos;s scope
        {data.masked_columns.length > 0 && ` · masked: ${data.masked_columns.join(", ")}`}
      </p>
    </div>
  );
}

function QualityTab({ name }: { name: string }) {
  const { data, error, loading, reload } = useApi<QualityReport>(`/datasets/${name}/quality`);
  if (loading) return <LoadingState rows={6} />;
  if (error) return <ErrorState message={error} onRetry={() => void reload()} />;
  if (!data) return null;
  const tone = data.quality_score >= 0.98 ? "success" : data.quality_score >= 0.9 ? "warning" : "danger";
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <StatCard label="Quality score" value={fmt.pct(data.quality_score)} tone={tone} />
        <StatCard label="Rows" value={fmt.int(data.row_count)} hint={`${fmt.int(data.distinct_keys)} distinct keys`} />
        <StatCard label="Duplicate key rows" value={fmt.int(data.duplicate_key_rows)} tone={data.duplicate_key_rows ? "warning" : "default"} />
        <StatCard label="Exact duplicate rows" value={fmt.int(data.exact_duplicate_rows)} tone={data.exact_duplicate_rows ? "warning" : "default"} />
      </div>
      <Section title="Issues">
        {data.issues.length === 0 ? (
          <p className="text-xs text-success">No issues detected.</p>
        ) : (
          <ul className="space-y-1 text-xs">
            {data.issues.map((i) => (
              <li key={i} className="rounded-md border border-warning/25 bg-warning/5 px-2.5 py-1.5">
                {i}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Column profile">
        <DataTable
          columns={["name", "type", "nulls", "null_pct", "distinct", "access"]}
          rows={data.columns}
          pageSize={20}
          searchable={false}
          renderCell={(col, v) => {
            if (col === "null_pct")
              return (
                <div className="flex items-center gap-2">
                  <Progress value={Math.min(100, Number(v))} className="h-1 w-16" />
                  <span>{Number(v).toFixed(2)}%</span>
                </div>
              );
            return fmt.cell(v);
          }}
        />
      </Section>
    </div>
  );
}

function ComparePanel({ datasets }: { datasets: Dataset[] }) {
  const { auth } = useAuth();
  const names = datasets.map((d) => d.name);
  const [base, setBase] = useState(names.includes("transactions") ? "transactions" : (names[0] ?? ""));
  const [candidate, setCandidate] = useState(names.includes("transactions_v2") ? "transactions_v2" : (names[1] ?? ""));
  const [engine, setEngine] = useState<"sql" | "spark">("sql");
  const [result, setResult] = useState<Comparison | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const sparkAllowed = auth?.permissions.spark_jobs.includes("compare_datasets") ?? false;

  const run = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api.post<Comparison>("/datasets/compare", { base, candidate, engine }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const drift = result?.schema_drift;
  const schema = result?.schema;
  const typeChanges = drift
    ? Object.entries(drift.type_changes).map(([c, t]) => `${c}: ${t.from} → ${t.to}`)
    : schema
      ? Object.entries(schema.type_changes).map(([c, t]) => `${c}: ${t.replace(" -> ", " → ")}`)
      : [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-2">
        {[
          { label: "Base", value: base, set: setBase },
          { label: "Candidate", value: candidate, set: setCandidate },
        ].map((s) => (
          <div key={s.label} className="space-y-1">
            <div className="text-[11px] text-muted-foreground">{s.label}</div>
            <Select value={s.value} onValueChange={s.set}>
              <SelectTrigger className="w-48" aria-label={s.label}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {names.map((n) => (
                  <SelectItem key={n} value={n}>
                    {n}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ))}
        <div className="space-y-1">
          <div className="text-[11px] text-muted-foreground">Engine</div>
          <div className="flex rounded-lg border p-0.5" role="radiogroup" aria-label="Engine">
            {(["sql", "spark"] as const).map((e) => (
              <button
                key={e}
                role="radio"
                aria-checked={engine === e}
                disabled={e === "spark" && !sparkAllowed}
                onClick={() => setEngine(e)}
                title={e === "spark" && !sparkAllowed ? "Your role may not run Spark jobs" : undefined}
                className={cn("h-6 rounded-md px-2.5 text-xs disabled:opacity-40", engine === e ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}
              >
                {e === "sql" ? "SQL (DuckDB)" : "PySpark job"}
              </button>
            ))}
          </div>
        </div>
        <Button onClick={run} disabled={busy || !base || !candidate || base === candidate}>
          {busy ? <Loader2 className="animate-spin" /> : <GitCompare />} Compare
        </Button>
        {busy && engine === "spark" && <span className="text-xs text-muted-foreground">Spark jobs take ~10–20 s locally…</span>}
      </div>

      {error && <ErrorState message={error} />}
      {!result && !error && !busy && (
        <EmptyState icon={GitCompare} title="Compare two datasets" description="Reconciles row counts, missing and duplicate keys, column-level value changes and schema drift." />
      )}
      {busy && <LoadingState rows={5} />}
      {result && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
            <StatCard label="Base rows" value={fmt.int(result.row_counts?.base)} />
            <StatCard label="Candidate rows" value={fmt.int(result.row_counts?.candidate)} hint={result.row_counts?.difference != null ? `Δ ${fmt.int(result.row_counts.difference)}` : undefined} />
            <StatCard label="Missing in candidate" value={fmt.int(result.missing_in_candidate)} tone={result.missing_in_candidate ? "danger" : "success"} />
            <StatCard label="Extra in candidate" value={fmt.int(result.extra_in_candidate)} tone={result.extra_in_candidate ? "warning" : "success"} />
            <StatCard label="Duplicate keys" value={fmt.int(result.duplicate_keys_in_candidate)} hint={`${fmt.int(result.duplicate_extra_rows_in_candidate)} extra rows`} tone={result.duplicate_keys_in_candidate ? "warning" : "success"} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Column value changes" description={`Joined on ${result.key}`}>
              <DataTable
                columns={["column", "changed", "nulls_introduced"]}
                rows={Object.entries(result.column_changes).map(([column, v]) => ({ column, ...v }))}
                searchable={false}
                emptyText="No value changes in shared columns"
              />
            </Section>
            <Section title="Schema drift">
              <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-1.5 rounded-md border p-3 text-xs">
                <dt className="text-muted-foreground">Removed</dt>
                <dd className="font-mono">{(drift?.removed_columns ?? schema?.removed_columns ?? []).join(", ") || "none"}</dd>
                <dt className="text-muted-foreground">Added</dt>
                <dd className="font-mono">{(drift?.added_columns ?? schema?.added_columns ?? []).join(", ") || "none"}</dd>
                {drift && (
                  <>
                    <dt className="text-muted-foreground">Probable renames</dt>
                    <dd className="font-mono">
                      {Object.entries(drift.probable_renames)
                        .map(([a, b]) => `${a} → ${b}`)
                        .join(", ") || "none"}
                    </dd>
                  </>
                )}
                <dt className="text-muted-foreground">Type changes</dt>
                <dd className="font-mono">{typeChanges.join(", ") || "none"}</dd>
              </dl>
            </Section>
          </div>
          {result.samples && (
            <Section title="Sample keys">
              <div className="grid gap-2 text-xs md:grid-cols-2">
                <div className="rounded-md border p-2.5">
                  <div className="mb-1 text-muted-foreground">Missing in candidate</div>
                  <div className="font-mono break-all">{result.samples.missing_keys.join(", ") || "—"}</div>
                </div>
                <div className="rounded-md border p-2.5">
                  <div className="mb-1 text-muted-foreground">Duplicated in candidate</div>
                  <div className="font-mono break-all">{result.samples.duplicate_keys.join(", ") || "—"}</div>
                </div>
              </div>
            </Section>
          )}
          <p className="text-[11px] text-muted-foreground">
            Engine: {result.engine ?? (engine === "spark" ? "spark" : "sql")}
            {result.report_path && <> · report: <span className="font-mono">{result.report_path}</span></>}
          </p>
        </div>
      )}
    </div>
  );
}

const DEFAULT_SQL = `SELECT status, COUNT(*) AS transactions, ROUND(SUM(amount), 2) AS amount
FROM transactions
GROUP BY status
ORDER BY transactions DESC`;

function SqlConsole() {
  const { auth } = useAuth();
  const [sql, setSql] = useState(DEFAULT_SQL);
  const [result, setResult] = useState<QueryResult | null>(null);
  const [error, setError] = useState<ApiError | string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setResult(await api.post<QueryResult>("/sql", { sql, max_rows: 200 }));
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e : errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="rounded-lg border bg-card">
        <Textarea
          value={sql}
          onChange={(e) => setSql(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              void run();
            }
          }}
          rows={6}
          spellCheck={false}
          aria-label="SQL query"
          className="resize-y border-0 bg-transparent font-mono text-xs shadow-none focus-visible:ring-0 dark:bg-transparent"
        />
        <div className="flex items-center gap-2 border-t px-2 py-1.5">
          <Button size="sm" onClick={run} disabled={busy || sql.trim().length < 8}>
            {busy ? <Loader2 className="animate-spin" /> : <Play />} Run
          </Button>
          <span className="text-[11px] text-muted-foreground">Ctrl/⌘ + Enter · read-only SELECT · parsed &amp; validated with sqlglot</span>
          <div className="ml-auto">{auth?.permissions.can_export && <ExportDialog sql={sql} />}</div>
        </div>
      </div>
      {error &&
        (typeof error === "string" ? (
          <ErrorState message={error} />
        ) : (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-xs">
            <div className="flex items-center gap-2 font-medium text-destructive">
              <Lock className="size-3.5" /> {error.body.code}
            </div>
            <p className="mt-1">{error.body.message}</p>
            {error.body.details && Object.keys(error.body.details).length > 0 && (
              <CodeBlock code={JSON.stringify(error.body.details, null, 2)} language="json" className="mt-2" />
            )}
          </div>
        ))}
      {result && (
        <div className="space-y-2">
          <p className="text-[11px] text-muted-foreground">
            {fmt.int(result.row_count)} rows · {fmt.ms(result.elapsed_ms)}
            {result.truncated && " · truncated"}
            {result.masked_columns.length > 0 && ` · masked: ${result.masked_columns.join(", ")}`}
          </p>
          {inferChart(result.columns, result.rows) && <ResultChart columns={result.columns} rows={result.rows} height={200} />}
          <DataTable columns={result.columns} rows={result.rows} masked={result.masked_columns} pageSize={15} />
          <details className="text-xs">
            <summary className="cursor-pointer text-muted-foreground">Executed SQL (after validation and LIMIT enforcement)</summary>
            <CodeBlock code={result.sql} className="mt-2" />
          </details>
        </div>
      )}
    </div>
  );
}

export default function ExplorerPage() {
  const { data: datasets, error, loading, reload } = useApi<Dataset[]>("/datasets");
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState("schema");
  const name = selected ?? datasets?.[0]?.name ?? null;
  const schema = useApi<DatasetSchema>(name ? `/datasets/${name}/schema` : null);

  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-64 shrink-0 flex-col border-r" aria-label="Datasets">
        <div className="flex h-12 items-center border-b px-4 text-sm font-semibold">Data Explorer</div>
        <div className="scrollbar-thin flex-1 space-y-1 overflow-y-auto p-2">
          {loading && <LoadingState rows={5} />}
          {error && <ErrorState message={error} onRetry={() => void reload()} />}
          {datasets?.length === 0 && <EmptyState title="No datasets visible" description="Your role has no table grants." />}
          {datasets?.map((d) => (
            <button
              key={d.name}
              onClick={() => setSelected(d.name)}
              aria-current={d.name === name}
              className={cn(
                "w-full rounded-md px-2.5 py-2 text-left transition-colors hover:bg-muted/60",
                d.name === name && "bg-accent shadow-[inset_2px_0_0_0_var(--primary)]",
              )}
            >
              <div className="flex items-center gap-1.5 text-[13px] font-medium">
                <Database className={cn("size-3.5", d.name === name ? "text-primary" : "text-muted-foreground")} />
                {d.name}
              </div>
              <div className="mt-0.5 flex gap-2 pl-5 text-[11px] text-muted-foreground">
                <span>{fmt.int(d.row_count)} rows</span>
                <span>{d.column_count} cols</span>
                <span>{d.domain}</span>
              </div>
            </button>
          ))}
        </div>
      </aside>

      <div className="scrollbar-thin min-w-0 flex-1 overflow-y-auto">
        <Tabs value={tab} onValueChange={setTab} className="gap-0">
          <div className="sticky top-0 z-10 bg-background/95 backdrop-blur">
            <div className="relative">
              <TabsList className={cn("px-4", name && tab !== "compare" && tab !== "sql" && "pr-44")}>
                <TabsTrigger value="schema">Schema</TabsTrigger>
                <TabsTrigger value="preview">Preview</TabsTrigger>
                <TabsTrigger value="quality">Quality</TabsTrigger>
                <TabsTrigger value="compare">Compare</TabsTrigger>
                <TabsTrigger value="sql">SQL console</TabsTrigger>
              </TabsList>
              {name && tab !== "compare" && tab !== "sql" && (
                <span className="pointer-events-none absolute top-1/2 right-6 max-w-48 -translate-y-1/2 truncate font-mono text-[11px] text-muted-foreground">{name}</span>
              )}
            </div>
          </div>
          <div className="p-6">
            {name && tab !== "compare" && tab !== "sql" && schema.data && (
              <p className="mb-4 text-sm text-muted-foreground">{schema.data.description}</p>
            )}
            <TabsContent value="schema">
              {schema.loading && <LoadingState rows={8} />}
              {schema.error && <ErrorState message={schema.error} onRetry={() => void schema.reload()} />}
              {schema.data && <SchemaTab schema={schema.data} />}
            </TabsContent>
            <TabsContent value="preview">{name && <PreviewTab key={name} name={name} />}</TabsContent>
            <TabsContent value="quality">{name && <QualityTab key={name} name={name} />}</TabsContent>
            <TabsContent value="compare">{datasets && <ComparePanel datasets={datasets} />}</TabsContent>
            <TabsContent value="sql">
              <SqlConsole />
            </TabsContent>
          </div>
        </Tabs>
      </div>
    </div>
  );
}
