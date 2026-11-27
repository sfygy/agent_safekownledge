"""Bearer check for the four task routes. The token is not logged or stored."""

from __future__ import annotations

import secrets


def bearer_matches(authorization: str | None, token: str) -> bool:
    """True when no token is configured, or the header carries that exact token."""

    if token == "":
        return True
    if authorization is None or not authorization.startswith("Bearer "):
        return False
    presented = authorization[len("Bearer ") :]
    if len(presented) != len(token):
        return False
    return secrets.compare_digest(presented, token)
