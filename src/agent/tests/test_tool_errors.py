# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0

import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

AGENT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AGENT_DIR))
os.environ.update(
    USE_VCR="True",
    LLM_MODEL="azure/gpt-5.5",
    LLM_BASE_URL="http://llm.invalid",
)
os.environ.pop("FLAGD_HOST", None)

from langchain.tools import ToolException

from src.shared import tools

# The agent image copies src/shared/tools.py to src/agents/tools.py.
sys.modules["src.agents.tools"] = tools

from src.agents.agents import Agent


class ShopStub(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"error":"unavailable"}'
        self.send_response(500)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ToolErrorsTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), ShopStub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        previous = tools.BASE_URL
        tools.BASE_URL = f"127.0.0.1:{server.server_port}"
        cls.addClassCleanup(setattr, tools, "BASE_URL", previous)

    async def test_failed_request_raises(self):
        with self.assertRaises(httpx.HTTPStatusError):
            await tools.get_supported_currencies()

    async def test_invalid_input_raises_without_error_prefix(self):
        with self.assertRaises(ToolException) as raised:
            await tools.get_shipping_quote([{"quantity": 1}], "USD", {})
        self.assertFalse(str(raised.exception).startswith("Error"))

    async def test_failing_tool_does_not_fail_the_run(self):
        previous_dir = os.getcwd()
        os.chdir(AGENT_DIR)
        self.addCleanup(os.chdir, previous_dir)
        agent = Agent()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=agent.app), base_url="http://agent"
        ) as client:
            response = await client.post(
                "/prompt",
                json={"message": "What currencies are supported by the Astronomy Shop?"},
            )
        self.assertEqual(response.status_code, 200)
        messages = response.json()["response"]["messages"]
        (tool_message,) = [m for m in messages if m["type"] == "tool"]
        self.assertEqual(tool_message["status"], "error")
        self.assertTrue(tool_message["content"].startswith("Error: Server error"))


if __name__ == "__main__":
    unittest.main()
