// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import { Span, SpanProcessor } from "@opentelemetry/sdk-trace";
import SessionGateway from "../../gateways/Session.gateway";
import { AttributeNames } from "../enums/AttributeNames";

export class EnduserIdProcessor implements SpanProcessor {
    forceFlush(): Promise<void> {
        return Promise.resolve();
    }

    onStart(span: Span): void {
        // Read the session each time: the corporate login can change while the page is open.
        const { userId, corporateUserId, company } = SessionGateway.getSession();
        span.setAttribute(AttributeNames.ENDUSER_ID, userId);
        if (corporateUserId && company) {
            span.setAttribute(AttributeNames.CORPORATE_USER_ID, corporateUserId);
            span.setAttribute(AttributeNames.COMPANY, company);
        }
    }

    onEnd(): void {}

    shutdown(): Promise<void> {
        return Promise.resolve();
    }
}
