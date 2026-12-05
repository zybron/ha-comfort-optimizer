"""Plain-ASCII text helpers shared by the HA-layer modules."""

from __future__ import annotations


def ascii_text(text: str) -> str:
    """`text` with anything outside plain ASCII replaced by "?"."""
    return text.encode("ascii", "replace").decode("ascii")
