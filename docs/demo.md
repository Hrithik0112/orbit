# Archflow portfolio walkthrough

[Watch the browser-recorded demo](demo-media/orbit-demo.mp4). It follows Orbit's standard UI on a
fresh fixture workspace.

Start Docker Desktop and run `./scripts/demo.sh start`. Open
[the demo workspace](http://127.0.0.1:3100/). Paste the access key from the private local
`.orbit-demo/access.json` file into **Open a workspace**.

1. Open **Campaigns → Archflow trial campaign**. Use the Archflow product and its two seeded personas.
2. Select **Generate plan and assets**. Edit one asset, save a revision, and select **Evaluate draft**.
3. Approve the evaluated snapshot and select **Launch simulation**.
4. In the run view, wait for **WAITING EVENT**. Open a test signup page and submit the form. The
   timeline records one local conversion and a simulated CRM lead. View the test email in
   [Mailpit](http://127.0.0.1:8125/).
5. Return to the campaign and open **Analytics and optimization → Simulated**. Run a synthetic
   experiment, assess optimization, approve the allocation change, and apply it to a new version.
6. Run the follow-up simulation with the same settings. Orbit saves the two results in an insight.
   Evaluate and approve the new campaign version before a subsequent launch.

| Review and approval | Durable run |
| --- | --- |
| ![Approved exact campaign snapshot](demo-media/review.png) | ![Workflow waiting for a local signup](demo-media/run.png) |

| Experiment results | Optimization follow-up |
| --- | --- |
| ![Simulated funnel and comparison](demo-media/analytics.png) | ![Recorded before and after evidence](demo-media/optimization.png) |

## Repeat the browser regression

```sh
npm ci
npx playwright install --only-shell chromium
ORBIT_TEST_WEB_URL=http://127.0.0.1:3100 \
ORBIT_TEST_API_URL=http://127.0.0.1:8100 npm run test:e2e
```

To regenerate screenshots and record a Playwright video, also set `ORBIT_RECORD_DEMO=1` and
`ORBIT_DEMO_MEDIA_DIR=docs/demo-media`. Playwright stores the video in `test-results/browser`.
The regression seeds a separate synthetic workspace. It does not display an owner key during
recording. See [Playwright installation](https://playwright.dev/docs/intro) for browser prerequisites.

## Provenance and limits

The Archflow workspace is fictional. The fixture provider uses a local template and approved
demo facts. The four test emails are delivered to Mailpit and the conversion comes from a local
form submission. The A/B performance shown in the optimization view comes from a separately
seeded simulation, and the budget is simulated USD. These counts describe the demo.

Orbit is a local single-owner application. It has no production identity provider, external
delivery connector, or billing. The run uses one fixed workflow. SMTP uncertainty requires a
Mailpit check when a connection drops after a persisted send intent. The local four-contact
cohort is deliberately too small for a winner. The simulator demonstrates the evidence gate
with a larger synthetic cohort.
