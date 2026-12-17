"""Shared browser security controls."""

import secrets
from typing import Annotated

from fastapi import Depends, Form, Header, HTTPException, Request


def session_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


async def check_csrf(
    request: Request,
    csrf_token: Annotated[str | None, Form()] = None,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> bool:
    expected = request.session.get("csrf_token")
    supplied = csrf_token if csrf_token is not None else x_csrf_token
    return bool(
        expected and supplied and secrets.compare_digest(expected.encode(), supplied.encode())
    )


async def require_csrf(csrf_valid: Annotated[bool, Depends(check_csrf)]) -> None:
    if not csrf_valid:
        raise HTTPException(status_code=403, detail="Refresh the page and try again.")
