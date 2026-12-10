"use client";

import { Check, Download, EyeOff, Loader2, Lock, RefreshCw, ShieldAlert, ShieldCheck, ShieldX, X } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { CodeBlock } from "@/components/code-block";
import { DataTable } from "@/components/data-table";
import { downloadExport, ExportDialog } from "@/components/export-dialog";
import { PageHeader, Section } from "@/components/page-header";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { StatCard } from "@/components/stat-card";
import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { api, errorMessage } from "@/lib/api";
import { fmt } from "@/lib/format";
import type { AuditEvent, ExportRecord, RolePermissions } from "@/lib/types";
import { cn } from "@/lib/utils";

function Cell({ rule }: { rule: "allow" | "mask" | "deny" | "none" }) {
  const map = {
    allow: { icon: ShieldCheck, text: "visible", cls: "text-success" },
    mask: { icon: EyeOff, text: "masked", cls: "text-warning" },
    deny: { icon: ShieldX, text: "denied", cls: "text-destructive" },
    none: { icon: Lock, text: "no table access", cls: "text-muted-foreground" },
  }[rule];
  const Icon = map.icon;
  return (
    <span className={cn("inline-flex items-center gap-1 text-xs", map.cls)}>
      <Icon className="size-3.5" /> {map.text}
    </span>
  );
}

