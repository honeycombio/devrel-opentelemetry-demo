"""Emulated Bedrock Converse for store-chat, used when the llmEmulation flag is on.

The emulator replaces only ``converse_stream`` on the real boto3 client, so Strands
formats requests, runs tools, and records spans exactly as it does against Bedrock.
Each call picks what the real model did for that kind of question (weighted by the
routes seen in production telemetry), calls the real tools, and writes replies from
the tool results. Token usage and latency follow the real prompt size, so long order
histories or pasted email threads cost more tokens here too.
"""

import json
import math
import random
import re
import string
import threading
import time
import uuid
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

_DATA = json.loads(Path(__file__).with_name("llm_emulator_scenarios.json").read_text())
_CALIBRATION = _DATA["calibration"]
MODEL_IDS = _DATA["models"]

# Bedrock's default prompt cache lives five minutes after its last read.
_CACHE_TTL_SECONDS = 300
_last_cache_hit = {}
_cache_lock = threading.Lock()

# A UUID with version 1 in its third group: order IDs (tracking and refund IDs are version 4).
_ORDER_ID = r"[0-9a-f]{8}-[0-9a-f]{4}-1[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}"
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


def install(model, role: str) -> None:
    """Route a BedrockModel's Converse stream calls to the emulator for one agent role."""
    model.client.converse_stream = partial(_converse_stream, role)


# --- Bedrock wire format ------------------------------------------------------


def _converse_stream(role: str, *, modelId: str, messages: list, system: list | None = None, **_):
    turn = _ROLES[role](messages)
    calibration = _CALIBRATION[role]
    step = calibration["tool" if turn.get("tool") else "final"]
    answers_tool_result = any("toolResult" in b for b in messages[-1]["content"])
    lengths = turn.pop("output_tokens", None) or step.get("output_tokens")
    if lengths and (turn.get("tool") or answers_tool_result):
        own_tokens = _output_tokens(turn, calibration["tool_call_tokens"])
        _vary_length(role, turn, calibration["tool_call_tokens"], min(_sample(lengths), 4 * own_tokens))
    turn.pop("topic", None)

    usage = _usage(role, messages, turn, modelId)
    prompt_tokens = usage["inputTokens"] + usage.get("cacheReadInputTokens", 0) + usage.get("cacheWriteInputTokens", 0)
    extra_prompt_k = (prompt_tokens - calibration["typical_prompt_tokens"]) / 1000
    ttft = _sample(step["ttft_ms"]) + calibration["ttft_ms_per_1k_prompt_tokens"] * extra_prompt_k
    if random.random() < _DATA["slow_start"]["probability"]:
        ttft *= _sample(_DATA["slow_start"]["multiplier"])
    ms_per_token = _sample(step["ms_per_output_token"]) + calibration.get("ms_per_token_per_1k_prompt_tokens", 0) * max(0, extra_prompt_k)
    generation = usage["outputTokens"] * ms_per_token
    return {"stream": _events(turn, usage, max(ttft, 50), generation)}


def _vary_length(role: str, turn: dict, tool_call_tokens: int, target_tokens: float) -> None:
    """Pad a turn toward a sampled length, since the same question gets short or long answers."""
    pools = _DATA["elaborations"]
    if turn.get("tool"):
        pool = pools["preamble"] + pools.get(f"preamble_{turn['tool'][0]}", [])
    elif role == "supervisor":
        groups = ["general"] + pools["supervisor_topics"].get(turn.get("topic"), [])
        pool = [s for group in groups for s in pools["supervisor"][group]]
    else:
        pool = pools[role]
    text = turn.get("text") or ""
    closing = ""
    if not turn.get("tool"):
        # Splits off a closing question, the last sentence ending in "?", so padding goes before it.
        match = re.match(r"(.*[.!])\s+([^.!?\n]*\?)\s*$", text, re.DOTALL)
        if match:
            text, closing = match.groups()
    extras = random.sample(pool, len(pool))
    while extras and _output_tokens({**turn, "text": f"{text} {closing}"}, tool_call_tokens) < target_tokens:
        text = f"{text}\n\n{extras.pop()}" if text and not turn.get("tool") else f"{text} {extras.pop()}".strip()
    if closing:
        text = f"{text}\n\n{closing}"
    if text:
        turn["text"] = text


