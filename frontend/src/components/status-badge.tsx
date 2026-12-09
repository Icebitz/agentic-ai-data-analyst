import { cn } from "@/lib/utils";

const TONES: Record<string, string> = {
  ok: "bg-success/10 text-success border-success/20",
  completed: "bg-success/10 text-success border-success/20",
  approved: "bg-success/10 text-success border-success/20",
  allow: "bg-success/10 text-success border-success/20",
  passed: "bg-success/10 text-success border-success/20",
  running: "bg-primary/10 text-primary border-primary/20",
  pending: "bg-warning/10 text-warning border-warning/25",
  pending_approval: "bg-warning/10 text-warning border-warning/25",
  completed_with_warnings: "bg-warning/10 text-warning border-warning/25",
  flag: "bg-warning/10 text-warning border-warning/25",
  mask: "bg-warning/10 text-warning border-warning/25",
  blocked: "bg-destructive/10 text-destructive border-destructive/25",
  denied: "bg-destructive/10 text-destructive border-destructive/25",
  deny: "bg-destructive/10 text-destructive border-destructive/25",
  rejected: "bg-destructive/10 text-destructive border-destructive/25",
  failed: "bg-destructive/10 text-destructive border-destructive/25",
  error: "bg-destructive/10 text-destructive border-destructive/25",
  timeout: "bg-destructive/10 text-destructive border-destructive/25",
  budget_exceeded: "bg-destructive/10 text-destructive border-destructive/25",
  step_limit: "bg-destructive/10 text-destructive border-destructive/25",
};

const LABELS: Record<string, string> = {
  completed_with_warnings: "warnings",
  pending_approval: "pending approval",
  budget_exceeded: "budget exceeded",
  step_limit: "step limit",
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-md border px-1.5 text-[11px] font-medium whitespace-nowrap",
        TONES[status] ?? "bg-muted text-muted-foreground border-border",
        className,
      )}
    >
      <span className="size-1.5 rounded-full bg-current opacity-80" aria-hidden />
      {LABELS[status] ?? status.replaceAll("_", " ")}
    </span>
  );
}
