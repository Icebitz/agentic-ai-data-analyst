"use client";

import { useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { api, session } from "@/lib/api";
import type { RolePermissions } from "@/lib/types";

interface AuthState {
  userId: string;
  role: RolePermissions["role"];
  permissions: RolePermissions;
}

const AuthContext = createContext<{ auth: AuthState | null; logout: () => void } | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [auth, setAuth] = useState<AuthState | null>(null);

  useEffect(() => {
    if (!session.token) {
      router.replace("/login");
      return;
    }
    api
      .get<{ user_id: string; role: RolePermissions["role"]; permissions: RolePermissions }>("/auth/me")
      .then((me) => setAuth({ userId: me.user_id, role: me.role, permissions: me.permissions }))
      .catch(() => router.replace("/login"));
  }, [router]);

  const logout = useCallback(() => {
    session.clear();
    router.replace("/login");
  }, [router]);

  return <AuthContext.Provider value={{ auth, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
