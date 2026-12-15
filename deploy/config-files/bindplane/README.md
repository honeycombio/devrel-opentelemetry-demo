# BindPlane Setup

BindPlane node agents run as a DaemonSet in the `bindplane-agent` namespace. They receive traces and logs from the daemonset collector and forward them through BindPlane SaaS for processing (e.g., email redaction).

## Components

- `bindplane-agent.yaml` — DaemonSet, ServiceAccount, Services, RBAC. Applied with `kubectl apply -f`, NOT managed by Pulumi.
- `.be` — OpAMP secret key (gitignored)

## S3 Export

Bucket: `aurelia-bindplane-telemetry` (eu-west-1)

The S3 destination is configured in BindPlane SaaS and pushed to the agents
over OpAMP; the rendered config is at `/etc/otel/storage/config.yaml` inside a
`bindplane-node-agent` pod. Only the logs pipeline exports to S3.

**It does not batch.** The `awss3/aurelia-bindplane-telemetry` exporter has
`sending_queue: {enabled: false}` and no batch processor anywhere in the
config, so every request the daemonset collector forwards becomes its own S3
PUT. `resource_attrs_to_s3` splits each request further by resource. That is
a lot of tiny PUTs. Every S3 exporter should write about once a minute: in the
BindPlane UI, put a Batch processor (timeout 60s, batch size well above a
minute of traffic) in front of the S3 destination, or turn on its sending
queue with batching and a 60s flush timeout.

### AWS Permissions (TECH DEBT - done via CLI, not Pulumi)

These changes were made manually on 2026-03-06 and need to be moved into the infra Pulumi stack:

1. **IAM policy `s3-access-policy-d4c609d` v2** — added `aurelia-bindplane-telemetry` bucket to the resource list. The infra Pulumi stack still has v1; next `pulumi up` of the infra stack will revert this unless updated.

2. **Pod Identity Association `a-c9jrupiwpskgs4q6e`** — associates `bindplane-agent` service account in `bindplane-agent` namespace with `s3-access-role-05ec9b2`. Not in any Pulumi stack.

Both should be incorporated into the infra Pulumi stack to avoid drift.
