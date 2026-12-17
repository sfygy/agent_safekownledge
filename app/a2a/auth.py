"""Bearer check for task and admin routes. Tokens are never logged or stored."""

from __future__ import annotations

import secrets
from typing import Literal

AuthStatus = Literal["ok", "unauthenticated", "misconfigured"]


def is_local_env(app_env: str) -> bool:
    """True only when APP_ENV explicitly identifies local development."""

    return app_env.strip().lower() == "local"


def check_bearer_auth(
    authorization: str | None,
    token: str,
    *,
    app_env: str = "local",
) -> AuthStatus:
    """Fail closed outside local environments when no bearer token is set."""

    if token == "":
        return "ok" if is_local_env(app_env) else "misconfigured"
    if authorization is None or not authorization.startswith("Bearer "):
        return "unauthenticated"
    presented = authorization[len("Bearer ") :]
    if len(presented) != len(token):
        return "unauthenticated"
    return "ok" if secrets.compare_digest(presented, token) else "unauthenticated"


def bearer_matches(
    authorization: str | None,
    token: str,
    *,
    app_env: str = "local",
) -> bool:
    """True when authentication passes under the active environment policy."""

    return check_bearer_auth(authorization, token, app_env=app_env) == "ok"
