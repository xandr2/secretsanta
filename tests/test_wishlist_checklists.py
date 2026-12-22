"""Regression coverage for wishlist prices, completion, and event snapshots."""

import asyncio
import re

from fastapi import Request
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import database
from app.main import app
from app.models import Event, EventStatus, GlobalWishlist, Participant, User
from app.routers import events, wishlists
from tests.auth_helpers import read_csrf_token


def checklist_fields(response):
    return {
        name: re.search(rf'name="{name}" value="([^"]+)"', response.text)[1]
        for name in ("revision", "csrf_token")
    }


async def test_checklist_visibility_and_active_event_lock(
    authenticated_client, db_session, test_user, other_user, monkeypatch
):
    client = authenticated_client
    wishlist = GlobalWishlist(
        user_id=test_user.id, title="Books", content="1. A novel\n2. A cookbook"
    )
    event = Event(
        code="WIS-123", title="Gift exchange", budget=30, target_count=3, creator_id=test_user.id
    )
    db_session.add_all([wishlist, event])
    await db_session.commit()
    path = f"/wishlists/{wishlist.id}"
    share = f"/wishlists/share/{wishlist.share_uuid}"
    join = f"/events/{event.id}/join-confirm"
    fields = checklist_fields(client.get("/wishlists/"))

    assert (
        client.post(f"{path}/checklist", data={**fields, "csrf_token": "invalid"}).status_code
        == 403
    )
    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, wishlists.get_current_user, lambda: other_user)
        assert client.post(f"{path}/checklist", data=fields).status_code == 404

    complete = {**fields, "completed_lines": "0"}
    assert (
        client.post(f"{path}/checklist", data=complete, follow_redirects=False).status_code == 303
    )
    owner_page = client.get("/wishlists/")
    assert "A novel" in owner_page.text
    assert re.search(r'value="0"\s+checked', owner_page.text)
    public = client.get(share)
    assert "A novel" not in public.text
    assert "A cookbook" in public.text
    assert client.post(f"{path}/checklist", data=fields).status_code == 409

    # Reordering or adding items preserves completion on the existing item.
    response = client.post(
        f"{path}/edit",
        data={
            "title": "Books",
            "item_name": ["A cookbook", "A novel", "A dictionary"],
            "item_url": ["https://shop.example/cookbook", "https://shop.example/novel", ""],
            "additional_info": "Any one book is fine.",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    public = client.get(share)
    assert "A novel" not in public.text
    assert 'href="https://shop.example/cookbook"' in public.text
    assert "https://shop.example/novel" not in public.text
    assert "Any one book is fine." in public.text
    assert "A novel" not in client.get(f"/events/{event.id}/select-wishlist").text

    assert (
        client.post(join, data={"wishlist_id": wishlist.id}, follow_redirects=False).status_code
        == 302
    )
    participant = await db_session.scalar(
        select(Participant).where(Participant.event_id == event.id)
    )
    assert participant.wishlist_id == wishlist.id
    assert "A cookbook" in participant.wishlist_text
    assert "A novel" not in participant.wishlist_text
    assert participant.wishlist_items == [
        {"name": "A cookbook", "url": "https://shop.example/cookbook"},
        {"name": "A dictionary", "url": ""},
    ]
    assert participant.wishlist_info == "Any one book is fine."

    locked_page = client.get("/wishlists/")
    assert "Locked while used in an active event" in locked_page.text
    assert "disabled" in locked_page.text
    assert client.get(f"{path}/edit").status_code == 409
    assert client.post(f"{path}/edit", data={"title": "Edited"}).status_code == 409
    assert client.post(f"{path}/checklist", data=checklist_fields(locked_page)).status_code == 409
    assert client.post(f"{path}/delete").status_code == 409

    # A finished event keeps its snapshot and releases the checklist.
    event.status = EventStatus.MATCHED
    await db_session.commit()
    unlocked_fields = checklist_fields(client.get("/wishlists/"))
    assert (
        client.post(f"{path}/checklist", data=unlocked_fields, follow_redirects=False).status_code
        == 303
    )
    assert "A novel" in client.get(share).text
    assert client.post(f"{path}/delete", follow_redirects=False).status_code == 302
    await db_session.refresh(participant)
    assert participant.wishlist_id is None
    assert "A novel" not in participant.wishlist_text
    assert participant.wishlist_items[0]["url"] == "https://shop.example/cookbook"
    assert participant.wishlist_info == "Any one book is fine."


async def test_invite_wishlist_order_and_budget_validation(
    authenticated_client, db_session, test_user, other_user
):
    client = authenticated_client
    event = Event(
        code="WIS-456", title="Gift exchange", budget=50, target_count=3, creator_id=other_user.id
    )
    db_session.add(event)
    for title, minimum, maximum, status in (
        ("Priced at 45", "45", "", 302),
        ("Inside range", "46.50", "62.50", 302),
        ("Priced at 70", "", "70", 302),
        ("Blank price", "", "", 302),
        ("Zero price", "0", "0", 302),
        ("Reversed range", "52", "49", 400),
        ("Negative price", "-4", "", 400),
        ("Non-finite price", "NaN", "", 400),
        ("Too many decimals", "1.234", "", 400),
    ):
        response = client.post(
            "/wishlists/create",
            data={"title": title, "content": "Books", "price_min": minimum, "price_max": maximum},
            follow_redirects=False,
        )
        assert response.status_code == status

    completed = GlobalWishlist(
        user_id=test_user.id,
        title="Fully complete",
        content="Already received",
        completed_lines=[0],
        price_min_cents=5000,
    )
    db_session.add(completed)
    await db_session.commit()

    invite = client.post("/events/join", data={"code": event.code})
    assert invite.status_code == 200
    page = invite.text
    assert page.index("Inside range") < page.index("Priced at 45") < page.index("Priced at 70")
    assert page.index("Priced at 70") < min(page.index("Blank price"), page.index("Zero price"))
    assert page.count("Best match") == 1
    assert page.index("Inside range") < page.index("Best match") < page.index("Priced at 45")
    assert "$46.50–$62.50" in page
    assert "Fully complete" not in page

    direct = client.get(f"/events/{event.id}/select-wishlist", params={"code": event.code})
    assert "Best match" in direct.text
    rejected = client.post(
        f"/events/{event.id}/join-confirm",
        data={"wishlist_id": completed.id, "code": event.code},
    )
    assert "Please provide a wishlist" in rejected.text
    assert (
        client.post(
            "/events/create",
            data={"title": "Any budget", "budget": "", "target_count": 2},
            follow_redirects=False,
        ).status_code
        == 302
    )
    assert (
        client.post(
            f"/events/{event.id}/join-confirm",
            data={"wishlist_id": "", "custom_wishlist": "Custom books", "code": event.code},
            follow_redirects=False,
        ).status_code
        == 302
    )


async def test_upgrade_preserves_legacy_wishlists_and_snapshots(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'legacy.db'}")
    monkeypatch.setattr(database, "engine", engine)
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql('CREATE TABLE "user" (id INTEGER PRIMARY KEY, name TEXT)')
            await conn.exec_driver_sql('INSERT INTO "user" VALUES (1, \'Santa\')')
            await conn.exec_driver_sql(
                "CREATE TABLE globalwishlist (id INTEGER PRIMARY KEY, content TEXT)"
            )
            await conn.exec_driver_sql(
                "CREATE TABLE participant (id INTEGER PRIMARY KEY, wishlist_text TEXT)"
            )
            await conn.exec_driver_sql("INSERT INTO globalwishlist VALUES (1, 'Books')")
            await conn.exec_driver_sql("INSERT INTO participant VALUES (1, 'A past snapshot')")

        await database.init_db()
        await database.init_db()
        async with engine.connect() as conn:
            user = await conn.exec_driver_sql(
                'SELECT name, invite_attempt_window, invite_attempt_count FROM "user"'
            )
            assert user.one() == ("Santa", 0, 0)
            row = (
                await conn.exec_driver_sql(
                    "SELECT content, price_min_cents, price_max_cents, completed_lines, "
                    "additional_info, item_links FROM globalwishlist"
                )
            ).one()
            assert row == ("Books", None, None, "[]", "", "{}")
            row = (
                await conn.exec_driver_sql(
                    "SELECT wishlist_text, wishlist_id, wishlist_info, wishlist_items FROM participant"
                )
            ).one()
            assert row == ("A past snapshot", None, "", None)
    finally:
        await engine.dispose()


async def test_concurrent_joins_cannot_overfill_event(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'concurrent.db'}")
    monkeypatch.setattr(database, "engine", engine)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def session_override():
        async with sessions() as session:
            yield session

    try:
        await database.init_db()
        async with sessions() as session:
            users = [
                User(google_id=str(i), email=f"santa{i}@example.com", name=f"Santa {i}")
                for i in range(4)
            ]
            session.add_all(users)
            await session.flush()
            event = Event(
                code="RAC-123",
                title="Gift exchange",
                budget=30,
                target_count=2,
                creator_id=users[0].id,
            )
            session.add(event)
            await session.commit()

        async def user_override(request: Request):
            return users[int(request.headers["x-test-user"])]

        with monkeypatch.context() as patch:
            patch.setitem(app.dependency_overrides, database.get_session, session_override)
            patch.setitem(app.dependency_overrides, events.get_current_user, user_override)
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                form = await client.get("/events/join", headers={"x-test-user": "1"})
                client.headers["x-csrf-token"] = read_csrf_token(form)
                results = await asyncio.gather(
                    *(
                        client.post(
                            f"/events/{event.id}/join-confirm",
                            data={"code": event.code, "custom_wishlist": "Books"},
                            headers={"x-test-user": str(index)},
                        )
                        for index in (1, 1, 2, 3)
                    )
                )
                assert all(result.status_code in (200, 302) for result in results)

                async with sessions() as session:
                    waiting = await session.get(Event, event.id)
                    assert waiting.status == EventStatus.OPEN

                draws = await asyncio.gather(
                    *(client.post(f"/events/{event.id}/draw", headers={"x-test-user": "0"}) for _ in range(2))
                )
                assert all(result.headers["location"] == f"/events/{event.id}" for result in draws)

        async with sessions() as session:
            saved_event = await session.get(Event, event.id)
            participants = (await session.scalars(select(Participant))).all()
            assert saved_event.status == EventStatus.MATCHED
            assert (
                len({participant.user_id for participant in participants}) == len(participants) == 2
            )
            assert participants[0].santa_for_user_id == participants[1].user_id
            assert participants[1].santa_for_user_id == participants[0].user_id
    finally:
        await engine.dispose()
