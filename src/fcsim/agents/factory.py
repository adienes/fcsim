"""Backend selection lives here, not in the game or audit drivers."""

from .agy import AgyRunner
from .anthropic_api import AnthropicApiRunner
from .claude import ClaudeCodeRunner
from .codex import CodexRunner
from .gemini_api import GeminiApiRunner
from .openai_api import OpenAiCompatRunner
from .runner import DEFAULT_MODEL, Runner, RunnerError
from .stream import SESSION_TURNS, PersistentStreamRunner

BACKENDS = ("claude", "codex", "agy", "anthropic-api", "gemini-api", "openai-compat")


def make_runner(
    backend: str = "claude",
    *,
    model: str | None = None,
    persistent: bool = False,
    max_turns: int = SESSION_TURNS,
    answer_form: dict | None = None,
    **options,
) -> Runner:
    if persistent and backend in ("claude", "agy"):
        return PersistentStreamRunner(backend, model=model, max_turns=max_turns, **options)
    if backend == "claude":
        return ClaudeCodeRunner(model=model or DEFAULT_MODEL, **options)
    if backend == "codex":
        return CodexRunner(model=model, **options)
    if backend == "agy":
        return AgyRunner(model=model, **options)
    if backend == "anthropic-api":
        return AnthropicApiRunner(model=model, answer_form=answer_form, **options)
    if backend == "gemini-api":
        return GeminiApiRunner(model=model, **options)
    if backend == "openai-compat":
        return OpenAiCompatRunner(model=model, **options)
    raise RunnerError(f"Unknown model backend {backend!r}; choose from {', '.join(BACKENDS)}.")
