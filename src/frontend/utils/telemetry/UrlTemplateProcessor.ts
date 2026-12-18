// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import { Context } from "@opentelemetry/api";
import { ReadableSpan, Span, SpanProcessor } from "@opentelemetry/sdk-trace";

const URL_TEMPLATES: Array<[RegExp, string]> = [
    // /api/products/ followed by exactly one path segment, the product ID
    [/^\/api\/products\/[^/]+$/, '/api/products/{productId}'],
];

export class UrlTemplateProcessor implements SpanProcessor {
    forceFlush(): Promise<void> {
        return Promise.resolve();
    }

    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    onStart(span: Span, parentContext: Context): void {
        const url = (span as unknown as ReadableSpan).attributes['url.full'];
        if (typeof url !== 'string') return;

        const { pathname } = new URL(url);
        span.setAttribute('url.path', pathname);
        span.setAttribute('url.template', URL_TEMPLATES.find(([pattern]) => pattern.test(pathname))?.[1] ?? pathname);
    }

    // eslint-disable-next-line @typescript-eslint/no-unused-vars, @typescript-eslint/no-empty-function
    onEnd(span: ReadableSpan): void {}

    shutdown(): Promise<void> {
        return Promise.resolve();
    }
}
