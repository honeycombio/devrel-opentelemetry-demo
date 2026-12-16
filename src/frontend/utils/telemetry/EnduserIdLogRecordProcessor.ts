// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0

import { LogRecordProcessor, ReadWriteLogRecord } from "@opentelemetry/sdk-logs";
import SessionGateway from "../../gateways/Session.gateway";
import { AttributeNames } from "../enums/AttributeNames";

export class EnduserIdLogRecordProcessor implements LogRecordProcessor {
    forceFlush(): Promise<void> {
        return Promise.resolve();
    }

    onEmit(logRecord: ReadWriteLogRecord): void {
        const { userId, corporateUserId, company } = SessionGateway.getSession();
        logRecord.setAttribute(AttributeNames.ENDUSER_ID, userId);
        if (corporateUserId && company) {
            logRecord.setAttribute(AttributeNames.CORPORATE_USER_ID, corporateUserId);
            logRecord.setAttribute(AttributeNames.COMPANY, company);
        }
    }

    shutdown(): Promise<void> {
        return Promise.resolve();
    }
}
