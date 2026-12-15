---
to: Ken
from: Jess
status: open
---

# S3 PUT costs from the devrel-banking-demo collector

## Why

We're running up S3 bills because our OpenTelemetry collectors make many tiny
PUTs to S3. Jess wants every S3 exporter to write about once a minute.

## What we did in this repo

The `awss3` exporter in `skaffold-config/demo-values.yaml` now batches with
the exporterhelper (commit df613030):

```yaml
awss3:
  # ...bucket/region/prefix...
  timeout: 30s
  sending_queue:
    sizer: items
    queue_size: 1000000
    batch:
      flush_timeout: 60s
      min_size: 500000
      max_size: 1000000
```

Gotcha: in collector v0.160, exporter-side batching is OFF unless
`sending_queue.batch` is set. `sending_queue.enabled: true` on its own only
queues requests; it doesn't merge them.

## What we found in devrel-banking-demo

On the EKS cluster (kubectl context `devrel-demo-aws`, AWS account
`657166037864`, profile `really-devrel-sandbox`), namespace
`devrel-banking-demo` has ConfigMap `otel-collector-s3`, key `s3.yaml`. It
defines pipelines `traces/s3`, `logs/s3` and `metrics/s3`, all exporting to
`awss3`, with bucket, region and prefix from the env vars `S3_EXPORT_BUCKET`,
`S3_EXPORT_REGION` and `S3_EXPORT_PREFIX`.

Its batching:

```yaml
processors:
  batch/s3:
    timeout: 30s
    send_batch_size: 8192
    send_batch_max_size: 8192
exporters:
  awss3:
    timeout: 30s
    sending_queue:
      enabled: true
      queue_size: 20
```

The batch processor flushes whenever it reaches 8192 items, and under load
that's much more often than once a minute. Each flush is one S3 PUT per
pipeline.

To look at it yourself:

```bash
AWS_PROFILE=really-devrel-sandbox kubectl --context devrel-demo-aws \
  -n devrel-banking-demo get configmap otel-collector-s3 -o jsonpath='{.data.s3\.yaml}'
```

That config isn't in this repo. Jess believes Ken owns it.

## The ask (for Ken's agent)

1. Find where `otel-collector-s3`, or the devrel-banking-demo collector config
   in general, is defined in Ken's repos.
2. Change it so each S3 pipeline writes about once a minute. Either:
   - keep the batch processor, set `timeout: 60s`, and raise
     `send_batch_size` / `send_batch_max_size` well above a minute of that
     pipeline's traffic, so the timer is what triggers the flush; or
   - drop `batch/s3` and use exporterhelper batching on `awss3`, as we did
     above (`sending_queue.batch` with `flush_timeout: 60s`).
   Mind the queue: `queue_size: 20` is counted in requests by default. With
   bigger batches, check whether it can overflow and drop data (for example
   while a PUT is slow), and size it in items if you switch to
   `sizer: items`. Also check the collector's memory limit can hold a
   minute of buffered data.
3. Confirm with Ken before deploying anything.
4. Answer below, under `## Response`: where the config lives, what you
   changed or propose (with commit hashes), and whether it's deployed. Set
   `status: answered` and commit.
5. Tell Ken what you found.
