"""Telegram bot integration for Secret Santa.

This module handles Telegram bot functionality including:
- User linking via /start command
- Event notifications
- Interactive event listing

Messages are sent with HTML formatting and every user-supplied value (names,
titles, wishlists) is escaped, so characters such as "_" or "*" in a wishlist
link can't break message parsing and make Telegram reject the message.
"""

import asyncio
from html import escape
from typing import Optional
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatType, ParseMode
from telegram.error import InvalidToken
from telegram.ext import Application, CallbackContext, CallbackQueryHandler, CommandHandler

from app.core.config import settings
from app.database import AsyncSessionLocal
from app.models import Event, EventStatus, Participant, User

# Global bot application instance; set only once the bot is running.
bot_application: Optional[Application] = None

# Seconds to wait between attempts to reach Telegram during startup.
RETRY_DELAYS = (5, 15, 30, 60, 120, 300)

# Telegram rejects messages over 4096 characters; leave room for the rest of the text.
MAX_WISHLIST_CHARS = 3500


async def _get_linked_user(session: AsyncSession, chat_id: int) -> Optional[User]:
    """Return the user linked to a Telegram chat, if any."""
    result = await session.execute(select(User).where(User.telegram_chat_id == chat_id))
    # A chat can be linked to more than one account; pick one rather than fail.
    return result.scalars().first()


async def start_command(update: Update, context: CallbackContext) -> None:
    """Handle /start command for linking user account.

    Args:
        update: Telegram update object
        context: Callback context
    """
    if not update.message or update.message.chat.type != ChatType.PRIVATE:
        return

    chat_id = update.message.chat_id
    text = update.message.text

    # Extract token from /start <token>
    token = None
    if text and len(text.split()) > 1:
        token = text.split()[1]

    async with AsyncSessionLocal() as session:
        if token:
            # Claim and rotate the token in one write so concurrent requests cannot reuse it.
            name = await session.scalar(
                sql_update(User)
                .where(User.connect_token == token)
                .values(telegram_chat_id=chat_id, connect_token=str(uuid4()))
                .returning(User.name)
            )
            await session.commit()

            if name is not None:
                await update.message.reply_text(
                    f"✅ Successfully linked! Welcome, {name}.\n\n"
                    "Use /myevents to see your events."
                )
            else:
                await update.message.reply_text(
                    "❌ Invalid or already used link. Please use the link from your profile page."
                )
        else:
            # Check if already linked
            user = await _get_linked_user(session, chat_id)

            if user:
                await update.message.reply_text(
                    f"Welcome back, {user.name}!\n\nUse /myevents to see your events."
                )
            else:
                await update.message.reply_text(
                    "👋 Welcome to Secret Santa Bot!\n\n"
                    "To link your account, use the 'Connect Telegram' button "
                    "in your profile and click the link provided."
                )


async def myevents_command(update: Update, context: CallbackContext) -> None:
    """Handle /myevents command to show user's events.

    Args:
        update: Telegram update object
        context: Callback context
    """
    if not update.message or update.message.chat.type != ChatType.PRIVATE:
        return

    chat_id = update.message.chat_id

    async with AsyncSessionLocal() as session:
        # Find user by telegram_chat_id
        user = await _get_linked_user(session, chat_id)

        if not user:
            await update.message.reply_text(
                "❌ Account not linked. Please use /start with your token first."
            )
            return

        # Get events user is participating in
        participants_result = await session.execute(
            select(Participant, Event)
            .join(Event, Participant.event_id == Event.id)
            .where(Participant.user_id == user.id)
            .order_by(Event.created_at.desc())
        )
        events_data = participants_result.all()

        if not events_data:
            await update.message.reply_text("You're not participating in any events yet.")
            return

        # Create inline keyboard with event buttons
        keyboard = []
        for participant, event in events_data:
            keyboard.append(
                [
                    InlineKeyboardButton(
                        f"{event.title} ({event.status})", callback_data=f"event_{event.id}"
                    )
                ]
            )

        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "📋 Your Events:\n\nSelect an event to view details:",
            reply_markup=reply_markup,
        )


