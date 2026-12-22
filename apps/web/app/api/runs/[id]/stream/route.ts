import { cookies } from "next/headers";
import { accessCookie, api, ApiError, type Workspace } from "../../../../api-client";

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export async function GET(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!uuid.test(id)) return new Response(null, { status: 404 });
  const key = (await cookies()).get(accessCookie)?.value;
  if (!key) return new Response(null, { status: 401 });

  try {
    const workspace = await api<Workspace>("/workspaces/current", {}, key);
    const origin = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
    const headers = new Headers({ Authorization: `Bearer ${key}` });
    const cursor = request.headers.get("last-event-id");
    if (cursor) headers.set("Last-Event-ID", cursor);
    const query = new URLSearchParams({ after: new URL(request.url).searchParams.get("after") ?? "0" });
    const result = await fetch(
      `${origin}/api/v1/workspaces/${workspace.id}/runs/${id}/stream?${query}`,
      { headers, cache: "no-store", signal: request.signal },
    );
    if (!result.ok) return new Response(null, { status: result.status });
    return new Response(result.body, {
      headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", "X-Accel-Buffering": "no" },
    });
  } catch (error) {
    return new Response(null, { status: error instanceof ApiError ? error.status : 503 });
  }
}