def _events(turn: dict, usage: dict, ttft_ms: float, generation_ms: float):
    start = time.monotonic()
    time.sleep(ttft_ms / 1000)
    yield {"messageStart": {"role": "assistant"}}
    index = 0
    if turn.get("text"):
        yield {"contentBlockDelta": {"delta": {"text": turn["text"]}, "contentBlockIndex": index}}
        yield {"contentBlockStop": {"contentBlockIndex": index}}
        index += 1
    if turn.get("tool"):
        name, tool_input = turn["tool"]
        tool_use_id = "tooluse_" + uuid.uuid4().hex[:22]
        yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tool_use_id, "name": name}}, "contentBlockIndex": index}}
        yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(tool_input)}}, "contentBlockIndex": index}}
        yield {"contentBlockStop": {"contentBlockIndex": index}}
    time.sleep(generation_ms / 1000)
    yield {"messageStop": {"stopReason": "tool_use" if turn.get("tool") else "end_turn"}}
    yield {
        "metadata": {
            "usage": usage,
            "metrics": {
                "latencyMs": int((time.monotonic() - start) * 1000),
                "timeToFirstByteMs": int(ttft_ms),
            },
        }
    }


def _usage(role: str, messages: list, turn: dict, model_id: str) -> dict:
    calibration = _CALIBRATION[role]
    other_chars, customer_chars = _content_chars(messages)
    input_tokens = round(
        calibration["input_base"]
        + calibration["input_per_char"] * other_chars
        + calibration.get("input_per_customer_char", calibration["input_per_char"]) * customer_chars
    )
    output_tokens = _output_tokens(turn, calibration["tool_call_tokens"])
    usage = {"inputTokens": input_tokens, "outputTokens": output_tokens}

    cached = calibration.get("cached_prefix_tokens")
    if cached:
        now = time.monotonic()
        with _cache_lock:
            warm = now - _last_cache_hit.get(model_id, -math.inf) < _CACHE_TTL_SECONDS
            _last_cache_hit[model_id] = now
        usage["cacheReadInputTokens"] = cached if warm else 0
        usage["cacheWriteInputTokens"] = 0 if warm else cached
    usage["totalTokens"] = input_tokens + output_tokens + (cached or 0)
    return usage


def _content_chars(messages: list) -> tuple[int, int]:
    """Count characters of model and tool content, and of the customer's own prose, which takes fewer tokens per character."""
    other, customer = 0, 0
    for message in messages:
        for block in message["content"]:
            if "text" in block:
                if message["role"] == "user":
                    customer += len(block["text"])
                else:
                    other += len(block["text"])
            elif "toolUse" in block:
                other += len(json.dumps(block["toolUse"]["input"]))
            elif "toolResult" in block:
                other += len(_tool_result_text(block["toolResult"]))
    return other, customer


def _output_tokens(turn: dict, tool_call_tokens: int) -> int:
    tokens = len(turn.get("text") or "") / 4
    if turn.get("tool"):
        tokens += tool_call_tokens + len(json.dumps(turn["tool"][1])) / 3.5
    return max(1, round(tokens))


def _sample(percentiles: list) -> float:
    """Draw from a log-normal distribution with the observed P10, P50 and P90.

    The upper and lower halves get their own spread, because real distributions
    are skewed: supervisor replies run from 52 to 311 tokens around a median of 98.
    """
    p10, p50, p90 = percentiles
    z = random.gauss(0, 1)
    spread = (math.log(p90) - math.log(p50) if z > 0 else math.log(p50) - math.log(p10)) / 1.2816
    return math.exp(math.log(p50) + spread * z)


# --- Conversation helpers -----------------------------------------------------


def _tool_result_text(result: dict) -> str:
    parts = []
    for block in result.get("content", []):
        if "text" in block:
            parts.append(block["text"])
        elif "json" in block:
            parts.append(json.dumps(block["json"]))
    return "\n".join(parts)


def _texts(message: dict) -> list[str]:
    return [b["text"] for b in message["content"] if "text" in b]


def _tool_calls(messages: list) -> list[tuple[str, dict, dict]]:
    """Every (tool name, input, result) this agent has run so far, in order."""
    results = {}
    for message in messages:
        for block in message["content"]:
            if "toolResult" in block:
                results[block["toolResult"]["toolUseId"]] = block["toolResult"]
    calls = []
    for message in messages:
        for block in message["content"]:
            if "toolUse" in block and block["toolUse"]["toolUseId"] in results:
                use = block["toolUse"]
                calls.append((use["name"], use["input"], results[use["toolUseId"]]))
    return calls


