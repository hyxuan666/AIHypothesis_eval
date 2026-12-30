"""Actual provider-reported usage; prices must be explicitly supplied by the user."""
import math

TOKEN_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")


def usage_summary(calls, prices=None, elapsed_seconds=None, successful_candidates=None):
    totals = {k: 0 for k in TOKEN_KEYS}
    roles, missing, incomplete, failed = {}, 0, 0, 0
    usd, priced = 0.0, True
    for call in calls:
        usage = call.get("usage") or {}
        role = call.get("model_role", call.get("role", "unknown"))
        row = roles.setdefault(role, {"api_calls": 0, **dict.fromkeys(TOKEN_KEYS, 0)})
        row["api_calls"] += 1
        missing += not bool(usage)
        incomplete += any(type(usage.get(k)) is not int for k in TOKEN_KEYS)
        failed += call.get("status") in ("failed", "invalid", "transport_failed")
        for key in TOKEN_KEYS:
            n = usage.get(key)
            if type(n) is int and n >= 0:
                totals[key] += n
                row[key] += n
        model = call.get("returned_model") or call.get("requested_model")
        price = (prices or {}).get(model)
        if not price or any(type(usage.get(k)) is not int for k in ("prompt_tokens", "completion_tokens")):
            priced = False
            continue
        for key in ("input_per_million", "output_per_million"):
            if type(price.get(key)) not in (int, float) or not math.isfinite(price[key]) or price[key] < 0:
                raise ValueError("Prices must be explicit nonnegative finite USD per million tokens")
        details = usage.get("input_tokens_details", usage.get("prompt_tokens_details", {})) or {}
        cached = details.get("cached_tokens", 0)
        if cached and "cached_input_per_million" not in price:
            priced = False  # A cache discount/rate is not guessed.
            continue
        cache_rate = price.get("cached_input_per_million", price["input_per_million"])
        if type(cache_rate) not in (int, float) or not math.isfinite(cache_rate) or cache_rate < 0:
            raise ValueError("Invalid cached input price")
        usd += ((usage["prompt_tokens"] - cached) * price["input_per_million"] + cached * cache_rate
                + usage["completion_tokens"] * price["output_per_million"]) / 1e6
    return {**totals, "api_calls": len(calls), "calls_without_reported_usage": missing,
            "calls_with_incomplete_usage": incomplete, "failed_calls": failed, "by_role": roles,
            "elapsed_seconds": elapsed_seconds, "successful_candidates": successful_candidates,
            "usd": usd if priced and prices is not None else "unavailable",
            "token_note": "Reported usage only; max_calls and per-request completion caps are not total-token budgets."}
