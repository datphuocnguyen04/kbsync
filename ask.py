"""Ask OptiBot a question, answered from the Gemini File Search store.

Usage: python ask.py "How do I add a YouTube video?"
"""
from __future__ import annotations

import os
import sys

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


def _generate(client, store_name: str, question: str):
    override = os.getenv("GEMINI_MODEL")
    models = [override] if override else FALLBACK_MODELS
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store_name]))],
        http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000),
    )
    for i, model in enumerate(models):
        last = i == len(models) - 1
        try:
            return model, client.models.generate_content(model=model, contents=question, config=config)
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


def ask(question: str) -> None:
    client = make_client(sdk_retry_attempts=1)  # no SDK retries: the model fallback handles failures
    store = get_or_create_store(client)
    model, resp = _generate(client, store.name, question)
    print(f"Q: {question}\n")
    print(resp.text or "(no text returned)")

    # Sources the model actually retrieved (from grounding metadata), de-duplicated.
    sources = []
    gm = resp.candidates[0].grounding_metadata if resp.candidates else None
    for gc in (gm.grounding_chunks or []) if gm else []:
        rc = gc.retrieved_context
        if not rc:
            continue
        meta = {m.key: m.string_value for m in (rc.custom_metadata or [])}
        entry = (meta.get("title") or rc.title, meta.get("section", ""), meta.get("url", rc.uri))
        if entry not in sources:
            sources.append(entry)
    print(f"\n--- retrieved sources ({model}) ---")
    for title, section, url in sources or [("(none)", "", "")]:
        print(f"- {title} — {section}\n  {url}")


if __name__ == "__main__":
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")
    ask(" ".join(sys.argv[1:]) or "How do I add a YouTube video?")
