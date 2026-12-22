import Link from "next/link";

export const dynamic = "force-dynamic";

async function serviceStatus(): Promise<boolean> {
  try {
    const response = await fetch(`${process.env.API_BASE_URL ?? "http://127.0.0.1:8000"}/api/v1/ready`, {
      cache: "no-store", signal: AbortSignal.timeout(5000),
    });
    return response.ok;
  } catch { return false; }
}

export default async function Home() {
  const ready = await serviceStatus();
  return <main>
    <header><Link className="logo" href="/">◌ orbit</Link><span className="badge">LOCAL WORKSPACE · SIMULATION</span></header>
    <section className="intro"><p className="eyebrow">YOUR CAMPAIGN CONTROL ROOM</p>
      <h1>A clear path from<br/>brief to better outcomes.</h1>
      <p className="description">Plan with context. Review every claim. Run with confidence.<br/>Your local campaign workspace starts here.</p>
    </section>
    <section className="grid" aria-label="Project foundation">
      <article><p className="eyebrow">01 / FOUNDATION</p><h2>Local by design</h2><p>PostgreSQL, Redis, a durable worker entry point and Mailpit. No paid provider required.</p><span className={ready ? "status good" : "status"}>{ready ? "● Services ready" : "○ Services unavailable"}</span></article>
      <article><p className="eyebrow">02 / MODEL PROVIDER</p><h2>Fixtures first</h2><p>Deterministic, validated model fixtures establish the baseline before local model integration.</p><span className="status">Phase 0 scaffold</span></article>
      <article><p className="eyebrow">03 / NEXT MILESTONE</p><h2>Business context</h2><p>Workspace access, approved claims, personas and synthetic contacts arrive in Phase 1.</p><span className="status">Planned</span></article>
    </section>
    <footer>Orbit / Local-first marketing orchestration<span>Simulation only · No campaign execution yet</span></footer>
  </main>;
}
