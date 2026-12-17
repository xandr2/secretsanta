"""Tests for application settings."""

from app.core.config import Settings


def test_unknown_env_file_keys_are_ignored(tmp_path):
    """Extra variables in .env must not stop the app from starting."""
    env_file = tmp_path / ".env"
    env_file.write_text("TELEGRAM_BOT_USERNAME=santa_bot\nNOT_A_SETTING=1\n")

    settings = Settings(_env_file=env_file)
    assert settings.telegram_bot_username == "santa_bot"