function PermissionsTab() {
  const { data, error, loading, reload } = useApi<{ current: RolePermissions; roles: RolePermissions[] }>("/security/permissions");
  const rows = useMemo(() => {
    if (!data) return [];
    const tables = [...new Set(data.roles.flatMap((r) => r.tables))].sort();
    const out: { resource: string; sensitive: boolean; rules: Record<string, "allow" | "mask" | "deny" | "none"> }[] = [];
    for (const t of tables) {
      out.push({ resource: t, sensitive: false, rules: Object.fromEntries(data.roles.map((r) => [r.role, r.tables.includes(t) ? "allow" : "none"])) });
      const cols = [...new Set(data.roles.flatMap((r) => Object.keys(r.column_rules[t] ?? {})))].sort();
      for (const c of cols) {
        out.push({
          resource: `${t}.${c}`,
          sensitive: true,
          rules: Object.fromEntries(data.roles.map((r) => [r.role, r.tables.includes(t) ? (r.column_rules[t]?.[c] ?? "allow") : "none"])),
        });
      }
    }
    return out;
  }, [data]);

  if (loading) return <LoadingState rows={8} />;
  if (error) return <ErrorState message={error} onRetry={() => void reload()} />;
  if (!data) return null;
  const caps: [string, (r: RolePermissions) => React.ReactNode][] = [
    ["Export data", (r) => (r.can_export ? <Check className="size-4 text-success" /> : <X className="size-4 text-muted-foreground" />)],
    ["Approve exports", (r) => (r.can_approve_exports ? <Check className="size-4 text-success" /> : <X className="size-4 text-muted-foreground" />)],
    ["View full audit log", (r) => (r.can_view_audit ? <Check className="size-4 text-success" /> : <X className="size-4 text-muted-foreground" />)],
    ["Run evaluations", (r) => (r.can_run_evaluations ? <Check className="size-4 text-success" /> : <X className="size-4 text-muted-foreground" />)],
    ["Spark jobs", (r) => <span className="font-mono text-[11px]">{r.spark_jobs.join(", ") || "none"}</span>],
  ];
  return (
    <div className="space-y-6">
      <div className="grid gap-2 md:grid-cols-3">
        {data.roles.map((r) => (
          <div key={r.role} className={cn("rounded-lg border p-3", r.role === data.current.role && "border-primary/40 bg-primary/5")}>
            <div className="flex items-center gap-2 text-sm font-medium capitalize">
              {r.role}
              {r.role === data.current.role && <span className="rounded bg-primary/15 px-1.5 text-[10px] font-normal text-primary normal-case">you</span>}
            </div>
            <p className="mt-1 text-xs text-muted-foreground">{r.description}</p>
          </div>
        ))}
      </div>
      <Section title="Data access matrix" description="Table grants and tag-based column rules. Enforced in the query engine (role-scoped DuckDB views) and the SQL validator, not by the LLM.">
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full text-xs">
            <thead className="bg-muted/40 text-muted-foreground">
              <tr>
                <th className="px-3 py-2 text-left font-medium">Resource</th>
                {data.roles.map((r) => (
                  <th key={r.role} className="px-3 py-2 text-left font-medium capitalize">
                    {r.role}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.resource} className="border-t">
                  <td className={cn("px-3 py-1.5 font-mono", row.sensitive ? "pl-7 text-muted-foreground" : "font-medium")}>{row.resource}</td>
                  {data.roles.map((r) => (
                    <td key={r.role} className="px-3 py-1.5">
                      <Cell rule={row.rules[r.role]} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
      <Section title="Capabilities">
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full text-xs">
            <thead className="bg-muted/40 text-muted-foreground">
              <tr>
                <th className="w-1/4 px-3 py-2 text-left font-medium">Capability</th>
                {data.roles.map((r) => (
                  <th key={r.role} className="px-3 py-2 text-left font-medium capitalize">
                    {r.role}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {caps.map(([label, fn]) => (
                <tr key={label} className="border-b last:border-0">
                  <td className="px-3 py-2 text-muted-foreground">{label}</td>
                  {data.roles.map((r) => (
                    <td key={r.role} className="px-3 py-2">
                      {fn(r)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  );
}

function ExportsTab() {
  const { auth } = useAuth();
  const { data, error, loading, reload } = useApi<ExportRecord[]>("/exports");
  const [busy, setBusy] = useState<string | null>(null);

  const decide = async (id: string, approve: boolean) => {
    setBusy(id);
    try {
      await api.post(`/exports/${id}/${approve ? "approve" : "reject"}`, {});
      toast.success(approve ? "Export approved" : "Export rejected");
      void reload(true);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <p className="text-xs text-muted-foreground">
          {auth?.permissions.can_approve_exports
            ? "Approve or reject pending exports. You cannot approve your own requests (separation of duties)."
            : "Your export requests. Sensitive or large exports wait for admin approval."}
        </p>
        <div className="ml-auto flex gap-2">
          {auth?.permissions.can_export && <ExportDialog onCreated={() => void reload(true)} />}
          <Button variant="outline" size="sm" onClick={() => void reload()}>
            <RefreshCw /> Refresh
          </Button>
        </div>
      </div>
      {loading && !data && <LoadingState rows={4} />}
      {error && <ErrorState message={error} onRetry={() => void reload()} />}
      {data?.length === 0 && <EmptyState title="No export requests" description={auth?.permissions.can_export ? "Request an export from a SQL query." : "Your role is not allowed to export data."} />}
      {data && data.length > 0 && (
        <div className="space-y-2">
          {data.map((x) => (
            <div key={x.id} className="rounded-lg border bg-card p-3">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={x.status} />
                {x.sensitive ? (
                  <span className="inline-flex items-center gap-1 text-[11px] text-warning">
                    <ShieldAlert className="size-3" /> sensitive: {x.details.sensitive_columns?.join(", ")}
                  </span>
                ) : null}
                <span className="font-mono text-[11px] text-muted-foreground">{x.id}</span>
                <span className="ml-auto text-[11px] text-muted-foreground">
                  {x.requested_by} ({x.role}) · {fmt.datetime(x.ts)} · {fmt.int(x.row_count)} rows
                  {x.approved_by && ` · decided by ${x.approved_by}`}
                </span>
              </div>
              <p className="mt-1.5 text-xs">
                <span className="text-muted-foreground">Reason:</span> {x.reason}
              </p>
              <CodeBlock code={x.sql} className="mt-2" />
              <div className="mt-2 flex gap-2">
                {x.status === "approved" && x.download_url && (
                  <Button size="sm" variant="outline" onClick={() => void downloadExport(x)}>
                    <Download /> Download CSV
                  </Button>
                )}
                {x.status === "pending_approval" && auth?.permissions.can_approve_exports && (
                  <>
                    <Button size="sm" disabled={busy === x.id || x.requested_by === auth.userId} onClick={() => void decide(x.id, true)} title={x.requested_by === auth.userId ? "You cannot approve your own request" : undefined}>
                      {busy === x.id ? <Loader2 className="animate-spin" /> : <Check />} Approve
                    </Button>
                    <Button size="sm" variant="destructive" disabled={busy === x.id} onClick={() => void decide(x.id, false)}>
                      <X /> Reject
                    </Button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function AuditTab() {
  const { auth } = useAuth();
  const [decision, setDecision] = useState("all");
  const { data, error, loading, reload } = useApi<AuditEvent[]>(`/audit/logs?limit=500${decision !== "all" ? `&decision=${decision}` : ""}`, { intervalMs: 20_000 });
  const [selected, setSelected] = useState<AuditEvent | null>(null);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of data ?? []) c[e.decision] = (c[e.decision] ?? 0) + 1;
    return c;
  }, [data]);

  return (
    <div className="space-y-4">
      {!auth?.permissions.can_view_audit && <p className="text-xs text-muted-foreground">Showing only your own events. The full audit log requires the admin role.</p>}
      {decision === "all" && data && (
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
          <StatCard label="Events" value={fmt.int(data.length)} />
          <StatCard label="Allowed" value={fmt.int(counts.allow ?? 0)} tone="success" />
          <StatCard label="Denied" value={fmt.int(counts.deny ?? 0)} tone={counts.deny ? "danger" : "default"} />
          <StatCard label="Flagged" value={fmt.int(counts.flag ?? 0)} tone={counts.flag ? "warning" : "default"} />
          <StatCard label="Pending / error" value={`${counts.pending ?? 0} / ${counts.error ?? 0}`} />
        </div>
      )}
      {error && <ErrorState message={error} onRetry={() => void reload()} />}
      {loading && !data && <LoadingState rows={8} />}
      {data && (
        <DataTable
          columns={["ts", "decision", "action", "resource", "user_id", "role", "reason"]}
          rows={data as unknown as Record<string, unknown>[]}
          pageSize={20}
          onRowClick={(r) => setSelected(r as unknown as AuditEvent)}
          emptyText="No audit events"
          toolbar={
            <>
              <Select value={decision} onValueChange={setDecision}>
                <SelectTrigger size="sm" className="w-36" aria-label="Filter by decision">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {["all", "allow", "deny", "flag", "pending", "error"].map((d) => (
                    <SelectItem key={d} value={d}>
                      {d === "all" ? "All decisions" : d}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Button variant="outline" size="sm" onClick={() => void reload()}>
                <RefreshCw />
              </Button>
            </>
          }
          renderCell={(c, v) => {
            if (c === "ts") return fmt.datetime(String(v));
            if (c === "decision") return <StatusBadge status={String(v)} />;
            if (c === "reason") return <span className="font-sans text-muted-foreground">{(v as string) ?? ""}</span>;
            return fmt.cell(v);
          }}
        />
      )}
      {selected && (
        <div className="space-y-2 rounded-lg border bg-card p-3">
          <div className="flex items-center gap-2 text-xs">
            <StatusBadge status={selected.decision} />
            <span className="font-mono">{selected.action}</span>
            <span className="text-muted-foreground">{selected.ts}</span>
            <Button variant="ghost" size="icon-xs" className="ml-auto" aria-label="Close event detail" onClick={() => setSelected(null)}>
              <X />
            </Button>
          </div>
          <p className="text-[11px] text-muted-foreground">
            request <span className="font-mono">{selected.request_id}</span> · run <span className="font-mono">{selected.run_id || "—"}</span>
          </p>
          <CodeBlock code={JSON.stringify(selected.details, null, 2)} language="json" />
        </div>
      )}
    </div>
  );
}

export default function SecurityPage() {
  return (
    <div className="scrollbar-thin h-full overflow-y-auto">
      <PageHeader title="Security & Audit" description="Deterministic RBAC, column masking, export approvals and an append-only audit trail of every tool call and decision." />
      <Tabs defaultValue="permissions" className="gap-0">
        <TabsList className="px-4">
          <TabsTrigger value="permissions">Permissions</TabsTrigger>
          <TabsTrigger value="exports">Export approvals</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
        </TabsList>
        <div className="p-6">
          <TabsContent value="permissions">
            <PermissionsTab />
          </TabsContent>
          <TabsContent value="exports">
            <ExportsTab />
          </TabsContent>
          <TabsContent value="audit">
            <AuditTab />
          </TabsContent>
        </div>
      </Tabs>
    </div>
  );
}
