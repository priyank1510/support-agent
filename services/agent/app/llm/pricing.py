"""Static price table used for the cost estimate shown in the observability drawer.

USD per 1M tokens. Prices move; this is an *estimate* surfaced as such in the UI.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input_per_m: float
    output_per_m: float


PRICES: dict[str, Price] = {
    "gpt-4o-mini": Price(0.15, 0.60),
    "gpt-4o": Price(2.50, 10.00),
    "gpt-4.1-mini": Price(0.40, 1.60),
    "gpt-4o-realtime-preview-2024-12-17": Price(5.00, 20.00),
    "text-embedding-3-small": Price(0.02, 0.0),
    "text-embedding-3-large": Price(0.13, 0.0),
    # Gemini. Paid-tier rates; the free tier bills nothing, so the figure shown
    # is "what this would cost at scale" rather than what is being spent now.
    "gemini-2.0-flash": Price(0.10, 0.40),
    "gemini-2.5-flash": Price(0.30, 2.50),
    "gemini-2.5-flash-lite": Price(0.10, 0.40),
    # Newer flash tiers: priced as 2.5-flash until Google publishes rates.
    # The UI labels the figure as an estimate, which this very much is.
    "gemini-flash-latest": Price(0.30, 2.50),
    "gemini-3": Price(0.30, 2.50),
    "gemini-embedding": Price(0.0, 0.0),
}

_FALLBACK = Price(0.50, 1.50)


def price_for(model: str) -> Price:
    if model in PRICES:
        return PRICES[model]
    for key, price in PRICES.items():
        if model.startswith(key):
            return price
    return _FALLBACK


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    p = price_for(model)
    cost = (prompt_tokens / 1_000_000) * p.input_per_m
    cost += (completion_tokens / 1_000_000) * p.output_per_m
    return round(cost, 6)
