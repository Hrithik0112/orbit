import { cookies } from "next/headers";
import { accessCookie, api, ApiError, type Workspace } from "../../../../../api-client";

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export async function GET(request: Request, { params }: { params: Promise<{ id: string; revision: string }> }) {
  const { id, revision } = await params;
  if (!uuid.test(id) || !/^[1-9]\d{0,8}$/.test(revision)) return new Response(null, { status: 404 });
  const key = (await cookies()).get(accessCookie)?.value;
  if (!key) return new Response(null, { status: 401 });

  try {
    const workspace = await api<Workspace>("/workspaces/current", {}, key);
    const origin = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
    const result = await fetch(`${origin}/api/v1/workspaces/${workspace.id}/assets/${id}/versions/${revision}/export`, {
      headers: { Authorization: `Bearer ${key}` },
      cache: "no-store",
      signal: request.signal,
    });
    if (!result.ok) return new Response(null, { status: result.status });
    return new Response(result.body, {
      headers: {
        "Content-Type": "application/json",
        "Cache-Control": "private, no-store",
        "Content-Disposition": `attachment; filename="orbit-${id}-v${revision}.json"`,
      },
    });
  } catch (error) {
    return new Response(null, { status: error instanceof ApiError ? error.status : 503 });
  }
}
