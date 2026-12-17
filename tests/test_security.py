"""Regression coverage for browser security and invite access controls."""

from types import SimpleNamespace

import pytest

from app import main
from app.models import Event
from app.routers import events
from tests.auth_helpers import log_in


@pytest.mark.parametrize(
    "path",
    [
        "/logout",
        "/events/create",
        "/events/join",
        "/events/17/join-confirm",
        "/events/17/unjoin",
        "/events/17/delete",
        "/wishlists/create",
        "/wishlists/17/edit",
        "/wishlists/17/checklist",
        "/wishlists/17/delete",
    ],
)
async def test_state_changing_forms_reject_forged_token(authenticated_client, path):
    headers = {"x-csrf-token": "wrong-token"}
    response = authenticated_client.post(path, data={}, headers=headers, follow_redirects=False)
    assert response.status_code == 403


async def test_form_token_is_bound_to_the_session(client, test_user, other_user):
    log_in(client, test_user)
    token = client.headers.pop("x-csrf-token")
    assert client.post("/logout", follow_redirects=False).status_code == 403
    log_in(client, other_user)
    del client.headers["x-csrf-token"]
    assert client.post("/logout", data={"csrf_token": token}).status_code == 403


async def test_html_uses_same_origin_assets_and_security_headers(authenticated_client):
    client = authenticated_client
    response = client.get("/dashboard")
    assert "private, no-store" == response.headers["Cache-Control"]
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert 'href="/static/app.css"' in response.text
    assert 'src="/static/app.js"' in response.text
    assert "cdn.tailwindcss.com" not in response.text
    for path, content_type in (("/static/app.css", "text/css"), ("/static/app.js", "javascript")):
        asset = client.get(path)
        assert asset.status_code == 200
        assert content_type in asset.headers["Content-Type"]
        assert asset.headers["X-Content-Type-Options"] == "nosniff"


async def test_invite_attempts_share_a_limit_across_entry_points(
    authenticated_client, db_session, other_user, monkeypatch
):
    client = authenticated_client
    event = Event(
        code="RAT-123", title="Gift exchange", budget=40, target_count=3, creator_id=other_user.id
    )
    db_session.add(event)
    await db_session.commit()
    monkeypatch.setattr(events, "time", SimpleNamespace(time=lambda: 120))
    monkeypatch.setattr(events, "INVITE_ATTEMPTS_PER_MINUTE", 3)
    join_path = "/events/join"
    select_path = f"/events/{event.id}/select-wishlist"
    confirm_path = f"/events/{event.id}/join-confirm"
    assert client.get(join_path, params={"code": "BAD-123"}).status_code == 200
    assert client.post(join_path, data={"code": "BAD-123"}).status_code == 200
    assert (
        client.get(select_path, params={"code": "BAD-123"}, follow_redirects=False).status_code
        == 302
    )
    for response in (
        client.get(join_path, params={"code": event.code}),
        client.post(join_path, data={"code": event.code}),
        client.get(select_path, params={"code": event.code}),
        client.post(confirm_path, data={"code": event.code, "custom_wishlist": "Books"}),
    ):
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "60"
    monkeypatch.setattr(events, "time", SimpleNamespace(time=lambda: 180))
    assert client.get(select_path, params={"code": event.code}).status_code == 200


@pytest.mark.parametrize(
    "verified, expected", [(False, "/login?error=invalid_user"), (True, "/dashboard")]
)
async def test_oauth_requires_verified_google_email(client, monkeypatch, verified, expected):
    async def authorize_access_token(_request):
        return {
            "userinfo": {
                "sub": "oauth-test-user",
                "email": "oauth@example.test",
                "email_verified": verified,
                "name": "Santa",
            }
        }

    monkeypatch.setattr(main.oauth.google, "authorize_access_token", authorize_access_token)
    response = client.get("/auth/google/callback", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"] == expected