def _match_scenario(question: str) -> dict:
    lowered = question.lower()
    for scenario in _DATA["scenarios"] + _DATA["fallback_scenarios"]:
        if any(re.search(pattern, lowered) for pattern in scenario["match"]):
            return scenario
    raise AssertionError("the generic_other fallback matches every question")


def _weighted(routes: dict) -> str:
    names = list(routes)
    return random.choices(names, weights=[routes[n] for n in names])[0]


_FORMATTER = string.Formatter()


def _render(variants: list[str], facts: dict) -> str | None:
    """Pick a template whose placeholders all have facts, like a model only saying what it knows."""
    usable = [
        v for v in variants
        if all(name in facts for _, name, _, _ in _FORMATTER.parse(v) if name)
    ]
    return random.choice(usable).format(**facts) if usable else None


def _reply(table: dict, keys: list[str], facts: dict) -> str:
    for key in keys:
        if key in table:
            text = _render(table[key], facts)
            if text:
                return text
    return _render(table["generic"], facts) or facts.get("summary", "")


# --- Order facts --------------------------------------------------------------


def _money(cost: dict | None) -> str | None:
    if not cost:
        return None
    return f"${cost['units'] + cost.get('nanos', 0) / 1e9:,.2f} {cost.get('currencyCode', 'USD')}"


def _long_date(value: str) -> str:
    day = datetime.fromisoformat(value[:10])
    return f"{day:%B} {day.day}, {day.year}"


def _order_facts(order: dict) -> dict:
    facts = {
        "order_id": order["orderId"],
        "order_status": order.get("status") or "unknown",
        "created_date": _long_date(order["createdAt"]) if order.get("createdAt") else None,
        "total": _money(order.get("totalCost")),
        "tracking_id": order.get("shippingTrackingId") or None,
    }
    items = order.get("items") or []
    if items:
        facts["items"] = ", ".join(
            f"{i['item']['quantity']} × Product {i['item']['productId']} ({_money(i['cost'])} each)" for i in items
        )
    address = order.get("shippingAddress")
    if address:
        facts["address"] = f"{address['streetAddress']}, {address['city']}, {address['state']} {address['zipCode']}, {address['country']}"
    return {k: v for k, v in facts.items() if v}


def _parse_json(result: dict):
    if result.get("status") == "error":
        return None
    try:
        return json.loads(_tool_result_text(result))
    except ValueError:
        return None


def _newest_first(orders: list) -> list:
    return sorted(orders, key=lambda o: o.get("createdAt", ""), reverse=True)


# --- Order status sub-agent (Nova Lite) ---------------------------------------
# Real chain from telemetry: lookup_orders, then usually get_order, then
# check_shipping, then a summary. Detail questions lean on get_order,
# delivery questions lean on check_shipping.


def _order_status_agent(messages: list) -> dict:
    prompt = _texts(messages[0])[0]
    email = re.search(r"Customer email: (\S+)", prompt).group(1)
    question = prompt.split("Question:", 1)[-1]
    topic = _match_scenario(question)["topic"]
    wants_details = topic in ("items", "price", "return", "refund_item", "refund_timing")
    calls = _tool_calls(messages)
    table = _DATA["order_agent_replies"]

    if not calls:
        return {"tool": ("lookup_orders", {"email": email})}
    failed = next((c for c in calls if c[2].get("status") == "error"), None)
    if failed:
        return {"text": _render(table["tool_error"], {"tool": failed[0], "error": _tool_result_text(failed[2])[:200]})}

    orders = _parse_json(calls[0][2]) or []
    if not orders:
        return {"text": _render(table["no_orders"], {"email": email})}
    orders = _newest_first(orders)
    facts = _order_facts(orders[0]) | {"order_count": len(orders), "email": email}
    done = {name for name, _, _ in calls}

    if "get_order" not in done and len(calls) == 1 and random.random() < (0.95 if wants_details else 0.55):
        return {"tool": ("get_order", {"order_id": orders[0]["orderId"]})}
    for name, _, result in calls:
        if name == "get_order" and isinstance(detail := _parse_json(result), dict):
            facts |= _order_facts(detail)
        if name == "check_shipping" and isinstance(shipping := _parse_json(result), dict):
            facts["shipping_status"] = shipping["status"]
            facts["eta_iso"] = shipping["estimated_delivery"]
    if "check_shipping" not in done and facts.get("tracking_id") and (not wants_details or random.random() < 0.4):
        return {"tool": ("check_shipping", {"tracking_id": facts["tracking_id"]})}

    order_ref = re.search(r"ORD-\d+", question)
    if order_ref:
        keys = ["not_found"]
        facts["order_ref"] = order_ref.group(0)
    elif len(orders) > 1:
        keys = ["many"]
    elif "shipping_status" in facts:
        keys = ["details_status"] if wants_details else ["status"]
    else:
        keys = ["details"]
    text = next(filter(None, (_render(table[k], facts) for k in keys)), None)
    return {"text": text or _render(table["details"], facts) or f"Order ID: {facts['order_id']}"}


