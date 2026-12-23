# DevRel Instance of the OpenTelemetry Demo

There are 2 versions of the demo running. One is in AWS EKS, the other in Azure AKS. Along with local versions for each team member in the same clusters.

The local version can be deployed to either cloud, and is self-contained entirely.

## Anatomy of the instances

All instances include:

- Otel Demo
- OpenTelemetry Collectors
  - Daemonset
    > This is for filelogs, kubeletstats and OTLP ingest from the services
  - Deployment
    > This is for k8s events, and cluster metrics
- Refinery / Honeycomb
  > The collectors export straight to Refinery and `api.honeycomb.io`.

For all instances, OTLP ingest comes through the use of a k8s service rather than a NodeIP. This enables multiple instances of the demo to run in the same cluster, each with their own collector instances.

### AWS

On AWS, we use the ALB ingress controller to provide a public URL for the frontend-proxy service. Then we use external-dns via Route53 to create a domain under aurelia.honeydemo.io. This uses the wildcard certificate for \*.aurelia.honeydemo.io for the ALB.

There are 2 ALBs, one of them is shared for the local instances, the other is dedicated to the main instance.

### Azure

On Azure, we use the webapprouting addon for AKS to provide a public URL for the frontend-proxy service. Then we use external-dns via Azure DNS to create a domain under zurelia.honeydemo.io.

Additionally, we use cert-manager and letsencrypt to provide a TLS certificate for the frontend-proxy service.

## Setup for Local Development

Regardless of the cloud, you'll need the following installed.

