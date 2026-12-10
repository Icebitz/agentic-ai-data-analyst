"use client";

import {
  CheckCircle2,
  ChevronDown,
  CircleDashed,
  Clock,
  Coins,
  Cpu,
  Hash,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Wrench,
  XCircle,
} from "lucide-react";
import { useState } from "react";

import { CodeBlock } from "@/components/code-block";
import { StatusBadge } from "@/components/status-badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Progress } from "@/components/ui/progress";
import { fmt } from "@/lib/format";
import type { Run, RunEvent, ToolCall } from "@/lib/types";
import { cn } from "@/lib/utils";

const NODE_LABELS: Record<string, string> = {
  guard: "Security screening",
  plan: "Supervisor planning",
  execute: "Data agent execution",
  evaluate: "Answer evaluation",
  respond: "Final response",
};

function Block({ title, children, defaultOpen = true }: { title: string; children: React.ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Collapsible open={open} onOpenChange={setOpen} className="border-b">
      <CollapsibleTrigger className="flex w-full items-center justify-between px-4 py-2 text-[11px] font-medium tracking-wide text-muted-foreground uppercase hover:text-foreground">
        {title}
        <ChevronDown className={cn("size-3.5 transition-transform", !open && "-rotate-90")} />
      </CollapsibleTrigger>
      <CollapsibleContent className="px-4 pb-3">{children}</CollapsibleContent>
    </Collapsible>
  );
}

function Metric({ icon: Icon, label, value }: { icon: typeof Clock; label: string; value: string }) {
  return (
    <div className="rounded-md border bg-card px-2 py-1.5">
      <div className="flex items-center gap-1 text-[10px] text-muted-foreground">
        <Icon className="size-3" />
        {label}
      </div>
      <div className="font-mono text-xs font-medium tabular-nums">{value}</div>
    </div>
  );
}

function Timeline({ events, live }: { events: RunEvent[]; live: boolean }) {
  const nodes = new Map<string, { start: number; end?: number; extra?: string }>();
  for (const e of events) {
    const key = `${e.node}${e.attempt ? `#${e.attempt}` : ""}`;
    if (e.type === "node_started") nodes.set(key, { start: e.t_ms });
    if (e.type === "node_finished" && nodes.has(key)) {
      const n = nodes.get(key)!;
      n.end = e.t_ms;
      if (e.node === "evaluate") n.extra = e.passed ? `passed · score ${e.score}` : "failed";
      if (e.node === "execute") n.extra = `${e.tool_calls} tool call(s)`;
      if (e.node === "plan") n.extra = (e.plan as { intent?: string })?.intent;
      if (e.node === "respond") n.extra = String(e.status);
    }
  }
  if (!nodes.size) return <p className="text-xs text-muted-foreground">{live ? "Starting…" : "No events"}</p>;
  return (
    <ol className="relative space-y-2.5 border-l pl-4">
      {[...nodes.entries()].map(([key, n]) => {
        const [node, attempt] = key.split("#");
        return (
          <li key={key} className="relative">
            <span className="absolute top-0.5 -left-[21px] flex size-3 items-center justify-center rounded-full bg-background">
              {n.end == null ? <Loader2 className="size-3 animate-spin text-primary" /> : <CheckCircle2 className="size-3 text-success" />}
            </span>
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-medium">
                {NODE_LABELS[node] ?? node}
                {attempt && Number(attempt) > 1 && <span className="ml-1 text-warning">(correction {Number(attempt) - 1})</span>}
              </span>
              <span className="font-mono text-[10px] text-muted-foreground tabular-nums">
                {n.end != null ? fmt.ms(n.end - n.start) : `+${n.start} ms`}
              </span>
            </div>
            {n.extra && <div className="text-[11px] text-muted-foreground">{n.extra}</div>}
          </li>
        );
      })}
    </ol>
  );
}

