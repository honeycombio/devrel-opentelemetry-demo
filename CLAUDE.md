# Claude Code Project Notes

This is the DevRel OpenTelemetry Demo project. Our job is to "make it real" -- to make concrete demonstrations of everything Marketing says about the Honeycomb product. We use this project to create data in Honeycomb, so that people and agents in Honeycomb can make insightful deductions about what is happening in production.

This is a fork of the OpenTelemetry Demo. It's a fake e-commerce app.

## Notes from teammates: check `teammate-notes/` first

Jess, Martin and Ken leave each other notes in `teammate-notes/`, one file per note,
named `for-<name>-<topic>.md`, with `to:`/`from:`/`status:` frontmatter. At the
start of a session, work out who your user is (`git config user.name`, or
what they tell you), look for notes whose `to:` names them or says `all` and
whose `status` is `open`, and bring those up before other work. Notes from
your user marked `answered` have a reply for them. `teammate-notes/README.md` says how
to act on, answer, and close a note.

## Building and Deploying

### Local Kubernetes deployment via Skaffold

Use the `./run` script to build and deploy services:

```bash
AWS_PROFILE=devrel-sandbox ./run <service1> <service2> ...
```

Service names match the `image:` entries in `skaffold.yaml` (e.g. `accounting`, `frontend`, `frontendproxy`, `storechat`).

**Which services to pass as args:** only the ones whose source has changed between your branch and the last release. Every `./run` invocation deploys the full Helm chart, but services not listed in the args fall back to the chart's default image — which is the registry's released `latest-*` tag (already has the most recent merged code), not the OTel-upstream image. They don't need rebuilding.

In practice: diff against the last release (typically `main`), pick only the services with source changes under `src/<service>` (or `deploy/config-files/custom-collector` for the `otelcollector` image), and pass those. Config-only changes (Helm values, collector YAML _referenced by_ skaffold-config/) ride along on the chart deploy and don't need any image rebuild.

### How to know when it's done

The `./run` script blocks on `skaffold run --port-forward`. Look for this line in the output to confirm deployment is complete:

```
Port forwarding service/frontend-proxy in namespace martin-local, remote port 8080 -> http://127.0.0.1:9191
Press Ctrl+C to exit
```

The port number (9191, 9192, etc.) increments if a previous port-forward is still bound. Use whatever port is shown.

### Collector configuration: local vs. production

For **local dev deployments** (`{user}-local` via `./run`), the collector
config is in `skaffold-config/demo-values.yaml` — Skaffold passes it to
Helm as a values override. The files under `deploy/config-files/collector/`
are for the **production cluster** (`devrel-demo` namespace on EKS) only.

### Common issues

- **`./run` fails with "Ingest key is not set"**: `HONEYCOMB_API_KEY` isn't in the environment. Jess's key lives in `.be`, but **don't `source .be`** — it also runs `k config use-context devrel-demo-aws` (prod). Export just the key: `eval "$(grep '^export HONEYCOMB_API_KEY=' .be)"`, then `./run ...`.
- **A new/changed flagd flag doesn't show up in flagd-ui after `./run`**: flagd's init container copies `src/flagd/demo.flagd.json` out of the `flagd-custom-config` ConfigMap only at pod start. Run `kubectl -n <you>-local rollout restart deploy/flagd` (this resets hand-flipped flags to the file's defaults). A prod release restarts flagd as part of the deploy, so no manual step there.
- **Multiple skaffold processes**: If previous runs are still alive (holding port-forwards), kill them before starting a new run. Check with `ps aux | grep skaffold`.
- **AWS credentials**: The script sources `.skaffold.env` which sets `AWS_PROFILE=devrel-sandbox`. If running in a context where env vars aren't inherited, pass `AWS_PROFILE=devrel-sandbox` explicitly.
- **Docker must be running**: Skaffold uses Docker to build images. Start Docker before running.

## Expected gaps in traces (don't go hunting)

**flagd feature-flag spans are dropped at the collector, deliberately.**
`filter/drop_flagd_spans` removes anything with
`rpc.service == "flagd.evaluation.v1.Service"`, anything from
`service.name == "flagd"`, and anything with `server.address == "flagd"`. The
rule is duplicated in two places, so change both:
`deploy/config-files/collector/values-daemonset.yaml` (production) and
`skaffold-config/demo-values.yaml` (local `*-local` deploys).

That third condition exists because **cart is .NET, where `Grpc.Net.Client`
rides on `HttpClient`, so one flagd lookup produces two nested spans**: the
gRPC-client span (`flagd.evaluation.v1.Service/ResolveBoolean`) and a
`System.Net.Http` child named `POST`. Only the parent carries `rpc.*`, so the
original rule dropped the parent and left the child orphaned — a `POST` span
whose `trace.parent_id` never arrives, ~119k/day. You can't turn the double
span off in-app: `SuppressDownstreamInstrumentation` stopped working at
`OpenTelemetry.Instrumentation.Http` 1.6.0 and we're on 1.14.0.

Cart's instrumentation is correct (`AddHttpClientInstrumentation()` and
`AddGrpcClientInstrumentation()` in `src/cart/src/Program.cs`) — verified with a
standalone repro on the same package versions, which emits both spans. We filter
in the collector rather than removing instrumentation from cart, to avoid fork
drift in a file we sync from upstream and to avoid silently blinding any future
HTTP call cart makes.

