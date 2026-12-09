"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const KEYWORDS =
  /\b(SELECT|FROM|WHERE|GROUP BY|ORDER BY|LIMIT|JOIN|LEFT|INNER|ON|AS|AND|OR|NOT|IN|IS|NULL|CASE|WHEN|THEN|ELSE|END|WITH|DESC|ASC|HAVING|DISTINCT|UNION|ALL|BETWEEN|LIKE|FILTER|OVER|PARTITION BY|CAST|TIMESTAMP|DATE)\b/g;

function highlight(sql: string) {
  const parts: (string | { k: string })[] = [];
  let last = 0;
  for (const m of sql.matchAll(KEYWORDS)) {
    parts.push(sql.slice(last, m.index), { k: m[0] });
    last = (m.index ?? 0) + m[0].length;
  }
  parts.push(sql.slice(last));
  return parts.map((p, i) =>
    typeof p === "string" ? (
      <span key={i}>{p}</span>
    ) : (
      <span key={i} className="text-primary">
        {p.k}
      </span>
    ),
  );
}

export function CodeBlock({ code, language = "sql", className }: { code: string; language?: "sql" | "json" | "text"; className?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className={cn("group relative rounded-md border bg-muted/40", className)}>
      <Button
        variant="ghost"
        size="icon-xs"
        className="absolute top-1 right-1 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
        aria-label="Copy to clipboard"
        onClick={() => {
          void navigator.clipboard.writeText(code);
          setCopied(true);
          setTimeout(() => setCopied(false), 1200);
        }}
      >
        {copied ? <Check className="text-success" /> : <Copy />}
      </Button>
      <pre className="scrollbar-thin overflow-x-auto p-2.5 pr-8 font-mono text-[11.5px] leading-relaxed whitespace-pre-wrap break-words">
        {language === "sql" ? highlight(code) : code}
      </pre>
    </div>
  );
}
