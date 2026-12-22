"""Tests for wishlist functionality.

This module tests CRUD operations for wishlists and sharing.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Event, GlobalWishlist, Participant, User
from tests.auth_helpers import log_in


@pytest.mark.asyncio
async def test_create_wishlist(authenticated_client: TestClient, test_user: User):
    """Test creating a wishlist."""
    response = authenticated_client.get("/wishlists/create")
    assert response.status_code == 200

    # Create wishlist
    response = authenticated_client.post(
        "/wishlists/create",
        data={"title": "Test Wishlist", "content": "1. Item one\n2. Item two"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["location"] == "/wishlists"


@pytest.mark.asyncio
async def test_list_wishlists(authenticated_client: TestClient, db_session, test_user: User):
    """Test listing wishlists."""
    # Create a test wishlist
    wishlist = GlobalWishlist(
        user_id=test_user.id,
        title="Test Wishlist",
        content="1. Item one\n2. Item two",
    )
    db_session.add(wishlist)
    await db_session.commit()

    response = authenticated_client.get("/wishlists")
    assert response.status_code == 200
    assert "Test Wishlist" in response.text


@pytest.mark.asyncio
async def test_edit_wishlist(authenticated_client: TestClient, db_session, test_user: User):
    """Test editing a wishlist."""
    # Create a test wishlist
    wishlist = GlobalWishlist(
        user_id=test_user.id,
        title="Original Title",
        content="Original content",
    )
    db_session.add(wishlist)
    await db_session.commit()

    # Edit wishlist
    response = authenticated_client.post(
        f"/wishlists/{wishlist.id}/edit",
        data={"title": "Updated Title", "content": "Updated content"},
        follow_redirects=False,
    )
    assert response.status_code == 302

    # Verify update
    await db_session.refresh(wishlist)
    assert wishlist.title == "Updated Title"
    assert wishlist.content == "Updated content"


@pytest.mark.asyncio
async def test_delete_wishlist(authenticated_client: TestClient, db_session, test_user: User):
    """Test deleting a wishlist."""
    # Create a test wishlist
    wishlist = GlobalWishlist(
        user_id=test_user.id,
        title="To Delete",
        content="Content",
    )
    db_session.add(wishlist)
    await db_session.commit()
    wishlist_id = wishlist.id

    # Delete wishlist
    response = authenticated_client.post(
        f"/wishlists/{wishlist_id}/delete",
        follow_redirects=False,
    )
    assert response.status_code == 302

    # Verify deletion
    result = await db_session.execute(
        select(GlobalWishlist).where(GlobalWishlist.id == wishlist_id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_share_wishlist_public(client: TestClient, db_session, test_user: User):
    """Test public wishlist sharing (no auth required)."""
    # Create a test wishlist
    wishlist = GlobalWishlist(
        user_id=test_user.id,
        title="Shared Wishlist",
        content="1. Item one\n2. Item two",
    )
    db_session.add(wishlist)
    await db_session.commit()

    # Access share link without authentication
    response = client.get(f"/wishlists/share/{wishlist.share_uuid}")
    assert response.status_code == 200
    assert "Shared Wishlist" in response.text
    assert "Shared by" in response.text
    assert test_user.name in response.text


@pytest.mark.asyncio
async def test_wishlist_formatting(authenticated_client: TestClient, db_session, test_user: User):
    """Test wishlist content formatting for numbered lists."""
    from app.routers.wishlists import format_wishlist_content

    # Test numbered list
    content = "1. tetris\n2. smt"
    formatted = format_wishlist_content(content)
    assert formatted["is_list"] is True
    assert formatted["items"] == ["tetris", "smt"]

    # Test plain text
    content = "Just some text"
    formatted = format_wishlist_content(content)
    assert formatted["is_list"] is False
    assert formatted["items"] == [content]

    # Numbers of two or more digits are stripped too
    content = "\n".join(f"{i}. item {i}" for i in range(1, 12))
    formatted = format_wishlist_content(content)
    assert formatted["is_list"] is True
    assert formatted["items"] == [f"item {i}" for i in range(1, 12)]


async def test_wishlist_rows_keep_links_aligned_when_editing(authenticated_client, db_session):
    client = authenticated_client
    create = client.post(
        "/wishlists/create",
        data={
            "title": "Books and mugs",
            "item_name": ["A mug", "", "1. A paperback"],
            "item_url": ["https://shop.example/mug", "", "https://shop.example/book"],
            "additional_info": "The linked stores have sales.",
        },
        follow_redirects=False,
    )
    assert create.status_code == 302
    wishlist = await db_session.scalar(select(GlobalWishlist))
    edit_url = f"/wishlists/{wishlist.id}/edit"
    share_url = f"/wishlists/share/{wishlist.share_uuid}"
    assert '>1. A paperback</textarea>' in client.get(edit_url).text
    assert "The linked stores have sales." in client.get(share_url).text

    invalid = client.post(edit_url, data={
        "title": wishlist.title,
        "item_name": ["A paperback"],
        "item_url": ["ftp://shop.example/book"],
    })
    assert invalid.status_code == 400
    assert "Item links must be valid web addresses" in invalid.text
    assert 'value="ftp://shop.example/book"' in invalid.text

    saved = client.post(edit_url, data={
        "title": wishlist.title,
        "item_name": ["1. A paperback"],
        "item_url": ["https://shop.example/book"],
        "additional_info": "",
    }, follow_redirects=False)
    assert saved.status_code == 302
    shared = client.get(share_url)
    assert 'href="https://shop.example/book"' in shared.text
    assert ">1. A paperback</a>" in shared.text
    assert "shop.example/mug" not in shared.text
    assert "The linked stores have sales." not in shared.text


async def test_custom_wishlist_links_and_info_on_draw_result(
    client, db_session, test_user, other_user
):
    event = Event(code="CUSTOM", title="Exchange", budget=25, target_count=2, creator_id=test_user.id)
    db_session.add(event)
    await db_session.flush()
    db_session.add(Participant(
        user_id=other_user.id, event_id=event.id, wishlist_text="Tea",
    ))
    await db_session.commit()

    event_url = f"/events/{event.id}"
    log_in(client, test_user)
    joined = client.post(f"{event_url}/join-confirm", data={
        "item_name": ["A mug"],
        "item_url": ["https://shop.example/mug"],
        "additional_info": "Any color is fine.",
    }, follow_redirects=False)
    assert joined.status_code == 302
    editor = client.get(f"{event_url}/select-wishlist")
    assert 'value="https://shop.example/mug"' in editor.text
    assert "Any color is fine." in editor.text

    assert client.post(f"{event_url}/draw", follow_redirects=False).status_code == 303
    log_in(client, other_user)
    result = client.get(event_url)
    assert 'href="https://shop.example/mug"' in result.text
    assert "Any color is fine." in result.text


async def test_item_controls_preserve_draft_without_javascript(authenticated_client, db_session):
    client = authenticated_client
    draft = {
        "title": "",
        "item_name": ["A mug"],
        "item_url": ["https://shop.example/mug"],
        "additional_info": "Any color is fine.",
    }
    added = client.post("/wishlists/create", data={**draft, "item_action": "add"})
    assert added.status_code == 200
    assert added.text.count('name="item_name"') == 3  # Two form rows and the template.
    assert 'value="https://shop.example/mug"' in added.text
    assert "Any color is fine." in added.text
    assert await db_session.scalar(select(GlobalWishlist)) is None

    removed = client.post("/wishlists/create", data={
        **draft,
        "item_name": ["A mug", "A book"],
        "item_url": ["https://shop.example/mug", ""],
        "item_action": "remove:0",
    })
    assert removed.status_code == 200
    assert removed.text.count('name="item_name"') == 2
    assert ">A book</textarea>" in removed.text
    assert "https://shop.example/mug" not in removed.text
    assert await db_session.scalar(select(GlobalWishlist)) is None
