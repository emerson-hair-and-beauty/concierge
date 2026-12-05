"""
LLM Provider abstraction.
Change LLM_PROVIDER in app/.env (or environment) to switch everything:
  LLM_PROVIDER=openai   (default)
  LLM_PROVIDER=gemini

Every model call goes through the public functions of this file. Set
LLM_LOG_FILE to log each call (see _log_call below).
"""
import json
import asyncio
import time
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Awaitable, Dict, List

from app.core.config import LLM_PROVIDER, OPENAI_API_KEY, GEMINI_API_KEY

# ---------------------------------------------------------------------------
# Model config — override via env if needed
# ---------------------------------------------------------------------------
import os

_openai = None


def _openai_client():
    """Return one shared client. A new client per call repeats the TLS setup
    and opens new connections, which slows every user when many chat at once."""
    global _openai
    if _openai is None:
        from openai import AsyncOpenAI
        _openai = AsyncOpenAI(api_key=OPENAI_API_KEY)
    return _openai

OPENAI_CHAT_MODEL     = os.getenv("OPENAI_CHAT_MODEL",     "gpt-4.1-mini")
# gpt-4.1, not gpt-4o, and deliberately not gpt-5. Measured on the composer prompt
# across three scenarios, two replies each, scored by scripts/review/tone_judge.py:
#
#   gpt-4o    3.8s   quality 3.58   met the length limit 0 times out of 6
#   gpt-4.1   3.5s   quality 4.45   met the length limit 6 times out of 6
#   gpt-5    39.7s   quality 4.40   met it, but spends ~1,600 tokens reasoning first
#
# gpt-4o cannot hold a sentence limit: told 1-3 sentences it writes 4 to 6, every
# time, even after the contradictions in the prompt were removed. gpt-5 writes well
# but is a reasoning model, and 40 seconds is not a chat reply. gpt-4.1 is the same
# speed as what this replaced, with fewer output tokens.
OPENAI_COMPOSER_MODEL = os.getenv("OPENAI_COMPOSER_MODEL", "gpt-4.1")
OPENAI_EMBED_MODEL    = os.getenv("OPENAI_EMBED_MODEL",    "text-embedding-3-small")
EMBED_DIMENSIONS      = int(os.getenv("EMBED_DIMENSIONS",  "384"))

GEMINI_CHAT_MODEL  = os.getenv("GEMINI_CHAT_MODEL",  "gemini-2.5-flash-lite")
GEMINI_EMBED_MODEL = "models/gemini-embedding-001"


# ---------------------------------------------------------------------------
# The local log of model calls
# ---------------------------------------------------------------------------

def _log_call(kind: str, model: str, request: Dict, response: Any, started: float) -> None:
    """Add one line to LLM_LOG_FILE: the call, the model, the request, the answer, and the time.

    Caution: a line holds the guest's words. Set LLM_LOG_FILE only on your own
    computer, never on Render. Without it, nothing is logged.
    scripts/replay/live_loop.py sets it for a live run.
    """
    path = os.getenv("LLM_LOG_FILE")
    if not path:
        return
    entry = {
        "at": datetime.now(timezone.utc).isoformat(),
        "kind": kind,
        "model": model,
        "ms": int((time.monotonic() - started) * 1000),
        "request": request,
        "response": response,
    }
    with open(path, "a", encoding="utf-8") as log:
        log.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


async def _logged(kind: str, model: str, request: Dict, call: Awaitable) -> Any:
    """Wait for the call, and log it, also when it fails."""
    started = time.monotonic()
    try:
        response = await call
    except Exception as error:
        _log_call(kind, model, request, {"error": repr(error)}, started)
        raise
    _log_call(kind, model, request, response, started)
    return response


# ---------------------------------------------------------------------------
# generate_json — structured single-shot call, returns a dict
# Used by: signal_detector, intent_detector, clarification_generator
# ---------------------------------------------------------------------------

# The calls that read the guest's message (signal, intent, clarification) can use
# another provider than the rest. Only these calls move. The embedding must stay on
# LLM_PROVIDER, because the Pinecone index was built with that embedding model.
READER_PROVIDER = os.getenv("READER_PROVIDER", LLM_PROVIDER)


async def generate_json(prompt: str) -> Dict:
    if READER_PROVIDER == "openai":
        return await _logged("generate_json", OPENAI_CHAT_MODEL, {"prompt": prompt}, _openai_json(prompt))
    return await _logged("generate_json", GEMINI_CHAT_MODEL, {"prompt": prompt}, _gemini_json(prompt))


# ---------------------------------------------------------------------------
# generate_reasoning_json — one call to a reasoning model, returns a dict
# Used by: thesis_reasoner. The effort setting controls how long the model
# thinks. A higher effort costs more tokens and makes the guest wait longer.
# ---------------------------------------------------------------------------

