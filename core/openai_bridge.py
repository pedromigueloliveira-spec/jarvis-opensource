"""Optional OpenAI API bridge for JARVIS.

This module is intentionally separate from the Gemini Live voice session.
It uses OPENAI_API_KEY from the process environment and never writes secrets
to config/api_keys.json. API usage is billed separately from ChatGPT plans.
"""
from __future__ import annotations

import os
from typing import Optional


DEFAULT_MODEL = "gpt-4.1-mini"


def ask_openai(prompt: str, *, model: str = DEFAULT_MODEL,
               instructions: Optional[str] = None) -> str:
    """Send one text request to OpenAI and return the response text.

    Install the optional SDK with: python -m pip install openai
    Set OPENAI_API_KEY in the environment before starting JARVIS.
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")

    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Add it to your shell environment; "
            "do not paste API keys into source files or GitHub."
        )

    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError(
            "The optional OpenAI SDK is missing. Install it with: "
            "python -m pip install openai"
        ) from exc

    client = OpenAI(api_key=api_key)
    response = client.responses.create(
        model=model,
        instructions=instructions or "You are JARVIS, a helpful desktop assistant.",
        input=prompt.strip(),
    )
    text = getattr(response, "output_text", None)
    if not text:
        raise RuntimeError("OpenAI returned no text response.")
    return text.strip()