function ToolCallItem({ call }: { call: ToolCall }) {
  const [open, setOpen] = useState(false);
  const Icon = call.status === "ok" ? CheckCircle2 : call.status === "running" ? Loader2 : call.status === "denied" ? ShieldAlert : XCircle;
  const sql = typeof call.input.sql === "string" ? (call.input.sql as string) : null;
  return (
    <div className="rounded-md border bg-card">
      <button className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Icon
          className={cn(
            "size-3.5 shrink-0",
            call.status === "ok" && "text-success",
            call.status === "running" && "animate-spin text-primary",
            call.status === "denied" && "text-destructive",
            call.status === "error" && "text-destructive",
          )}
        />
        <span className="font-mono text-xs font-medium">{call.tool}</span>
        <span className="ml-auto font-mono text-[10px] text-muted-foreground tabular-nums">{fmt.ms(call.duration_ms)}</span>
        <ChevronDown className={cn("size-3 text-muted-foreground transition-transform", !open && "-rotate-90")} />
      </button>
      <div className="px-2.5 pb-1.5 text-[11px] text-muted-foreground">{call.summary || (call.status === "running" ? "running…" : "")}</div>
      {open && (
        <div className="space-y-1.5 border-t p-2.5">
          {sql ? <CodeBlock code={sql} /> : <CodeBlock code={JSON.stringify(call.input, null, 2)} language="json" />}
          {call.error && (
            <div className="rounded border border-destructive/30 bg-destructive/5 p-2 text-[11px] text-destructive">
              <span className="font-mono">{call.error.code}</span>: {call.error.message}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Score({ label, value }: { label: string; value: number }) {
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-[11px]">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-mono tabular-nums">{fmt.pct(value, 0)}</span>
      </div>
      <Progress value={value * 100} className="h-1" />
    </div>
  );
}

export function TracePanel({ run, events, toolCalls, live }: { run: Run | null; events: RunEvent[]; toolCalls: ToolCall[]; live: boolean }) {
  if (!run && !live) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center">
        <CircleDashed className="size-5 text-muted-foreground" />
        <p className="text-xs text-muted-foreground">Ask a question to see the agent&apos;s plan, tool calls, SQL, evaluation and cost.</p>
      </div>
    );
  }
  const usage = run?.usage;
  const ev = run?.evaluation;
  return (
    <div className="text-sm">
      <div className="flex items-center gap-2 border-b px-4 py-2.5">
        {live ? <StatusBadge status="running" /> : run && <StatusBadge status={run.status} />}
        {run && <span className="truncate font-mono text-[10px] text-muted-foreground">{run.run_id}</span>}
      </div>
      {run && (
        <div className="grid grid-cols-2 gap-1.5 border-b p-3">
          <Metric icon={Clock} label="Duration" value={fmt.ms(run.duration_ms)} />
          <Metric icon={Hash} label="Tokens" value={usage?.llm_mode === "mock" ? "0 (mock)" : fmt.int(usage?.total_tokens)} />
          <Metric icon={Coins} label="Est. cost" value={fmt.usd(usage?.cost_usd ?? 0)} />
          <Metric icon={Cpu} label="Model" value={usage?.model ?? "—"} />
        </div>
      )}
      {run?.screen && (run.screen.prompt_injection_suspected || run.screen.sensitive_request) && (
        <div className="flex items-start gap-2 border-b bg-warning/5 px-4 py-2 text-[11px] text-warning">
          <ShieldAlert className="mt-0.5 size-3.5 shrink-0" />
          <span>
            {run.screen.prompt_injection_suspected ? "Prompt-injection pattern detected. " : ""}
            {run.screen.sensitive_request ? `Sensitive terms: ${run.screen.sensitive_terms.join(", ")}. ` : ""}
            Enforcement is deterministic at the tool layer.
          </span>
        </div>
      )}
      <Block title="Execution timeline">
        <Timeline events={events} live={live} />
      </Block>
      {run?.plan && (
        <Block title="Plan">
          <div className="mb-1.5 flex flex-wrap gap-1">
            <span className="rounded bg-primary/10 px-1.5 py-0.5 font-mono text-[10px] text-primary">{run.plan.intent}</span>
            {run.plan.datasets.map((d) => (
              <span key={d} className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px]">
                {d}
              </span>
            ))}
          </div>
          <ol className="list-decimal space-y-0.5 pl-4 text-xs text-muted-foreground">
            {run.plan.tasks.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ol>
        </Block>
      )}
      <Block title={`Tool calls (${toolCalls.length})`}>
        {toolCalls.length === 0 ? (
          <p className="text-xs text-muted-foreground">{live ? "Waiting for the agent…" : "No tool calls"}</p>
        ) : (
          <div className="space-y-1.5">
            {toolCalls.map((c, i) => (
              <ToolCallItem key={`${c.id}-${i}`} call={c} />
            ))}
          </div>
        )}
      </Block>
      {ev && (
        <Block title="Evaluation">
          <div className="mb-2 flex items-center gap-2 text-xs">
            {ev.passed ? <ShieldCheck className="size-4 text-success" /> : <ShieldAlert className="size-4 text-warning" />}
            <span className="font-medium">{ev.passed ? "Verified against tool results" : "Verification issues"}</span>
            <span className="ml-auto font-mono tabular-nums">{fmt.pct(ev.score, 0)}</span>
          </div>
          <div className="space-y-1.5">
            <Score label="Faithfulness (numbers grounded)" value={ev.faithfulness} />
            <Score label="Tool selection" value={ev.tool_selection} />
            <Score label="Completeness" value={ev.completeness} />
            <Score label="Security compliance" value={ev.security_compliant ? 1 : 0} />
            {ev.judge_score != null && <Score label="LLM judge" value={ev.judge_score} />}
          </div>
          <p className="mt-2 text-[11px] text-muted-foreground">
            {ev.numbers_checked} number(s) checked · {ev.denied_tool_calls} denied call(s) · attempts {run?.attempts}
            {ev.judge == null && " · LLM judge: n/a in mock mode"}
          </p>
          {ev.failures.length > 0 && (
            <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11px] text-warning">
              {ev.failures.map((f, i) => (
                <li key={i}>{f}</li>
              ))}
            </ul>
          )}
        </Block>
      )}
      {run && (
        <Block title="Raw events" defaultOpen={false}>
          <div className="scrollbar-thin max-h-64 space-y-0.5 overflow-auto font-mono text-[10px]">
            {events.map((e, i) => (
              <div key={i} className="flex gap-2">
                <span className="w-12 shrink-0 text-right text-muted-foreground tabular-nums">{e.t_ms}</span>
                <span className="text-primary">{e.type}</span>
                <span className="truncate text-muted-foreground">{String(e.node ?? e.tool ?? "")}</span>
              </div>
            ))}
          </div>
        </Block>
      )}
      {run && (
        <div className="flex items-center gap-1.5 px-4 py-2 text-[10px] text-muted-foreground">
          <Wrench className="size-3" /> Observable events and tool summaries only. Model reasoning is not exposed.
        </div>
      )}
    </div>
  );
}
