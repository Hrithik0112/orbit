import { cookies } from "next/headers";
import { createWorkspace, importContacts, openWorkspace, removeContext, saveContext, updateWorkspace } from "./actions";
import { accessCookie, api, ApiError, offsetOf, type Claim, type Contact, type ContextRecord, type Page, type Workspace } from "./api-client";
import { ActionForm } from "./form";
import { Nav, Pager } from "./nav";
import { Landing, LandingFooter } from "./landing";

type Params = Record<string, string | string[] | undefined>;

function ContextFields({ record }: { record?: ContextRecord }) {
  return <>
    <label>Name<input name="name" required maxLength={120} defaultValue={record?.name} /></label>
    <label>Description<textarea name="description" required maxLength={4000} defaultValue={record?.description} /></label>
  </>;
}

function ClaimFields({ products, record }: { products: ContextRecord[]; record?: Claim }) {
  return <>
    <label>Product<select name="product_id" required defaultValue={record?.product_id ?? ""}>
      <option value="" disabled>Select a product</option>
      {products.map(product => <option key={product.id} value={product.id}>{product.name}</option>)}
    </select></label>
    <label>Approved statement<textarea name="statement" required maxLength={4000} defaultValue={record?.statement} /></label>
    <label>Source<input name="source" required maxLength={120} defaultValue={record?.source} /></label>
    <label className="check"><input type="checkbox" name="active" defaultChecked={record?.active ?? true} /> Active claim</label>
  </>;
}

function Setup() {
  return <main className="landing-page">
    <Nav />
    <Landing />
    <section id="get-started" className="workspace-entry">
    <div className="section-heading"><p className="eyebrow">Your next campaign starts here</p><h2>Make space for your ideas.</h2><p>Create a workspace or pick up where you left off.</p></div>
    <div className="columns">
      <section className="panel">
        <h2>Create a workspace</h2>
        <ActionForm action={createWorkspace} label="Create workspace">
          <label>Your name<input name="owner_name" required maxLength={120} autoComplete="name" /></label>
          <label>Workspace name<input name="name" maxLength={120} defaultValue="My workspace" /></label>
          <label className="check"><input type="checkbox" name="demo" /> Use the Archflow demo with 200 synthetic contacts</label>
        </ActionForm>
      </section>
      <section className="panel">
        <h2>Open a workspace</h2>
        <ActionForm action={openWorkspace} label="Open workspace">
          <label>Workspace access key<input name="access_key" type="password" autoComplete="current-password" required /></label>
        </ActionForm>
      </section>
    </div>
    </section>
    <LandingFooter />
  </main>;
}

