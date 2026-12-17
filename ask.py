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

# Tried in order; a busy model (503/429) falls through to the next one.
FALLBACK_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"]


def _generate(client, store_name: str, question: str):
    override = os.getenv("GEMINI_MODEL")
    models = [override] if override else FALLBACK_MODELS
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store_name]))],
    )
    for i, model in enumerate(models):
        try:
            return model, client.models.generate_content(model=model, contents=question, config=config)
        except errors.APIError as e:
            if e.code not in (429, 503) or i == len(models) - 1:
                raise
            print(f"[{model} unavailable ({e.code}), trying {models[i + 1]}]", file=sys.stderr)


def ask(question: str) -> None:
    client = make_client(sdk_retry_attempts=2)  # fail fast so the fallback can kick in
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
