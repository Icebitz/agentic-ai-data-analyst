"use client";

import { Eye, Loader2, ShieldCheck, Sparkles, UserCog } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errorMessage, session } from "@/lib/api";
import { cn } from "@/lib/utils";

const ROLE_INFO: Record<string, { icon: typeof Eye; text: string }> = {
  admin: { icon: UserCog, text: "Full access, approves exports, full audit log" },
  analyst: { icon: ShieldCheck, text: "All datasets, PII masked, exports need approval" },
  viewer: { icon: Eye, text: "Aggregated sales only, no customer data or exports" },
};

export default function LoginPage() {
  const router = useRouter();
  const [users, setUsers] = useState<{ user_id: string; role: string }[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .get<{ user_id: string; role: string }[]>("/auth/users")
      .then((u) => {
        setUsers(u);
        setUsername((cur) => cur || (u.find((x) => x.role === "analyst")?.user_id ?? u[0]?.user_id ?? ""));
      })
      .catch((e) => setLoadError(errorMessage(e)));
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.post<{ token: string; user_id: string; role: string }>("/auth/login", { username, password });
      session.set(res.token, { user_id: res.user_id, role: res.role });
      router.replace("/analyst");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="flex min-h-full items-center justify-center p-6">
      <div className="w-full max-w-sm space-y-6">
        <div className="text-center">
          <div className="mx-auto mb-3 flex size-10 items-center justify-center rounded-xl bg-primary text-primary-foreground">
            <Sparkles className="size-5" />
          </div>
          <h1 className="text-lg font-semibold tracking-tight">Agentic AI Data Analyst</h1>
          <p className="mt-1 text-xs text-muted-foreground">Sign in with a demo identity to try role-based governance.</p>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-xl border bg-card p-5">
          <fieldset className="space-y-2">
            <legend className="mb-2 text-sm font-medium">User</legend>
            {loadError && (
              <p className="text-xs text-destructive" role="alert">
                Backend unreachable: {loadError}
              </p>
            )}
            {!users && !loadError && <div className="h-36 animate-pulse rounded-md bg-muted" />}
            {users?.map((u) => {
              const info = ROLE_INFO[u.role];
              const Icon = info?.icon ?? Eye;
              return (
                <label
                  key={u.user_id}
                  className={cn(
                    "flex cursor-pointer items-start gap-2.5 rounded-lg border p-2.5 transition-colors hover:bg-muted/40",
                    username === u.user_id && "border-primary/50 bg-primary/5",
                  )}
                >
                  <input type="radio" name="user" value={u.user_id} checked={username === u.user_id} onChange={() => setUsername(u.user_id)} className="sr-only" />
                  <Icon className={cn("mt-0.5 size-4", username === u.user_id ? "text-primary" : "text-muted-foreground")} />
                  <div>
                    <div className="text-sm font-medium">
                      {u.user_id} <span className="text-xs font-normal text-muted-foreground capitalize">· {u.role}</span>
                    </div>
                    <div className="text-[11px] text-muted-foreground">{info?.text}</div>
                  </div>
                </label>
              );
            })}
          </fieldset>
          <div className="space-y-1.5">
            <Label htmlFor="password">Password</Label>
            <Input id="password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            <p className="text-[11px] text-muted-foreground">Demo passwords are configured via environment variables (see .env.example).</p>
          </div>
          {error && (
            <p className="text-xs text-destructive" role="alert">
              {error}
            </p>
          )}
          <Button type="submit" className="w-full" disabled={busy || !username || !password}>
            {busy && <Loader2 className="animate-spin" />} Sign in
          </Button>
        </form>
      </div>
    </main>
  );
}
