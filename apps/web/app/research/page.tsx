import { redirect } from "next/navigation";
import { api, ApiError, type RetrievedEvidence, type Workspace } from "../api-client";
import { Nav } from "../nav";

async function search(query: string, method: string) {
  const workspace = await api<Workspace>("/workspaces/current");
  return query.length >= 2
    ? api<RetrievedEvidence[]>(`/workspaces/${workspace.id}/retrieve`, {
      method: "POST", body: JSON.stringify({ query, method }),
    })
    : [];
}

export default async function ResearchPage({ searchParams }: {
  searchParams: Promise<{ q?: string; method?: string }>;
}) {
  const values = await searchParams;
  const query = typeof values.q === "string" ? values.q.trim().slice(0, 500) : "";
  const method = values.method === "lexical" || values.method === "vector" ? values.method : "hybrid";
  let rows: RetrievedEvidence[];
  try {
    rows = await search(query, method);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) redirect("/");
    return <main><Nav signedIn /><p role="alert">{error.message}</p></main>;
  }
  return <main>
    <Nav signedIn />
    <div className="intro"><h1>Workspace evidence</h1>
      <p>Search active product claims and measured campaign insights.</p></div>
    <section className="panel">
      <form method="get">
        <label>Search evidence<input name="q" defaultValue={query} minLength={2} maxLength={500} required /></label>
        <label>Ranking<select name="method" defaultValue={method}>
          <option value="hybrid">Hybrid</option><option value="lexical">Text</option><option value="vector">Vector</option>
        </select></label>
        <button>Search</button>
      </form>
    </section>
    {query.length >= 2 && !rows.length && <p>No matching evidence.</p>}
    {rows.map(row => <article className="panel" key={row.source_id}>
      <span className="badge">{row.kind === "claim" ? "Approved claim" : "Measured insight"}</span>
      <h2>{row.title}</h2>
      {row.kind === "insight" && <p>{row.body}</p>}
      <p className="muted">{row.source ? `${row.source} · Revision ${row.revision} · ` : ""}{row.source_id}</p>
    </article>)}
  </main>;
}
