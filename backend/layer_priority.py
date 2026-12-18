"""Canonical front-to-back priority for parsed poster layers."""

from __future__ import annotations

from typing import Any


LAYER_PRIORITY_VERSION = 1

_TEXT_ROLES = {
    "title",
    "herotitle",
    "subtitle",
    "productname",
    "sellingpoint",
    "price",
    "slogan",
    "footer",
    "badge",
    "intro",
    "year",
    "logo",
}
_ROLE_ALIASES = {
    "colorblock": "colorblock",
    "color-block": "colorblock",
    "color_block": "colorblock",
    "colourblock": "colorblock",
    "geometricpattern": "geometricpattern",
    "geometric-pattern": "geometricpattern",
}


def layer_priority(role: Any, element_type: Any) -> int:
    """Return 0 for the top tier and larger numbers for lower tiers."""
    normalized_type = str(element_type or "").strip().lower()
    normalized_role = str(role or "").strip().lower()
    normalized_role = _ROLE_ALIASES.get(normalized_role, normalized_role)
    if normalized_type == "text" or normalized_role in _TEXT_ROLES:
        return 0
    if normalized_role == "product":
        return 1
    if normalized_role == "decoration":
        return 2
    # Color blocks and geometric patterns sit at the back. Unknown graphic
    # roles stay at the same lowest tier so they cannot float above the
    # explicitly ordered categories.
    return 3


def apply_layer_priority(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order a parse result top-to-bottom while preserving in-tier order.

    Category priority always wins over the vision model's suggested zIndex.
    Within one tier, the original response order stays intact.
    """
    ranked = sorted(
        enumerate(observations),
        key=lambda pair: (
            layer_priority(
                pair[1].get("role") or pair[1].get("roleCandidate"),
                pair[1].get("type"),
            ),
            pair[0],
        ),
    )
    total = len(ranked)
    for position, (_, observation) in enumerate(ranked):
        observation["zIndex"] = total - position
    observations[:] = [observation for _, observation in ranked]
    return observations
