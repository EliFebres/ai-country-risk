"""What model calls cost: `project` prints an estimate before a paid step, `Meter` sums what the provider reported.

An unknown model id raises rather than costing zero, so a budget cap can never be silently void.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "PRICES_USD_PER_1M",
    "price_of",
    "cost_usd",
    "project",
    "Meter",
    "BudgetExhausted",
]


# USD per 1,000,000 tokens, (input, output); reasoning tokens bill as output.
# Dated model ids where one exists, since an alias can change model, cost and answers silently.
PRICES_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-2024-08-06":       (2.50, 10.00),
    "gpt-4o-mini-2024-07-18":  (0.15,  0.60),
    "gpt-4.1-2025-04-14":      (2.00,  8.00),
    "gpt-4.1-mini-2025-04-14": (0.40,  1.60),
    "gpt-4.1-nano-2025-04-14": (0.10,  0.40),
    "gpt-6-luna":              (0.10,  0.50),
}

#: USD per 1M cached input tokens, where the provider bills a cache hit apart.
#: A model missing here bills cached tokens at its full input rate, which can only overstate the bill.
CACHED_INPUT_USD_PER_1M: dict[str, float] = {
    "gpt-6-luna": 0.01,
}


class BudgetExhausted(RuntimeError):
    """Raised when projected or metered spend passes the cap the caller set."""


def price_of(model: str) -> tuple[float, float]:
    """Return the price of `model` in USD per 1M tokens.

    Args:
        model: The model id, as in `PRICES_USD_PER_1M`.

    Returns:
        ``(input, output)`` USD per 1M tokens.

    Raises:
        KeyError: If the model is not in the table, so an unpriced model is never assumed free.
    """
    try:
        return PRICES_USD_PER_1M[model]
    except KeyError:
        raise KeyError(
            f"no price for {model!r}. Add it to usage.PRICES_USD_PER_1M rather "
            f"than letting the run bill an unknown amount."
        ) from None


def cost_usd(model: str, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0) -> float:
    """Return the USD cost of a number of tokens on `model`.

    Args:
        model: The model id.
        input_tokens: Prompt tokens, cached ones included (as the API reports them).
        output_tokens: Completion tokens, reasoning tokens included.
        cached_input_tokens: The cache hits within `input_tokens`, billed at the cached rate where known.

    Returns:
        The cost in USD.

    Raises:
        KeyError: If the model has no price.
    """
    inp, out = price_of(model)
    cached = min(max(cached_input_tokens, 0), input_tokens)
    cached_rate = CACHED_INPUT_USD_PER_1M.get(model, inp)
    return (((input_tokens - cached) / 1_000_000) * inp + (cached / 1_000_000) * cached_rate
            + (output_tokens / 1_000_000) * out)


def project(
    label: str,
    *,
    model: str,
    calls: int,
    input_tokens_per_call: int,
    output_tokens_per_call: int,
    cap_usd: float | None = None,
) -> float:
    """Print and return the projected cost of a paid step, before it spends.

    Args:
        label: What is about to run, in a few words.
        model: The dated model id.
        calls: How many calls the step will make at most.
        input_tokens_per_call: Estimated prompt tokens per call.
        output_tokens_per_call: Estimated completion tokens per call.
        cap_usd: If given, a projection above it raises instead of only printing.

    Returns:
        The projected cost in USD.

    Raises:
        BudgetExhausted: If the projection exceeds `cap_usd`.
        KeyError: If the model has no price.
    """
    total = cost_usd(model, calls * input_tokens_per_call, calls * output_tokens_per_call)
    print(
        f"[cost] {label}: {calls} calls on {model} "
        f"(~{input_tokens_per_call} in / {output_tokens_per_call} out each) "
        f"-> projected ${total:.4f}"
    )
    if cap_usd is not None and total > cap_usd:
        raise BudgetExhausted(
            f"{label} projects ${total:.2f}, over the ${cap_usd:.2f} cap"
        )
    return total


@dataclass
class Meter:
    """Accumulates real token usage as reported by the provider.

    Usage lives only on LangChain's raw `AIMessage`, so every metered call site asks
    for the raw response (`include_raw=True`); without it the meter would read zero.
    """

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    # Inside `output_tokens` (billed as output), also counted apart so a reasoning model's bill can be read.
    reasoning_tokens: int = 0
    #: Cache hits, inside `input_tokens`, billed at the cached rate.
    cached_input_tokens: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)
    unmetered_calls: int = 0
    #: What the provider said about the last metered call: tokens, the model id
    #: it answered as, its system fingerprint, where an undated model changing under its id would show.
    last: dict[str, Any] | None = None

    def add(self, model: str, input_tokens: int, output_tokens: int,
            reasoning_tokens: int = 0, cached_input_tokens: int = 0) -> None:
        """Count one call's tokens, in total and under its model.

        Args:
            model: The model id the call was made on.
            input_tokens: Prompt tokens, cached ones included.
            output_tokens: Completion tokens, reasoning ones included.
            reasoning_tokens: The reasoning tokens within `output_tokens`.
            cached_input_tokens: The cache hits within `input_tokens`.
        """
        self.calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.reasoning_tokens += reasoning_tokens
        self.cached_input_tokens += cached_input_tokens
        slot = self.by_model.setdefault(
            model, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "cached_input_tokens": 0}
        )
        slot["calls"] += 1
        slot["input_tokens"] += input_tokens
        slot["output_tokens"] += output_tokens
        slot["reasoning_tokens"] += reasoning_tokens
        slot["cached_input_tokens"] = slot.get("cached_input_tokens", 0) + cached_input_tokens

    def add_response(self, model: str, response: Any) -> bool:
        """Meter one LangChain response; one without usage counts as unmetered, not free.

        Args:
            model: The model id the call was made on.
            response: An `AIMessage`, or an ``include_raw`` dict whose ``"raw"`` holds one.

        Returns:
            True if usage metadata was found and counted.
        """
        raw = response
        if isinstance(response, dict):
            raw = response.get("raw", response)
        usage = getattr(raw, "usage_metadata", None)
        if not usage and isinstance(raw, dict):
            usage = raw.get("usage_metadata")
        if not usage:
            self.unmetered_calls += 1
            self.calls += 1
            return False
        reasoning = int((usage.get("output_token_details") or {}).get("reasoning") or 0)
        cached = int((usage.get("input_token_details") or {}).get("cache_read") or 0)
        self.add(model, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)), reasoning, cached)
        meta = getattr(raw, "response_metadata", None) or {}
        self.last = {"model": model, "input_tokens": int(usage.get("input_tokens", 0)),
                     "output_tokens": int(usage.get("output_tokens", 0)), "reasoning_tokens": reasoning,
                     "response_model": meta.get("model_name"),
                     "system_fingerprint": meta.get("system_fingerprint"),
                     "finish_reason": meta.get("finish_reason")}
        return True

    @property
    def spend_usd(self) -> float:
        """The metered spend so far, in USD, summed per model at each model's prices."""
        return sum(
            cost_usd(model, s["input_tokens"], s["output_tokens"], s.get("cached_input_tokens", 0))
            for model, s in self.by_model.items()
        )

    def check(self, cap_usd: float) -> None:
        """Raise if metered spend has passed `cap_usd`; every metered loop calls it.

        Args:
            cap_usd: The spend ceiling in USD.

        Raises:
            BudgetExhausted: If the metered spend exceeds `cap_usd`.
        """
        if self.spend_usd > cap_usd:
            raise BudgetExhausted(
                f"spent ${self.spend_usd:.2f}, over the ${cap_usd:.2f} cap"
            )

    def summary(self) -> str:
        """Return the one-line ``[cost] actual`` summary: total, then each model's calls, tokens and cost.

        Returns:
            The line, with the count of unmetered calls appended when there were any.
        """
        parts = [
            f"{m}: {s['calls']} calls, "
            f"{s['input_tokens']}+{s['output_tokens']} tok"
            + (f" ({s['reasoning_tokens']} reasoning)" if s.get("reasoning_tokens") else "")
            + (f" ({s['cached_input_tokens']} cached in)" if s.get("cached_input_tokens") else "")
            + f", ${cost_usd(m, s['input_tokens'], s['output_tokens'], s.get('cached_input_tokens', 0)):.4f}"
            for m, s in sorted(self.by_model.items())
        ]
        tail = f" ({self.unmetered_calls} calls reported no usage)" if self.unmetered_calls else ""
        return f"[cost] actual ${self.spend_usd:.4f} — " + "; ".join(parts) + tail
