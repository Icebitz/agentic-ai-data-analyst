import type { ReactNode } from "react";

import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/hooks/use-auth";
import { ChatProvider } from "@/hooks/use-chat";

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <AuthProvider>
      <ChatProvider>
        <AppShell>{children}</AppShell>
      </ChatProvider>
    </AuthProvider>
  );
}
