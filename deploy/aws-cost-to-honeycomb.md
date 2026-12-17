# AWS cost into Honeycomb: what we created by hand

These AWS resources were created with the AWS CLI, not Pulumi. This file
records the commands so they can be rebuilt, torn down or moved into code.

- **AWS account:** 657166037864 (profile `really-devrel-sandbox`)
- **Region:** `us-east-1`. AWS publishes billing metrics only there.
- **Destination:** Honeycomb dogfood, team `devrel-demo`, environment
  `aws-cost`. The streamed billing metrics land in the `metrics` dataset:
  Honeycomb puts all OTel metrics there, whatever dataset name the URL
  carries (logs and spans go to a dataset named for their `service.name`).
  The backfill events are in `aws-billing-backfill`. The ingest key below
  is shown as `$HONEYCOMB_INGEST_KEY`.
- **Tag:** every resource that takes tags has `purpose=aws-cost-to-honeycomb`.

## Gotcha: zsh eats `$VAR:role`

Write ARNs out in full; don't build them from shell variables. In zsh (the
default shell on macOS, and what Claude Code's Bash tool runs),
`$ACCT:role` is not `$ACCT` followed by `:role`. `:r` is a modifier that
strips a filename extension, so `arn:aws:iam::$ACCT:role/x` becomes
`arn:aws:iam::657166037864ole/x`. `:l` (lowercase) does the same to
`$ACCT:log-group`. AWS then answers with the misleading `Invalid role ARN`.
Use `${ACCT}:role` if you must, or quote the heredoc (`<<'EOF'`) and write
the values literally, as below.

## CloudWatch billing metrics → Firehose → Honeycomb

The account already had billing alerts turned on, so `AWS/Billing`
`EstimatedCharges` metrics exist for the total and for each AWS service.
AWS updates them a few times a day.

**The total leaves out AWS Marketplace.** The per-service metrics add up to
the `total` metric (dimension `Currency` only) plus `AWSMarketplace`. To get
all spend, sum the per-service values; don't add `total` to them.

**History:** the metric stream doesn't backfill. `scripts/backfill-aws-billing.py`
sent the previous 14 days to the dataset `aws-billing-backfill` (same team
and environment), one event per published data point, with
`aws.billing.charges_since_last_update` for spend between updates.

```
CloudWatch metric stream aws-billing-to-honeycomb (AWS/Billing only, OTel 1.0 format)
  → Firehose aws-billing-to-honeycomb
  → https://api-dogfood.honeycomb.io/1/kinesis_events/aws-billing
  → Honeycomb dataset `metrics` (the URL's dataset name is ignored for metrics)
  (failed deliveries → s3://devrel-aws-cost-firehose-backup-657166037864/failed/)
  (delivery errors   → CloudWatch Logs /aws/firehose/aws-billing-to-honeycomb)
```

### Setup

