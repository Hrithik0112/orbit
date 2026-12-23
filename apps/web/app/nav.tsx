import Link from "next/link";
import { signOut } from "./actions";

export function Nav({ signedIn = false }: { signedIn?: boolean }) {
  return <header className={signedIn ? "app-header" : "public-header"}>
    <Link className="logo" href="/"><span className="brand-mark" aria-hidden="true">o</span> orbit</Link>
    {signedIn && <nav aria-label="Main navigation">
      <Link href="/">Workspace</Link>
      <Link href="/campaigns">Campaigns</Link>
      <Link href="/research">Evidence</Link>
      <form action={signOut}><button className="quiet">Sign out</button></form>
    </nav>}
    {signedIn ? <span className="badge simulation-badge"><span className="status-dot" /> Simulation</span> : <nav aria-label="Main navigation"><a href="#how-it-works">How it works</a><a className="nav-cta" href="#get-started">Open a workspace <span aria-hidden="true">↗</span></a></nav>}
  </header>;
}

export function Pager({ offset, total, href }: {
  offset: number; total: number; href: (offset: number) => string;
}) {
  return <div className="pagination">
    {offset > 0 && <Link href={href(Math.max(0, offset - 25))}>Previous</Link>}
    <span>{offset < total ? `${offset + 1}–${Math.min(total, offset + 25)} of ${total}` : `Total: ${total}`}</span>
    {offset + 25 < total && <Link href={href(offset + 25)}>Next</Link>}
  </div>;
}
