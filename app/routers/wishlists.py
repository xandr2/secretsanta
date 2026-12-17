"""Owner checklist and public wishlist routes."""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import GlobalWishlist, Participant, User
from app.services.wishlists import (
    NUMBERED_ITEM,
    active_wishlist_ids,
    carry_completed_lines,
    checklist,
    checklist_revision,
    get_owned_wishlist,
    parse_price_range,
    pending_content,
    price_label,
)
from app.utils_templates import get_template_context


def format_wishlist_content(content: str) -> dict:
    """Format wishlist content, detecting numbered lists.

    Args:
        content: Raw wishlist content

    Returns:
        dict with 'is_list' bool and 'items' list
    """
    if not content:
        return {"is_list": False, "items": []}

    lines = [line.strip() for line in content.strip().split("\n") if line.strip()]
    if not lines:
        return {"is_list": False, "items": []}

    is_list = False
    items = []

    for line in lines:
        match = NUMBERED_ITEM.match(line)
        if match:
            is_list = True
            # Keep only the item text; the page numbers the list itself
            items.append(match.group(1).strip())
        elif is_list:
            # Once a list has started, other lines continue it
            items.append(line)
        else:
            # Not a list format
            return {"is_list": False, "items": [content]}

    return {"is_list": is_list, "items": items if is_list else [content]}


