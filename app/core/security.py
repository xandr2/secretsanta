"""Shared browser security controls."""

import secrets
from typing import Annotated

from fastapi import Form, Header, HTTPException, Request


def session_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


async def require_csrf(
    request: Request,
    csrf_token: Annotated[str | None, Form()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> None:
    expected = request.session.get("csrf_token")
    supplied = csrf_token if csrf_token is not None else x_csrf_token
    if (
        not expected
        or not supplied
        or not secrets.compare_digest(expected.encode(), supplied.encode())
    ):
        raise HTTPException(status_code=403, detail="Refresh the page and try again.")