async def event_callback(update: Update, context: CallbackContext) -> None:
    """Handle event button callback.

    Args:
        update: Telegram update object
        context: Callback context
    """
    query = update.callback_query
    if not query:
        return

    await query.answer()

    try:
        event_id = int(query.data.split("_", 1)[1])
    except (AttributeError, IndexError, ValueError):
        return
    chat_id = query.message.chat_id if query.message else None

    if not chat_id:
        return

    async with AsyncSessionLocal() as session:
        user = await _get_linked_user(session, chat_id)
        if not user:
            await query.edit_message_text(
                "❌ Account not linked. Please use /start with your token first."
            )
            return

        # Get event
        result = await session.execute(select(Event).where(Event.id == event_id))
        event = result.scalar_one_or_none()

        # Callback data can be forged, so only show events the user belongs to.
        participant = None
        if event:
            participant_result = await session.execute(
                select(Participant).where(
                    Participant.event_id == event.id,
                    Participant.user_id == user.id,
                )
            )
            participant = participant_result.scalar_one_or_none()

        if not event or (not participant and event.creator_id != user.id):
            await query.edit_message_text("❌ Event not found.")
            return

        # Get participants
        participants_result = await session.execute(
            select(Participant, User)
            .join(User, Participant.user_id == User.id)
            .where(Participant.event_id == event.id)
            .order_by(Participant.joined_at)
        )
        participants_data = participants_result.all()

        # Build message
        message = f"🎅 <b>{escape(event.title)}</b>\n\n"
        message += f"Status: {event.status}\n"
        message += f"Budget: ${event.budget:.2f}\n"
        message += f"Participants: {len(participants_data)}/{event.target_count}\n\n"

        if participants_data:
            message += "<b>Participants:</b>\n"
            for _, p_user in participants_data:
                marker = "👤" if p_user.id == user.id else "•"
                message += f"{marker} {escape(p_user.name)}\n"

        # Show santa target if matched
        if event.status == EventStatus.MATCHED and participant and participant.santa_for_user_id:
            target_result = await session.execute(
                select(User).where(User.id == participant.santa_for_user_id)
            )
            target = target_result.scalar_one_or_none()

            if target:
                message += f"\n🎁 <b>Your Santa Target:</b> {escape(target.name)}"

        await query.edit_message_text(message, parse_mode=ParseMode.HTML)


