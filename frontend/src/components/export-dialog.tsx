"use client";

import { Download, FileOutput, Loader2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";
import type { ExportRecord } from "@/lib/types";

export async function downloadExport(rec: ExportRecord) {
  if (!rec.download_url) return;
  try {
    if (/^https?:\/\//.test(rec.download_url)) window.open(rec.download_url, "_blank", "noopener");
    else await api.download(rec.download_url, `export_${rec.id}.csv`);
  } catch (e) {
    toast.error(errorMessage(e));
  }
}

export function ExportDialog({ sql: initialSql = "", trigger, onCreated }: { sql?: string; trigger?: ReactNode; onCreated?: (r: ExportRecord) => void }) {
  const [open, setOpen] = useState(false);
  const [sql, setSql] = useState(initialSql);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ExportRecord | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const rec = await api.post<ExportRecord>("/exports/request", { sql, reason });
      setResult(rec);
      onCreated?.(rec);
      toast.success(rec.status === "approved" ? "Export approved by policy" : "Export submitted for approval");
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (o) {
          setSql(initialSql);
          setResult(null);
          setError(null);
        }
      }}
    >
      <DialogTrigger asChild>
        {trigger ?? (
          <Button variant="outline" size="sm">
            <FileOutput /> Request export
          </Button>
        )}
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Request data export</DialogTitle>
          <DialogDescription>
            The query is validated and executed in your role&apos;s scope. Exports containing sensitive columns or large row counts
            require admin approval by a different user.
          </DialogDescription>
        </DialogHeader>
        {result ? (
          <div className="space-y-2 rounded-md border p-3 text-sm">
            <div className="flex items-center gap-2">
              <StatusBadge status={result.status} />
              <span className="font-mono text-xs text-muted-foreground">{result.id}</span>
            </div>
            <p className="text-xs text-muted-foreground">
              {result.row_count.toLocaleString()} rows
              {result.details.sensitive_columns?.length ? ` · sensitive: ${result.details.sensitive_columns.join(", ")}` : ""}
            </p>
            {result.download_url && (
              <Button size="sm" onClick={() => void downloadExport(result)}>
                <Download /> Download CSV
              </Button>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="export-sql">SQL</Label>
              <Textarea id="export-sql" value={sql} onChange={(e) => setSql(e.target.value)} rows={5} className="font-mono text-xs" placeholder="SELECT … FROM …" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="export-reason">Business justification</Label>
              <Textarea id="export-reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="e.g. Monthly revenue report for finance review" />
            </div>
            {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
          </div>
        )}
        <DialogFooter>
          {result ? (
            <Button variant="outline" onClick={() => setOpen(false)}>
              Close
            </Button>
          ) : (
            <Button onClick={submit} disabled={busy || sql.trim().length < 8 || reason.trim().length < 5}>
              {busy && <Loader2 className="animate-spin" />} Submit request
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