async def get_current_user(request: Request, session: AsyncSession = Depends(get_session)):
    """Get current authenticated user from session."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None

    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


router = APIRouter(prefix="/wishlists", tags=["wishlists"])
templates = Jinja2Templates(directory="templates")


async def require_owned_wishlist(
    session: AsyncSession, wishlist_id: int, user_id: int, *, for_update: bool = False
) -> GlobalWishlist:
    wishlist = await get_owned_wishlist(session, wishlist_id, user_id, for_update=for_update)
    if wishlist is None:
        raise HTTPException(status_code=404, detail="Wishlist not found")
    if await session.scalar(
        active_wishlist_ids().where(Participant.wishlist_id == wishlist_id).limit(1)
    ):
        raise HTTPException(
            status_code=409, detail="This wishlist is locked while used in an active event."
        )
    return wishlist


def wishlist_form(request: Request, user: User, wishlist=None, form=None, error=None):
    if form is None:
        form = {
            "title": wishlist.title if wishlist else "",
            "content": wishlist.content if wishlist else "",
        }
        for name in ("price_min", "price_max"):
            cents = getattr(wishlist, f"{name}_cents", None)
            form[name] = f"{cents / 100:.2f}" if cents is not None else ""
    return templates.TemplateResponse(
        request,
        "wishlists/edit.html" if wishlist else "wishlists/create.html",
        get_template_context(request, user=user, wishlist=wishlist, form=form, error=error),
        status_code=400 if error else 200,
    )


def wishlist_fields(title: str, price_min: str, price_max: str):
    if not title.strip():
        raise ValueError("Enter a wishlist title.")
    return parse_price_range(price_min, price_max)


@router.get("/", response_class=HTMLResponse)
async def list_wishlists(
    request: Request,
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    rows = await session.execute(
        select(GlobalWishlist, GlobalWishlist.id.in_(active_wishlist_ids()).label("locked"))
        .where(GlobalWishlist.user_id == user.id)
        .order_by(GlobalWishlist.created_at.desc(), GlobalWishlist.id.desc())
    )
    wishlists = [
        {
            "wishlist": wishlist,
            "locked": locked,
            "checklist": checklist(wishlist.content),
            "price": price_label(wishlist),
            "revision": checklist_revision(wishlist),
        }
        for wishlist, locked in rows
    ]
    csrf_token = request.session.setdefault("checklist_csrf", secrets.token_urlsafe(32))
    return templates.TemplateResponse(
        request,
        "wishlists/list.html",
        get_template_context(request, user=user, wishlists=wishlists, csrf_token=csrf_token),
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/create", response_class=HTMLResponse)
async def create_wishlist_form(request: Request, user: User | None = Depends(get_current_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return wishlist_form(request, user)


@router.post("/create", response_class=HTMLResponse)
async def create_wishlist(
    request: Request,
    title: str = Form(...),
    content: str = Form(""),
    price_min: str = Form(""),
    price_max: str = Form(""),
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    try:
        lower, upper = wishlist_fields(title, price_min, price_max)
    except ValueError as error:
        form = dict(title=title, content=content, price_min=price_min, price_max=price_max)
        return wishlist_form(request, user, form=form, error=str(error))

    session.add(
        GlobalWishlist(
            user_id=user.id,
            title=title.strip(),
            content=content,
            price_min_cents=lower,
            price_max_cents=upper,
        )
    )
    await session.commit()
    return RedirectResponse(url="/wishlists", status_code=302)


@router.get("/{wishlist_id}/edit", response_class=HTMLResponse)
async def edit_wishlist_form(
    request: Request,
    wishlist_id: int,
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    wishlist = await require_owned_wishlist(session, wishlist_id, user.id)
    return wishlist_form(request, user, wishlist=wishlist)


@router.post("/{wishlist_id}/edit", response_class=HTMLResponse)
async def update_wishlist(
    request: Request,
    wishlist_id: int,
    title: str = Form(...),
    content: str = Form(""),
    price_min: str = Form(""),
    price_max: str = Form(""),
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    wishlist = await require_owned_wishlist(session, wishlist_id, user.id, for_update=True)
    try:
        lower, upper = wishlist_fields(title, price_min, price_max)
    except ValueError as error:
        form = dict(title=title, content=content, price_min=price_min, price_max=price_max)
        return wishlist_form(request, user, wishlist=wishlist, form=form, error=str(error))

    wishlist.title = title.strip()
    wishlist.completed_lines = carry_completed_lines(wishlist, content)
    wishlist.content = content
    wishlist.price_min_cents = lower
    wishlist.price_max_cents = upper
    await session.commit()
    return RedirectResponse(url="/wishlists", status_code=302)


@router.post("/{wishlist_id}/checklist")
async def update_checklist(
    request: Request,
    wishlist_id: int,
    revision: Annotated[str, Form()],
    csrf_token: Annotated[str, Form()],
    completed_lines: Annotated[list[int] | None, Form()] = None,
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    expected = request.session.get("checklist_csrf", "")
    if not expected or not secrets.compare_digest(expected.encode(), csrf_token.encode()):
        raise HTTPException(status_code=403, detail="Refresh the wishlist page and try again.")
    wishlist = await require_owned_wishlist(session, wishlist_id, user.id, for_update=True)
    selected = set(completed_lines or [])
    if not selected <= checklist(wishlist.content).keys():
        raise HTTPException(status_code=400, detail="Invalid wishlist item.")
    if sorted(selected) != wishlist.completed_lines:
        if revision != checklist_revision(wishlist):
            raise HTTPException(
                status_code=409, detail="This wishlist changed. Refresh and try again."
            )
        wishlist.completed_lines = sorted(selected)
    await session.commit()
    return RedirectResponse(url="/wishlists", status_code=303)


@router.post("/{wishlist_id}/delete", response_class=HTMLResponse)
async def delete_wishlist(
    request: Request,
    wishlist_id: int,
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    wishlist = await require_owned_wishlist(session, wishlist_id, user.id, for_update=True)
    # Finished events retain their snapshots even if the original list is deleted.
    await session.execute(
        update(Participant).where(Participant.wishlist_id == wishlist_id).values(wishlist_id=None)
    )
    await session.delete(wishlist)
    await session.commit()
    return RedirectResponse(url="/wishlists", status_code=302)


@router.get("/share/{share_uuid}", response_class=HTMLResponse)
async def share_wishlist(
    request: Request,
    share_uuid: str,
    session: AsyncSession = Depends(get_session),
):
    row = (
        await session.execute(
            select(GlobalWishlist, User).join(User).where(GlobalWishlist.share_uuid == share_uuid)
        )
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Wishlist not found")

    wishlist, owner = row
    return templates.TemplateResponse(
        request,
        "wishlists/share.html",
        get_template_context(
            request,
            wishlist=wishlist,
            owner=owner,
            price=price_label(wishlist),
            items=checklist(pending_content(wishlist)).values(),
        ),
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
