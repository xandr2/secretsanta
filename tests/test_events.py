"""Tests for event functionality.

This module tests event creation, joining, and matching logic.
"""

import pytest
from fastapi.testclient import TestClient

from app.models import Event, EventStatus, Participant, User
from app.utils import generate_invite_code
from tests.auth_helpers import log_in


@pytest.mark.asyncio
async def test_create_event(authenticated_client: TestClient, test_user: User):
    """Test creating an event."""
    response = authenticated_client.get("/events/create")
    assert response.status_code == 200

    # Create event
    response = authenticated_client.post(
        "/events/create",
        data={
            "title": "Christmas 2024",
            "description": "Secret Santa event",
            "budget": "50.00",
            "target_count": "5",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "/events/" in response.headers["location"]


@pytest.mark.asyncio
async def test_event_detail(authenticated_client: TestClient, db_session, test_user: User):
    """Test viewing event details."""
    from app.utils import generate_invite_code

    # Create test event
    event = Event(
        code=generate_invite_code(),
        title="Test Event",
        description="Test description",
        budget=50.0,
        target_count=3,
        creator_id=test_user.id,
    )
    db_session.add(event)
    await db_session.commit()

    response = authenticated_client.get(f"/events/{event.id}")
    assert response.status_code == 200
    assert "Test Event" in response.text
    assert event.code in response.text
    # The status badge shows "OPEN", not the enum's repr
    assert "EventStatus." not in response.text


@pytest.mark.asyncio
async def test_join_event_form(authenticated_client: TestClient):
    """Test join event form."""
    response = authenticated_client.get("/events/join")
    assert response.status_code == 200
    assert "Event Code" in response.text


@pytest.mark.asyncio
async def test_join_event_invalid_code(authenticated_client: TestClient):
    """Test joining event with invalid code."""
    response = authenticated_client.post(
        "/events/join",
        data={"code": "INVALID"},
        follow_redirects=False,
    )
    assert response.status_code == 200
    assert "Invalid event code" in response.text or "error" in response.text.lower()


@pytest.mark.asyncio
async def test_matching_logic(db_session, test_user: User):
    """Test derangement shuffle matching logic."""
    from app.services.matching import check_and_trigger_matching, derangement_shuffle

    # Test derangement shuffle
    items = [1, 2, 3, 4]
    shuffled = derangement_shuffle(items)
    assert len(shuffled) == len(items)
    assert all(shuffled[i] != items[i] for i in range(len(items)))

    # Create event with target count
    event = Event(
        code="TEST-01",
        title="Test Match",
        budget=50.0,
        target_count=3,
        creator_id=test_user.id,
    )
    db_session.add(event)
    await db_session.commit()

    # Create additional test users
    user2 = User(
        google_id="test2",
        email="test2@example.com",
        name="Test User 2",
    )
    user3 = User(
        google_id="test3",
        email="test3@example.com",
        name="Test User 3",
    )
    db_session.add(user2)
    db_session.add(user3)
    await db_session.commit()

    # Create participants
    p1 = Participant(
        user_id=test_user.id,
        event_id=event.id,
        wishlist_text="Wishlist 1",
    )
    p2 = Participant(
        user_id=user2.id,
        event_id=event.id,
        wishlist_text="Wishlist 2",
    )
    p3 = Participant(
        user_id=user3.id,
        event_id=event.id,
        wishlist_text="Wishlist 3",
    )
    db_session.add(p1)
    db_session.add(p2)
    db_session.add(p3)
    await db_session.commit()

    # Trigger matching
    result = await check_and_trigger_matching(event.id, db_session)
    assert result is True

    # Verify event is matched
    await db_session.refresh(event)
    assert event.status == EventStatus.MATCHED

    # Verify all participants have santa_for_user_id
    await db_session.refresh(p1)
    await db_session.refresh(p2)
    await db_session.refresh(p3)
    assert p1.santa_for_user_id is not None
    assert p2.santa_for_user_id is not None
    assert p3.santa_for_user_id is not None

    # Verify no one is their own santa
    assert p1.santa_for_user_id != p1.user_id
    assert p2.santa_for_user_id != p2.user_id
    assert p3.santa_for_user_id != p3.user_id


async def make_event(db_session, creator: User, target_count: int = 3) -> Event:
    """Create an OPEN event owned by the given user."""
    event = Event(
        code=generate_invite_code(),
        title="Family Santa",
        budget=30.0,
        target_count=target_count,
        creator_id=creator.id,
    )
    db_session.add(event)
    await db_session.commit()
    await db_session.refresh(event)
    return event


async def get_participant(db_session, event: Event, user: User):
    """Return the user's participant record for the event, if any."""
    from sqlalchemy import select

    result = await db_session.execute(
        select(Participant).where(Participant.event_id == event.id, Participant.user_id == user.id)
    )
    return result.scalar_one_or_none()


@pytest.mark.asyncio
async def test_create_event_rejects_invalid_input(authenticated_client: TestClient, db_session):
    """Server-side validation, for requests that skip the browser's checks."""
    from sqlalchemy import select

    cases = [
        ({"title": "Solo", "budget": "10", "target_count": "1"}, "at least 2 participants"),
        ({"title": "Negative", "budget": "-5", "target_count": "3"}, "Budget must be"),
        ({"title": "NaN", "budget": "nan", "target_count": "3"}, "Budget must be"),
        ({"title": "   ", "budget": "10", "target_count": "3"}, "Please enter a title"),
    ]
    for data, message in cases:
        response = authenticated_client.post("/events/create", data=data, follow_redirects=False)
        assert response.status_code == 400, data
        assert message in response.text

    result = await db_session.execute(select(Event))
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_event_page_hidden_from_non_members(
    client: TestClient, db_session, test_user: User, other_user: User
):
    """Event IDs can't be used to view someone else's event or its invite code."""
    event = await make_event(db_session, test_user)

    response = client.get(f"/events/{event.id}", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/login"

    log_in(client, other_user)
    for url in (f"/events/{event.id}", f"/events/{event.id}/select-wishlist"):
        response = client.get(url, follow_redirects=False)
        assert response.status_code == 302, url
        assert response.headers["location"] == "/events/join"


@pytest.mark.asyncio
async def test_joining_by_event_id_requires_invite_code(
    client: TestClient, db_session, test_user: User, other_user: User
):
    """Joining needs the invite code; after joining, the event page opens."""
    event = await make_event(db_session, test_user)
    log_in(client, other_user)

    # Without the code: refused and nothing saved
    response = client.post(
        f"/events/{event.id}/join-confirm",
        data={"custom_wishlist": "Warm socks"},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/events/join"
    assert await get_participant(db_session, event, other_user) is None

    # Entering the code (any case, stray spaces) opens the wishlist form
    response = client.post("/events/join", data={"code": f"  {event.code.lower()} "})
    assert response.status_code == 200
    assert f'name="code" value="{event.code}"' in response.text

    # An empty wishlist shows an error but leaves the form usable
    response = client.post(
        f"/events/{event.id}/join-confirm",
        data={"custom_wishlist": "   ", "code": event.code},
    )
    assert "Please provide a wishlist" in response.text
    assert 'onsubmit="return false;"' not in response.text

    response = client.post(
        f"/events/{event.id}/join-confirm",
        data={"custom_wishlist": "Warm socks", "code": event.code},
        follow_redirects=False,
    )
    assert response.headers["location"] == f"/events/{event.id}"
    assert await get_participant(db_session, event, other_user) is not None

    response = client.get(f"/events/{event.id}")
    assert response.status_code == 200
    assert event.code in response.text

    # Leaving sends a non-creator back to the dashboard
    response = client.post(f"/events/{event.id}/unjoin", follow_redirects=False)
    assert response.headers["location"] == "/dashboard"
    assert await get_participant(db_session, event, other_user) is None


@pytest.mark.asyncio
async def test_matching_needs_two_participants(db_session, test_user: User):
    """An event with a target of 1 (old data) must not match someone with themselves."""
    from app.services.matching import check_and_trigger_matching

    event = await make_event(db_session, test_user, target_count=1)
    db_session.add(Participant(user_id=test_user.id, event_id=event.id, wishlist_text="Books"))
    await db_session.commit()

    assert await check_and_trigger_matching(event.id, db_session) is False
    await db_session.refresh(event)
    assert event.status == EventStatus.OPEN


@pytest.mark.asyncio
async def test_matching_runs_only_once(db_session, test_user: User, other_user: User):
    """If another request matched the event first, a second match is refused."""
    from sqlalchemy import select, text

    from app.services.matching import check_and_trigger_matching

    event = await make_event(db_session, test_user, target_count=2)
    for user in (test_user, other_user):
        db_session.add(Participant(user_id=user.id, event_id=event.id, wishlist_text="Tea"))
    await db_session.commit()

    # Another request matches the event; this session's copy still says OPEN
    await db_session.execute(
        text("UPDATE event SET status = 'MATCHED' WHERE id = :id"), {"id": event.id}
    )
    await db_session.commit()
    assert event.status == EventStatus.OPEN

    assert await check_and_trigger_matching(event.id, db_session) is False
    result = await db_session.execute(select(Participant).where(Participant.event_id == event.id))
    assert all(p.santa_for_user_id is None for p in result.scalars().all())


def test_event_status_renders_as_value():
    """Templates and bot messages show "MATCHED", not "EventStatus.MATCHED"."""
    assert str(EventStatus.MATCHED) == "MATCHED"
    assert f"{EventStatus.OPEN}" == "OPEN"
