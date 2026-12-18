"""Ask OptiBot a question, answered only from the Gemini File Search store.

Usage:
    python ask.py "How do I add a YouTube video?"    # one question
    python ask.py                                    # interactive: ask several questions, empty line to quit
"""
from __future__ import annotations

import os
import sys
import time

from dotenv import load_dotenv
from google.genai import errors, types

from kb.gemini_store import get_or_create_store, make_client

# Verbatim from the take-home brief.
SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

# Tried in order; a busy (429/5xx) or too-slow model falls through to the next one.
FALLBACK_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"]
# Per-model time limit: an overloaded model can hang for minutes instead of returning 503.
TIMEOUT_S = max(10, int(os.getenv("ASK_TIMEOUT_S", "30")))  # API minimum is 10 s
FALLTHROUGH_CODES = (429, 500, 502, 503, 504)
MAX_SOURCES = 3  # same limit as the "Article URL:" citations in the prompt
NOT_FOUND = ("I couldn't find this in the OptiSigns help-center docs, so I won't guess.\n"
             "Try rephrasing, or browse https://support.optisigns.com/hc/en-us")


def _config(model: str, store_name: str) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store_name]))],
        # Retrieval answers don't need long reasoning: low thinking halves latency (~9 s -> ~5 s) on 3.x models.
        thinking_config=types.ThinkingConfig(thinking_level="low") if model.startswith("gemini-3") else None,
        http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000),
    )


def _generate(client, store_name: str, question: str):
    override = os.getenv("GEMINI_MODEL")
    models = [override] if override else FALLBACK_MODELS
    for i, model in enumerate(models):
        last = i == len(models) - 1
        try:
            return model, client.models.generate_content(model=model, contents=question,
                                                         config=_config(model, store_name))
        except errors.APIError as e:
            if e.code == 402:
                sys.exit("Gemini prepayment credits are depleted - top up in AI Studio > Billing.")
            if e.code not in FALLTHROUGH_CODES or last:
                raise
            reason = "timed out" if e.code == 504 else f"unavailable ({e.code})"
        except Exception as e:  # client-side timeout or connection error
            if last or "timeout" not in type(e).__name__.lower():
                raise
            reason = "timed out"
        print(f"[{model} {reason}, trying {models[i + 1]}]", file=sys.stderr)


def extract_sources(resp) -> list[tuple[str, list[str], str]]:
    """Articles the answer was grounded on: (title, [sections], url), one entry per article, in rank order."""
    gm = resp.candidates[0].grounding_metadata if resp.candidates else None
    by_url: dict[str, tuple[str, list[str], str]] = {}
    for gc in (gm.grounding_chunks or []) if gm else []:
        rc = gc.retrieved_context
        if not rc:
            continue
        meta = {m.key: m.string_value for m in (rc.custom_metadata or [])}
        url = meta.get("url") or rc.uri or ""
        _, sections, _ = by_url.setdefault(url, (meta.get("title") or rc.title or url, [], url))
        section = meta.get("section", "")
        if section and section not in sections:
            sections.append(section)
    return list(by_url.values())


def answer(client, store_name: str, question: str) -> None:
    t0 = time.monotonic()
    model, resp = _generate(client, store_name, question)
    sources = extract_sources(resp)
    print(f"Q: {question}\n")
    # "Only answer using the uploaded docs": nothing retrieved means nothing to ground an answer on.
    print((resp.text or "").strip() if sources else NOT_FOUND)
    print(f"\n--- sources ({model}, {time.monotonic() - t0:.1f}s) ---")
    for title, sections, url in sources[:MAX_SOURCES] or [("(none retrieved)", [], "")]:
        print(f"- {title}" + (f" — {', '.join(sections)}" if sections else "") + (f"\n  {url}" if url else ""))


def main() -> None:
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")
    client = make_client(sdk_retry_attempts=1)  # no SDK retries: the model fallback handles failures
    store_name = get_or_create_store(client).name
    question = " ".join(sys.argv[1:]).strip()
    if question:
        answer(client, store_name, question)
        return
    print("OptiBot - ask about OptiSigns (empty line to quit)")
    while question := input("\n> ").strip():
        answer(client, store_name, question)


if __name__ == "__main__":
    main()
