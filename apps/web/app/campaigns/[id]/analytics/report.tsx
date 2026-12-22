import type { ArmMetrics, ExperimentMetrics, Provenance } from "../../../api-client";

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });
const date = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });

export const provenanceLabel = (provenance: Provenance) => provenance === "simulated"
  ? "Simulated" : "Observed locally";

export const rate = (value: number | null) => value === null ? "—" : percent.format(value);
export const money = (cents: number) => dollars.format(cents / 100);

const funnel = [
  ["assigned", "Assigned"],
  ["simulated_impressions", "Simulated ad impressions"],
  ["emails", "Emails"],
  ["clicked", "Clicked"],
  ["visited", "Visited"],
  ["converted", "Trial signups"],
] as const satisfies readonly [keyof ArmMetrics, string][];

export function Report({ data }: { data: ExperimentMetrics }) {
  const { comparison, arms } = data;
  return <section className="panel">
    <h2>Trial signup results <span className="badge">{provenanceLabel(data.provenance)}</span></h2>
    <p>{data.hypothesis}</p>
    <p className="muted">{date.format(new Date(data.starts_at))} to {date.format(new Date(data.ends_at))} UTC</p>
    {data.configuration && <p className="muted">
      Configured signup probabilities · A {rate(data.configuration.probability_a)} · B {rate(data.configuration.probability_b)}
    </p>}
    <div className="table-scroll"><table>
      <thead><tr><th scope="col">Measure</th>{arms.map(arm => <th scope="col" key={arm.variant}>Variant {arm.variant}</th>)}</tr></thead>
      <tbody>
        {funnel.map(([key, label]) => <tr key={key}>
          <th scope="row">{label}</th>{arms.map(arm => <td key={arm.variant}>
            <span className="funnel-count">{arm[key]}</span>
            <progress className={`funnel-${arm.variant.toLowerCase()}`} max={Math.max(1, ...arms.map(a => a.assigned))}
              value={arm[key]} aria-label={`${label} for variant ${arm.variant}`} />
          </td>)}
        </tr>)}
        <tr><th scope="row">Signup rate</th>{arms.map(arm => <td key={arm.variant}>{rate(arm.conversion_rate)}</td>)}</tr>
        <tr><th scope="row">Simulated spend / allocation</th>
          {arms.map(arm => <td key={arm.variant}>{money(arm.simulated_spend_cents)} / {money(arm.allocation_cents)}</td>)}
        </tr>
      </tbody>
    </table></div>
    <p className="muted">Signup rate uses all assigned contacts. Impressions and spend are simulated.</p>
    <h3>{comparison.winner ? `Variant ${comparison.winner} leads` : comparison.status.replaceAll("_", " ").toLowerCase()}</h3>
    <p>{comparison.explanation}</p>
    {comparison.confidence_interval && comparison.difference_b_minus_a !== null && comparison.p_value !== null &&
      <p>Effect (B − A): {(100 * comparison.difference_b_minus_a).toFixed(1)} percentage points.
        {" "}95% CI {(100 * comparison.confidence_interval[0]).toFixed(1)} to {(100 * comparison.confidence_interval[1]).toFixed(1)}.
        {" "}Fisher exact p {comparison.p_value < 0.001 ? "< 0.001" : `= ${comparison.p_value.toFixed(3)}`}.
      </p>}
  </section>;
}
