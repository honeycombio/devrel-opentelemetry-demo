# Plan: AWS cost data in Honeycomb

Status: CloudWatch billing estimates stream into Honeycomb and work. The AWS
Marketplace line turned out to be Bedrock models. The bill
export (CUR 2.0) part, which was the main plan, isn't started. The next steps
are below, in order.

The goal, in Jess's words: "catch weird services that we didn't know we were
spending on". Freshness of a day or so is plenty.

## Where things are

- **Record of every AWS resource created by hand, with setup and teardown
  commands:** `deploy/aws-cost-to-honeycomb.md`. Keep it current: add every
  AWS command you run that creates, changes or deletes something.
- **Report and decision log:** claude.ai artifact "AWS cost into Honeycomb"
  (slug `e0656e6b-dc0a-492a-a983-47e713367675`,
  https://claude.ai/artifact/Ui9RjMd2CBuWnmP2Go7LFn). It compares the options;
  Jess's decisions came in its comment threads.
- **Backfill script:** `scripts/backfill-aws-billing.py` (`--dry-run` to
  preview).
- **AWS:** account 657166037864, profile `really-devrel-sandbox`, region
  `us-east-1` (billing data lives only there). SSO tokens expire; if the CLI
  says "Token has expired", ask Jess to run
  `aws sso login --profile really-devrel-sandbox`.
- **Honeycomb:** dogfood, team `devrel-demo`, environment `aws-cost`
  (https://ui-dogfood.honeycomb.io/devrel-demo/environments/aws-cost/). The
  ingest key is in this session's history, not in the repo. Jess considers
  ingest keys non-secret, but keep it out of committed files anyway.
  - `metrics`: the live CloudWatch stream. Month-to-date estimate per service:
    `MAX(amazonaws.com/AWS/Billing/EstimatedCharges)` grouped by
    `Dimensions.ServiceName`. The row with no service name is AWS's total.
  - `aws-billing-backfill`: 14 days of the same estimates before the stream
    started, one event per update, with spend since the previous update in
    `aws.billing.charges_since_last_update`.

## Decisions already made

- **Data sources:** use the CUR 2.0 bill export, which covers every service,
  and also the CloudWatch `EstimatedCharges` metrics. That second part is done.
- **Not doing:** OpenCost or Prometheus.
- **Cost measure:** unblended cost. "I don't need exact numbers, and I'd rather
  not count our savings plan etc."
- **Destination:** Honeycomb dogfood, `devrel-demo` / `aws-cost`.
- **Timestamps:** Honeycomb accepts any timestamp in the past. More than an
  hour in the future gets weird.
- **Split cost allocation:** this is what itemizes EKS cost by pod and
  namespace. It's set in the higher-level Honeycomb management account
  (702835727665), which SRE can't get to soon. Jess asked: "Can we try
  something and see whether it works?"

## Next steps

### 1. Board: done

**AWS sandbox cost**:
https://ui-dogfood.honeycomb.io/devrel-demo/environments/aws-cost/board/rGkb6DSmMnJ

The panels:

- A text panel explaining the numbers.
- Two stats: AWS's total, and Marketplace.
- Month-to-date spend by service, from `metrics`, last 7 days.
- Daily spend by service, from `aws-billing-backfill`, fixed to Dec 3–17.
- A preset filter on `Dimensions.ServiceName`.

The Honeycomb MCP has `update_board`, so the board can be changed in place.
The `create-honeycomb-board` skill says there's no update tool; that's out of
date.

The text panel links to `deploy/aws-cost-to-honeycomb.md` on GitHub `main`.
That link works only once these commits are pushed.

On every `metrics` query, filter `aws.exporter.arn` ends-with
`aws-billing-to-honeycomb`. That skips a duplicate set of test points.

### EKS: extended support explains the EKS line

EKS bills about $31/day because two clusters are still on Kubernetes 1.34,
which entered extended support on Dec 1 2026. Extended support costs
$0.60/hr per cluster, against $0.10/hr for standard support:

- `main-eksCluster-6a6e98a`: devrel-demo-aws, eu-west-1, 1.34.
- `battleships-dev-eks`: us-east-1, 1.34. Not ours.
- `main-eksCluster-f5e296b`: eu-west-1, 1.36, standard support.

The devrel-demo cluster is defined in `infra-aws/ekscluster.ts` in
`honeycombio/devrel-opentelemetry-demo-infra`. It sets no `version:`, which
is how it fell into extended support. It also hard-codes 15 m6a.xlarge nodes.
Pods request only about 15% of the CPU and 21% of the memory. What limits
the node count is pods: 277 pods at 58 per node needs at least 5 nodes, and
8 leaves headroom. There's no cluster autoscaler, and no metrics-server
(`kubectl top` fails), so the usage figures are requests, not actual use.
Lowering `desiredCapacity` terminates nodes without draining them, so
cordon and drain first.

### 2. The AWS Marketplace charge is Bedrock models: done

CloudWatch's `AWSMarketplace` line is models on Bedrock that aren't Amazon's
own. Cost Explorer itemizes it: each model is its own SERVICE, named
`<model> (Amazon Bedrock Edition)`. There is no service called
"AWS Marketplace", so a filter on that name matches nothing.

Month to date through Dec 22, unblended:

| Service | USD |
|---|---|
| Claude Haiku 4.5 (Amazon Bedrock Edition) | 678 |
| Amazon Bedrock | 116 |
| Claude Opus 5.5 (Amazon Bedrock Edition) | 45 |
| Claude Sonnet 4.5 (Amazon Bedrock Edition) | 23 |
| Amazon Bedrock AgentCore | 14 |
| OpenAI GPT-5.6 Terra (Amazon Bedrock Edition) | 5 |

That's about $880 for Bedrock in all, the biggest cost. EKS is next at $641.
Haiku 4.5 alone is $678, about $24/day before Dec 18 and $30/day after.

Ken's `llmEmulation` flag (#68, released in 3.2.1, on by default) swaps
store-chat's and llm-evals' Bedrock calls for an emulator. In the CloudWatch
stream the `AWSMarketplace` estimate had been climbing about $10 every six
hours. After the release it rose by one more delayed update, then about $4.50
over the next 18 hours, and not at all in the last six. Cost Explorer will
show it as a drop in the daily Haiku line from Dec 22 on; it runs about a day
behind. Whatever still spends on Bedrock after that isn't store-chat.

The query, at $0.01 a call:

```bash
aws ce get-cost-and-usage --region us-east-1 \
  --time-period Start=2026-12-01,End=2026-12-23 \
  --granularity MONTHLY --metrics UnblendedCost \
  --group-by Type=DIMENSION,Key=SERVICE
```

Cost Explorer's figures run higher than CloudWatch's `EstimatedCharges` for
the same services: EKS shows $641 here and $539 there.

### 3. Try a CUR 2.0 export from this account

This tests whether split cost allocation data shows up without the management
account. **Ask Jess before creating it**: it was proposed and not yet approved.

- **Create the export:** use `aws bcm-data-exports create-export` in
  `us-east-1`.
  - Table: `COST_AND_USAGE_REPORT`, with
    `INCLUDE_SPLIT_COST_ALLOCATION_DATA = TRUE`.
  - Format: Parquet, `OVERWRITE_REPORT`.
  - Destination: a new bucket, tagged `purpose=aws-cost-to-honeycomb`. Its
    bucket policy has to let `bcm-data-exports.amazonaws.com` and
    `billingreports.amazonaws.com` write to it, scoped with `aws:SourceAccount`.
- **Wait:** the first data arrives within about 24 hours.
- **What to look for:**
  - Whether any `split_line_item_*` columns are filled in for EKS.
  - Whether the export can be created from a member account at all. If AWS
    refuses, that's the answer, and it goes back to Jess.
- **Record it:** add every command to `deploy/aws-cost-to-honeycomb.md`.

### 4. Pipeline from the CUR export to Honeycomb

Not designed in detail yet. The shape: an S3 event triggers a Lambda that reads
the Parquet files and sends one event per line item to the Honeycomb batch API
(`POST https://api-dogfood.honeycomb.io/1/batch/<dataset>`, header
`X-Honeycomb-Team`). Questions to settle:

- **Repeated deliveries:** AWS rewrites the whole month's files several times
  a day, so the same line items keep arriving. Options:
  - send only the rows that changed;
  - stamp each event with a delivery ID and query only the latest;
  - send once a day after the month closes.
- **Timestamps:** use `line_item_usage_start_date` for each event's timestamp.
- **Columns:** which ones to keep. CUR 2.0 has hundreds. At least:
  - service and usage type
  - resource ID
  - unblended cost
  - the split cost allocation columns
  - resource tags
- **Hosting:** where the Lambda's code lives. A small directory under
  `deploy/` with its own README would fit this repo.

### 5. Later: move the hand-made resources into Pulumi

The stream, Firehose, roles, bucket and log group were all made with the CLI.
The `infra-aws` Pulumi project is where they'd go.

## Gotchas found so far

- **zsh mangles ARNs built from variables.** `$ACCT:role` loses the `:r`.
  Details are in `deploy/aws-cost-to-honeycomb.md`. Write ARNs out literally.
- **Metrics always land in the `metrics` dataset.** The dataset name in the
  Kinesis URL is ignored for metrics. Logs and spans go to a dataset named
  for their `service.name`.
- **Don't trust the Honeycomb MCP's `get_dataset_columns` list for
  `metrics`.** It leaves out most columns (`Dimensions.*`, `cloud.*`,
  `Namespace`). Query columns by name instead. If a query naming several
  columns fails with "unknown column", drop just that column and retry: one
  bad name sinks the whole query. Feedback about this was sent to the MCP
  team.
- **AWS's billing total leaves out Marketplace.** Total spend is the sum of
  the per-service values, not the total plus the services.
- **The ingest key gets a 401 from `/1/auth` on the US and EU APIs.** It
  belongs to dogfood (`api-dogfood.honeycomb.io`). The `honeycomb-whoami`
  skill tries every deployment.
