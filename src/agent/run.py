#!/usr/bin/python

# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0


import asyncio
import logging
import os

from dotenv import load_dotenv
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.openai import OpenAIInstrumentor
from src.agents.agents import Agent
from src.agents.feature_flags import init_feature_flags
from traceloop.sdk import Traceloop

logging.basicConfig(level=logging.INFO)

load_dotenv()


# Workaround for https://github.com/traceloop/openllmetry/issues/4678 and
# https://github.com/traceloop/openllmetry/issues/4932: the LangChain
# instrumentation reports invoke_agent on two spans per run and names model
# calls "<class>.chat" instead of "chat <model>".
def fix_genai_spans(span):
    attributes = span._attributes
    operation = attributes.get("gen_ai.operation.name")
    if operation == "invoke_agent" and attributes.get("traceloop.span.kind") == "workflow":
        del attributes["gen_ai.operation.name"]
    elif operation == "chat" and span.name.endswith(".chat"):
        span._name = f"chat {attributes.get('gen_ai.request.model', '')}".strip()


Traceloop.init(
    app_name=os.getenv("OTEL_SERVICE_NAME", "agent"),
    span_postprocess_callback=fix_genai_spans,
)

init_feature_flags()

HTTPXClientInstrumentor().instrument()

if not OpenAIInstrumentor().is_instrumented_by_opentelemetry:
    OpenAIInstrumentor().instrument()


async def start_servers():
    """Run the LangGraph Agent server"""
    tasks = []
    agent = Agent()
    FastAPIInstrumentor.instrument_app(agent.app)
    tasks.append(agent.launch())
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    try:
        asyncio.run(start_servers())
    except KeyboardInterrupt:
        logging.info("Shutting down servers...")
