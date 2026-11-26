#!/usr/bin/env bash
# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
# Tells Honeycomb that a production deploy has finished, using a deployment.finished goal event.
# Requires HONEYCOMB_GOAL_WEBHOOK in the environment.
set -euo pipefail

if [ -z "${HONEYCOMB_GOAL_WEBHOOK:-}" ]; then
  echo "HONEYCOMB_GOAL_WEBHOOK is not set" >&2
  exit 1
fi

VERSION="${1:?usage: send-deployment-finished.sh <version>}"
SERVICE="devrel-opentelemetry-demo"

PAYLOAD=$(jq -n \
  --arg id "gha-${GITHUB_RUN_ID:-$(date +%s)}-${GITHUB_RUN_ATTEMPT:-1}-$SERVICE" \
  --arg service "$SERVICE" \
  --arg version "$VERSION" \
  '{
    type: "deployment.finished",
    version: 1,
    id: $id,
    data: {
      service: $service,
      service_version: $version
    }
  }')

if [ "${DRY_RUN:-}" = "1" ]; then
  echo "$PAYLOAD"
  exit 0
fi

curl -sS --fail-with-body -X POST "https://api.honeycomb.io/1/goals/events" \
  -H "Authorization: Bearer $HONEYCOMB_GOAL_WEBHOOK" \
  -H "Content-Type: application/json" \
  -d "$PAYLOAD"