```bash
export AWS_PROFILE=really-devrel-sandbox AWS_REGION=us-east-1

# 1. S3 bucket for Firehose's failed deliveries
aws s3api create-bucket --bucket devrel-aws-cost-firehose-backup-657166037864 --region us-east-1
aws s3api put-public-access-block --bucket devrel-aws-cost-firehose-backup-657166037864 \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-tagging --bucket devrel-aws-cost-firehose-backup-657166037864 \
  --tagging 'TagSet=[{Key=purpose,Value=aws-cost-to-honeycomb}]'

# 2. CloudWatch log group for Firehose delivery errors
aws logs create-log-group --log-group-name /aws/firehose/aws-billing-to-honeycomb --tags purpose=aws-cost-to-honeycomb
aws logs create-log-stream --log-group-name /aws/firehose/aws-billing-to-honeycomb --log-stream-name HttpDelivery
aws logs put-retention-policy --log-group-name /aws/firehose/aws-billing-to-honeycomb --retention-in-days 14

# 3. IAM role for Firehose: writes failed deliveries to S3 and errors to the log group
cat > fh-trust.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"firehose.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
cat > fh-policy.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:AbortMultipartUpload","s3:GetBucketLocation","s3:GetObject","s3:ListBucket","s3:ListBucketMultipartUploads","s3:PutObject"],"Resource":["arn:aws:s3:::devrel-aws-cost-firehose-backup-657166037864","arn:aws:s3:::devrel-aws-cost-firehose-backup-657166037864/*"]}]}
EOF
cat > fh-logs-policy.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["logs:PutLogEvents"],"Resource":"arn:aws:logs:us-east-1:657166037864:log-group:/aws/firehose/aws-billing-to-honeycomb:*"}]}
EOF
aws iam create-role --role-name aws-cost-firehose-delivery \
  --assume-role-policy-document file://fh-trust.json --tags Key=purpose,Value=aws-cost-to-honeycomb
aws iam put-role-policy --role-name aws-cost-firehose-delivery --policy-name s3-backup --policy-document file://fh-policy.json
aws iam put-role-policy --role-name aws-cost-firehose-delivery --policy-name cloudwatch-logs --policy-document file://fh-logs-policy.json

# 4. IAM role for the metric stream: puts records on the Firehose stream
cat > ms-trust.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"streams.metrics.cloudwatch.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
cat > ms-policy.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["firehose:PutRecord","firehose:PutRecordBatch"],"Resource":"arn:aws:firehose:us-east-1:657166037864:deliverystream/aws-billing-to-honeycomb"}]}
EOF
aws iam create-role --role-name aws-cost-metric-stream \
  --assume-role-policy-document file://ms-trust.json --tags Key=purpose,Value=aws-cost-to-honeycomb
aws iam put-role-policy --role-name aws-cost-metric-stream --policy-name firehose-put --policy-document file://ms-policy.json

# 5. Firehose stream to Honeycomb dogfood. This heredoc is unquoted so the key
#    expands; nothing else in it is a variable.
cat > fh.json <<EOF
{"EndpointConfiguration":{"Url":"https://api-dogfood.honeycomb.io/1/kinesis_events/aws-billing","Name":"Honeycomb dogfood","AccessKey":"$HONEYCOMB_INGEST_KEY"},
 "BufferingHints":{"SizeInMBs":1,"IntervalInSeconds":60},
 "CloudWatchLoggingOptions":{"Enabled":true,"LogGroupName":"/aws/firehose/aws-billing-to-honeycomb","LogStreamName":"HttpDelivery"},
 "RequestConfiguration":{"ContentEncoding":"GZIP"},
 "RoleARN":"arn:aws:iam::657166037864:role/aws-cost-firehose-delivery",
 "RetryOptions":{"DurationInSeconds":300},
 "S3BackupMode":"FailedDataOnly",
 "S3Configuration":{"RoleARN":"arn:aws:iam::657166037864:role/aws-cost-firehose-delivery","BucketARN":"arn:aws:s3:::devrel-aws-cost-firehose-backup-657166037864","Prefix":"failed/","ErrorOutputPrefix":"errors/","CompressionFormat":"UNCOMPRESSED"}}
EOF
aws firehose create-delivery-stream --delivery-stream-name aws-billing-to-honeycomb \
  --delivery-stream-type DirectPut --http-endpoint-destination-configuration file://fh.json
aws firehose tag-delivery-stream --delivery-stream-name aws-billing-to-honeycomb \
  --tags Key=purpose,Value=aws-cost-to-honeycomb
rm fh.json

# 6. Metric stream, AWS/Billing only
aws cloudwatch put-metric-stream --name aws-billing-to-honeycomb \
  --firehose-arn 'arn:aws:firehose:us-east-1:657166037864:deliverystream/aws-billing-to-honeycomb' \
  --role-arn 'arn:aws:iam::657166037864:role/aws-cost-metric-stream' \
  --output-format opentelemetry1.0 --include-filters Namespace=AWS/Billing \
  --tags Key=purpose,Value=aws-cost-to-honeycomb
```

