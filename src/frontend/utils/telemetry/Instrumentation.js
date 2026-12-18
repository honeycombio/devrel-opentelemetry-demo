// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

const {SpanKind} = require('@opentelemetry/api');
const {NodeSDK} = require('@opentelemetry/sdk-node');
const {getNodeAutoInstrumentations} = require('@opentelemetry/auto-instrumentations-node');
const {OTLPTraceExporter} = require('@opentelemetry/exporter-trace-otlp-grpc');
const {OTLPMetricExporter} = require('@opentelemetry/exporter-metrics-otlp-grpc');
const {OTLPLogExporter} = require('@opentelemetry/exporter-logs-otlp-grpc');
const {BaggageSpanProcessor} = require('@opentelemetry/baggage-span-processor');
const {BatchSpanProcessor} = require('@opentelemetry/sdk-trace');
const {BatchLogRecordProcessor} = require('@opentelemetry/sdk-logs');
const {PeriodicExportingMetricReader} = require('@opentelemetry/sdk-metrics');
const {alibabaCloudEcsDetector} = require('@opentelemetry/resource-detector-alibaba-cloud');
const {awsEc2Detector, awsEksDetector} = require('@opentelemetry/resource-detector-aws');
const {containerDetector} = require('@opentelemetry/resource-detector-container');
const {gcpDetector} = require('@opentelemetry/resource-detector-gcp');
const {envDetector, hostDetector, osDetector, processDetector} = require('@opentelemetry/resources');

const BAGGAGE_SPAN_ATTRIBUTES = ['session.id', 'enduser.id', 'user.id', 'demo.corporate_user.id', 'demo.company'];

// Workaround for https://github.com/open-telemetry/opentelemetry-js/issues/4959: instrumentation-http names server spans
// by method only. Next.js sets http.route on them (vercel/next.js#90832) but does not rename them.
class HttpServerSpanNameProcessor {
  onStart() {}

  onEnding(span) {
    const route = span.attributes['http.route'];
    const method = span.attributes['http.request.method'] ?? span.attributes['http.method'];
    if (route && method && span.kind === SpanKind.SERVER && span.instrumentationScope.name === '@opentelemetry/instrumentation-http') {
      span.updateName(`${method} ${route}`);
    }
  }

  onEnd() {}

  forceFlush() {
    return Promise.resolve();
  }

  shutdown() {
    return Promise.resolve();
  }
}

const sdk = new NodeSDK({
  instrumentations: getNodeAutoInstrumentations({
    // disable fs/dns/net instrumentation to reduce noise
    '@opentelemetry/instrumentation-fs': { enabled: false },
    '@opentelemetry/instrumentation-dns': { enabled: false },
    '@opentelemetry/instrumentation-net': { enabled: false },
  }),
  spanProcessors: [
    new BaggageSpanProcessor(key => BAGGAGE_SPAN_ATTRIBUTES.includes(key)),
    new HttpServerSpanNameProcessor(),
    new BatchSpanProcessor({ exporter: new OTLPTraceExporter() })
  ],
  logRecordProcessors: [
    new BatchLogRecordProcessor({ exporter: new OTLPLogExporter() })
  ],
  metricReaders: [
    new PeriodicExportingMetricReader({ exporter: new OTLPMetricExporter() }),
  ],
  resourceDetectors: [
    containerDetector,
    envDetector,
    hostDetector,
    osDetector,
    processDetector,
    alibabaCloudEcsDetector,
    awsEksDetector,
    awsEc2Detector,
    gcpDetector,
  ],
});

sdk.start();
