"""One request to a model, in the same form for every provider. Needs only the standard library.

messages.py has the form of a conversation. Each provider translates it into its own."""

import http.client
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace

from ...types import PilotSpec
from .messages import AssistantMessage, Message, ModelReply, ToolCall, ToolResult, UserMessage

RETRY_STATUS = (408, 429, 500, 502, 503, 504, 529)  # 529 is Anthropic's "overloaded"
RETRIES = 8  # about 3 minutes in all, because a pilot that gives up spoils the game for four
BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 60.0
REQUEST_SECONDS = 600


class ApiError(Exception):
    """The provider refused a request, or did not answer after every retry."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _retry_after(error: Exception) -> float | None:
    try:
        return float(error.headers["Retry-After"])
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def post_json(url: str, body: dict, headers: dict[str, str]) -> dict:
    """Sends one request, again if the provider is busy or the connection breaks."""
    data = json.dumps(body).encode()
    # Some providers block the name that Python's urllib gives itself.
    headers = {"Content-Type": "application/json", "User-Agent": "pilot/1.0", **headers}
    local = urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")
    opener = urllib.request.build_opener(*[urllib.request.ProxyHandler({})] if local else [])
    for attempt in range(RETRIES + 1):
        pause = None
        try:
            request = urllib.request.Request(url, data, headers)
            with opener.open(request, timeout=REQUEST_SECONDS) as r:
                answer = json.loads(r.read())
            if isinstance(answer, dict):
                return answer
            error = ApiError("The provider's answer is not a JSON object.")
        except urllib.error.HTTPError as e:
            with e:
                text = e.read().decode("utf-8", "replace")[:1000]
            error = ApiError(f"HTTP {e.code}: {text}", e.code)
            if e.code not in RETRY_STATUS:
                raise error from None
            pause = _retry_after(e)
        except (OSError, http.client.HTTPException, ValueError) as e:  # URLError is an OSError
            error = ApiError(f"No usable answer: {type(e).__name__}: {e}")
        if attempt < RETRIES:
            if pause is None:
                pause = BACKOFF_SECONDS * 2**attempt * random.uniform(0.75, 1.25)
            time.sleep(min(pause, MAX_BACKOFF_SECONDS))
    raise error


def _joined(said: list[tuple[str, list[dict]]]) -> list[tuple[str, list[dict]]]:
    """Merges neighbours of the same role: the results of one reply belong in one message."""
    joined: list[tuple[str, list[dict]]] = []
    for role, parts in said:
        if not parts:  # an empty reply, which providers refuse to take back
            continue
        if joined and joined[-1][0] == role:
            joined[-1][1].extend(parts)
        else:
            joined.append((role, list(parts)))
    return joined


class ApiProvider:
    """A provider of models. Subclasses say what is theirs, and translate the request and the answer."""

    kind = ""
    base_url = ""
    base_url_env = ""  # the variable that holds the address, if the provider has none of its own
    key_names: tuple[str, ...] = ()
    needs_key = True
    reports_cost = False  # whether an answer says what it cost, which a budget needs

    def __init__(self, spec: PilotSpec):
        self.spec = spec
        if not spec.model:
            raise ValueError(f"{spec.kind} needs a model, for example {spec.kind}:MODEL.")
        self.model = spec.model
        usual = os.environ.get(self.base_url_env, "") if self.base_url_env else self.base_url
        self.base_url = (spec.base_url or usual).rstrip("/")
        if not self.base_url:
            raise ValueError(f"{spec.kind} needs a base_url.")
        names = (spec.api_key_env,) if spec.api_key_env else self.key_names
        self.key = next((os.environ[x] for x in names if os.environ.get(x)), "")
        if not self.key and (self.needs_key or spec.api_key_env):
            raise ValueError(f"{spec.kind} needs an API key in {' or '.join(names)}.")

    def complete(
        self, system_prompt: str, messages: list[Message], tools: list[dict]
    ) -> ModelReply:
        """The model's next message. Blocks until it is there. Raises ApiError."""
        path, body = self.request(system_prompt, messages, tools)
        try:
            answer = post_json(f"{self.base_url}/{path}", body, self.headers())
            return self.response(answer)
        except ApiError as e:
            text = str(e).replace(self.key, "[key]") if self.key else str(e)
            raise ApiError(f"{self.spec.kind}: {text}", e.status) from None
        except (AttributeError, KeyError, TypeError, IndexError) as e:
            raise ApiError(f"{self.spec.kind}: cannot read the answer: {e!r}") from e

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def request(
        self, system_prompt: str, messages: list[Message], tools: list[dict]
    ) -> tuple[str, dict]:
        raise NotImplementedError

    def response(self, answer: dict) -> ModelReply:
        raise NotImplementedError

    def moved(self, message: Message) -> Message:
        """The same message, fit to follow another history than the one it was written after."""
        return message


