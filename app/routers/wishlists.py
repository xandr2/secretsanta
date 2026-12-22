"""Owner checklist and public wishlist routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_csrf
from app.database import get_session
from app.models import GlobalWishlist, Participant, User
from app.services.wishlists import (
    NUMBERED_ITEM,
    active_wishlist_ids,
    apply_item_action,
    carry_completed_lines,
    checklist,
    checklist_revision,
    get_owned_wishlist,
    item_rows,
    numbered_content,
    parse_item_rows,
    parse_price_range,
    pending_items,
    price_label,
    wishlist_items,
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
            "items": list(wishlist_items(wishlist).values()) if wishlist else [],
            "additional_info": wishlist.additional_info if wishlist else "",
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


def read_wishlist_form(
    title: Annotated[str, Form()] = "",
    price_min: Annotated[str, Form()] = "",
    price_max: Annotated[str, Form()] = "",
    additional_info: Annotated[str | None, Form()] = None,
    content: Annotated[str, Form()] = "",
    item_name: Annotated[list[str] | None, Form()] = None,
    item_url: Annotated[list[str] | None, Form()] = None,
    item_action: Annotated[str, Form()] = "",
) -> dict:
    has_rows = item_name is not None or item_url is not None
    return {
        "title": title,
        "price_min": price_min,
        "price_max": price_max,
        "additional_info": additional_info,
        "content": content,
        "has_rows": has_rows,
        "item_action": item_action,
        "items": (
            item_rows(item_name, item_url) if has_rows
            else [{"name": name, "url": ""} for name in checklist(content).values()]
        ),
    }


def wishlist_fields(form: dict, wishlist: GlobalWishlist | None = None) -> dict:
    title = form["title"].strip()
    if not title:
        raise ValueError("Enter a wishlist title.")
    lower, upper = parse_price_range(form["price_min"], form["price_max"])
    content = form["content"]
    links = wishlist.item_links if wishlist and content == wishlist.content else {}
    if form["has_rows"]:
        items = parse_item_rows(form["items"])
        content = numbered_content(items)
        links = {str(index): item["url"] for index, item in enumerate(items) if item["url"]}
    info = form["additional_info"]
    return {
        "title": title,
        "content": content,
        "item_links": links,
        "additional_info": (
            (info or "").strip() if form["has_rows"] or info is not None
            else (wishlist.additional_info if wishlist else "")
        ),
        "price_min_cents": lower,
        "price_max_cents": upper,
    }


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
            "checklist": wishlist_items(wishlist),
            "price": price_label(wishlist),
            "revision": checklist_revision(wishlist),
        }
        for wishlist, locked in rows
    ]
    return templates.TemplateResponse(
        request,
        "wishlists/list.html",
        get_template_context(request, user=user, wishlists=wishlists),
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/create", response_class=HTMLResponse)
async def create_wishlist_form(request: Request, user: User | None = Depends(get_current_user)):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return wishlist_form(request, user)


@router.post("/create", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
async def create_wishlist(
    request: Request,
    form: Annotated[dict, Depends(read_wishlist_form)],
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if form["item_action"]:
        form["items"] = apply_item_action(form["items"], form["item_action"])
        return wishlist_form(request, user, form=form)
    try:
        fields = wishlist_fields(form)
    except ValueError as error:
        return wishlist_form(request, user, form=form, error=str(error))

    session.add(GlobalWishlist(user_id=user.id, **fields))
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


@router.post("/{wishlist_id}/edit", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
async def update_wishlist(
    request: Request,
    wishlist_id: int,
    form: Annotated[dict, Depends(read_wishlist_form)],
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    wishlist = await require_owned_wishlist(session, wishlist_id, user.id, for_update=True)
    if form["item_action"]:
        form["items"] = apply_item_action(form["items"], form["item_action"])
        return wishlist_form(request, user, wishlist=wishlist, form=form)
    try:
        fields = wishlist_fields(form, wishlist)
    except ValueError as error:
        return wishlist_form(request, user, wishlist=wishlist, form=form, error=str(error))

    if wishlist.content != fields["content"]:
        wishlist.completed_lines = carry_completed_lines(wishlist, fields["content"])
    wishlist.sqlmodel_update(fields)
    await session.commit()
    return RedirectResponse(url="/wishlists", status_code=302)


@router.post("/{wishlist_id}/checklist", dependencies=[Depends(require_csrf)])
async def update_checklist(
    request: Request,
    wishlist_id: int,
    revision: Annotated[str, Form()],
    completed_lines: Annotated[list[int] | None, Form()] = None,
    user: User | None = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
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


@router.post("/{wishlist_id}/delete", response_class=HTMLResponse, dependencies=[Depends(require_csrf)])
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
            items=pending_items(wishlist),
        ),
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
