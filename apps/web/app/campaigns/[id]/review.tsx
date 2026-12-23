import Link from "next/link";
import { updateAsset } from "../../actions";
import type { GeneratedVersion } from "../../api-client";
import { ActionForm } from "../../form";

const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const channelLabels: Record<string, string> = { email: "Email", landing: "Landing page", ad: "Ad" };

export function Review({ campaign, workspace, versions, selected, editable }: {
  campaign: string;
  workspace: string;
  versions: GeneratedVersion[];
  selected: GeneratedVersion;
  editable: boolean;
}) {
  const plan = selected.plan;
  return <>
    <section className="panel">
      <h2>Campaign plan · Version {selected.number}</h2>
      {versions.length > 1 && <nav aria-label="Campaign versions">
        {versions.map((version, index) => <Link key={version.id}
          aria-current={version.id === selected.id ? "page" : undefined}
          href={index === 0 ? `/campaigns/${campaign}` : `?version=${version.number}`}>
          v{version.number}{index === 0 ? " (latest)" : ""}
        </Link>)}
      </nav>}
      <p>{plan.summary}</p>
      <dl>
        <dt>Product</dt><dd>{selected.product_name}</dd>
        <dt>Success criteria</dt><dd>{plan.success_criteria}</dd>
        <dt>Trial sign-up target</dt><dd>{plan.target_conversions} in {plan.attribution_days} days</dd>
      </dl>
    </section>
    {plan.audiences.map(audience => {
      const persona = selected.personas.find(person => person.id === audience.persona_id);
      return <section className="panel" key={audience.persona_id}>
        <h2>{persona?.name ?? "Audience"}</h2>
        <p>{audience.rationale}</p>
        <div className="columns">
          {audience.variants.map(variant => <div key={variant.key}>
            <h3>Variant {variant.key}</h3>
            <p>{variant.hypothesis}</p>
            <p className="muted">{currency.format(variant.budget_cents / 100)} simulated allocation</p>
            {selected.assets.filter(a => a.persona_id === audience.persona_id && a.variant === variant.key).map(asset => {
              const { revision } = asset;
              const { content } = revision;
              return <details key={asset.id}>
                <summary>{channelLabels[asset.channel]} · {content.headline} · v{revision.number}</summary>
                <p className="asset-body">{content.body}</p>
                <p>{content.cta} <code>{content.cta_path}</code></p>
                {content.claim_ids.length > 0 && <ul>
                  {selected.claims.filter(claim => content.claim_ids.includes(claim.id)).map(claim => <li key={claim.id}>
                    {claim.statement} <span className="muted">· {claim.source} · v{claim.revision}</span>
                  </li>)}
                </ul>}
                <p className="muted">Initial checks passed</p>
                <ul className="muted">{revision.checks.map(check => <li key={check}>{check}</li>)}</ul>
                <p><a href={`/api/assets/${asset.id}/${revision.number}/export`} download>Download revision JSON</a></p>
                {editable && <ActionForm key={revision.number}
                  action={updateAsset.bind(null, workspace, campaign, asset.id, revision.number)} label="Save new revision">
                  <label>{asset.channel === "email" ? "Subject" : "Headline"}
                    <input name="headline" defaultValue={content.headline} required maxLength={asset.channel === "ad" ? 80 : 120} />
                  </label>
                  <label>Body<textarea name="body" defaultValue={content.body} required maxLength={asset.channel === "ad" ? 280 : 1200} /></label>
                  <label>Call to action<input name="cta" defaultValue={content.cta} required maxLength={120} /></label>
                  {selected.claims.map(claim => <label key={claim.id} className="check">
                    <input name="claim_id" type="checkbox" value={claim.id} defaultChecked={content.claim_ids.includes(claim.id)} />
                    {claim.statement}
                  </label>)}
                </ActionForm>}
              </details>;
            })}
          </div>)}
        </div>
      </section>;
    })}
  </>;
}
