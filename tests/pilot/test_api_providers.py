"""The requests to each API, what is read from its answers, and what happens when it does not answer."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pilot_helpers import (
    KEY,
    PretendModel,
    check,
    clean_environment,
    finish,
    refusal,
    serve,
)

from pilots.adapters.api import providers
from pilots.adapters.api.messages import ToolResult, UserMessage
from pilots.types import PilotSpec
from table.pilot_tools import TOOL_SPECS

clean_environment()
refused = refusal(ValueError, providers.ApiError)
providers.BACKOFF_SECONDS = 0.01
providers.RETRIES = 3
MODEL = f"http://127.0.0.1:{serve(PretendModel).server_port}"


def provider(kind, **k):
    return providers.make_provider(PilotSpec(kind, k.pop("model", "m"), base_url=MODEL, **k))


def ask(p, messages, *replies, tools=TOOL_SPECS):
    """The last request and the response."""
    PretendModel.asked.clear()
    PretendModel.replies[:] = [x if isinstance(x, tuple) else (200, x) for x in replies]
    response = p.complete("Play well.", messages, tools)
    path, headers, body = PretendModel.asked[-1]
    return path, {k.lower(): v for k, v in headers.items()}, body, response


def talk(response):
    """A conversation in which the model made these calls, and they were run."""
    failed = [False, True]
    results = [
        ToolResult(x.id, x.name, "said", bad)
        for x, bad in zip(response.tool_calls, failed, strict=False)
    ]
    return [UserMessage("Go."), response.message(), *results]


GO = [UserMessage("Go.")]
ACT = {"code": "1", "answers": ["ok"]}

# --- Chat Completions
calls = [
    {"id": "c1", "type": "function", "function": {"name": "act", "arguments": json.dumps(ACT)}},
    {"id": "c2", "type": "function", "function": {"name": "wait", "arguments": "{broken"}},
]
usage = {"prompt_tokens": 100, "completion_tokens": 7, "cost": 0.5}
usage["prompt_tokens_details"] = {"cached_tokens": 60}
said = {"role": "assistant", "content": None, "tool_calls": calls, "refusal": None}
said["reasoning_details"] = [{"type": "reasoning.encrypted", "data": "abc"}]
answer = {"choices": [{"message": said, "finish_reason": "tool_calls"}], "usage": usage}
openai = provider("openai", effort="high", temperature=0.5, max_output_tokens=99)
path, headers, body, response = ask(openai, GO, answer)
check("openai: the address", path == "/chat/completions", path)
check("openai: the key", headers["authorization"] == f"Bearer {KEY}", headers)
got = [body[k] for k in ("model", "reasoning_effort", "temperature", "max_completion_tokens")]
check("openai: the settings", got == ["m", "high", 0.5, 99], body)
want = {k: TOOL_SPECS[1][k] for k in ("name", "description")}
want["parameters"] = TOOL_SPECS[1]["input_schema"]
got = body["tools"]
good = got[1] == {"type": "function", "function": want} and len(got) == len(TOOL_SPECS)
check("openai: the tools", good, got)
want = [{"role": "system", "content": "Play well."}, {"role": "user", "content": "Go."}]
check("openai: the messages", body["messages"] == want, body["messages"])
got = [(x.id, x.name, x.arguments) for x in response.tool_calls]
want = [("c1", "act", ACT), ("c2", "wait", "{broken")]
check("openai: reads the calls", got == want, got)
got = (response.input_tokens, response.output_tokens, response.cached_tokens, response.cost_usd)
check("openai: reads the usage", got == (100, 7, 60, 0.5), response)
_, _, body, _ = ask(openai, talk(response), answer)
sent = body["messages"][2]
check("openai: the thinking goes back", sent["reasoning_details"] == said["reasoning_details"])
got = [x["function"]["arguments"] for x in sent["tool_calls"]]
check("openai: only JSON goes back", got == [json.dumps(ACT), "{}"], sent)
want = [{"role": "tool", "tool_call_id": x, "content": "said"} for x in ("c1", "c2")]
check("openai: the results", body["messages"][3:] == want, body["messages"])
_, headers, body, _ = ask(provider("ollama", max_output_tokens=9), GO, answer, tools=[])
got = "authorization" not in headers and body["max_tokens"] == 9 and "tools" not in body
check("ollama needs no key", got, (headers, body))

# --- Anthropic
blocks = [
    {"type": "thinking", "thinking": "", "signature": "abc"},
    {"type": "text", "text": "Hm."},
    {"type": "tool_use", "id": "t1", "name": "act", "input": ACT},
    {"type": "tool_use", "id": "t2", "name": "wait", "input": {}},
]
usage = {"input_tokens": 10, "output_tokens": 7, "cache_read_input_tokens": 60}
usage["cache_creation_input_tokens"] = 30
answer = {"content": blocks, "stop_reason": "tool_use", "usage": usage}
claude = provider("anthropic", effort="high")
path, headers, body, response = ask(claude, GO, answer)
check("anthropic: the address", path == "/messages", path)
got = (headers["x-api-key"], headers["anthropic-version"])
check("anthropic: the headers", got == (KEY, "2023-06-01"), headers)
CACHE = {"type": "ephemeral"}
want = [{"type": "text", "text": "Play well.", "cache_control": CACHE}]
check("anthropic: the system prompt is cached", body["system"] == want, body["system"])
want = [*TOOL_SPECS[:-1], {**TOOL_SPECS[-1], "cache_control": CACHE}]
check("anthropic: so are the tools", body["tools"] == want, body["tools"])
check("the tools themselves stay as they are", "cache_control" not in TOOL_SPECS[-1])
got = (body["output_config"], body["thinking"])
check("anthropic: effort", got == ({"effort": "high"}, {"type": "adaptive"}), body)
got = (response.text, [(x.id, x.name, x.arguments) for x in response.tool_calls])
check("anthropic: reads the calls", got == ("Hm.", [("t1", "act", ACT), ("t2", "wait", {})]), got)
got = (response.input_tokens, response.output_tokens, response.cached_tokens)
check("anthropic: reads the usage", got == (100, 7, 60), response)
_, _, body, _ = ask(claude, talk(response), answer)
sent = body["messages"]
check("anthropic: the thinking goes back", sent[1]["content"] == blocks, sent)
want = [
    {"type": "tool_result", "tool_use_id": "t1", "content": "said"},
    {"type": "tool_result", "tool_use_id": "t2", "content": "said", "is_error": True},
]
want[1]["cache_control"] = CACHE
check(
    "anthropic: the results are one message", sent[2:] == [{"role": "user", "content": want}], sent
)

# --- Gemini
parts = [
    {"text": "thinking", "thought": True},
    {"functionCall": {"name": "act", "args": ACT}, "thoughtSignature": "abc"},
    {"functionCall": {"id": "g2", "name": "wait"}},
]
usage = {"promptTokenCount": 100, "candidatesTokenCount": 5, "thoughtsTokenCount": 2}
usage["cachedContentTokenCount"] = 60
answer = {"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]}
answer["usageMetadata"] = usage
gemini = provider("gemini-api", effort="high", temperature=0.5)
path, headers, body, response = ask(gemini, GO, answer)
check("gemini-api: the address has no key", path == "/models/m:generateContent", path)
check("gemini-api: the key", headers["x-goog-api-key"] == KEY, headers)
tools = {x["name"]: x for x in body["tools"][0]["functionDeclarations"]}
text = json.dumps(body["tools"])
good = (
    len(tools) == len(TOOL_SPECS) and "additionalProperties" not in text and '"default"' not in text
)
check("gemini-api: the tools", good, text)
got = "parameters" not in tools["wait"] and tools["say"]["parameters"]["required"] == ["code"]
check("gemini-api: no empty parameters", got, tools)
want = {"temperature": 0.5, "thinkingConfig": {"thinkingLevel": "high"}}
check("gemini-api: the settings", body["generationConfig"] == want, body["generationConfig"])
got = [(x.name, x.arguments) for x in response.tool_calls]
check("gemini-api: reads the calls", got == [("act", ACT), ("wait", {})] and not response.text, got)
got = (response.input_tokens, response.output_tokens, response.cached_tokens)
check("gemini-api: reads the usage", got == (100, 7, 60), response)
_, _, body, _ = ask(gemini, talk(response), answer)
check("gemini-api: the signatures go back", body["contents"][1]["parts"] == parts, body)
want = [
    {"functionResponse": {"name": "act", "response": {"result": "said"}}},
    {"functionResponse": {"name": "wait", "response": {"error": "said"}, "id": "g2"}},
]
check("gemini-api: the results", body["contents"][2] == {"role": "user", "parts": want}, body)
blocked = {"promptFeedback": {"blockReason": "SAFETY"}}
_, _, _, response = ask(gemini, GO, blocked)
check("gemini-api: a blocked prompt", (response.text, response.stop_reason) == ("", "SAFETY"))

# --- trouble
FINE = {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}
_, _, _, response = ask(openai, GO, (429, {}), (500, {}), (200, b"<html>"), FINE)
check("busy servers are asked again", response.text == "hi" and len(PretendModel.asked) == 4)
why = refused(ask, openai, GO, *[(503, {})] * 4)
check("but not forever", "HTTP 503" in why and len(PretendModel.asked) == 4, why)
why = refused(ask, openai, GO, (401, {"error": f"bad key {KEY}"}))
good = "HTTP 401" in why and KEY not in why and len(PretendModel.asked) == 1
check("a refusal is final, and hides the key", good, why)
why = refused(ask, openai, GO, {"error": {"message": "no credits"}})
check("an error with status 200", "no credits" in why, why)
check("an answer without choices", "cannot read" in refused(ask, openai, GO, {}))
for kind, k, part in (
    ("openai", {"api_key_env": "NO_SUCH_KEY"}, "an API key in NO_SUCH_KEY"),
    ("openai", {"model": None}, "needs a model"),
    ("openai-compat", {"base_url": None}, "needs a base_url"),
    ("claude", {}, "is not an API"),
):
    spec = PilotSpec(kind, **{"model": "m", **k})
    why = refused(providers.make_provider, spec)
    check(f"{kind} {part}", part in why, why)
os.environ["OPENAI_BASE_URL"] = MODEL + "/v1/"
got = providers.make_provider(PilotSpec("openai-compat", "m")).base_url
check("OPENAI_BASE_URL is for openai-compat", got == MODEL + "/v1", got)
got = providers.make_provider(PilotSpec("openai", "m")).base_url
check("and not for openai", got == "https://api.openai.com/v1", got)
check("every provider knows its kind", all(k == v.kind for k, v in providers.PROVIDERS.items()))

finish()