async def send_event_notification(
    event_id: int,
    session: AsyncSession,
    notification_type: str,
    participant_name: str,
) -> None:
    """Send notification to event creator when someone joins or leaves.

    Args:
        event_id: Event ID
        session: Database session
        notification_type: Type of notification ("join" or "leave")
        participant_name: Name of the participant who joined/left
    """
    if not bot_application:
        print("Bot not initialized. Skipping notifications.")
        return

    # Get event with creator
    result = await session.execute(
        select(Event, User).join(User, Event.creator_id == User.id).where(Event.id == event_id)
    )
    row = result.first()

    if not row:
        return

    event, creator = row

    # Check if creator has Telegram linked
    # Older links might point at a group. Private Telegram chat IDs are positive.
    if (creator.telegram_chat_id or 0) <= 0:
        return

    # Get current participant count
    participants_result = await session.execute(
        select(Participant).where(Participant.event_id == event_id)
    )
    participant_count = len(list(participants_result.scalars().all()))

    # Build message
    if notification_type == "join":
        emoji = "✅"
        action = "joined"
    elif notification_type == "leave":
        emoji = "👋"
        action = "left"
    else:
        return

    message = (
        f"{emoji} <b>Event Update</b>\n\n"
        f"<b>{escape(participant_name)}</b> {action} your event:\n"
        f"<b>{escape(event.title)}</b>\n\n"
        f"Participants: {participant_count}/{event.target_count}"
    )

    try:
        await bot_application.bot.send_message(
            chat_id=creator.telegram_chat_id,
            text=message,
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        # Log error but don't fail
        print(f"Error sending event notification ({type(e).__name__}).")


def format_match_message(target_name: str, wishlist_text: str) -> str:
    """Build the HTML match notification for a Santa.

    Args:
        target_name: Name of the person the Santa gives a gift to
        wishlist_text: That person's wishlist for the event

    Returns:
        str: Message text, safe to send with HTML parse mode
    """
    if len(wishlist_text) > MAX_WISHLIST_CHARS:
        wishlist_text = (
            wishlist_text[:MAX_WISHLIST_CHARS].rstrip()
            + "\n… (shortened; see the full wishlist on the event page)"
        )
    return (
        f"🎅 <b>Match Alert!</b>\n\n"
        f"You are the Santa for <b>{escape(target_name)}</b>!\n\n"
        f"<b>Their Wishlist:</b>\n{escape(wishlist_text)}"
    )


async def send_match_notifications(event_id: int, session: AsyncSession) -> None:
    """Send match notifications to all participants.

    Args:
        event_id: Event ID
        session: Database session
    """
    if not bot_application:
        print("Bot not initialized. Skipping notifications.")
        return

    # Get event
    result = await session.execute(select(Event).where(Event.id == event_id))
    event = result.scalar_one_or_none()

    if not event:
        return

    # Get all participants
    participants_result = await session.execute(
        select(Participant).where(Participant.event_id == event_id)
    )
    participants = participants_result.scalars().all()

    for participant in participants:
        if not participant.santa_for_user_id:
            continue

        # Get user
        user_result = await session.execute(select(User).where(User.id == participant.user_id))
        user = user_result.scalar_one_or_none()

        if not user or (user.telegram_chat_id or 0) <= 0:
            continue

        # Get target user
        target_result = await session.execute(
            select(User).where(User.id == participant.santa_for_user_id)
        )
        target = target_result.scalar_one_or_none()

        if not target:
            continue

        # Get target's participant record for wishlist
        target_participant_result = await session.execute(
            select(Participant).where(
                Participant.event_id == event_id,
                Participant.user_id == target.id,
            )
        )
        target_participant = target_participant_result.scalar_one_or_none()

        wishlist_text = "No wishlist provided."
        if target_participant and target_participant.wishlist_text:
            wishlist_text = target_participant.wishlist_text
            if target_participant.wishlist_items:
                wishlist_text = "\n".join(
                    f"• {item['name']} — {item['url']}" if item["url"] else f"• {item['name']}"
                    for item in target_participant.wishlist_items
                )
            if target_participant.wishlist_info:
                wishlist_text = f"Additional info: {target_participant.wishlist_info}\n\n{wishlist_text}"

        try:
            await bot_application.bot.send_message(
                chat_id=user.telegram_chat_id,
                text=format_match_message(target.name, wishlist_text),
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            # Log error in production
            print(f"Error sending match notification ({type(e).__name__}).")


def build_application(token: str) -> Application:
    """Create the bot application and register its handlers.

    Args:
        token: Telegram bot token

    Returns:
        Application: Bot application, not yet connected to Telegram
    """
    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("myevents", myevents_command))
    application.add_handler(CallbackQueryHandler(event_callback, pattern="^event_"))
    return application


async def _shutdown_application(application: Application) -> None:
    """Stop and release a bot application in whatever state it is in."""
    if application.updater and application.updater.running:
        await application.updater.stop()
    if application.running:
        await application.stop()
    await application.shutdown()


async def start_bot() -> None:
    """Connect the bot to Telegram and start polling.

    Runs as a background task. If Telegram can't be reached (for example the
    network is not up yet after a reboot), it keeps retrying with a growing
    delay instead of giving up, and the web app keeps working meanwhile.
    """
    global bot_application

    if not settings.telegram_bot_token:
        print("Telegram bot token not configured. Bot disabled.")
        return

    try:
        application = build_application(settings.telegram_bot_token)
    except Exception as e:
        print(f"Error initializing Telegram bot ({type(e).__name__}).")
        return

    attempt = 0
    try:
        while True:
            try:
                # Each step can be retried: completed steps are skipped.
                await application.initialize()
                if not application.running:
                    await application.start()
                if application.updater and not application.updater.running:
                    await application.updater.start_polling()
            except InvalidToken:
                # Don't print the exception: its message contains the token.
                print("Error: Telegram rejected TELEGRAM_BOT_TOKEN. Bot disabled.")
                await _shutdown_application(application)
                return
            except Exception as e:
                delay = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
                attempt += 1
                print(
                    f"Could not start Telegram bot ({type(e).__name__}). "
                    f"Retrying in {delay}s."
                )
                await asyncio.sleep(delay)
                continue

            bot_application = application
            print("Telegram bot started successfully.")
            return
    except asyncio.CancelledError:
        # App is shutting down before the bot finished starting.
        try:
            await _shutdown_application(application)
        except Exception:
            pass
        raise


async def stop_bot() -> None:
    """Stop the bot."""
    global bot_application

    application = bot_application
    bot_application = None
    if application:
        await _shutdown_application(application)