# o3 at low effort. Measured on 10 cases (6 from a real Emerson WhatsApp chat):
#   gpt-5.4-mini low  9/10 agree  2.8s  ~470 output tokens, but its questions were unclear
#   o3 low            8/10 agree  4.5s  ~560 output tokens, the clearest questions
#   gpt-5.4 / 5.5     8/10 agree  8-11s, no gain for the wait
#   gpt-5.4-mini medium 8/10 agree 6.9s, ~1,550 output tokens: more thinking did not help
THESIS_MODEL  = os.getenv("THESIS_MODEL",  "o3")
THESIS_EFFORT = os.getenv("THESIS_EFFORT", "low")


async def generate_reasoning_json(prompt: str, model: str | None = None, effort: str | None = None) -> Dict:
    model, effort = model or THESIS_MODEL, effort or THESIS_EFFORT
    return await _logged("generate_reasoning_json", model, {"prompt": prompt, "effort": effort},
                         _openai_reasoning_json(prompt, model, effort))


async def _openai_reasoning_json(prompt: str, model: str, effort: str) -> Dict:
    response = await _openai_client().chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "Respond with valid JSON only."},
            {"role": "user", "content": prompt},
        ],
        response_format={"type": "json_object"},
        reasoning_effort=effort,
    )
    return json.loads(response.choices[0].message.content)


# ---------------------------------------------------------------------------
# call_with_tools — one step of a model that calls tools, returns a dict
# Used by: the loop (app/chat/turn/loop.py). docs/REBUILD_PLAN.md, section 4.
# ---------------------------------------------------------------------------

# The same model and effort as the thesis step, because they gave the clearest
# questions (see THESIS_MODEL above). The A/B test can try another model here.
LOOP_MODEL  = os.getenv("LOOP_MODEL",  "o3")
LOOP_EFFORT = os.getenv("LOOP_EFFORT", "low")

# The evidence reader opens and reads blog posts. It reads a lot of text, so it
# uses a fast, low-cost model. It is not a reasoning model, so it has no effort.
EVIDENCE_MODEL = os.getenv("EVIDENCE_MODEL", "gpt-4.1-mini")


async def call_with_tools(
    messages: List[Dict], tools: List[Dict], model: str = LOOP_MODEL, effort: str | None = LOOP_EFFORT,
) -> Dict:
    """One step: the model reads the messages and calls one or more of the tools.

    Returns {"content": str | None, "tool_calls": [{"id", "name", "arguments"}],
    "usage": {...}}. "arguments" is the JSON text that the model wrote. The
    caller checks it, because a model can write arguments that do not fit.
    `effort` is for a reasoning model; without it, the call uses temperature 0.
    """
    request = {"messages": messages, "tools": [t["function"]["name"] for t in tools], "effort": effort}
    return await _logged("call_with_tools", model, request, _openai_tool_step(messages, tools, model, effort))


async def _openai_tool_step(messages: List[Dict], tools: List[Dict], model: str, effort: str | None) -> Dict:
    options = {"reasoning_effort": effort} if effort else {"temperature": 0}
    response = await _openai_client().chat.completions.create(
        model=model,
        messages=messages,
        tools=tools,
        # Each loop ends only with a tool, so every step calls one.
        tool_choice="required",
        **options,
    )
    message = response.choices[0].message
    usage = response.usage
    return {
        "content": message.content,
        "tool_calls": [
            {"id": call.id, "name": call.function.name, "arguments": call.function.arguments}
            for call in (message.tool_calls or [])
        ],
        "usage": {
            "prompt_tokens": usage.prompt_tokens if usage else 0,
            "completion_tokens": usage.completion_tokens if usage else 0,
        },
    }


