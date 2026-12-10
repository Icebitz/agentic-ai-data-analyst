"use client";

import {
  Activity,
  Database,
  FlaskConical,
  LogOut,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { useLocalPref, useMounted } from "@/hooks/use-local-pref";
import { cn } from "@/lib/utils";

const NAV: { href: string; label: string; icon: LucideIcon }[] = [
  { href: "/analyst", label: "AI Analyst", icon: Sparkles },
  { href: "/explorer", label: "Data Explorer", icon: Database },
  { href: "/runs", label: "Agent Runs", icon: Activity },
  { href: "/evaluations", label: "Evaluations", icon: FlaskConical },
  { href: "/security", label: "Security & Audit", icon: ShieldCheck },
  { href: "/settings", label: "Settings", icon: Settings },
];

function NavItem({ href, label, icon: Icon, collapsed, active }: (typeof NAV)[number] & { collapsed: boolean; active: boolean }) {
  const link = (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex h-8 items-center gap-2.5 rounded-md px-2 text-[13px] text-sidebar-foreground/75 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
        active && "bg-sidebar-accent font-medium text-foreground shadow-[inset_2px_0_0_0_var(--primary)]",
        collapsed && "justify-center px-0",
      )}
    >
      <Icon className={cn("size-4 shrink-0", active && "text-primary")} />
      {!collapsed && <span className="truncate">{label}</span>}
    </Link>
  );
  if (!collapsed) return link;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

function BackendStatus({ collapsed }: { collapsed: boolean }) {
  const { data, error } = useApi<{ status: string; mode: string; llm_mode: string }>("/health", { intervalMs: 30_000 });
  const ok = data?.status === "ok" && !error;
  const label = error ? "Backend offline" : data ? `${data.mode} · ${data.llm_mode}` : "Connecting…";
  return (
    <div className={cn("flex items-center gap-2 px-2 text-[11px] text-muted-foreground", collapsed && "justify-center px-0")} title={label}>
      <span className={cn("size-1.5 rounded-full", ok ? "bg-success" : error ? "bg-destructive" : "bg-warning")} />
      {!collapsed && <span className="truncate font-mono">{label}</span>}
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { auth, logout } = useAuth();
  const { resolvedTheme, setTheme } = useTheme();
  const [sidebar, setSidebar] = useLocalPref("ui.sidebar", "open");
  const mounted = useMounted();
  const collapsed = sidebar === "collapsed";
  const toggle = () => setSidebar(collapsed ? "open" : "collapsed");

  return (
    <div className="flex h-full">
      <aside
        className={cn(
          "flex shrink-0 flex-col border-r bg-sidebar transition-[width] duration-150",
          collapsed ? "w-14" : "w-56",
        )}
      >
        <div className={cn("flex h-12 items-center gap-2 border-b px-3", collapsed && "justify-center px-0")}>
          <div className="flex size-6 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <Sparkles className="size-3.5" />
          </div>
          {!collapsed && (
            <div className="leading-tight">
              <div className="text-[13px] font-semibold">Data Analyst</div>
              <div className="text-[10px] text-muted-foreground">Agentic AI platform</div>
            </div>
          )}
        </div>
        <nav className="flex-1 space-y-0.5 p-2" aria-label="Main">
          {NAV.map((item) => (
            <NavItem key={item.href} {...item} collapsed={collapsed} active={pathname.startsWith(item.href)} />
          ))}
        </nav>
        <div className="space-y-2 border-t p-2">
          <BackendStatus collapsed={collapsed} />
          {auth && !collapsed && (
            <div className="rounded-md border bg-background/40 px-2 py-1.5">
              <div className="truncate text-xs font-medium">{auth.userId}</div>
              <div className="text-[11px] text-muted-foreground capitalize">{auth.role}</div>
            </div>
          )}
          <div className={cn("flex items-center gap-1", collapsed && "flex-col")}>
            <Button variant="ghost" size="icon-sm" aria-label="Toggle theme" onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}>
              {mounted && resolvedTheme === "light" ? <Moon /> : <Sun />}
            </Button>
            <Button variant="ghost" size="icon-sm" aria-label="Sign out" onClick={logout}>
              <LogOut />
            </Button>
            <Button variant="ghost" size="icon-sm" className={cn(!collapsed && "ml-auto")} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} onClick={toggle}>
              {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
            </Button>
          </div>
        </div>
      </aside>
      <main className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
        {children}
        {!auth && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-background">
            <p className="text-sm text-muted-foreground">Checking session…</p>
          </div>
        )}
      </main>
    </div>
  );
}