class ChatCompletionsProvider(ApiProvider):
    """OpenAI's Chat Completions, which most other providers and local servers speak as well."""

    limit_name = "max_tokens"  # what the limit on a reply is called
    # The thinking of some models, which they need back during a chain of tool calls.
    THINKING = ("reasoning_details", "reasoning_content")

    def request(
        self, system_prompt: str, messages: list[Message], tools: list[dict]
    ) -> tuple[str, dict]:
        said = [{"role": "system", "content": system_prompt}]
        for x in messages:
            if isinstance(x, ToolResult):
                said.append({"role": "tool", "tool_call_id": x.tool_call_id, "content": x.content})
            elif isinstance(x, UserMessage):
                said.append({"role": "user", "content": x.content})
            elif x.content or x.tool_calls:
                said.append(self._assistant(x))
        body: dict = {"model": self.model, "messages": said}
        if tools:
            names = {"name": "name", "description": "description", "input_schema": "parameters"}
            body["tools"] = [
                {"type": "function", "function": {new: tool[old] for old, new in names.items()}}
                for tool in tools
            ]
        spec = self.spec
        if spec.effort:
            body["reasoning_effort"] = spec.effort
        if spec.temperature is not None:
            body["temperature"] = spec.temperature
        if spec.max_output_tokens:
            body[self.limit_name] = spec.max_output_tokens
        return "chat/completions", body

    def _assistant(self, message: AssistantMessage) -> dict:
        said: dict = {"role": "assistant", "content": message.content or None}
        if message.tool_calls:
            said["tool_calls"] = [
                {
                    "id": x.id,
                    "type": "function",
                    "function": {
                        "name": x.name,
                        # Some servers refuse a conversation with arguments that are not JSON.
                        "arguments": json.dumps(
                            x.arguments if isinstance(x.arguments, dict) else {}
                        ),
                    },
                }
                for x in message.tool_calls
            ]
        return said | {k: v for k, v in (message.raw or {}).items() if k in self.THINKING}

    def response(self, answer: dict) -> ModelReply:
        if answer.get("error"):  # OpenRouter sends some errors with status 200
            raise ApiError(f"The provider reports {json.dumps(answer['error'])[:1000]}")
        choice = answer["choices"][0]
        message = choice["message"]
        text = message.get("content") or ""
        if isinstance(text, list):
            text = "".join(x.get("text") or "" for x in text)
        calls = []
        for i, call in enumerate(message.get("tool_calls") or []):
            arguments = call["function"].get("arguments") or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    pass  # stays a text
            name = call["function"]["name"]
            calls.append(ToolCall(call.get("id") or f"call-{i}", name, arguments))
        used = answer.get("usage") or {}
        return ModelReply(
            text=text,
            tool_calls=calls,
            input_tokens=used.get("prompt_tokens") or 0,
            output_tokens=used.get("completion_tokens") or 0,
            cached_tokens=(used.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
            stop_reason=choice.get("finish_reason") or "",
            raw={k: message[k] for k in self.THINKING if message.get(k)},
            cost_usd=used.get("cost"),  # only OpenRouter says
        )


class OpenAIProvider(ChatCompletionsProvider):
    kind = "openai"
    base_url = "https://api.openai.com/v1"
    key_names = ("OPENAI_API_KEY",)
    limit_name = "max_completion_tokens"


class OpenRouterProvider(ChatCompletionsProvider):
    kind = "openrouter"
    base_url = "https://openrouter.ai/api/v1"
    key_names = ("OPENROUTER_API_KEY",)
    reports_cost = True


class OllamaProvider(ChatCompletionsProvider):
    kind = "ollama"
    base_url = "http://127.0.0.1:11434/v1"
    needs_key = False


class OpenAICompatProvider(ChatCompletionsProvider):
    """Any other server with Chat Completions."""

    kind = "openai-compat"
    base_url_env = "OPENAI_BASE_URL"
    needs_key = False


class AnthropicProvider(ApiProvider):
    """Anthropic's Messages API."""

    kind = "anthropic"
    base_url = "https://api.anthropic.com/v1"
    key_names = ("ANTHROPIC_API_KEY",)
    MAX_TOKENS = 16_000  # the API needs a limit. This also leaves room for thinking

    def headers(self) -> dict[str, str]:
        return {"x-api-key": self.key, "anthropic-version": "2023-06-01"}

    def request(
        self, system_prompt: str, messages: list[Message], tools: list[dict]
    ) -> tuple[str, dict]:
        cache = {"cache_control": {"type": "ephemeral"}}
        said = _joined([self._blocks(x) for x in messages])
        if said:
            # A game is hundreds of requests that each repeat the ones before, so cache up to the last block.
            role, blocks = said[-1]
            said[-1] = (role, [*blocks[:-1], blocks[-1] | cache])
        spec = self.spec
        body: dict = {
            "model": self.model,
            "max_tokens": spec.max_output_tokens or self.MAX_TOKENS,
            "system": [{"type": "text", "text": system_prompt, **cache}],
            "messages": [{"role": role, "content": blocks} for role, blocks in said],
        }
        if tools:
            body["tools"] = [*tools[:-1], tools[-1] | cache]
        if spec.effort:
            body["output_config"] = {"effort": spec.effort}
            body["thinking"] = {"type": "adaptive"}
        if spec.temperature is not None:
            body["temperature"] = spec.temperature
        return "messages", body

    @staticmethod
    def _blocks(message: Message) -> tuple[str, list[dict]]:
        text = [{"type": "text", "text": message.content}] if message.content.strip() else []
        if isinstance(message, UserMessage):
            return "user", text
        if isinstance(message, ToolResult):
            result = {"type": "tool_result", "tool_use_id": message.tool_call_id}
            result["content"] = message.content or "(empty)"
            return "user", [result | ({"is_error": True} if message.is_error else {})]
        if not text and not message.tool_calls:
            return "assistant", []
        calls = [
            {"type": "tool_use", "id": x.id, "name": x.name, "input": x.arguments}
            for x in message.tool_calls
        ]
        return "assistant", message.raw or text + calls

    def response(self, answer: dict) -> ModelReply:
        blocks = answer["content"]
        used = answer.get("usage") or {}
        cached = used.get("cache_read_input_tokens") or 0
        written = used.get("cache_creation_input_tokens") or 0
        return ModelReply(
            text="".join(x["text"] for x in blocks if x["type"] == "text"),
            tool_calls=[
                ToolCall(x["id"], x["name"], x["input"]) for x in blocks if x["type"] == "tool_use"
            ],
            input_tokens=(used.get("input_tokens") or 0) + cached + written,
            output_tokens=used.get("output_tokens") or 0,
            cached_tokens=cached,
            stop_reason=answer.get("stop_reason") or "",
            raw=blocks,
        )

    def moved(self, message: Message) -> Message:
        """Without the thinking, whose signatures are valid only after the messages it was written after."""
        if not isinstance(message, AssistantMessage):
            return message
        thinking = ("thinking", "redacted_thinking")
        return replace(message, raw=[x for x in message.raw or [] if x["type"] not in thinking])


class GeminiAPIProvider(ApiProvider):
    """Google's Gemini API."""

    kind = "gemini-api"
    base_url = "https://generativelanguage.googleapis.com/v1beta"
    key_names = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    OWN_ID = "local-"  # ids that this program made up, because older models send none

    def headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.key}  # not in the address, which ends up in logs

    def request(
        self, system_prompt: str, messages: list[Message], tools: list[dict]
    ) -> tuple[str, dict]:
        said = _joined([self._parts(x) for x in messages])
        body: dict = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": role, "parts": parts} for role, parts in said],
        }
        if tools:
            body["tools"] = [{"functionDeclarations": [self._declaration(x) for x in tools]}]
        spec, config = self.spec, {}
        if spec.temperature is not None:
            config["temperature"] = spec.temperature
        if spec.max_output_tokens:
            config["maxOutputTokens"] = spec.max_output_tokens
        if spec.effort:
            config["thinkingConfig"] = {"thinkingLevel": spec.effort}
        if config:
            body["generationConfig"] = config
        model = urllib.parse.quote(self.model.removeprefix("models/"), safe="")
        return f"models/{model}:generateContent", body

    @classmethod
    def _declaration(cls, tool: dict) -> dict:
        declaration = {"name": tool["name"], "description": tool["description"]}
        if tool["input_schema"]["properties"]:  # an object without any is refused
            declaration["parameters"] = cls._schema(tool["input_schema"])
        return declaration

    @classmethod
    def _schema(cls, schema: dict) -> dict:
        """The schema without the keywords that Gemini does not know."""
        known = {k: v for k, v in schema.items() if k not in ("additionalProperties", "default")}
        if "properties" in known:
            known["properties"] = {k: cls._schema(v) for k, v in known["properties"].items()}
        if "items" in known:
            known["items"] = cls._schema(known["items"])
        return known

    def _parts(self, message: Message) -> tuple[str, list[dict]]:
        text = [{"text": message.content}] if message.content else []
        if isinstance(message, UserMessage):
            return "user", text
        if isinstance(message, ToolResult):
            key = "error" if message.is_error else "result"
            answer = {"name": message.name, "response": {key: message.content}}
            if not message.tool_call_id.startswith(self.OWN_ID):
                answer["id"] = message.tool_call_id
            return "user", [{"functionResponse": answer}]
        if not text and not message.tool_calls:
            return "model", []
        calls = [
            {"functionCall": {"name": x.name, "args": x.arguments}} for x in message.tool_calls
        ]
        return "model", message.raw or text + calls

    def response(self, answer: dict) -> ModelReply:
        candidate = (answer.get("candidates") or [{}])[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        calls = []
        for part in parts:
            if call := part.get("functionCall"):
                # Unique in the whole conversation, since the results name the call they answer.
                call_id = call.get("id") or f"{self.OWN_ID}{random.getrandbits(48):x}"
                calls.append(ToolCall(call_id, call["name"], call.get("args") or {}))
        blocked = (answer.get("promptFeedback") or {}).get("blockReason")
        used = answer.get("usageMetadata") or {}
        thoughts = used.get("thoughtsTokenCount") or 0
        return ModelReply(
            text="".join(x.get("text") or "" for x in parts if not x.get("thought")),
            tool_calls=calls,
            input_tokens=used.get("promptTokenCount") or 0,
            output_tokens=(used.get("candidatesTokenCount") or 0) + thoughts,
            cached_tokens=used.get("cachedContentTokenCount") or 0,
            stop_reason=candidate.get("finishReason") or blocked or "",
            raw=parts,
        )


PROVIDERS: dict[str, type[ApiProvider]] = {
    x.kind: x
    for x in (
        OpenAIProvider,
        OpenRouterProvider,
        OllamaProvider,
        OpenAICompatProvider,
        AnthropicProvider,
        GeminiAPIProvider,
    )
}


def make_provider(spec: PilotSpec) -> ApiProvider:
    """The provider for this pilot. Raises ValueError if its key, address or model is missing."""
    if spec.kind not in PROVIDERS:
        raise ValueError(f"{spec.kind} is not an API. APIs: {', '.join(PROVIDERS)}.")
    return PROVIDERS[spec.kind](spec)