async def _openai_json(prompt: str) -> Dict:
    client = _openai_client()
    response = await client.chat.completions.create(
        model=OPENAI_CHAT_MODEL,
        messages=[
            {"role": "system", "content": "Respond with valid JSON only."},
            {"role": "user", "content": prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )
    return json.loads(response.choices[0].message.content)


async def _gemini_json(prompt: str, schema: Dict | None = None) -> Dict:
    from google import genai
    client = genai.Client(api_key=GEMINI_API_KEY)
    cfg = {"response_mime_type": "application/json"}
    if schema:
        cfg["response_schema"] = schema
    response = await client.aio.models.generate_content(
        model=GEMINI_CHAT_MODEL,
        contents=prompt,
        config=cfg,
    )
    return json.loads(response.text)


# ---------------------------------------------------------------------------
# stream_text — streaming call, yields {"type": "content"|"token_usage", ...}
# Used by: response_composer, routine_prompt
# ---------------------------------------------------------------------------

async def stream_text(prompt: str, temperature: float = 0.1) -> AsyncGenerator:
    if LLM_PROVIDER == "openai":
        model, source = OPENAI_COMPOSER_MODEL, _openai_stream(prompt, temperature)
    else:
        model, source = GEMINI_CHAT_MODEL, _gemini_stream(prompt, temperature)
    started, parts, usage = time.monotonic(), [], None
    request = {"prompt": prompt, "temperature": temperature}
    try:
        async for chunk in source:
            if chunk.get("type") == "content":
                parts.append(chunk["content"])
            elif chunk.get("type") == "token_usage":
                usage = chunk.get("usage")
            yield chunk
    except Exception as error:
        _log_call("stream_text", model, request, {"text": "".join(parts), "error": repr(error)}, started)
        raise
    # The log keeps the whole reply as one text, not the pieces of the stream.
    _log_call("stream_text", model, request, {"text": "".join(parts), "usage": usage}, started)


async def _openai_stream(prompt: str, temperature: float = 0.1) -> AsyncGenerator:
    client = _openai_client()
    stream = await client.chat.completions.create(
        model=OPENAI_COMPOSER_MODEL,
        messages=[{"role": "user", "content": prompt}],
        stream=True,
        temperature=temperature,
    )
    prompt_tokens = 0
    completion_tokens = 0
    async for chunk in stream:
        delta = chunk.choices[0].delta if chunk.choices else None
        if delta and delta.content:
            yield {"type": "content", "content": delta.content}
        if chunk.usage:
            prompt_tokens     = chunk.usage.prompt_tokens or 0
            completion_tokens = chunk.usage.completion_tokens or 0

    if prompt_tokens or completion_tokens:
        yield {
            "type": "token_usage",
            "model": OPENAI_COMPOSER_MODEL,
            "usage": {
                "prompt_tokens":     prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens":      prompt_tokens + completion_tokens,
            },
        }


async def _gemini_stream(prompt: str, temperature: float = 0.1) -> AsyncGenerator:
    from google import genai
    from google.genai.errors import ClientError
    client = genai.Client(api_key=GEMINI_API_KEY)
    model_pool = [GEMINI_CHAT_MODEL, "gemini-2.0-flash-lite"]
    model_index = 0
    retries = 0

    while retries <= 5:
        try:
            async for chunk in await client.aio.models.generate_content_stream(
                model=model_pool[model_index], contents=prompt,
                config={"temperature": temperature},
            ):
                if chunk.candidates:
                    for candidate in chunk.candidates:
                        if candidate.content and candidate.content.parts:
                            for part in candidate.content.parts:
                                if getattr(part, "thought", None):
                                    yield {"type": "thought", "content": str(part.thought)}
                                elif getattr(part, "text", ""):
                                    yield {"type": "content", "content": part.text}
                if chunk.usage_metadata:
                    yield {
                        "type": "token_usage",
                        "model": model_pool[model_index],
                        "usage": {
                            "prompt_tokens":     chunk.usage_metadata.prompt_token_count or 0,
                            "completion_tokens": chunk.usage_metadata.candidates_token_count or 0,
                            "total_tokens":      chunk.usage_metadata.total_token_count or 0,
                        },
                    }
            break
        except ClientError as e:
            err = str(e).upper()
            if "RESOURCE_EXHAUSTED" in err or "429" in err or "NOT_FOUND" in err:
                retries += 1
                model_index = (model_index + 1) % len(model_pool)
                await asyncio.sleep(2 ** retries)
            else:
                raise


# ---------------------------------------------------------------------------
# embed — returns a float vector
# Used by: query_products, index_product_matrix
# ---------------------------------------------------------------------------

async def embed(text: str) -> List[float]:
    started = time.monotonic()
    if LLM_PROVIDER == "openai":
        model, vector = OPENAI_EMBED_MODEL, await _openai_embed(text)
    else:
        model, vector = GEMINI_EMBED_MODEL, await _gemini_embed(text)
    # The log keeps the size of the vector, not its numbers.
    _log_call("embed", model, {"text": text}, {"dimensions": len(vector)}, started)
    return vector


async def _openai_embed(text: str) -> List[float]:
    client = _openai_client()
    response = await client.embeddings.create(
        model=OPENAI_EMBED_MODEL,
        input=text,
        dimensions=EMBED_DIMENSIONS,
    )
    return response.data[0].embedding


async def _gemini_embed(text: str) -> List[float]:
    from google import genai
    client = genai.Client(api_key=GEMINI_API_KEY)
    response = await client.aio.models.embed_content(
        model=GEMINI_EMBED_MODEL,
        contents=text,
        config={"output_dimensionality": EMBED_DIMENSIONS},
    )
    return response.embeddings[0].values