### What actually happened, in order

The commands above are the clean version. Getting there, the zsh gotcha
mangled several ARNs, and these side effects came and went:

- A first Firehose role, `aws-cost-firehose-to-honeycomb`, had its trust
  policy changed three times while chasing the error. It's deleted, and
  `aws-cost-firehose-delivery` replaced it.
- The `cloudwatch-logs` policy was first stored with the mangled resource
  `657166037864og-group:…`, then corrected.
- The metric stream role's trust policy first had an `sts:ExternalId`
  condition. It was replaced with the plain form AWS documents.
- Throwaway Firehose streams named `aws-cost-roletest`, `aws-cost-test4` to
  `aws-cost-test7` and `aws-cost-test-*` were created to narrow down the
  error, then deleted. `aws-cost-test4` and `aws-cost-test5` briefly used the
  `battleships-dev-firehose-delivery` role, which wasn't changed.

## Temporary payload capture (in progress)

The streamed values reach Honeycomb's `metrics` dataset with no attributes at
all: no `ServiceName`, no `Currency`, not even the resource attributes. The
main Firehose backs up only failed deliveries, and every delivery succeeded,
so nothing shows what AWS sent. To see the raw OTel 1.0 payload, a second
stream writes a copy straight to S3 under `capture/`:

```bash
export AWS_PROFILE=really-devrel-sandbox AWS_REGION=us-east-1
aws firehose create-delivery-stream --delivery-stream-name aws-billing-capture \
  --delivery-stream-type DirectPut \
  --extended-s3-destination-configuration '{"RoleARN":"arn:aws:iam::657166037864:role/aws-cost-firehose-delivery","BucketARN":"arn:aws:s3:::devrel-aws-cost-firehose-backup-657166037864","Prefix":"capture/","ErrorOutputPrefix":"capture-errors/","BufferingHints":{"SizeInMBs":1,"IntervalInSeconds":60},"CompressionFormat":"UNCOMPRESSED"}' \
  --tags Key=purpose,Value=aws-cost-to-honeycomb
aws iam put-role-policy --role-name aws-cost-metric-stream --policy-name firehose-put-capture \
  --policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["firehose:PutRecord","firehose:PutRecordBatch"],"Resource":"arn:aws:firehose:us-east-1:657166037864:deliverystream/aws-billing-capture"}]}'
aws cloudwatch put-metric-stream --name aws-billing-capture \
  --firehose-arn 'arn:aws:firehose:us-east-1:657166037864:deliverystream/aws-billing-capture' \
  --role-arn 'arn:aws:iam::657166037864:role/aws-cost-metric-stream' \
  --output-format opentelemetry1.0 --include-filters Namespace=AWS/Billing \
  --tags Key=purpose,Value=aws-cost-to-honeycomb
```

Remove it once a payload is captured:

```bash
aws cloudwatch delete-metric-stream --name aws-billing-capture
aws firehose delete-delivery-stream --delivery-stream-name aws-billing-capture
aws iam delete-role-policy --role-name aws-cost-metric-stream --policy-name firehose-put-capture
```

## Teardown

```bash
export AWS_PROFILE=really-devrel-sandbox AWS_REGION=us-east-1
aws cloudwatch delete-metric-stream --name aws-billing-to-honeycomb
aws firehose delete-delivery-stream --delivery-stream-name aws-billing-to-honeycomb
aws iam delete-role-policy --role-name aws-cost-metric-stream --policy-name firehose-put
aws iam delete-role --role-name aws-cost-metric-stream
aws iam delete-role-policy --role-name aws-cost-firehose-delivery --policy-name s3-backup
aws iam delete-role-policy --role-name aws-cost-firehose-delivery --policy-name cloudwatch-logs
aws iam delete-role --role-name aws-cost-firehose-delivery
aws logs delete-log-group --log-group-name /aws/firehose/aws-billing-to-honeycomb
aws s3 rb s3://devrel-aws-cost-firehose-backup-657166037864 --force
```
