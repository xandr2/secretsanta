"""Authentication helpers for tests.

This module provides utilities to mock authentication in tests.
"""

import re

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User


def setup_auth_override(app: FastAPI, test_user: User):
    """Set up authentication override for all routers.

    Args:
        app: FastAPI application
        test_user: Test user to authenticate as
    """
    from fastapi import Depends, Request
    from app.database import get_session
    from app.main import get_current_user
    from app.routers import events, profile, wishlists

    async def override_get_current_user(
        request: Request, session: AsyncSession = Depends(get_session)
    ):
        return test_user

    # Override main app's get_current_user
    app.dependency_overrides[get_current_user] = override_get_current_user

    # Override router-level get_current_user functions
    app.dependency_overrides[wishlists.get_current_user] = override_get_current_user
    app.dependency_overrides[events.get_current_user] = override_get_current_user
    app.dependency_overrides[profile.get_current_user] = override_get_current_user


def teardown_auth_override(app: FastAPI):
    """Remove authentication overrides.

    Args:
        app: FastAPI application
    """
    from app.main import get_current_user
    from app.routers import events, profile, wishlists

    overrides_to_remove = [
        get_current_user,
        wishlists.get_current_user,
        events.get_current_user,
        profile.get_current_user,
    ]

    for override in overrides_to_remove:
        if override in app.dependency_overrides:
            del app.dependency_overrides[override]


def make_session_cookie(user_id: int) -> str:
    """Build a signed session cookie, as the app sets after Google login.

    Args:
        user_id: ID of the user to log in as

    Returns:
        str: Value for the "session" cookie
    """
    import json
    from base64 import b64encode

    from itsdangerous import TimestampSigner

    from app.core.config import settings

    data = b64encode(json.dumps({"user_id": user_id}).encode("utf-8"))
    return TimestampSigner(str(settings.secret_key)).sign(data).decode("utf-8")


def log_in(client, user: User) -> None:
    """Log a TestClient in as the given user with a real session cookie.

    Args:
        client: Test client
        user: User to log in as
    """
    # The test client stores cookies from "testserver" under this domain, so
    # the app's own Set-Cookie (e.g. on logout) replaces this one.
    client.cookies.set("session", make_session_cookie(user.id), domain="testserver.local")
    enable_csrf(client)


def read_csrf_token(response) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text)[1]


def enable_csrf(client) -> None:
    client.headers["x-csrf-token"] = read_csrf_token(client.get("/dashboard"))
