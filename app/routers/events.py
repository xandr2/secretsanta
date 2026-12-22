"""Routes for Event management.

This module handles creating events, joining events, and viewing event details.

Access rule: an event's page and wishlist form are open to its creator and its
participants. Anyone else must know the invite code to join, so event IDs in
URLs can't be used to browse or join other people's events.
"""

import math
import secrets
import time
from decimal import Decimal
from typing import Annotated, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_csrf
from app.database import get_session
from app.models import Event, EventStatus, GlobalWishlist, Participant, User
from app.services.matching import can_run_draw, draw_event, get_event_for_update
from app.services.wishlists import (
    apply_item_action,
    budget_distance,
    checklist,
    get_owned_wishlist,
    item_rows,
    numbered_content,
    parse_item_rows,
    pending_content,
    pending_items,
    price_bounds,
    price_label,
)
from app.utils import generate_invite_code
from app.utils_templates import get_template_context

router = APIRouter(prefix="/events", tags=["events"])
templates = Jinja2Templates(directory="templates")

MATCHED_EVENT_ERROR = (
    "Unfortunately, this event is already finished and matching has been completed."
)

INVITE_ATTEMPTS_PER_MINUTE = 20


async def limit_invite_attempts(session: AsyncSession, user_id: int, code: str | None) -> None:
    """Apply the same per-account limit to every invite-code entry point."""
    if not code:
        return
    window, elapsed = divmod(int(time.time()), 60)
    new_window = User.invite_attempt_window < window
    accepted = await session.scalar(
        update(User)
        .where(
            User.id == user_id,
            or_(new_window, User.invite_attempt_count < INVITE_ATTEMPTS_PER_MINUTE),
        )
        .values(
            invite_attempt_window=window,
            invite_attempt_count=case((new_window, 1), else_=User.invite_attempt_count + 1),
        )
        .returning(User.id)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    if accepted is None:
        raise HTTPException(
            status_code=429,
            detail="Too many invite attempts. Try again in a minute.",
            headers={"Retry-After": str(60 - elapsed)},
        )


async def get_current_user(request: Request, session: AsyncSession = Depends(get_session)):
    """Get current authenticated user from session."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None

    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


def normalize_code(code: Optional[str]) -> str:
    """Normalize a typed or pasted invite code (spaces, lower case)."""
    return (code or "").strip().upper()


def code_matches(event: Event, code: Optional[str]) -> bool:
    """Check whether the given invite code is the event's code."""
    return secrets.compare_digest(normalize_code(code).encode(), event.code.encode())


def can_access_event(
    event: Event, user: User, participant: Optional[Participant], code: Optional[str] = None
) -> bool:
    """Creators and participants can always open an event; others need its code."""
    return event.creator_id == user.id or participant is not None or code_matches(event, code)


async def get_participant(
    session: AsyncSession, event_id: int, user_id: int
) -> Optional[Participant]:
    """Get a user's participant record for an event, if they joined it."""
    result = await session.execute(
        select(Participant).where(Participant.event_id == event_id, Participant.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def get_wishlist_choices(session: AsyncSession, user_id: int, budget: float) -> list[dict]:
    """Rank selectable wishlists by distance to the event budget."""
    result = await session.scalars(
        select(GlobalWishlist)
        .where(GlobalWishlist.user_id == user_id)
        .order_by(GlobalWishlist.created_at.desc(), GlobalWishlist.id.desc())
    )
    choices = [
        {"wishlist": wishlist, "preview": content, "price": price_label(wishlist)}
        for wishlist in result
        if (content := pending_content(wishlist))
    ]
    if budget > 0:
        budget_cents = Decimal(str(budget)) * 100
        choices.sort(key=lambda choice: budget_distance(choice["wishlist"], budget_cents))
        if choices and price_bounds(choices[0]["wishlist"]) is not None:
            choices[0]["best_match"] = True
    return choices


def wishlist_selection(
    request: Request,
    user: User,
    event: Event,
    wishlists: list[dict],
    current_participant: Participant | None,
    **context,
):
    selected_id = current_participant.wishlist_id if current_participant else None
    items = []
    info = ""
    if current_participant and selected_id is None:
        items = current_participant.wishlist_items or [
            {"name": name, "url": ""} for name in checklist(current_participant.wishlist_text).values()
        ]
        info = current_participant.wishlist_info
    fields = {"custom_items": items, "custom_info": info, "selected_id": selected_id}
    fields.update(context)
    return templates.TemplateResponse(
        request,
        "events/select_wishlist.html",
        get_template_context(
            request, user=user, event=event, wishlists=wishlists,
            current_participant=current_participant, **fields,
        ),
    )


@router.get("", response_class=HTMLResponse)
async def list_events(
    request: Request,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    joined_events = select(Participant.event_id).where(Participant.user_id == user.id)
    visible_events = await session.scalars(
        select(Event)
        .where(or_(Event.creator_id == user.id, Event.id.in_(joined_events)))
        .order_by(Event.created_at.desc(), Event.id.desc())
    )
    events_by_status = {EventStatus.OPEN: [], EventStatus.MATCHED: []}
    for event in visible_events:
        events_by_status[event.status].append(event)

    return templates.TemplateResponse(
        request,
        "events/list.html",
        get_template_context(
            request,
            user=user,
            open_events=events_by_status[EventStatus.OPEN],
            past_events=events_by_status[EventStatus.MATCHED],
        ),
    )


@router.get("/create", response_class=HTMLResponse)
async def create_event_form(request: Request, user: Optional[User] = Depends(get_current_user)):
    """Show create event form.

    Args:
        request: FastAPI request object
        user: Current authenticated user

    Returns:
        HTMLResponse: Create event form or redirect to login
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    return templates.TemplateResponse(
        request, "events/create.html", get_template_context(request, user=user)
    )


@router.post("/create", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
async def create_event(
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    budget: float = Form(0),
    target_count: int = Form(...),
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Create a new event.

    Args:
        request: FastAPI request object
        title: Event title
        description: Event description
        budget: Budget limit
        target_count: Target number of participants
        user: Current authenticated user
        session: Database session

    Returns:
        RedirectResponse: Redirect to event detail page
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    # The form checks these too, but the server must not trust the browser.
    title = title.strip()
    error = None
    if not title:
        error = "Please enter a title."
    elif not math.isfinite(budget) or budget < 0:
        error = "Budget must be a number of 0 or more."
    elif target_count < 2:
        error = "An event needs at least 2 participants."
    if error:
        return templates.TemplateResponse(
            request,
            "events/create.html",
            get_template_context(request, user=user, error=error),
            status_code=400,
        )

    # Generate unique invite code
    code = generate_invite_code()
    # Ensure code is unique
    while True:
        result = await session.execute(select(Event).where(Event.code == code))
        if not result.scalar_one_or_none():
            break
        code = generate_invite_code()

    event = Event(
        code=code,
        title=title,
        description=description,
        budget=budget,
        target_count=target_count,
        creator_id=user.id,
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)

    return RedirectResponse(url=f"/events/{event.id}", status_code=302)


@router.get("/join", response_class=HTMLResponse)
async def join_event_form(
    request: Request,
    code: Optional[str] = None,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Show join event form.

    Args:
        request: FastAPI request object
        code: Optional event code from query parameter
        user: Current authenticated user
        session: Database session

    Returns:
        HTMLResponse: Join event form or redirect to login
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    # If code is provided, check if event exists and is matched
    if code:
        await limit_invite_attempts(session, user.id, code)
        result = await session.execute(select(Event).where(Event.code == normalize_code(code)))
        event = result.scalar_one_or_none()

        if event and event.status == EventStatus.MATCHED:
            # Participants are sent to the event page to see their match
            if await get_participant(session, event.id, user.id):
                return RedirectResponse(url=f"/events/{event.id}", status_code=302)
            return templates.TemplateResponse(
                request,
                "events/join.html",
                get_template_context(request, user=user, code=code, error=MATCHED_EVENT_ERROR),
            )

    return templates.TemplateResponse(
        request, "events/join.html", get_template_context(request, user=user, code=code)
    )


@router.post("/join", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
async def join_event(
    request: Request,
    code: str = Form(...),
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Process join event - show wishlist selection.

    Args:
        request: FastAPI request object
        code: Event invite code
        user: Current authenticated user
        session: Database session

    Returns:
        HTMLResponse: Wishlist selection page or error
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    # Find event by code
    code = normalize_code(code)
    await limit_invite_attempts(session, user.id, code)
    result = await session.execute(select(Event).where(Event.code == code))
    event = result.scalar_one_or_none()

    if not event:
        return templates.TemplateResponse(
            request,
            "events/join.html",
            get_template_context(request, user=user, code=code, error="Invalid event code"),
        )

    current_participant = await get_participant(session, event.id, user.id)

    # Check if event is already matched
    if event.status == EventStatus.MATCHED:
        # Participants are sent to the event page to see their match
        if current_participant:
            return RedirectResponse(url=f"/events/{event.id}", status_code=302)
        return templates.TemplateResponse(
            request,
            "events/join.html",
            get_template_context(request, user=user, code=code, error=MATCHED_EVENT_ERROR),
        )

    wishlists = await get_wishlist_choices(session, user.id, event.budget)
    return wishlist_selection(request, user, event, wishlists, current_participant)


@router.get("/{event_id}/select-wishlist", response_class=HTMLResponse)
async def select_wishlist_for_event(
    request: Request,
    event_id: int,
    code: Optional[str] = None,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Show wishlist selection page for a specific event (for joining or updating).

    Args:
        request: FastAPI request object
        event_id: Event ID
        code: Invite code, needed by users who are not in the event yet
        user: Current authenticated user
        session: Database session

    Returns:
        HTMLResponse: Wishlist selection page or redirect
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    await limit_invite_attempts(session, user.id, code)
    # Get event
    result = await session.execute(select(Event).where(Event.id == event_id))
    event = result.scalar_one_or_none()

    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    current_participant = await get_participant(session, event.id, user.id)
    if not can_access_event(event, user, current_participant, code):
        return RedirectResponse(url="/events/join", status_code=302)

    wishlists = await get_wishlist_choices(session, user.id, event.budget)

    # Check if event is already matched
    if event.status == EventStatus.MATCHED:
        # Participants are sent to the event page to see their match
        if current_participant:
            return RedirectResponse(url=f"/events/{event.id}", status_code=302)
        return wishlist_selection(request, user, event, wishlists, None, error=MATCHED_EVENT_ERROR)

    return wishlist_selection(request, user, event, wishlists, current_participant)


@router.post("/{event_id}/join-confirm", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
async def join_event_confirm(
    request: Request,
    event_id: int,
    wishlist_id: Optional[int] = Form(None),
    custom_wishlist: Optional[str] = Form(None),
    item_name: Annotated[list[str] | None, Form()] = None,
    item_url: Annotated[list[str] | None, Form()] = None,
    item_action: Annotated[str, Form()] = "",
    additional_info: Annotated[str, Form()] = "",
    code: Optional[str] = Form(None),
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Confirm join event with selected wishlist.

    Args:
        request: FastAPI request object
        event_id: Event ID
        wishlist_id: Selected wishlist ID (optional)
        custom_wishlist: Custom wishlist text (optional)
        code: Invite code, needed by users who are not in the event yet
        user: Current authenticated user
        session: Database session

    Returns:
        RedirectResponse: Redirect to event detail page
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    await limit_invite_attempts(session, user.id, code)
    event = await get_event_for_update(event_id, session)

    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    existing_participant = await get_participant(session, event.id, user.id)
    if not can_access_event(event, user, existing_participant, code):
        return RedirectResponse(url="/events/join", status_code=302)

    # Check if event is already matched
    if event.status == EventStatus.MATCHED:
        # Participants are sent to the event page to see their match
        if existing_participant:
            return RedirectResponse(url=f"/events/{event.id}", status_code=302)
        wishlists = await get_wishlist_choices(session, user.id, event.budget)
        return wishlist_selection(request, user, event, wishlists, None, error=MATCHED_EVENT_ERROR)

    wishlist_text = custom_wishlist or ""
    wishlist_info = additional_info.strip()
    wishlist_snapshot_items = None
    selected_wishlist_id = None
    raw_custom_items = item_rows(item_name, item_url)
    if item_action:
        wishlists = await get_wishlist_choices(session, user.id, event.budget)
        return wishlist_selection(
            request, user, event, wishlists, existing_participant,
            selected_id=None, custom_items=apply_item_action(raw_custom_items, item_action),
            custom_info=additional_info,
        )
    error = None
    if wishlist_id is not None:
        wishlist_text = ""
        wishlist_info = ""
        wishlist = await get_owned_wishlist(session, wishlist_id, user.id, for_update=True)
        if wishlist:
            wishlist_text = pending_content(wishlist)
            wishlist_info = wishlist.additional_info
            wishlist_snapshot_items = pending_items(wishlist)
            selected_wishlist_id = wishlist.id
    elif item_name is not None or item_url is not None:
        try:
            wishlist_snapshot_items = parse_item_rows(raw_custom_items)
            wishlist_text = numbered_content(wishlist_snapshot_items)
        except ValueError as exc:
            error = str(exc)

    if not error and not wishlist_text.strip():
        error = "Please provide a wishlist. You cannot join without a wishlist."
    if not error and not existing_participant:
        count = await session.scalar(
            select(func.count()).select_from(Participant).where(Participant.event_id == event.id)
        )
        if count >= event.target_count:
            error = "This event is full."

    if error:
        wishlists = await get_wishlist_choices(session, user.id, event.budget)
        return wishlist_selection(
            request, user, event, wishlists, existing_participant,
            error=error, retry=True, selected_id=wishlist_id,
            custom_items=raw_custom_items or [
                {"name": name, "url": ""} for name in checklist(custom_wishlist or "").values()
            ],
            custom_info=additional_info,
        )

    wishlist_fields = {
        "wishlist_text": wishlist_text.strip(),
        "wishlist_id": selected_wishlist_id,
        "wishlist_items": wishlist_snapshot_items,
        "wishlist_info": wishlist_info,
    }
    if existing_participant:
        # Update existing participant's wishlist
        existing_participant.sqlmodel_update(wishlist_fields)
        await session.commit()
        # Don't send join notification if already a participant
    else:
        # Create new participant
        participant = Participant(user_id=user.id, event_id=event.id, **wishlist_fields)
        session.add(participant)
        await session.commit()

        # Send notification to event creator
        try:
            from app.bot import send_event_notification

            await send_event_notification(
                event_id=event.id,
                session=session,
                notification_type="join",
                participant_name=user.name,
            )
        except Exception as e:
            # Log error but don't fail the join
            print(f"Error sending join notification: {e}")

    return RedirectResponse(url=f"/events/{event.id}", status_code=302)


@router.get("/{event_id}", response_class=HTMLResponse)
async def event_detail(
    request: Request,
    event_id: int,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Show event detail page.

    Args:
        request: FastAPI request object
        event_id: Event ID
        user: Current authenticated user
        session: Database session

    Returns:
        HTMLResponse: Event detail page
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    # Get event with creator
    result = await session.execute(
        select(Event, User).join(User, Event.creator_id == User.id).where(Event.id == event_id)
    )
    row = result.first()

    if not row:
        raise HTTPException(status_code=404, detail="Event not found")

    event, creator = row

    # Get current user's participant record if exists
    current_participant = await get_participant(session, event.id, user.id)

    # The page shows the invite code, so only the creator and participants see it.
    if not can_access_event(event, user, current_participant):
        return RedirectResponse(url="/events/join", status_code=302)

    # Get participants with user info
    participants_result = await session.execute(
        select(Participant, User)
        .join(User, Participant.user_id == User.id)
        .where(Participant.event_id == event.id)
        .order_by(Participant.joined_at)
    )
    participants_data = participants_result.all()

    # If matched, get santa target and their wishlist
    santa_target = None
    santa_wishlist = None
    if event.status == EventStatus.MATCHED and current_participant:
        for participant, member in participants_data:
            if member.id == current_participant.santa_for_user_id:
                santa_target = member
                santa_wishlist = participant
                break

    participants = [{"participant": p, "user": u} for p, u in participants_data]

    # Check if user is the creator
    is_creator = user.id == creator.id

    # Generate join link with code
    join_link = f"{request.url.scheme}://{request.url.netloc}/events/join?code={event.code}"

    # Get error message from query parameters if present
    error = request.query_params.get("error")

    return templates.TemplateResponse(
        request,
        "events/detail.html",
        get_template_context(
            request,
            user=user,
            event=event,
            creator=creator,
            participants=participants,
            current_participant=current_participant,
            santa_target=santa_target,
            santa_wishlist=santa_wishlist,
            is_creator=is_creator,
            draw_ready=is_creator and can_run_draw(event, [p for p, _ in participants_data]),
            join_link=join_link,
            error=error,
        ),
    )


@router.post("/{event_id}/ignore", dependencies=[Depends(require_csrf)])
async def set_ignored_participant(
    event_id: int,
    ignored_user_id: int = Form(...),
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    event = await get_event_for_update(event_id, session)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    participant = await get_participant(session, event.id, user.id)
    if not participant:
        raise HTTPException(status_code=403, detail="Only participants can make an Ignore choice")
    if event.status != EventStatus.OPEN:
        return RedirectResponse(url=f"/events/{event.id}", status_code=303)

    if ignored_user_id and (
        ignored_user_id == user.id or not await get_participant(session, event.id, ignored_user_id)
    ):
        error = urlencode({"error": "Choose another participant in this event, or clear your choice."})
        return RedirectResponse(url=f"/events/{event.id}?{error}", status_code=303)

    participant.ignored_user_id = ignored_user_id or None
    await session.commit()
    return RedirectResponse(url=f"/events/{event.id}#participants-heading", status_code=303)


@router.post("/{event_id}/draw", dependencies=[Depends(require_csrf)])
async def run_draw(
    event_id: int,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=303)

    event = await get_event_for_update(event_id, session)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.creator_id != user.id:
        raise HTTPException(status_code=403, detail="Only the host can run the draw")

    location = f"/events/{event.id}"
    if event.status == EventStatus.OPEN and (error := await draw_event(event, session)):
        location += "?" + urlencode({"error": error})
    return RedirectResponse(url=location, status_code=303)


@router.post("/{event_id}/unjoin", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
async def unjoin_event(
    request: Request,
    event_id: int,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Unjoin an event.

    Args:
        request: FastAPI request object
        event_id: Event ID
        user: Current authenticated user
        session: Database session

    Returns:
        RedirectResponse: Redirect to event detail page or dashboard
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    event = await get_event_for_update(event_id, session)

    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    # Check if event is already matched
    if event.status == EventStatus.MATCHED:
        return RedirectResponse(
            url=f"/events/{event.id}?error=Cannot unjoin a matched event", status_code=302
        )

    # Find participant
    participant = await get_participant(session, event.id, user.id)

    if not participant:
        return RedirectResponse(url=f"/events/{event.id}", status_code=302)

    # Clear choices pointing to the departing member while the event is locked.
    await session.execute(
        update(Participant)
        .where(Participant.event_id == event.id, Participant.ignored_user_id == user.id)
        .values(ignored_user_id=None)
    )
    await session.delete(participant)
    await session.commit()

    # Send notification to event creator
    try:
        from app.bot import send_event_notification

        await send_event_notification(
            event_id=event.id,
            session=session,
            notification_type="leave",
            participant_name=user.name,
        )
    except Exception as e:
        # Log error but don't fail the unjoin
        print(f"Error sending leave notification: {e}")

    # After leaving, only the creator can still open the event page
    if event.creator_id == user.id:
        return RedirectResponse(url=f"/events/{event.id}", status_code=302)
    return RedirectResponse(url="/dashboard", status_code=302)


@router.post("/{event_id}/delete", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
async def delete_event(
    request: Request,
    event_id: int,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Delete an event (only creator can delete, including matched events).

    Args:
        request: FastAPI request object
        event_id: Event ID
        user: Current authenticated user
        session: Database session

    Returns:
        RedirectResponse: Redirect to dashboard
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    event = await get_event_for_update(event_id, session)

    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    # Check if user is the creator
    if event.creator_id != user.id:
        raise HTTPException(status_code=403, detail="Only the event creator can delete the event")

    # Delete all participants first (cascade)
    participants_result = await session.execute(
        select(Participant).where(Participant.event_id == event.id)
    )
    participants = participants_result.scalars().all()
    for participant in participants:
        await session.delete(participant)

    # Delete event
    await session.delete(event)
    await session.commit()

    return RedirectResponse(url="/dashboard", status_code=302)
