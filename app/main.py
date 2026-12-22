"""FastAPI application entry point.

This module sets up the FastAPI application with Google OAuth authentication,
database initialization, and route handlers.
"""

import asyncio
import warnings
from contextlib import asynccontextmanager
from typing import Optional

import authlib.deprecate  # noqa: F401 (installs Authlib's warning filter first)
from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.sessions import SessionMiddleware

from app.bot import start_bot, stop_bot
from app.core.config import settings
from app.core.security import check_csrf, require_csrf, session_csrf_token
from app.database import get_session, init_db
from app.help_content import GUIDES, HELP_TOPICS
from app.models import User
from app.routers import events, profile, wishlists
from app.utils_templates import get_template_context

# Authlib warns at import that plain httpx is deprecated in favour of httpx2.
# Nothing to act on yet (python-telegram-bot still needs httpx), so keep it
# out of the container log. This filter must come after the import of
# authlib.deprecate above, which would otherwise override it.
warnings.filterwarnings("ignore", message="The httpx module is deprecated")
from authlib.integrations.starlette_client import OAuth  # noqa: E402

# Initialize templates
templates = Jinja2Templates(directory="templates")

# OAuth configuration
oauth = OAuth()
oauth.register(
    name="google",
    client_id=settings.google_client_id or "",
    client_secret=settings.google_client_secret or "",
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for startup and shutdown.

    Args:
        app: FastAPI application instance
    """
    # Startup: Initialize database
    await init_db()

    # Start the Telegram bot in the background, so a slow or unreachable
    # Telegram API never delays or blocks the web server.
    bot_task = asyncio.create_task(start_bot())

    yield

    # Shutdown: stop the bot, including one that is still retrying to connect
    bot_task.cancel()
    try:
        await bot_task
    except asyncio.CancelledError:
        pass
    except Exception as e:
        print(f"Telegram bot task failed ({type(e).__name__}).")
    try:
        await stop_bot()
    except Exception as e:
        print(f"Error stopping bot ({type(e).__name__}).")


# Create FastAPI app
app = FastAPI(
    title="Secret Santa",
    description="Self-hosted Secret Santa gift exchange organizer",
    lifespan=lifespan,
)

# Add session middleware for OAuth with proper cookie settings
# Configure cookies for OAuth CSRF protection
cookie_kwargs = {
    "secret_key": settings.secret_key,
    "same_site": settings.cookie_same_site,
    "https_only": settings.cookie_secure,
}
if settings.cookie_domain:
    cookie_kwargs["domain"] = settings.cookie_domain

app.add_middleware(SessionMiddleware, **cookie_kwargs)


@app.middleware("http")
async def browser_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' https: data:; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
    return response


app.mount("/static", StaticFiles(directory="static"), name="static")

# Register routers
app.include_router(wishlists.router)
app.include_router(profile.router)
app.include_router(events.router)


async def get_current_user(
    request: Request, session: AsyncSession = Depends(get_session)
) -> Optional[User]:
    """Get current authenticated user from session.

    Args:
        request: FastAPI request object
        session: Database session

    Returns:
        Optional[User]: Current user or None if not authenticated
    """
    user_id = request.session.get("user_id")
    if not user_id:
        return None

    from sqlalchemy import select

    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


@app.get("/", response_class=HTMLResponse)
async def root(
    request: Request, session: AsyncSession = Depends(get_session)
):
    """Root route - redirects to login or dashboard.

    Args:
        request: FastAPI request object
        session: Database session

    Returns:
        HTMLResponse: Redirect response
    """
    user = await get_current_user(request, session)
    if user:
        return RedirectResponse(url="/dashboard", status_code=302)
    return RedirectResponse(url="/login", status_code=302)


@app.get("/health", include_in_schema=False)
async def health() -> JSONResponse:
    """Liveness check used by the Docker HEALTHCHECK.

    Returns:
        JSONResponse: {"status": "ok"} once the server accepts requests
    """
    return JSONResponse({"status": "ok"})


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    """Login page route.

    Args:
        request: FastAPI request object

    Returns:
        HTMLResponse: Login page template
    """
    return templates.TemplateResponse(request, "login.html", get_template_context(request))


@app.get("/help", response_class=HTMLResponse)
async def help_page(
    request: Request, lang: str = "en", user: Optional[User] = Depends(get_current_user)
):
    lang = "uk" if lang == "ua" else lang
    lang = lang if lang in GUIDES else "en"
    return templates.TemplateResponse(
        request,
        "help.html",
        get_template_context(request, user=user, lang=lang, guide=GUIDES[lang], topics=HELP_TOPICS),
    )


@app.get("/auth/google")
async def google_auth(request: Request):
    """Initiate Google OAuth flow.

    Args:
        request: FastAPI request object

    Returns:
        RedirectResponse: Redirect to Google OAuth
    """
    # Use configured redirect URI if provided, otherwise auto-detect from request
    if settings.google_redirect_uri:
        redirect_uri = settings.google_redirect_uri
    else:
        redirect_uri = str(request.url_for("google_auth_callback"))
    
    return await oauth.google.authorize_redirect(request, redirect_uri)


@app.get("/auth/google/callback", name="google_auth_callback")
async def google_auth_callback(
    request: Request, session: AsyncSession = Depends(get_session)
):
    """Handle Google OAuth callback.

    Args:
        request: FastAPI request object
        session: Database session

    Returns:
        RedirectResponse: Redirect to dashboard or login
    """
    try:
        token = await oauth.google.authorize_access_token(request)
        
        # Fetch user info from Google's userinfo endpoint
        # Authlib may include userinfo in token response, but we fetch it explicitly to be sure
        user_info = token.get("userinfo")
        if not user_info:
            # Fetch user info using the access token
            import httpx
            access_token = token.get("access_token")
            if not access_token:
                print("Google OAuth response is missing its access token.")
                return RedirectResponse(url="/login?error=auth_failed", status_code=302)
            
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    "https://openidconnect.googleapis.com/v1/userinfo",
                    headers={"Authorization": f"Bearer {access_token}"}
                )
                if resp.status_code == 200:
                    user_info = resp.json()
                else:
                    print(f"Failed to fetch user info: Status {resp.status_code}")
                    return RedirectResponse(url="/login?error=auth_failed", status_code=302)

        google_id = user_info.get("sub") or user_info.get("id")
        email = user_info.get("email")
        name = user_info.get("name", "")
        avatar = user_info.get("picture")

        if not google_id or not email or user_info.get("email_verified") is not True:
            print("Google OAuth user info is missing a verified email or user ID.")
            return RedirectResponse(url="/login?error=invalid_user", status_code=302)

        # Check if user exists
        from sqlalchemy import select

        result = await session.execute(
            select(User).where(User.google_id == google_id)
        )
        user = result.scalar_one_or_none()

        if not user:
            # Create new user
            user = User(
                google_id=google_id,
                email=email,
                name=name,
                avatar=avatar,
                onboarding_pending=True,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
        else:
            # Update existing user info (name and avatar may change)
            user.name = name
            if avatar:
                user.avatar = avatar
            session.add(user)
            await session.commit()
            await session.refresh(user)

        # Rotate session-specific data on login.
        request.session.clear()
        request.session["user_id"] = user.id
        session_csrf_token(request)

        return RedirectResponse(url="/dashboard", status_code=302)

    except Exception as e:
        print(f"OAuth callback failed ({type(e).__name__}).")
        return RedirectResponse(url="/login?error=auth_failed", status_code=302)


@app.get("/logout", response_class=HTMLResponse)
async def confirm_logout(request: Request):
    """Recover from older logout links or a tab with a stale token."""
    if not request.session.get("user_id"):
        return RedirectResponse(url="/login", status_code=303)
    return templates.TemplateResponse(
        request,
        "confirm_logout.html",
        get_template_context(request, csrf_token=session_csrf_token(request)),
    )


@app.post("/logout")
async def logout(request: Request, csrf_valid: bool = Depends(check_csrf)):
    if not request.session.get("user_id"):
        return RedirectResponse(url="/login", status_code=303)
    if not csrf_valid:
        return RedirectResponse(url="/logout", status_code=303)
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@app.post("/onboarding/dismiss", dependencies=[Depends(require_csrf)])
async def dismiss_onboarding(
    destination: str = Form("dashboard"),
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    if user.onboarding_pending:
        user.onboarding_pending = False
        await session.commit()
    return RedirectResponse(url="/help" if destination == "help" else "/dashboard", status_code=303)


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    user: Optional[User] = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Dashboard route showing user's wishlists and events.

    Args:
        request: FastAPI request object
        user: Current authenticated user
        session: Database session

    Returns:
        HTMLResponse: Dashboard page or redirect to login
    """
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    from sqlalchemy import select

    from app.models import Event, GlobalWishlist, Participant
    from app.services.wishlists import active_wishlist_ids, price_label

    # Get user's wishlists
    wishlists_result = await session.execute(
        select(GlobalWishlist, GlobalWishlist.id.in_(active_wishlist_ids()).label("locked"))
        .where(GlobalWishlist.user_id == user.id)
        .order_by(GlobalWishlist.created_at.desc())
        .limit(5)
    )
    wishlists = wishlists_result.all()

    # Get events created by user
    events_created_result = await session.execute(
        select(Event)
        .where(Event.creator_id == user.id)
        .order_by(Event.created_at.desc())
        .limit(5)
    )
    events_created = events_created_result.scalars().all()

    # Get events user is participating in
    participants_result = await session.execute(
        select(Participant)
        .where(Participant.user_id == user.id)
        .order_by(Participant.joined_at.desc())
        .limit(5)
    )
    participants = participants_result.scalars().all()
    event_ids = [p.event_id for p in participants]
    events_joined = []
    if event_ids:
        events_joined_result = await session.execute(
            select(Event).where(Event.id.in_(event_ids))
        )
        events_joined = events_joined_result.scalars().all()

    return templates.TemplateResponse(
        request, "dashboard.html",
        get_template_context(
            request,
            user=user,
            wishlists=wishlists,
            wishlist_price=price_label,
            events_created=events_created,
            events_joined=events_joined,
        ),
    )

