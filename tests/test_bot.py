"""Tests for the Telegram bot (no network access).

The bot handlers are called with small stand-ins for Telegram's Update
objects, and the Telegram Application is replaced by a fake.
"""

from types import SimpleNamespace

import pytest
from telegram.error import InvalidToken, NetworkError

from app import bot
from app.models import Event, Participant, User
from tests.conftest import TestSessionLocal


def test_match_message_escapes_user_text():
    """Names and wishlists can't break Telegram's message formatting."""
    message = bot.format_match_message("<Bob & Alice>", "Lego_Set *big* <script>")
    assert "&lt;Bob &amp; Alice&gt;" in message
    assert "Lego_Set *big* &lt;script&gt;" in message
    assert "<script>" not in message


def test_match_message_shortens_long_wishlists():
    """Telegram rejects messages over 4096 characters."""
    message = bot.format_match_message("Bob", "x" * 10_000)
    assert len(message) < 4096
    assert "shortened" in message


class FakeUpdater:
    """Stand-in for telegram.ext.Updater."""

    def __init__(self):
        self.running = False

    async def start_polling(self):
        self.running = True

    async def stop(self):
        self.running = False


class FakeApplication:
    """Stand-in for telegram.ext.Application whose initialize() can fail."""

    def __init__(self, failures):
        self.failures = list(failures)
        self.init_calls = 0
        self.running = False
        self.updater = FakeUpdater()
        self.shut_down = False

    async def initialize(self):
        self.init_calls += 1
        if self.failures:
            raise self.failures.pop(0)

    async def start(self):
        self.running = True

    async def stop(self):
        self.running = False

    async def shutdown(self):
        self.shut_down = True


@pytest.fixture
def fake_telegram(monkeypatch):
    """Replace the Telegram application with a fake that fails as told."""

    def install(failures):
        application = FakeApplication(failures)
        monkeypatch.setattr(bot.settings, "telegram_bot_token", "123:fake-token")
        monkeypatch.setattr(bot, "build_application", lambda token: application)
        monkeypatch.setattr(bot, "RETRY_DELAYS", (0,))
        monkeypatch.setattr(bot, "bot_application", None)
        return application

    return install


@pytest.mark.asyncio
async def test_start_bot_retries_until_telegram_is_reachable(fake_telegram):
    """A network outage at startup delays the bot instead of disabling it."""
    application = fake_telegram([NetworkError("no route to host"), NetworkError("timed out")])

    await bot.start_bot()
    assert application.init_calls == 3
    assert application.running and application.updater.running
    assert bot.bot_application is application

    await bot.stop_bot()
    assert bot.bot_application is None
    assert application.shut_down
    assert not application.running and not application.updater.running


@pytest.mark.asyncio
async def test_start_bot_gives_up_on_rejected_token(fake_telegram, capsys):
    """A bad token is reported once, without printing the token itself."""
    application = fake_telegram([InvalidToken("The token `123:fake-token` was rejected.")])

    await bot.start_bot()
    assert bot.bot_application is None
    assert application.shut_down
    output = capsys.readouterr().out
    assert "rejected" in output
    assert "fake-token" not in output


@pytest.mark.asyncio
async def test_link_token_works_only_once(db_session, test_user: User, monkeypatch):
    """/start <token> links the account, and the same link can't be reused."""
    monkeypatch.setattr(bot, "AsyncSessionLocal", TestSessionLocal)
    token = test_user.connect_token
    replies = []

    async def reply_text(text, **kwargs):
        replies.append(text)

    group = SimpleNamespace(
        chat=SimpleNamespace(type="group"), chat_id=-777, text=f"/start {token}",
        reply_text=reply_text,
    )
    await bot.start_command(SimpleNamespace(message=group), None)
    assert not replies
    await db_session.refresh(test_user)
    assert test_user.telegram_chat_id is None
    assert test_user.connect_token == token

    private = SimpleNamespace(type="private")
    first = SimpleNamespace(chat=private, chat_id=777, text=f"/start {token}", reply_text=reply_text)
    await bot.start_command(SimpleNamespace(message=first), None)
    assert replies[-1].startswith("✅")
    await db_session.refresh(test_user)
    assert test_user.telegram_chat_id == 777
    assert test_user.connect_token != token

    second = SimpleNamespace(chat=private, chat_id=888, text=f"/start {token}", reply_text=reply_text)
    await bot.start_command(SimpleNamespace(message=second), None)
    assert replies[-1].startswith("❌")
    await db_session.refresh(test_user)
    assert test_user.telegram_chat_id == 777


@pytest.mark.asyncio
async def test_event_details_only_for_members(
    db_session, test_user: User, other_user: User, monkeypatch
):
    """Forged button data can't reveal events the user doesn't belong to."""
    monkeypatch.setattr(bot, "AsyncSessionLocal", TestSessionLocal)
    event = Event(code="ABC-123", title="Family_Santa", budget=20.0, target_count=3, creator_id=test_user.id)
    other_user.telegram_chat_id = 555
    db_session.add_all([event, other_user])
    await db_session.commit()

    edits = []

    async def answer():
        pass

    async def edit_message_text(text, **kwargs):
        edits.append(text)

    query = SimpleNamespace(
        data=f"event_{event.id}",
        message=SimpleNamespace(chat_id=555, chat=SimpleNamespace(type="private")),
        answer=answer,
        edit_message_text=edit_message_text,
    )
    update = SimpleNamespace(callback_query=query)

    await bot.event_callback(update, None)
    assert edits == ["❌ Event not found."]

    db_session.add(Participant(user_id=other_user.id, event_id=event.id, wishlist_text="Socks"))
    await db_session.commit()
    await bot.event_callback(update, None)
    assert "Family_Santa" in edits[-1]
    assert "Other User" in edits[-1]
    assert "Status: OPEN" in edits[-1]