- [kubectl](https://kubernetes.io/docs/tasks/tools/install-kubectl/)
- [helm](https://helm.sh/docs/intro/install/)
- [skaffold](https://skaffold.dev/docs/installation/)
- [pulumi](https://www.pulumi.com/docs/get-started/install/)

You'll also need access to our Pulumi Cloud.

## Honeycomb Setup

Local deploys export telemetry straight to Honeycomb. You need a Honeycomb API key with `events` and
`markers` permission for whichever team/environment you want your `{user}-local`
data to land in.

## .skaffold.env setup

`./run` sources `.skaffold.env` if it exists, then reads `HONEYCOMB_API_KEY` from the
environment. You can put the key in `.skaffold.env` or export it in your shell; either works.

```bash
export HONEYCOMB_API_KEY=
# optional per-purpose overrides; both default to HONEYCOMB_API_KEY
# export HONEYCOMB_INGEST_KEY=
# export HONEYCOMB_MARKERS_API_KEY=
```

To see where your local telemetry will land, run `scripts/local-honeycomb-destination.sh`.
It resolves the key the same way `./run` does and prints the team + environment.

`HONEYCOMB_MARKERS_API_KEY` is what `./run` uses to post a Honeycomb deploy marker
after each local skaffold run (via `scripts/create-local-deploy-marker.sh`).
It needs `markers` permission on whichever team/environment your telemetry
lands in — if it's missing, `./run` still deploys, it just logs a warning and
skips the marker. If unset, it falls back to `HONEYCOMB_API_KEY`.
`scripts/validate-honeycomb-keys.sh` checks both keys have the right
permissions and point at the same environment.

After a release or a "Deploy Specific Version" run finishes, the workflows post a `deployment.finished` event
to the Honeycomb goals API with `scripts/send-deployment-finished.sh`. It needs the `HONEYCOMB_GOAL_WEBHOOK` GitHub
secret. The event carries only the service name and `service_version`. `DRY_RUN=1` prints the payload instead of sending it.

## AWS Setup

You'll need to have the following installed:

- [aws cli](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)
- A Credential profile with access to the AWS DevRel Sandbox account
  Cut and paste: https://houndsh.slack.com/archives/C039LR4TQ0Z/p1767971921140419

## Azure Setup

<!-- TODO: Add instructions for Azure CLI and authentication -->

## Skaffold

```shell
./run
```

## Running the demo in an Amp orb

See [.agents/orb-README.md](.agents/orb-README.md).

## Setup for DevRel

Be a member of our Honeycomb Devrel Azure account, or the AWS DevRel Sandox account

There is another repo, devrel-opentelemetry-infra, that sets up the AKS and EKS clusters.
It also creates a container registry (ACR/ECR) and links the two together, so that the clusters can pull from the image repositories.
However, when we deploy things ourselves using skaffold, we're pushing them to ACR/ECR.

The OpenTelemetry collector is deployed by this repo. For application telemetry, it uses a service instead of Martin's favorite nodeIP, because we want multiples in the cluster sending to different Honeycomb environments. This is doing something weird, because we are devrel and we do weird things.

The collector config is not where you think it is!! Your collector config is in skaffold-config/demo-values.yaml

QUESTION for Martin: how do you get skaffold to redeploy only the collector?

The real collector config (for the public-facing demo) is in deploy/config-files/collector/values-daemonset.yaml

## The public one

When we do CI, in github actions, that pushes release images to GHCR instead. (that was easier, they can be public we don't care)

For now,
We can deploy those with ./deploy, which is a pulumi thinger for deploying this demo from GHCR to AKS.
Some one else could modify that and deploy to their cluster, since the images are public.

Currently, this is available at www.zurelia.honeydemo.io
This is the public one that we will keep and up and usable. That pushes Honeycomb data to the devrel-demos team, azure-otel-demo environment.

This version gets the cluster-level collector data, with kubernetes events. This is deployed in ./deploy

The k8s namespace for this one is devrel-demo.

## What does this cost? (AWS spend)

AWS cost data for our sandbox account (657166037864) is exported to Honeycomb: **dogfood**, team `devrel-demo`, environment [`aws-cost`](https://ui-dogfood.honeycomb.io/devrel-demo/environments/aws-cost/).

Start with the [AWS sandbox cost board](https://ui-dogfood.honeycomb.io/devrel-demo/environments/aws-cost/board/rGkb6DSmMnJ). It shows month-to-date spend by AWS service.

To query it yourself, use the `metrics` dataset: `MAX(amazonaws.com/AWS/Billing/EstimatedCharges)` grouped by `Dimensions.ServiceName`, filtered to `aws.exporter.arn` ends-with `aws-billing-to-honeycomb`. These are AWS's running estimates for the month, so don't `SUM` them over time. The row with no service name is AWS's total, which leaves out Marketplace (that's where Claude on Bedrock shows up).

The `AWSMarketplace` line is Bedrock models other than Amazon's, mostly Claude Haiku 4.5. That makes Bedrock our biggest cost. To see it per model, use Cost Explorer (`aws ce get-cost-and-usage`, grouped by `SERVICE`), where each model is its own service, named `<model> (Amazon Bedrock Edition)`. Store-chat's Bedrock calls are now emulated behind the `llmEmulation` flag, which is on by default. Turning it off brings the real cost back.

How the export is set up: [deploy/aws-cost-to-honeycomb.md](deploy/aws-cost-to-honeycomb.md). Findings and next steps: [plan-aws-cost.md](plan-aws-cost.md).

## Demo stories

Some scenarios in this repo are stories: real code, shipped through ordinary PRs and releases, that behaves
badly in production. There is no feature flag that turns on a pathology. The point is to have a genuine incident in
Honeycomb for people and agents to investigate.

### Slow login (Canvas Connectors)

Shows an incident being traced back to a recent code change, using the Linear, GitHub and incident.io connectors in a
Honeycomb Canvas.

**The setup (on `main`):**

- The `auth` service and the frontend Login link ([PR #42](https://github.com/honeycombio/devrel-opentelemetry-demo/pull/42)).
  Login is optional; checkout and loadgen don't need it. Corporate accounts sign in with a password or through a mocked
  SSO provider (`sso-mocks`).
- Our biggest customer, Globex, asked for a post-SSO check that the employee is still current
  ([PR #43](https://github.com/honeycombio/devrel-opentelemetry-demo/pull/43), Linear DVR-121). It shipped behind the
  flagd flag `auth.user-status-check`, targeted at Globex only. Tenants that haven't configured a status URL get
  `https://sso-status.<company-domain>/v1/users/<id>` by default, which is unreachable for every tenant except Globex.
  Only Globex has `enforce = true`, so for everyone else the check fails open: the login succeeds, after a 10s timeout.

**The trigger:** [PR #44, "Remove stale feature flags"](https://github.com/honeycombio/devrel-opentelemetry-demo/pull/44)
(Linear DVR-122). It looks like routine cleanup, but it deletes the Globex targeting, so the status check runs for
every SSO login. Once the release containing it is live (`2.9.3-release` was the first), non-Globex SSO logins take
about 10s longer. Password logins and Globex are unaffected.

**What you see in Honeycomb** (auth dataset, after the deploy marker):

- `oteldemo.AuthService/Login`: P95 `duration_ms` goes from about 130ms to about 10s, grouped by `demo.auth.method` and
  `demo.company`. About 40% of logins are affected, and login volume drops because loadgen users block.
- `CheckUserStatus` spans: `demo.auth.status_check.result = error`, `demo.auth.status_check.enforced = false`, P95 about
  10s. Use `parent.demo.company` to group by company.
- The Honeycomb trigger "Login latency check" (P95 of Login `duration_ms` > 500) sends a webhook to incident.io, which
  opens an incident within a couple of 5-minute evaluations.

**Current state:** PR #44 was reverted on `main` (`43de817b`), so `main` is healthy: the flag and its Globex
targeting are back. `2.9.3-release` shipped the broken version once, for the first recording.

**To trigger it (for example, to record another video):**

1. Let prod run healthy for a while, so the Canvas has a boring "before". (If the release running in prod still includes
   PR #44, first release the revert, or redeploy an older version with the `deploy-with-version.yml` workflow.)
2. Revert the revert on `main` (`git revert 43de817b`, ideally through a PR titled like the original, "Remove stale
   feature flags"), then cut a release: `./scripts/bump-release.sh patch --yes`. The incident starts as soon as the new
   `auth` pod is live; the code no longer asks flagd, so nothing else is needed.
3. Check the incident is open in incident.io with a severity, and that the connectors can see Linear DVR-121 and
   DVR-122, GitHub PRs #43 and #44 with their diffs, and the incident. Then open the Canvas and ask "Check on the latest
   changes I made. Could they have caused this?"

To put it back, release the revert again, or run `deploy-with-version.yml` with the previous version (no rebuild).

To try it locally, deploy with `./run auth frontend sso-mocks` from a commit with or without PR #44's change.

### Mastercard 2-series (a validator bug the frontend fix exposes)

Shows a checkout failure that is a real bug in a dependency, surfacing after a "fix" elsewhere. This one does use a
flag, but the flag only simulates the *frontend fix*; the bug itself is real code in the payment service's card
validator.

**The setup:**

- The load generator checks out with a Luhn-valid card from a random network: Mastercard 5-series 55%, Visa 10%,
  Amex 8%, Discover 5%, and 2-series Mastercard 22% (2-series is 2/5 of 5-series, so a big share of all checkouts hits
  `unknown` without a bigger share of Mastercards going 2-series; `CARD_NETWORKS` in `src/load-generator/locustfile.py`). The
  prefixes are chosen so the validator names the intended network (it types a few Visa and Discover ranges as
  `visa_electron` and `rupay`).
- The payment service accepts every network the validator recognises (it used to reject all but Visa and Mastercard).
- **The bug:** `simple-card-validator` 1.1.0 only knows Mastercard as `^5[1-5]`. Real 2-series Mastercards (2221-2720,
  issued since 2017) match no network, so the card comes back `unknown` and invalid, and `charge` throws
  `Credit card info is invalid.` even though the number passes Luhn.
- **The flag:** `frontendAllowsMastercard2Series` (in `src/flagd/demo.flagd.json`, default `off`). While it is off the
  loadgen never sends 2-series cards, as if the frontend rejected them before payment. Turning it on simulates a
  frontend fix that lets them through while payment's bug is still there. The loadgen re-reads the flag on every
  checkout, so a flip takes effect within seconds.

**The trigger:** turn `frontendAllowsMastercard2Series` on in flagd-ui. About 10% of loadgen checkouts then fail. The
flag name is allowed to hint at the cause here, since a frontend fix is a believable thing to have shipped (flagd-ui
flag changes also post a Honeycomb marker).

**What you see in Honeycomb:**

- `charge` spans (payment): `demo.payment.card_type = unknown`, `demo.payment.card_valid = false`, `error = true`.
- `oteldemo.CheckoutService/PlaceOrder` server spans (checkout, the span the Checkout SLOs are measured on):
  `demo.payment.strategy = CC_MASTERCARD`. So the client recognised the card as a Mastercard and payment did not. The
  strategy is chosen by the client, never derived downstream: the browser names the network as you type (and shows it
  under the card number), and the loadgen plays the browser by sending the same `PlaceOrderRequest.payment_strategy`
  enum (`PaymentStrategy` in `pb/demo.proto`, room for non-card strategies like Google Pay later). Both Mastercard
  series are `CC_MASTERCARD`; the browser's detector (`src/frontend/utils/PaymentStrategy.ts`) knows the 2-series,
  payment's validator doesn't. Failed checkouts group cleanly: `demo.payment.strategy = CC_MASTERCARD` vs
  `demo.payment.card_type = unknown`.
- Frontend-proxy `ingress` root spans for those traces return `http.response.status_code = 500`.
- Checkout Availability (`devrel-demos`, environment `demo`: PlaceOrder gRPC status 0, 99% over 7 days) and Frontend
  Availability burn budget. The checkout SLO's exhaustion alert posts to Slack `#general`, so expect noise.

**To try it by hand:** pay with `2223 0031 2200 3222`, any future expiry, any CVV. It is rejected with the same error.

**To put it back:** turn the flag off. The loadgen stops sending 2-series cards immediately.

**Gotchas:**

- flagd copies the flag file out of its ConfigMap only when the pod starts. After a deploy that adds or changes a
  flag, restart flagd (`kubectl -n <namespace> rollout restart deploy/flagd`) or the flag won't appear in flagd-ui.
  A release to `devrel-demo` restarts flagd as part of the deploy (verified with `2.9.5-release`), so the flag is there
  without a manual restart.
- Telemetry from `*-local` namespaces goes to a different Honeycomb team than the SLOs above, so a local run
  won't move them.

**Current state:** first shipped in `2.9.5-release`, with the flag off. Prod showed Visa-only cards before it; the full
network mix appears a few minutes after the new loadgen pods start.

**Not done yet:**

- Deploy `checkout`, `frontend` and `load-generator` (`./run checkout frontend load-generator`; the new proto field is additive, so the other services' regenerated code
  needs no rebuild) and confirm `demo.payment.strategy` shows on `PlaceOrder` spans for loadgen and for a browser checkout.
- Flip the flag in prod and confirm Checkout Availability's burn alerts (and the `#general` exhaustion alert) behave as
  hoped. If 22% failures is too loud or too quiet, tune the `mastercard_2series` weight in `CARD_NETWORKS`.
- flagd-ui flag changes post a Honeycomb marker, which can give away a blind scenario. A per-flag skip in the
  collector's flag-change pipeline (`skaffold-config/demo-values.yaml` and
  `deploy/config-files/collector/values-daemonset.yaml`) would fix that; not looked at in detail yet.

### Observatory Hour (a promo that is activated, not deployed)

Shows a latency "sharkfin" that starts when someone flips a flag, with no deploy behind it. The slow code shipped days
earlier and was unreachable until marketing switched the promo on. Full design and numbers: `plan-promo-sharkfin.md`.

**The setup:**

- Checkout accepts an optional promo code (a field on the checkout form; `PlaceOrderRequest.promo_code`). Two kinds of code exist.
  The everyday codes `WELCOME5`, `STARGAZER10` and `CLEARSKY15` take 5%, 10% and 15% off the order, are always live, and are priced inside
  checkout with no lookup, so they never slow anything down. About 30% of anonymous and corporate checkouts use one, flag on or off.
  `OBSERVATORY` is the other, and it is for **SSO corporate customers only**: "spend more, save more" on accessories and books, tiered 5% / 10% / 15% on eligible spend in the
  customer's **last 60 minutes** of orders (the latest 100 at most).
- While the flagd flag `promo.observatory-hour` is `off` (the default), checkout ignores the code and makes no extra call.
- **The bug:** when it is on, checkout calls `OrderService/ValidatePromo` in accounting. The orders table keeps the
  final total but not which lines were eligible, so accounting rebuilds the spend: for each of the customer's orders
  from the last 60 minutes (up to 100), for each line, it calls product-catalog `GetProduct` and (if eligible) currency `Convert`,
  one after another. Cost grows with the number of earlier orders, so only heavy buyers feel it.
- **Who qualifies:** accounting checks the order's email against `auth.corporate_user` and requires the company's
  `login_method` to be `sso`. Password-login corporate accounts and anonymous shoppers are refused immediately, before
  any history is read. (It checks the email, not a login token: the demo's login lives in the browser session.)
- **The cohort:** two `CircleClubBuyer` locust users (SSO employees of Kramerica) sign in through `/api/login`, see the flag
  go on, and each starts a 60-minute shopping session, placing a five to eight-line order every 50 to 90 s with the code. The rest of the checkout traffic is
  anonymous shoppers (about 30% use an everyday code, none send `OBSERVATORY`) and `corporate_checkout` users, who sign in first and, while the
  flag is on, enter the code half the time: SSO accounts are priced but fast (no recent orders), password accounts are
  refused. Anonymous checkouts are two thirds of the non-bulk traffic, corporate one third. A buyer
  starts a new session only after it has seen the flag off, so one flip is one fin. With two loadgen replicas there are
  four buyers, two per email, so each customer's history grows twice as fast.

**Schedule:** the flag has a targeting rule on `$flagd.timestamp` in `src/flagd/demo.flagd.json` that serves `on` from
01:00 to 02:00, 09:00 to 10:00 and 17:00 to 18:00 UTC (one hour in every 8; UTC, so an hour later in UK summer time).
flagd evaluates it on every lookup, so restarts and releases do not move or cut short a window. The rule has no `else`
branch: outside the window the flag serves its default variant, which is what flagd-ui shows and edits. So flagd-ui shows
`off` while a scheduled window is live, and a scheduled window posts no Honeycomb marker. The flag is
`schedulable: false`, so flagd-ui's random scheduler leaves it alone. To stop the schedule, remove the `targeting` block.

**Peak:** about 22 ms per earlier order scanned (measured in prod). With two loadgen replicas there are two buyers per
email, so about 100 orders by the end of the hour, and the 100-order cap holds the peak at roughly 2.5 s P50 and under
4 s even with more loadgen replicas (more buyers then give a flat top, not a higher fin).

**The trigger (by hand):** turn `promo.observatory-hour` on in flagd-ui. A manual flip posts a Honeycomb marker, which
is then the "what changed?" clue. Turn it off about an hour later, once the buyers have finished.

**What you see in Honeycomb:**

- `oteldemo.CheckoutService/PlaceOrder` and `POST /api/checkout` duration: P99 and the heatmap climb for about an
  hour, then drop; P50 stays flat. Nothing errors, so Checkout Availability does not move.
- `PlaceOrder` spans: `demo.promo.code`, `demo.promo.validation_ms`, `demo.promo.orders_scanned`,
  `demo.promo.items_scanned`, `demo.promo.discount_percent`. `validation_ms` against `orders_scanned` is a straight line.
- `ValidatePromo` (accounting): a long staircase of `GetProduct` and `Convert` child spans, longer on each order.
- BubbleUp on the fin: `demo.promo.code = OBSERVATORY`, `demo.company = kramerica` and two values of `user.hash` (a hash of
  the customer's email) making up the whole selection. The code alone is only a necessary condition: early orders in a session carry it and are fast, so
  `demo.promo.orders_scanned` and `demo.promo.validation_ms` are what separate the slow ones.

**Sampling:** Refinery keeps every trace whose `PlaceOrder` has `demo.promo.orders_scanned >= 1` (rule in
`deploy/config-files/refinery/rules.yaml`). Without it only traces over 1.7 s survived, so the heatmap showed the top of
the fin and not the climb. That is about 200 traces an hour, well under 1% of all traces. The first order of a session scans
nothing and is sampled like any other checkout.

**Before the booth:** check Kafka and accounting are healthy (orders reach Postgres only through them; no history means
no fin), and freeze releases if you flip it by hand: a release restarts flagd and puts a manual `on` back to `off`. The
scheduled windows are not affected.

**To put it back:** turn the flag off. Orders older than 60 minutes drop out of the lookback by themselves.

## Emulated LLMs (llmEmulation flag)

The `llmEmulation` flag stops store-chat and llm-evals from calling Bedrock. It contains cost, so it is on by default
in every environment, prod included. Turn it off in flagd-ui to call real Bedrock. flagd reloads
`src/flagd/demo.flagd.json` when its pod restarts, so a deploy or a `rollout restart deploy/flagd` turns it back on.
With it on, the load generator's store-chat tasks also run in local namespaces, because emulated chats cost nothing.

- **store-chat** keeps Strands, the tools, and the spans unchanged. Only the Bedrock call is replaced, by
  `src/storechat/llm_emulator.py`. Each question takes one of the routes the real model took for that kind of
  question, weighted by how often it took each one, and calls the real tools. The emulator writes the reply from the
  tool results. Input tokens grow with the real prompt, so a long order history or a pasted email thread costs more,
  as it does on Bedrock. Reply length, time to first token, and generation speed are drawn from distributions
  fitted to prod Bedrock calls, so the same question takes a different time and length on each turn.
- **llm-evals** scores with deterministic rules (`src/llm-evals/src/eval/rules.ts`) instead of the Haiku judge, so
  the same chat always gets the same score. It scores every final reply instead of sampling at `EVAL_SAMPLE_RATE` (10% by
  default), because rule scoring is free, so every turn of every store-chat conversation has an eval. Hallucination
  checks each claim's IDs, dates, and amounts against the grounding; Relevance compares topics; Bias looks for the tone problems the handbook rules out.
- Emulated spans carry `demo.gen_ai.emulated = true`. They keep the real model IDs, so Honeycomb's cost estimates on
  them show what Bedrock would have charged.

The questions, routes, reply templates, and token and latency calibration live in
`src/storechat/llm_emulator_scenarios.json`. They were mined from prod store-chat telemetry in Honeycomb. To teach the
emulator a new question, add a scenario with `match` patterns, the `routes` the real model takes, and any `replies`.
Put it before any broader scenario that would match first.

## Iteration

We can deploy from local to the cluster in a new namespace, using `skaffold`
It defaults to GHCR (release) images, but will build local images and pushes them to ACR.

It'll use your HONEYCOMB_API_KEY env var to send telemetry data with its own collector. (You won't get cluster-level events).

### Install skaffold

```shell
curl -Lo skaffold https://storage.googleapis.com/skaffold/releases/latest/skaffold-linux-amd64 && \
sudo install skaffold /usr/local/bin/
```

or on macOS

```shell
brew install skaffold
```

### Install azure-cli

```shell
brew update && brew install azure-cli
```

### log in to azure

```shell
az login
```

If you get `Error when retrieving token from sso: Token has expired and refresh failed`, then... it's probably trying to connect to EKS, and I should run `k config use-context devrel-azure` (because that's the name of my context for this cluster)

### log in to pulumi

This is only needed if you're going to deploy to the main demo! To run in your own namespace, you don't have to do this.

```shell
pulumi login
pulumi stack select honeycomb-devrel/prod
```

### get

### connect to k8s

```shell
./scripts/set-kubecontext.sh
```

### (optional) see what's going on in k8s

Run `k9s`

Type `:context`

Choose devrel-azure

Type `:namespace`

Choose all

### log in to ACR

```shell
./scripts/login-acr.sh
```

This outputs the azure container registry name
#TODO create

### run skaffold

cheat:

```shell
./run cartservice
```

... which does the stuff below:

where acrName is the name of the azure container registry, TODO make that easy

and cartservice is a comma-separated list of services to build locally.

and yourkey is an ingest key; you can use devrel-demo/development env if you want.

```shell
export HONEYCOMB_API_KEY=yourkey
skaffold run -d <azure container registry name>.azurecr.io -b cartservice --port-forward=user -l skaffold.dev/run-id=static
```

QUESTION: is `acrName` the thing

It makes a whole yourname-local namespace with all the stuff in it.

### shut down your iterative environment

```shell
skaffold delete
```

## eBPF Instrumentation (OBI)

We run [OpenTelemetry eBPF Instrumentation (OBI)](https://opentelemetry.io/docs/zero-code/obi/) to get kernel-level traces for services in the cluster without code changes. Config is in `kubernetes/helm-obi.yml`.

### Install / upgrade

```shell
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
helm install obi open-telemetry/opentelemetry-ebpf-instrumentation -n obi --create-namespace -f kubernetes/helm-obi.yml
# or to upgrade:
helm upgrade obi open-telemetry/opentelemetry-ebpf-instrumentation -n obi -f kubernetes/helm-obi.yml
```

### Excluding services

eBPF instruments everything in the `devrel-demo` namespace by default. We exclude Refinery (and its Redis) because eBPF traces go through Refinery, creating a feedback loop: Refinery generates traces that Refinery then processes, which generates more traces, etc.

Exclusions are in `kubernetes/helm-obi.yml` under `discovery.exclude_instrument`. If you add other telemetry-pipeline services to the namespace, you may need to exclude them too.

## Postgres query tracing (SQLCommenter)

Clients append a SQLCommenter comment (`/*traceparent='00-<trace>-<span>-01'*/`) to their queries: product-catalog (otelsql), accounting (`SqlCommenterInterceptor`) and auth (`sqlcommenter()` in `db.go`). In Postgres (`src/postgresql/Dockerfile`), the [opentelemetry-postgres](https://github.com/practical-otel/opentelemetry-postgres) extension (prebuilt v0.1.0 release, downloaded in the image build) sends a `SERVER` span per `SELECT`/`INSERT`/`UPDATE`/`DELETE`, parented to the client's DB span, straight to the collector over OTLP. In k8s the `astronomy-db` command in `deploy/config-files/demo/values.yaml` overrides the image's CMD, so it must also preload `opentelemetry_postgres`. Known gaps: DDL, parse/plan-time errors, and prepared statements that reuse the first `Parse`'s traceparent.

## Deploy to devrel-demo

Releasing is tag-driven and fully automated — pushing a release tag builds the images *and* deploys them to prod. There is no manual `pulumi up` step anymore.

```shell
git fetch --tags
./scripts/bump-release.sh patch   # or: minor / major
```

This reads the latest `*.*.*-release` tag, bumps it, then creates and pushes the new tag (add `--yes` to skip the confirmation prompts).

Pushing a tag matching `*.*.*-**` triggers the `[DevRel] Build and Publish` workflow (`.github/workflows/release-devrel.yml`):
[https://github.com/honeycombio/devrel-opentelemetry-demo/actions]()

- builds and pushes the changed component images tagged with the new version
- builds and pushes the custom collector image tagged `<version>-collector`
- runs `pulumi up` against stack `prod-aws` itself, with `container-tag=<version>` and `collector-container-tag=<version>-collector`

Wait for that workflow to go green — that's the whole release, no local pulumi commands needed.

To redeploy an already-built version (e.g. rollback) without rebuilding anything, run the `[DevRel] Deploy Specific Version` workflow (`deploy-with-version.yml`) manually from the Actions tab, passing the version and collector version tags.

Both workflows post a Honeycomb deploy marker (`/1/markers/__all__`, tagged
with the version and a link back to the Actions run) via
`scripts/create-deploy-marker.sh`, using the `HONEYCOMB_MARKERS_API_KEY`
repo secret (Settings → Secrets and variables → Actions). That key needs
`markers` permission on the environment `devrel-demo` ships to — it's a
separate secret from whatever key the production collector uses to ingest
telemetry.

### Troubleshooting

If skaffold gives you:

`Error: UPGRADE FAILED: another operation (install/upgrade/rollback) is in progress`

then you need to either rollback or delete the help release, by name. See all of the helm releases with:

```shell
helm list -Aa
```

for "All namespaces, also the ones that aren't fucking deployed yet"

Then see wtf it's doing, and if it's in the middle of an update you can

`helm rollback -n <you>-local <you>`

and if it's "pending install" you can

`helm delete -n <you>-local <you>`
