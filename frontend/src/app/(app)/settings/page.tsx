"use client";

import { Box, Cloud, Cpu, Loader2, Monitor, Moon, Play, Save, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { CodeBlock } from "@/components/code-block";
import { PageHeader } from "@/components/page-header";
import { ErrorState, LoadingState } from "@/components/states";
import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { useMounted } from "@/hooks/use-local-pref";
import { api, errorMessage } from "@/lib/api";
import { fmt } from "@/lib/format";
import type { AppSettings } from "@/lib/types";
import { cn } from "@/lib/utils";

function Row({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div className="flex items-center justify-between gap-4 border-b py-2.5 last:border-0">
      <div>
        <div className="text-sm">{label}</div>
        {hint && <div className="text-[11px] text-muted-foreground">{hint}</div>}
      </div>
      <div className="text-right font-mono text-xs">{children}</div>
    </div>
  );
}

function AgentConfig({ s, onSaved }: { s: AppSettings; onSaved: (s: AppSettings) => void }) {
  const { auth } = useAuth();
  const admin = auth?.role === "admin";
  const [form, setForm] = useState({
    claude_model: s.claude_model,
    max_agent_turns: s.max_agent_turns,
    max_corrections: s.max_corrections,
    max_budget_usd: s.max_budget_usd,
    llm_judge_enabled: s.llm_judge_enabled,
  });
  const [busy, setBusy] = useState(false);
  const dirty =
    form.claude_model !== s.claude_model ||
    form.max_agent_turns !== s.max_agent_turns ||
    form.max_corrections !== s.max_corrections ||
    form.max_budget_usd !== s.max_budget_usd ||
    form.llm_judge_enabled !== s.llm_judge_enabled;

  const save = async () => {
    setBusy(true);
    try {
      onSaved(await api.put<AppSettings>("/settings", form));
      toast.success("Settings saved (runtime only; restart resets to environment values)");
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const num = (key: "max_agent_turns" | "max_corrections" | "max_budget_usd", label: string, hint: string, step = 1, min = 0, max = 20) => (
    <div className="space-y-1.5">
      <Label htmlFor={key}>{label}</Label>
      <Input
        id={key}
        type="number"
        step={step}
        min={min}
        max={max}
        disabled={!admin}
        value={form[key]}
        onChange={(e) => setForm((f) => ({ ...f, [key]: Number(e.target.value) }))}
        className="font-mono"
      />
      <p className="text-[11px] text-muted-foreground">{hint}</p>
    </div>
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-sm">
          <Cpu className="size-4 text-primary" /> Agent configuration
        </CardTitle>
        <CardDescription>{admin ? "Runtime overrides, audited. They reset on restart." : "Read-only. Only admins can change agent limits."}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="claude_model">Claude model</Label>
            <Input id="claude_model" disabled={!admin} value={form.claude_model} onChange={(e) => setForm((f) => ({ ...f, claude_model: e.target.value }))} className="font-mono" />
            <p className="text-[11px] text-muted-foreground">Used by the supervisor and data agent{s.llm_mode === "mock" && " (inactive: mock mode)"}</p>
          </div>
          {num("max_agent_turns", "Max agent turns", "Upper bound on tool-calling turns per run", 1, 1, 20)}
          {num("max_corrections", "Max corrections", "Evaluator-driven retries (bounded)", 1, 0, 3)}
          {num("max_budget_usd", "Max budget per run (USD)", "Hard stop for Claude spend per request", 0.05, 0.05, 5)}
        </div>
        <div className="flex items-center justify-between rounded-md border p-3">
          <div>
            <Label htmlFor="judge">LLM-as-judge</Label>
            <p className="text-[11px] text-muted-foreground">Additional quality signal only. It never overrides deterministic security checks.</p>
          </div>
          <Switch id="judge" disabled={!admin} checked={form.llm_judge_enabled} onCheckedChange={(v) => setForm((f) => ({ ...f, llm_judge_enabled: v }))} />
        </div>
        {admin && (
          <div className="flex justify-end">
            <Button size="sm" onClick={save} disabled={!dirty || busy}>
              {busy ? <Loader2 className="animate-spin" /> : <Save />} Save changes
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

const SANDBOX_DEFAULT = `import statistics
values = [120.5, 98.0, 143.2, 87.9, 110.0]
print("mean", round(statistics.mean(values), 2))
print("stdev", round(statistics.stdev(values), 2))`;

function SandboxCard({ enabled }: { enabled: boolean }) {
  const { auth } = useAuth();
  const [code, setCode] = useState(SANDBOX_DEFAULT);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const allowed = enabled && auth?.permissions.can_export;

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setResult(await api.post<Record<string, unknown>>("/sandbox/run", { code }));
    } catch (e) {
      setResult(null);
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-sm">
          <Box className="size-4 text-primary" /> Code sandbox
        </CardTitle>
        <CardDescription>
          Python runs in a disposable container: non-root, no network, read-only root FS, dropped capabilities and CPU/memory/PID limits. Code is AST-screened first.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {!enabled && <p className="text-xs text-muted-foreground">Disabled on this deployment (SANDBOX_ENABLED=false). It requires a Docker daemon on the API host.</p>}
        {enabled && !auth?.permissions.can_export && <p className="text-xs text-muted-foreground">Your role is not allowed to use the sandbox.</p>}
        <Textarea value={code} onChange={(e) => setCode(e.target.value)} rows={6} disabled={!allowed} spellCheck={false} aria-label="Python code" className="font-mono text-xs" />
        <Button size="sm" onClick={run} disabled={!allowed || busy || !code.trim()}>
          {busy ? <Loader2 className="animate-spin" /> : <Play />} Run in sandbox
        </Button>
        {error && <ErrorState message={error} />}
        {result && (
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs">
              <StatusBadge status={String(result.status)} />
              <span className="text-muted-foreground">
                exit {String(result.exit_code ?? "—")} · {fmt.ms(result.duration_ms as number)}
              </span>
            </div>
            {result.stdout ? <CodeBlock code={String(result.stdout)} language="text" /> : null}
            {result.stderr ? <CodeBlock code={String(result.stderr)} language="text" className="border-destructive/30" /> : null}
            {Array.isArray(result.violations) && result.violations.length > 0 && (
              <ul className="list-disc pl-4 text-xs text-destructive">
                {(result.violations as string[]).map((v) => (
                  <li key={v}>{v}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default function SettingsPage() {
  const { auth } = useAuth();
  const { theme, setTheme } = useTheme();
  const { data, error, loading, reload, setData } = useApi<AppSettings>("/settings");
  const mounted = useMounted();

  return (
    <div className="scrollbar-thin h-full overflow-y-auto">
      <PageHeader title="Settings" description="Runtime configuration, agent limits and preferences. Secrets are never sent to the browser." />
      <div className="mx-auto max-w-4xl space-y-4 p-6">
        {loading && <LoadingState rows={6} />}
        {error && <ErrorState message={error} onRetry={() => void reload()} />}
        {data && (
          <>
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Cloud className="size-4 text-primary" /> Runtime
                </CardTitle>
                <CardDescription>Selected by environment variables at startup.</CardDescription>
              </CardHeader>
              <CardContent>
                <Row label="Execution mode" hint="local = DuckDB + local PySpark; aws = Athena + Glue + EMR Serverless">
                  {data.execution_mode}
                </Row>
                <Row label="LLM mode" hint={`configured: ${data.llm_mode_configured}`}>
                  <span className={cn(data.llm_mode === "mock" ? "text-warning" : "text-success")}>{data.llm_mode}</span>
                </Row>
                <Row label="Anthropic API key">{data.anthropic_key_configured ? "configured" : "not configured"}</Row>
                <Row label="Judge model">{data.judge_model}</Row>
                <Row label="Run timeout / tool timeout">
                  {data.max_run_seconds}s / {data.tool_timeout_seconds}s
                </Row>
                <Row label="Max result rows">{fmt.int(data.max_result_rows)}</Row>
                <Row label="Pricing (per 1M tokens)">
                  ${data.pricing_per_mtok.input} in / ${data.pricing_per_mtok.output} out
                </Row>
                <Row label="Reference date" hint="Anchors relative periods such as 'last month'">
                  {data.reference_date}
                </Row>
                <Row label="Spark available">{data.spark_available ? "yes" : "no"}</Row>
                <Row label="Sandbox">{data.sandbox_enabled ? "enabled" : "disabled"}</Row>
                {data.aws &&
                  Object.entries(data.aws).map(([k, v]) => (
                    <Row key={k} label={`AWS ${k.replaceAll("_", " ")}`}>
                      {v ?? "—"}
                    </Row>
                  ))}
              </CardContent>
            </Card>
            <AgentConfig key={JSON.stringify(data)} s={data} onSaved={setData} />
            <SandboxCard enabled={data.sandbox_enabled} />
          </>
        )}
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Preferences</CardTitle>
            <CardDescription>Stored in this browser only.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center justify-between">
              <Label>Theme</Label>
              <div className="flex rounded-lg border p-0.5" role="radiogroup" aria-label="Theme">
                {[
                  { v: "dark", icon: Moon },
                  { v: "light", icon: Sun },
                  { v: "system", icon: Monitor },
                ].map(({ v, icon: Icon }) => (
                  <button
                    key={v}
                    role="radio"
                    aria-checked={mounted && theme === v}
                    onClick={() => setTheme(v)}
                    className={cn("flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs capitalize", mounted && theme === v ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}
                  >
                    <Icon className="size-3.5" /> {v}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center justify-between border-t pt-4 text-sm">
              <div>
                <div>Signed in as {auth?.userId}</div>
                <div className="text-[11px] text-muted-foreground capitalize">{auth?.role} role · token stored in localStorage (demo auth)</div>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
