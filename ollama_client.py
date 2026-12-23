"""
ollama_client.py
----------------
Handles communication with a locally running Ollama instance.

Ollama must be running on the server:
    ollama serve          # starts the API on http://localhost:11434
    ollama pull llama3.2  # downloads the model (first-time only)
"""

import os

import requests

# Overridable so a container can reach Ollama on the host (host.docker.internal).
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
MODEL_NAME      = os.getenv("OLLAMA_MODEL", "llama3.2")
REQUEST_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))    # seconds — LLM inference can be slow on first call

_SYSTEM_PROMPT = (
    "You are a helpful Windchill software support assistant. "
    "Answer the user's question using ONLY the documentation context provided below. "
    "Be concise and factual. "
    "If the answer cannot be found in the context, respond with:\n"
    "\"I don't have specific information about that in the documentation. "
    "Please contact your Windchill administrator for further assistance.\"\n"
    "Do not invent steps or information that are not in the context."
)


def ask_ollama(question: str, context: str, timeout: int | None = None) -> str:
    """
    Send *question* to Ollama with the documentation *context* and return
    the generated answer as a plain string.
    """
    prompt = (
        f"{_SYSTEM_PROMPT}\n\n"
        f"=== DOCUMENTATION CONTEXT ===\n"
        f"{context}\n"
        f"=== END OF CONTEXT ===\n\n"
        f"User Question: {question}\n\n"
        f"Answer:"
    )

    req_timeout = timeout if timeout is not None else REQUEST_TIMEOUT

    try:
        resp = requests.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={
                "model":  MODEL_NAME,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.1,   # low temp → factual, consistent
                    "num_predict": 600,
                },
            },
            timeout=req_timeout,
        )
        resp.raise_for_status()
        return resp.json().get("response", "No response generated.")

    except requests.exceptions.ConnectionError:
        return (
            "⚠️ Ollama is not running on this server. "
            "Please start it with: ollama serve"
        )
    except requests.exceptions.Timeout:
        return "⚠️ The AI took too long to respond. Please try again."
    except requests.exceptions.HTTPError as exc:
        return f"⚠️ Ollama returned an error: {exc}"
    except Exception as exc:
        return f"⚠️ Unexpected error: {exc}"


def check_ollama_status() -> dict:
    """
    Check whether Ollama is reachable and whether the target model is available.

    Returns a dict with keys: running (bool), models (list), target_model_ready (bool).
    """
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        if resp.status_code == 200:
            models = [m["name"] for m in resp.json().get("models", [])]
            # Accept both "llama3.2" and "llama3.2:latest"
            ready = any(MODEL_NAME in m for m in models)
            return {"running": True, "models": models, "target_model_ready": ready}
        return {"running": False, "models": [], "target_model_ready": False}
    except Exception:
        return {"running": False, "models": [], "target_model_ready": False}
