"use client";

import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";

import { api, errorMessage } from "@/lib/api";
import type { Run, RunEvent, ToolCall } from "@/lib/types";

export interface ChatTurn {
  id: string;
  question: string;
  events: RunEvent[];
  toolCalls: ToolCall[];
  run: Run | null;
  pending: boolean;
  error: string | null;
}

interface ChatContextValue {
  turns: ChatTurn[];
  selected: ChatTurn | null;
  busy: boolean;
  ask: (question: string) => Promise<void>;
  stop: () => void;
  select: (id: string) => void;
  clear: () => void;
}

const ChatContext = createContext<ChatContextValue | null>(null);

function applyEvent(turn: ChatTurn, e: RunEvent): ChatTurn {
  if (e.type === "result") {
    const run = e.result as Run;
    return { ...turn, run, events: run.events, toolCalls: run.tool_calls, pending: false };
  }
  const next = { ...turn, events: [...turn.events, e] };
  if (e.type === "tool_call_started") {
    next.toolCalls = [
      ...turn.toolCalls,
      {
        id: String(e.id),
        tool: String(e.tool),
        input: (e.input as Record<string, unknown>) ?? {},
        ok: null,
        status: "running",
        duration_ms: null,
        error: null,
        data: null,
        summary: "",
      },
    ];
  } else if (e.type === "tool_call_finished") {
    let matched = false;
    next.toolCalls = turn.toolCalls.map((c) => {
      if (matched || c.id !== e.id || c.status !== "running") return c;
      matched = true;
      return {
        ...c,
        status: e.status as ToolCall["status"],
        ok: e.status === "ok",
        duration_ms: (e.duration_ms as number) ?? null,
        summary: String(e.summary ?? ""),
        error: (e.error as ToolCall["error"]) ?? null,
      };
    });
  }
  return next;
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);

  const update = (id: string, fn: (t: ChatTurn) => ChatTurn) => setTurns((ts) => ts.map((t) => (t.id === id ? fn(t) : t)));

  const ask = useCallback(async (question: string) => {
    const id = `turn_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
    setTurns((ts) => [...ts, { id, question, events: [], toolCalls: [], run: null, pending: true, error: null }]);
    setSelectedId(id);
    controller.current?.abort();
    const ac = new AbortController();
    controller.current = ac;
    try {
      await api.stream("/chat/stream", { question }, (e) => update(id, (t) => applyEvent(t, e)), ac.signal);
      update(id, (t) => (t.pending ? { ...t, pending: false, error: t.run ? null : "The stream ended before a result was returned." } : t));
    } catch (e) {
      const aborted = ac.signal.aborted;
      update(id, (t) => ({ ...t, pending: false, error: aborted ? "Cancelled by user." : errorMessage(e) }));
    } finally {
      if (controller.current === ac) controller.current = null;
    }
  }, []);

  const stop = useCallback(() => controller.current?.abort(), []);
  const clear = useCallback(() => {
    controller.current?.abort();
    setTurns([]);
    setSelectedId(null);
  }, []);

  const selected = turns.find((t) => t.id === selectedId) ?? turns.at(-1) ?? null;
  const busy = turns.some((t) => t.pending);

  return (
    <ChatContext.Provider value={{ turns, selected, busy, ask, stop, select: setSelectedId, clear }}>{children}</ChatContext.Provider>
  );
}

export function useChat() {
  const ctx = useContext(ChatContext);
  if (!ctx) throw new Error("useChat must be used inside ChatProvider");
  return ctx;
}
