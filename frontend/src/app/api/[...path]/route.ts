import type { NextRequest } from "next/server";

/**
 * Backend-for-frontend proxy: the browser only talks to this Next.js server, which forwards to the
 * FastAPI backend (BACKEND_URL, server-side only). Responses are streamed so SSE works end to end.
 */
const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const FORWARD_HEADERS = ["authorization", "content-type", "x-request-id", "accept"];

async function proxy(req: NextRequest, ctx: RouteContext<"/api/[...path]">) {
  const { path } = await ctx.params;
  const target =
    path.length === 1 && path[0] === "health"
      ? `${BACKEND_URL}/health`
      : `${BACKEND_URL}/api/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;

  const headers = new Headers();
  for (const h of FORWARD_HEADERS) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  const hasBody = !["GET", "HEAD"].includes(req.method);
  try {
    const upstream = await fetch(target, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      cache: "no-store",
    });
    const out = new Headers();
    for (const h of ["content-type", "x-request-id", "content-disposition", "cache-control"]) {
      const v = upstream.headers.get(h);
      if (v) out.set(h, v);
    }
    return new Response(upstream.body, { status: upstream.status, headers: out });
  } catch {
    return Response.json(
      { error: { code: "backend_unavailable", message: "The analysis backend is not reachable.", details: {} } },
      { status: 503 },
    );
  }
}

export { proxy as GET, proxy as POST, proxy as PUT };