Note the `feature_flag.evaluation` span event stays on the _calling_ span
(OpenFeature's `TraceEnricherHook` writes to `Activity.Current`), so flag data
is never lost — only the RPC spans are.

**`meta.span_count` on the root won't match what you count.** Refinery stamps it
at decision time; spans that arrive afterwards show up with
`meta.refinery.send_reason: trace_send_late_span` and are _not_ in that count.

## Cutting a release (deploying to devrel-demo/prod)

See `devrel-README.md` → "Deploy to devrel-demo" for the full writeup. Short version: `./scripts/bump-release.sh patch` tags and pushes, which triggers `.github/workflows/release-devrel.yml` to build images _and_ deploy to the `prod-aws` Pulumi stack automatically — no manual `pulumi up` needed. To redeploy an existing version without rebuilding, use the `deploy-with-version.yml` workflow instead.

If a release run's jobs get cancelled or fail without running any steps (check https://www.githubstatus.com for an Actions incident), the runners were starved, not the code. When the run ends, `gh run rerun <run-id> --failed` retries only the failed/cancelled jobs, and `deploy` runs once they pass. Repeat until it succeeds (2.9.5 took two retries).

## Load generator and flags

The loadgen (`src/load-generator/locustfile.py`) reads flagd over OFREP on every use (`get_flagd_value`, no caching), so a flag flip takes effect on its next task. Its checkouts use generated Luhn-valid cards from several networks (`CARD_NETWORKS`); see the "Mastercard 2-series" story in `devrel-README.md`. Payment's card validator (`simple-card-validator` 1.1.0) mis-types 2-series Mastercards as `unknown`/invalid — that is a deliberate, kept bug, not something to fix. Loadgen traces have root span `ingress` from `frontend-proxy` (not `user_checkout_*`), so filter on `root.service.name = frontend-proxy` to isolate them from browser traffic.

Local telemetry (`modernity` / `devrel-demo--local-`) and the shared prod demo (`devrel-demos` / `demo`) are different Honeycomb teams, and the SLOs (e.g. Checkout Availability) live in the prod one, so a local run never moves them.

## Querying telemetry from the local cluster

The local cluster (namespace `{user}-local`) ships directly to Honeycomb. The key determines the destination team + environment — **don't guess which env to query**. Resolve it before running any MCP query:

```bash
scripts/local-honeycomb-destination.sh
```

It resolves the key the way `./run` does: source `.skaffold.env`, then `HONEYCOMB_INGEST_KEY`, falling back to `HONEYCOMB_API_KEY`. **Don't grep `.skaffold.env` for the key** — it's often exported in the developer's shell instead (Jess keeps it in a personal, git-excluded `.be` file), so the file may not contain it at all.

The returned `environment.slug` is what to pass as `environment_slug`; the team determines which MCP server. For Jess, it's team `modernity`, env `devrel-demo--local-`, via the `honeycomb-devrel-demo` MCP server with `team: "modernity"`. (Martin's goes to `martindotnet-pro`.)

## AWS cost questions

When someone asks what the demo or our AWS account costs, the data is in Honeycomb **dogfood**, team `devrel-demo`, environment `aws-cost`. That is a different Honeycomb from the one holding the demo's own telemetry. See `devrel-README.md` → "What does this cost?" for the board and how to query it, and `plan-aws-cost.md` for findings and gotchas.

## Production cluster access

The shared/"production" demo runs on the **`devrel-demo-aws`** kubectl context (EKS, account `657166037864`, eu-west-1; pulumi stack `infra-aws/prod`). Authenticate with `AWS_PROFILE=really-devrel-sandbox` — that profile maps to account `657166037864`. (The plain `devrel-sandbox` profile may have no creds locally; `set-kubecontext.sh` defaults to it but the _prod_ account is `really-devrel-sandbox`.)

The production **app deployment lives in the `devrel-demo` namespace**. The `*-local` namespaces (`jessitron-local`, `martin-local`, etc.) are per-developer Skaffold deploys, and `orion` is a separate cluster (us-west-2, different account).

```bash
AWS_PROFILE=really-devrel-sandbox kubectl --context devrel-demo-aws -n devrel-demo get pods
```

## Querying order / customer data (the order store)

Orders flow: **checkout → Kafka `orders` topic → accounting service → Postgres**. The system of record is the Postgres table `accounting."order"` (schema `accounting`; note `order` is reserved so it must be quoted). Columns include `order_id`, `email`, `user_id`, `transaction_id`, `total_cost_*`, `order_status`, `created_at`. Sibling tables: `accounting.orderitem`, `accounting.shipping`. Defined in `src/accounting/Entities.cs`; persisted in `src/accounting/Consumer.cs`.

Postgres lives in the `astronomy-db` pod (label `app.kubernetes.io/name=astronomy-db`): database `astronomy_db`, superuser `postgres`/`changeit` (the app connects as `astronomy_user`/`astronomy_password`). Pod name has a generated suffix, so resolve it by label.

`scripts/query-production-order-emails.sh` does this end-to-end (finds the pod, prints order totals + emails). It's all demo/synthetic data, no real PII.

**Gotcha — orders depend on Kafka being healthy.** The accounting consumer only persists orders it reads from the Kafka `orders` topic. If the `kafka` pod is crash-looping (check `RESTARTS` in `get pods`), the consumer logs `2/2 brokers are down` / `topic orders does not exist` and the `accounting.order` table stays **empty** even though checkout may still be taking orders. An empty order table usually means "Kafka is down," not "nobody ordered." In that case, order emails are only visible in checkout telemetry (Honeycomb), not the DB.