# --- Refund sub-agent (Nova Micro) --------------------------------------------


def _refund_agent(messages: list) -> dict:
    prompt = _texts(messages[0])[0]
    email = re.search(r"Customer email: (\S+)", prompt).group(1)
    request = prompt.split("Request:", 1)[-1].lower()
    calls = _tool_calls(messages)
    table = _DATA["refund_agent_replies"]

    if not calls:
        return {"tool": ("lookup_orders", {"email": email})}
    failed = next((c for c in calls if c[2].get("status") == "error"), None)
    if failed:
        return {"text": _render(table["tool_error"], {"tool": failed[0], "error": _tool_result_text(failed[2])[:200]})}

    orders = _newest_first(_parse_json(calls[0][2]) or [])
    if not orders:
        return {"text": _render(table["no_orders"], {"email": email})}
    if re.search(r"earlier|older|previous", request) and len(orders) > 1:
        older = [o for o in orders[1:] if o.get("status") != "refunded"]
        target = older[0] if older else orders[-1]
    elif len(orders) == 1 or re.search(r"most recent|latest|last", request):
        target = orders[0]
    else:
        listing = "\n".join(
            f"- {o['orderId']} ({_long_date(o['createdAt'])}, {_money(o.get('totalCost'))}, {o.get('status')})"
            for o in orders
        )
        return {"text": _render(table["choose"], {"order_count": len(orders), "email": email, "order_list": listing})}

    done = [name for name, _, _ in calls]
    if "get_order" not in done:
        return {"tool": ("get_order", {"order_id": target["orderId"]})}
    if "refund_order" not in done:
        return {"tool": ("refund_order", {"order_id": target["orderId"], "email": email})}

    outcome = _parse_json(calls[-1][2]) or {}
    facts = {"order_id": target["orderId"]}
    if outcome.get("success"):
        return {"text": _render(table["success"], facts | {"refund_txn": outcome["refundTransactionId"]})}
    return {"text": _render(table["failed"], facts | {"refund_error": outcome.get("status") or "unknown error"})}


# --- Supervisor (Claude Haiku) ------------------------------------------------


def _customer_email(messages: list) -> str | None:
    """The email the customer gave: the chat form's prefix, or one they typed, newest first."""
    for message in reversed(messages):
        if message["role"] != "user":
            continue
        for text in reversed(_texts(message)):
            if m := re.search(r"\[Customer email: ([^\]]+)\]", text):
                return m.group(1)
            # An email address typed into the message.
            if m := re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
                return m.group(0)
    return None


def _supervisor(messages: list) -> dict:
    last = messages[-1]
    tool_results = [b["toolResult"] for b in last["content"] if "toolResult" in b]
    # Newest first: every customer message so far, with the email prefix removed.
    asked = [
        re.sub(r"^\[Customer email: [^\]]+\]\n", "", text)
        for m in reversed(messages) if m["role"] == "user"
        for text in reversed(_texts(m))
    ]
    question = asked[0]
    email = _customer_email(messages)
    scenario = _match_scenario(question)
    # A turn that only answers the assistant's question ("someone@example.com",
    # "yes") carries on the latest earlier request, as a model reads the whole chat.
    replies = [t for m in messages if m["role"] == "assistant" for t in _texts(m)]
    answering = (
        scenario["id"] == "generic_other"
        and bool(replies) and "?" in replies[-1]
        # An email address, or a reply that starts with yes or a synonym.
        and bool(re.search(r"@|^\W*(yes|yeah|yep|sure|ok(ay)?|correct|please|go ahead)\b", question, re.I))
    )
    if answering:
        for earlier in asked[1:]:
            if (match := _match_scenario(earlier))["id"] != "generic_other":
                question, scenario = earlier, match
                break
        else:
            answering = False

    lengths = scenario.get("output_tokens", {})
    if tool_results:
        text, topic = _supervisor_reply(scenario, question, _tool_result_text(tool_results[0]), tool_results[0], email)
        return {"text": text, "topic": topic, "output_tokens": lengths.get("final")}

    routes = scenario["routes"]
    if answering:
        # The customer already answered the clarifying question, so act on it.
        routes = {r: w for r, w in routes.items() if r != "reply"} or routes
    route = _weighted(routes)
    if route == "reply":
        return {"text": random.choice(scenario.get("replies") or _DATA["ask_email"])}
    if not email:
        return {"text": random.choice(_DATA["ask_email"])}
    order_ref = re.search(r"ORD-\d+", question)
    tool_question = scenario.get("tool_question", "{question}").format(
        question=question[:300], order_ref=order_ref.group(0) if order_ref else "my order"
    )
    turn = {"tool": (route, {"question": tool_question, "email": email}), "output_tokens": lengths.get("tool")}
    if scenario.get("preamble"):
        turn["text"] = random.choice(scenario["preamble"])
    elif random.random() < _DATA["preamble_share"]:
        turn["text"] = random.choice(_DATA["preambles"][route])
    return turn


