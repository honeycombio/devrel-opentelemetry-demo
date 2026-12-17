# AWS cost into Honeycomb: what we created by hand

These AWS resources were created with the AWS CLI, not Pulumi. This file
records the commands so they can be rebuilt, torn down or moved into code.

- **AWS account:** 657166037864 (profile `really-devrel-sandbox`)
- **Region:** `us-east-1`. AWS publishes billing metrics only there.
- **Destination:** Honeycomb dogfood, team `devrel-demo`, environment
  `aws-cost`, dataset `aws-billing`. The ingest key below is shown as
  `$HONEYCOMB_INGEST_KEY`.
- **Tag:** every resource that takes tags has `purpose=aws-cost-to-honeycomb`.

## CloudWatch billing metrics → Firehose → Honeycomb

The account already had billing alerts turned on, so `AWS/Billing`
`EstimatedCharges` metrics exist for the total and for each AWS service.

```
CloudWatch metric stream (AWS/Billing only)
  → Firehose aws-billing-to-honeycomb
  → https://api-dogfood.honeycomb.io/1/kinesis_events/aws-billing
  (failed deliveries → s3://devrel-aws-cost-firehose-backup-657166037864/failed/)
```

### Setup

```bash
export AWS_PROFILE=really-devrel-sandbox AWS_REGION=us-east-1
ACCT=657166037864
BUCKET=devrel-aws-cost-firehose-backup-$ACCT

# 1. S3 bucket for Firehose's failed deliveries
aws s3api create-bucket --bucket $BUCKET --region us-east-1
aws s3api put-public-access-block --bucket $BUCKET --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-tagging --bucket $BUCKET --tagging 'TagSet=[{Key=purpose,Value=aws-cost-to-honeycomb}]'

# 2. IAM role for Firehose: writes failed deliveries to the bucket
cat > fh-trust.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"firehose.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
cat > fh-policy.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["s3:AbortMultipartUpload","s3:GetBucketLocation","s3:GetObject","s3:ListBucket","s3:ListBucketMultipartUploads","s3:PutObject"],"Resource":["arn:aws:s3:::$BUCKET","arn:aws:s3:::$BUCKET/*"]}]}
EOF
aws iam create-role --role-name aws-cost-firehose-to-honeycomb \
  --assume-role-policy-document file://fh-trust.json --tags Key=purpose,Value=aws-cost-to-honeycomb
aws iam put-role-policy --role-name aws-cost-firehose-to-honeycomb \
  --policy-name s3-backup --policy-document file://fh-policy.json

# The role was first created with an sts:ExternalId condition, then given
# aws:SourceAccount, then no condition, chasing the Firehose error under
# "Status". The policy above, with no condition, is the one in place now:
#   aws iam update-assume-role-policy --role-name aws-cost-firehose-to-honeycomb \
#     --policy-document file://fh-trust.json

# 2b. CloudWatch log group for Firehose delivery errors
LG=/aws/firehose/aws-billing-to-honeycomb
aws logs create-log-group --log-group-name $LG --tags purpose=aws-cost-to-honeycomb
aws logs create-log-stream --log-group-name $LG --log-stream-name HttpDelivery
aws logs put-retention-policy --log-group-name $LG --retention-in-days 14
cat > fh-logs-policy.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["logs:PutLogEvents"],"Resource":"arn:aws:logs:us-east-1:$ACCT:log-group:$LG:*"}]}
EOF
aws iam put-role-policy --role-name aws-cost-firehose-to-honeycomb \
  --policy-name cloudwatch-logs --policy-document file://fh-logs-policy.json

# 3. IAM role for the metric stream: puts records on the Firehose stream
cat > ms-trust.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"streams.metrics.cloudwatch.amazonaws.com"},"Action":"sts:AssumeRole","Condition":{"StringEquals":{"sts:ExternalId":"$ACCT"}}}]}
EOF
cat > ms-policy.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["firehose:PutRecord","firehose:PutRecordBatch"],"Resource":"arn:aws:firehose:us-east-1:$ACCT:deliverystream/aws-billing-to-honeycomb"}]}
EOF
aws iam create-role --role-name aws-cost-metric-stream \
  --assume-role-policy-document file://ms-trust.json --tags Key=purpose,Value=aws-cost-to-honeycomb
aws iam put-role-policy --role-name aws-cost-metric-stream \
  --policy-name firehose-put --policy-document file://ms-policy.json

# 4. Firehose stream to Honeycomb dogfood. NOT CREATED YET: see "Status".
cat > fh.json <<EOF
{"EndpointConfiguration":{"Url":"https://api-dogfood.honeycomb.io/1/kinesis_events/aws-billing","Name":"Honeycomb dogfood","AccessKey":"$HONEYCOMB_INGEST_KEY"},
 "BufferingHints":{"SizeInMBs":1,"IntervalInSeconds":60},
 "CloudWatchLoggingOptions":{"Enabled":true,"LogGroupName":"$LG","LogStreamName":"HttpDelivery"},
 "RequestConfiguration":{"ContentEncoding":"GZIP"},
 "RoleARN":"arn:aws:iam::$ACCT:role/aws-cost-firehose-to-honeycomb",
 "RetryOptions":{"DurationInSeconds":300},
 "S3BackupMode":"FailedDataOnly",
 "S3Configuration":{"RoleARN":"arn:aws:iam::$ACCT:role/aws-cost-firehose-to-honeycomb","BucketARN":"arn:aws:s3:::$BUCKET","Prefix":"failed/","ErrorOutputPrefix":"errors/","CompressionFormat":"UNCOMPRESSED"}}
EOF
aws firehose create-delivery-stream --delivery-stream-name aws-billing-to-honeycomb \
  --delivery-stream-type DirectPut --http-endpoint-destination-configuration file://fh.json \
  --tags Key=purpose,Value=aws-cost-to-honeycomb

# 5. Metric stream, AWS/Billing only. NOT CREATED YET.
aws cloudwatch put-metric-stream --name aws-billing-to-honeycomb \
  --firehose-arn arn:aws:firehose:us-east-1:$ACCT:deliverystream/aws-billing-to-honeycomb \
  --role-arn arn:aws:iam::$ACCT:role/aws-cost-metric-stream \
  --output-format opentelemetry1.0 --include-filters Namespace=AWS/Billing \
  --tags Key=purpose,Value=aws-cost-to-honeycomb
```

