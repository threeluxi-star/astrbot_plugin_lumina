"""Request-local usage and cooldown hints. Raw replies and headers remain transient."""

from contextvars import ContextVar
from email.utils import parsedate_to_datetime
import time
import math
import re

attempt = ContextVar("lumina_usage", default=None)


def read(obj, *names):
    for key in names:
        n = obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)
        if type(n) is int and 0 < n < 2**53:
            return n
    return 0


def observe(data):
    into = attempt.get()
    if into is None:
        return
    if isinstance(data, dict):
        u = (
            data.get("usage")
            or data.get("usageMetadata")
            or data.get("token_usage")
            or data
        )
    else:
        u = (
            getattr(data, "usage", None)
            or getattr(data, "usage_metadata", None)
            or getattr(data, "token_usage", None)
            or data
        )
    inp = read(
        u, "prompt_tokens", "input_tokens", "input", "promptTokenCount", "inputTokens"
    ) or (read(u, "input_other") + read(u, "input_cached"))
    out = read(
        u,
        "completion_tokens",
        "output_tokens",
        "output",
        "candidatesTokenCount",
        "outputTokens",
    )
    total = (
        read(u, "total_tokens", "total", "totalTokenCount", "totalTokens") or inp + out
    )
    size = read(
        data,
        "context_window",
        "contextWindow",
        "context_window_size",
        "max_context_tokens",
    ) or read(u, "context_window")
    if total:
        into.update(prompt_tokens=inp, completion_tokens=out, total_tokens=total)
    if 1024 <= size <= 100_000_000:
        into["window"] = size


def cooldown(exc, default):
    headers = (
        getattr(exc, "headers", None)
        or getattr(getattr(exc, "response", None), "headers", {})
        or {}
    )
    hint = (
        getattr(exc, "retry_after", None)
        or headers.get("Retry-After")
        or headers.get("retry-after")
    )
    raw = str(exc)
    if hint is None:
        m = re.search(
            r"(?:retry[-_ ]?after|retry in|try again in|resets? in)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(ms|hours?|minutes?|h|m|s)?",
            raw,
            re.I,
        )
        if m:
            hint = float(m[1]) * {
                "ms": 0.001,
                "h": 3600,
                "hour": 3600,
                "hours": 3600,
                "minutes": 60,
                "minute": 60,
                "m": 60,
            }.get((m[2] or "s").lower(), 1)
    try:
        seconds = float(hint)
    except (ValueError, TypeError):
        try:
            seconds = parsedate_to_datetime(str(hint)).timestamp() - time.time()
        except (ValueError, TypeError, OverflowError, OSError, AttributeError):
            seconds = (
                86400
                if re.search(
                    r"daily.{0,22}(exhausted|exceeded|reached)|每日额度.*(耗尽|超限)",
                    raw,
                    re.I,
                )
                else default
            )
    return (
        min(7 * 86400, max(1, math.ceil(seconds)))
        if math.isfinite(seconds) and seconds > 0
        else default
    )


def budget(h, umo, cfg):
    settings = h.config.get("context_windows", [])
    ids = {
        "ag": cfg.get("ag_model") or h.config.get("ag_default_model"),
        "direct": h.config.get("direct_model"),
        "gpt": cfg.get("gpt_choice") or h.config.get("gpt_model"),
        "native": cfg.get("provider_id"),
    }
    state = getattr(getattr(h, "router", None), "status", {}).get(umo, {})
    model = ids.get(cfg["model_route"]) or (
        state.get("source") if not state.get("fallback") else ""
    )
    cap = (
        state.get("window")
        if not state.get("fallback") and not state.get("visual")
        else None
    )
    for pair in settings if isinstance(settings, list) else ():
        label, sep, limit = str(pair).rpartition("=")
        if (
            model
            and sep
            and label.strip() == model
            and re.fullmatch(r"\d{4,9}", limit.strip())
            and int(limit) >= 1024
        ):
            cap = min(cap or 100_000_000, int(limit))
    return (
        min(cfg["context_budget"], cap - min(4096, cap // 10))
        if cap
        else cfg["context_budget"]
    )