def _supervisor_reply(scenario: dict, question: str, summary: str, result: dict, email: str | None) -> tuple[str, str]:
    table = _DATA["supervisor_replies"]
    if result.get("status") == "error" or re.search(r"tool failed", summary):
        return _reply(table, ["tool_error"], {}), "none"
    if re.search(r"No orders were found", summary):
        return _reply(table, ["no_orders"], {"email": email or "that address", "summary": summary}), "none"

    facts = _facts_from_summary(summary)
    facts["apology"] = "I'm sorry to hear the item arrived damaged. " if re.search(r"damaged|broken", question, re.I) else ""
    topic = "refund" if "refund_txn" in facts else scenario["topic"]
    keys = []
    if topic in ("refund", "refund_item") and re.search(r"refund.*(failed|error)", summary, re.I):
        keys.append("refund.failed")
    elif topic == "refund" and "refund_txn" not in facts:
        named = re.search(r"most recent|latest|last", question, re.I)
        keys.append("refund.choose" if facts.get("order_count", 1) > 1 and not named else "refund.confirm")
    if facts.get("order_count", 1) > 1:
        keys.append(f"{topic}.many")
    if "shipping_status" in facts:
        keys.append(f"{topic}.{facts['shipping_status']}")
    keys += [topic, "status" if "shipping_status" in facts else "items"]
    summary = re.sub(r"\*\*|`|<thinking>.*?</thinking>\s*", "", summary, flags=re.S).strip()
    return _reply(table, keys, facts | {"summary": summary}), "refund_done" if "refund_txn" in facts else topic


def _facts_from_summary(summary: str) -> dict:
    """Read back the facts a sub-agent reported, as the supervisor model does from its tool result."""
    facts = {}
    if m := re.search(_ORDER_ID, summary):
        facts["order_id"] = m.group(0)
    if m := re.search(r"[Tt]racking (?:ID|number)\W+(?:is\W+)?(" + _UUID + ")", summary):
        facts["tracking_id"] = m.group(1)
    if m := re.search(r"transaction ID\W+(?:is\W+)?(" + _UUID + ")", summary):
        facts["refund_txn"] = m.group(1)
    if m := re.search(r"failed: ([^.\n]+)", summary):
        facts["refund_error"] = m.group(1)
    eta = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", summary)
    if eta:
        facts["eta"] = _long_date(eta.group(1))
    if m := re.search(r"\b(processing|shipped|in_transit|in transit|delivered)\b", summary, re.I):
        status = m.group(1).lower().replace(" ", "_")
        if status == "delivered" and eta and eta.group(1) > datetime.now(timezone.utc).date().isoformat():
            status = "on_its_way"
        facts["shipping_status"] = status
        facts["status_sentence"] = _DATA["status_sentences"][status]
    if m := re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}", summary):
        facts["order_date"] = m.group(0)
    if m := re.search(r"Total(?: Cost)?:\**\s*(\$[\d,]+\.\d\d(?: [A-Z]{3})?)", summary):
        facts["total"] = m.group(1)
    if m := re.search(r"Items:\**\s*(.+)", summary):
        facts["items"] = m.group(1).strip()
    if m := re.search(r"(?:You have|There are) (\d+) orders", summary):
        facts["order_count"] = int(m.group(1))
    if m := re.search(r"order (ORD-\d+) was not found", summary):
        facts["order_ref"] = m.group(1)
    return facts


_ROLES = {
    "supervisor": _supervisor,
    "order_status_agent": _order_status_agent,
    "refund_agent": _refund_agent,
}