## Status

Steps 1 to 3 exist. Step 4 fails: `create-delivery-stream` with an HTTP
endpoint destination answers `InvalidParameterValueException: Invalid role
ARN`. It fails in its smallest form too, with no access key and with a
placeholder URL. The same role works for a stream with an S3 destination
(tested with a throwaway stream, `aws-cost-roletest`, since deleted).
Changing the trust policy didn't help, and neither did waiting for IAM to
settle.

The account's one other Firehose stream, `battleships-dev-cloudwatch-metrics`
(made by Terraform), has an HTTP destination and a role with the same trust
policy and permissions. Its role was last used on 2026-11-18.

## Teardown

```bash
export AWS_PROFILE=really-devrel-sandbox AWS_REGION=us-east-1
aws cloudwatch delete-metric-stream --name aws-billing-to-honeycomb
aws firehose delete-delivery-stream --delivery-stream-name aws-billing-to-honeycomb
aws iam delete-role-policy --role-name aws-cost-metric-stream --policy-name firehose-put
aws iam delete-role --role-name aws-cost-metric-stream
aws iam delete-role-policy --role-name aws-cost-firehose-to-honeycomb --policy-name s3-backup
aws iam delete-role-policy --role-name aws-cost-firehose-to-honeycomb --policy-name cloudwatch-logs
aws iam delete-role --role-name aws-cost-firehose-to-honeycomb
aws logs delete-log-group --log-group-name /aws/firehose/aws-billing-to-honeycomb
aws s3 rb s3://devrel-aws-cost-firehose-backup-657166037864 --force
```
