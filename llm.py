"""One helper for every LLM call: send a prompt, get back a validated Pydantic object."""
import re
from typing import Type, TypeVar

from ollama import Client
from pydantic import BaseModel, ValidationError

from config import OLLAMA_HOST, OLLAMA_MODEL

T = TypeVar("T", bound=BaseModel)
DEFAULT_MODEL = OLLAMA_MODEL  # eval/run_eval.py can switch this to compare models
# timeout: never wait forever. First call can be slow while the model loads into the GPU.
_client = Client(host=OLLAMA_HOST, timeout=180)


def _extract_json(text: str) -> str:
    """Small models sometimes wrap JSON in <think> tags or ```json fences. Keep only the JSON."""
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    match = re.search(r"(?s)\{.*\}", text)
    return match.group(0) if match else text


def call_llm(system: str, user: str, schema: Type[T], model: str | None = None,
             max_tokens: int = 600) -> T | None:
    """Ask the model for JSON matching `schema`. Retry once; return None if it still fails.

    Why a schema: Ollama forces the output into this exact JSON shape, so small models
    can't ramble. Why temperature 0: we want the same answer every time, not creativity.
    """
    model = model or DEFAULT_MODEL
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(1, 3):
        response = _client.chat(
            model=model,
            messages=messages,
            format=schema.model_json_schema(),
            # 4096 keeps qwen3:4b fully on a 4 GB GPU; 8192 spills into RAM and gets very slow
            options={"temperature": 0, "num_ctx": 4096, "num_predict": max_tokens},
            keep_alive="30m",  # keep the model loaded between emails
            think=False,       # Qwen3's "thinking" mode is slow; not needed here
            stream=False,
        )
        raw = response.message.content or ""
        try:
            return schema.model_validate_json(_extract_json(raw))
        except ValidationError as error:
            # Show WHY it failed in the terminal, so problems are never silent.
            print(f"[llm] attempt {attempt} invalid output: {error.errors()[0]['msg']}")
            print(f"[llm] raw output was: {raw[:300]!r}")
    return None


def check_ollama(model: str | None = None) -> None:
    """Fail early with a clear message if Ollama isn't running or the model is missing."""
    model = model or DEFAULT_MODEL
    try:
        _client.show(model)
    except Exception as error:
        raise RuntimeError(
            f"Can't use '{model}'. Is the Ollama app running? Did you run: ollama pull {model}"
        ) from error