async function WorkspaceContent({ workspace, params }: { workspace: Workspace; params: Params }) {
  const base = `/workspaces/${workspace.id}`;
  const kinds = ["products", "personas"] as const;
  const [products, personas, claims, contacts] = await Promise.all([
    api<Page<ContextRecord>>(`${base}/context/products?offset=${offsetOf(params.products)}`),
    api<Page<ContextRecord>>(`${base}/context/personas?offset=${offsetOf(params.personas)}`),
    api<Page<Claim>>(`${base}/context/claims?offset=${offsetOf(params.claims)}`),
    api<Page<Contact>>(`${base}/contacts?offset=${offsetOf(params.contacts)}`),
  ]);
  const productPages = await Promise.all(Array.from({ length: Math.ceil(products.total / 100) },
    (_, index) => api<Page<ContextRecord>>(`${base}/context/products?limit=100&offset=${index * 100}`),
  ));
  const productOptions = productPages.flatMap(page => page.items);
  const collections = { products, personas };
  const pageHref = (kind: string, offset: number) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (typeof value === "string") query.set(key, value);
    }
    query.set(kind, String(offset));
    return `/?${query}#${kind}`;
  };

  return <main>
    <Nav signedIn />
    <div className="intro"><p className="eyebrow">Your workspace</p><h1>{workspace.name}</h1><p>Everything your next campaign needs to get moving.</p></div>
    <nav className="context-overview" aria-label="Workspace collections">
      <a href="#products"><span>Products</span><strong>{products.total}</strong><span aria-hidden="true">↗</span></a>
      <a href="#personas"><span>Personas</span><strong>{personas.total}</strong><span aria-hidden="true">↗</span></a>
      <a href="#claims"><span>Approved claims</span><strong>{claims.total}</strong><span aria-hidden="true">↗</span></a>
      <a href="#contacts"><span>Synthetic contacts</span><strong>{contacts.total}</strong><span aria-hidden="true">↗</span></a>
    </nav>
    <section className="panel">
      <h2>Workspace settings</h2>
      <ActionForm action={updateWorkspace.bind(null, workspace.id)} label="Save workspace">
        <label>Name<input name="name" required maxLength={120} defaultValue={workspace.name} /></label>
        <label>Brand rules<textarea name="brand_rules" maxLength={4000} defaultValue={workspace.brand_rules} /></label>
        <p className="muted">To block phrases during evaluation, add a line like <code>Ban: guaranteed results; free forever</code>.</p>
      </ActionForm>
    </section>
    <div className="columns">
      {kinds.map(kind => <section className="panel" key={kind} id={kind}>
        <h2>{kind === "products" ? "Products" : "Personas"}</h2>
        {collections[kind].total === 0 && <p className="muted">No {kind} yet.</p>}
        {collections[kind].items.map(record => <details key={record.id}>
          <summary>{record.name}</summary>
          <ActionForm action={saveContext.bind(null, workspace.id, kind, record.id)} label="Save changes">
            <ContextFields record={record} />
          </ActionForm>
          <ActionForm action={removeContext.bind(null, workspace.id, kind, record.id)}
            label="Delete record" confirm={`Delete “${record.name}”?`} />
        </details>)}
        <Pager offset={offsetOf(params[kind])} total={collections[kind].total} href={offset => pageHref(kind, offset)} />
        <details><summary>Add {kind === "products" ? "a product" : "a persona"}</summary>
          <ActionForm action={saveContext.bind(null, workspace.id, kind, null)} label="Add record"><ContextFields /></ActionForm>
        </details>
      </section>)}
    </div>
    <section className="panel" id="claims">
      <h2>Approved claims</h2>
      {claims.total === 0 && <p className="muted">No approved claims yet.</p>}
      {claims.items.map(record => <details key={record.id}>
        <summary>{record.statement} <span className="muted">· v{record.revision} · {record.active ? "Active" : "Inactive"}</span></summary>
        <ActionForm action={saveContext.bind(null, workspace.id, "claims", record.id)} label="Save claim">
          <ClaimFields products={productOptions} record={record} />
        </ActionForm>
        <ActionForm action={removeContext.bind(null, workspace.id, "claims", record.id)}
          label="Delete claim" confirm="Delete this approved claim?" />
      </details>)}
      <Pager offset={offsetOf(params.claims)} total={claims.total} href={offset => pageHref("claims", offset)} />
      {productOptions.length ? <details><summary>Add a claim</summary>
        <ActionForm action={saveContext.bind(null, workspace.id, "claims", null)} label="Add claim">
          <ClaimFields products={productOptions} />
        </ActionForm>
      </details> : <p>Add a product to attach a claim.</p>}
    </section>
    <section className="panel" id="contacts">
      <h2>Synthetic contacts</h2>
      <ActionForm action={importContacts.bind(null, workspace.id)} label="Import CSV">
        <label>CSV file<input type="file" name="file" accept=".csv,text/csv" required /></label>
        <p className="muted">Use the columns <code>name,email,segment</code> and reserved addresses such as <code>lee@example.test</code>.</p>
      </ActionForm>
      {contacts.items.length > 0 && <div className="table-scroll"><table>
        <thead><tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Segment</th></tr></thead>
        <tbody>{contacts.items.map(contact => <tr key={contact.id}>
          <td>{contact.name}</td><td>{contact.email}</td><td>{contact.segment}</td>
        </tr>)}</tbody>
      </table></div>}
      <Pager offset={offsetOf(params.contacts)} total={contacts.total} href={offset => pageHref("contacts", offset)} />
    </section>
  </main>;
}

export default async function Home({ searchParams }: { searchParams: Promise<Params> }) {
  if (!(await cookies()).has(accessCookie)) return <Setup />;
  try {
    const workspace = await api<Workspace>("/workspaces/current");
    return await WorkspaceContent({ workspace, params: await searchParams });
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401) return <Setup />;
    return <main><Nav signedIn /><p className="error" role="alert">{error.message}</p></main>;
  }
}
