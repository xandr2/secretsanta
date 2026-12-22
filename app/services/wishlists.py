"""Checklist handling, prices, and the link between saved lists and events."""

import re
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
from itertools import zip_longest
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, EventStatus, GlobalWishlist, Participant

NUMBERED_ITEM = re.compile(r"^\d+\.(?!\d)\s*(\S.*)$")
PRICE = re.compile(r"(?:[0-9]{1,7}(?:\.[0-9]{0,2})?|\.[0-9]{1,2})")


def checklist(content: str) -> dict[int, str]:
    items = {}
    for index, line in enumerate(content.splitlines()):
        line = line.strip()
        if line:
            numbered = NUMBERED_ITEM.match(line)
            items[index] = numbered[1] if numbered else line
    return items


def item_rows(names: list[str] | None, urls: list[str] | None) -> list[dict[str, str]]:
    return [
        {"name": name, "url": url}
        for name, url in zip_longest(names or [], urls or [], fillvalue="")
    ]


def apply_item_action(rows: list[dict[str, str]], action: str) -> list[dict[str, str]]:
    """Handle add and remove requests from browsers without the editor script."""
    if action == "add":
        return [*rows, {"name": "", "url": ""}]
    return [item for index, item in enumerate(rows) if action != f"remove:{index}"]


def parse_item_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    items = []
    for name_and_url in rows:
        name = " ".join(name_and_url["name"].splitlines()).strip()
        url = name_and_url["url"].strip()
        if not name:
            if url:
                raise ValueError("Enter an item name for each link.")
            continue
        if url:
            try:
                parts = urlsplit(url)
                valid_url = (
                    parts.scheme in {"http", "https"}
                    and parts.hostname
                    and parts.username is None
                    and (parts.port is None or parts.port > 0)
                    and not re.search(r"[\s\\\x00-\x1f\x7f]", url)
                )
            except ValueError:
                valid_url = False
            if not valid_url:
                raise ValueError("Item links must be valid web addresses starting with https:// or http://.")
        items.append({"name": name, "url": url})
    return items


def numbered_content(items: list[dict[str, str]]) -> str:
    return "\n".join(f"{index}. {item['name']}" for index, item in enumerate(items, start=1))


def wishlist_items(wishlist: GlobalWishlist) -> dict[int, dict[str, str]]:
    return {
        index: {"name": name, "url": wishlist.item_links.get(str(index), "")}
        for index, name in checklist(wishlist.content).items()
    }


def pending_items(wishlist: GlobalWishlist) -> list[dict[str, str]]:
    completed = set(wishlist.completed_lines)
    return [item for index, item in wishlist_items(wishlist).items() if index not in completed]


def checklist_revision(wishlist: GlobalWishlist) -> str:
    return sha256(repr((wishlist.content, wishlist.completed_lines)).encode()).hexdigest()


def carry_completed_lines(wishlist: GlobalWishlist, content: str) -> list[int]:
    """Carry completion forward for unchanged items, including repeated items."""
    completed = set(wishlist.completed_lines)
    previous = defaultdict(list)
    for index, item in checklist(wishlist.content).items():
        previous[item].append(index in completed)

    occurrences = defaultdict(int)
    carried = []
    for index, item in checklist(content).items():
        occurrence = occurrences[item]
        prior = previous.get(item, [])
        if occurrence < len(prior) and prior[occurrence]:
            carried.append(index)
        occurrences[item] += 1
    return carried


def pending_content(wishlist: GlobalWishlist) -> str:
    completed = set(wishlist.completed_lines)
    return "\n".join(
        line for index, line in enumerate(wishlist.content.splitlines()) if index not in completed
    ).strip()


def parse_price_range(minimum: str, maximum: str) -> tuple[int | None, int | None]:
    prices = []
    for value in (minimum.strip(), maximum.strip()):
        if not value:
            prices.append(None)
        elif PRICE.fullmatch(value):
            prices.append(int(Decimal(value) * 100))
        else:
            raise ValueError("Enter prices from $0 to $9,999,999.99 with up to two decimal places.")
    lower, upper = prices
    upper = upper or None
    if lower is not None and upper is not None and lower > upper:
        raise ValueError("The minimum price must be at or below the maximum price.")
    if not (lower or upper):
        return None, None
    return lower, upper


def price_bounds(wishlist: GlobalWishlist) -> tuple[int, int] | None:
    lower, upper = wishlist.price_min_cents, wishlist.price_max_cents
    if upper:
        return lower if lower is not None else upper, upper
    return (lower, lower) if lower else None


def price_label(wishlist: GlobalWishlist) -> str:
    bounds = price_bounds(wishlist)
    if bounds is None:
        return "No price set"
    lower, upper = bounds
    if lower == upper:
        return f"${lower / 100:,.2f}"
    return f"${lower / 100:,.2f}–${upper / 100:,.2f}"


def budget_distance(wishlist: GlobalWishlist, budget_cents: Decimal) -> tuple:
    bounds = price_bounds(wishlist)
    if bounds is None:
        return True, 0, 0
    lower, upper = bounds
    return (
        False,
        max(lower - budget_cents, budget_cents - upper, 0),
        abs(lower + upper - 2 * budget_cents),
    )


def active_wishlist_ids():
    return (
        select(Participant.wishlist_id)
        .join(Event)
        .where(Event.status == EventStatus.OPEN, Participant.wishlist_id.is_not(None))
    )


async def get_owned_wishlist(
    session: AsyncSession, wishlist_id: int, user_id: int, *, for_update: bool = False
) -> GlobalWishlist | None:
    owned = (GlobalWishlist.id == wishlist_id, GlobalWishlist.user_id == user_id)
    statement = select(GlobalWishlist).where(*owned)
    if for_update:
        # SQLite has no row-level FOR UPDATE; a no-op write acquires its write lock.
        if session.get_bind().dialect.name == "sqlite":
            await session.execute(update(GlobalWishlist).where(*owned).values(id=GlobalWishlist.id))
        else:
            statement = statement.with_for_update()
        statement = statement.execution_options(populate_existing=True)
    return await session.scalar(statement)
