import sys
import pytest
from app.telegram_bot import TelegramBotService


def test_telegram_bot_command_parsing():
    actions = []

    def mock_status():
        return "Wave: 5 | Mana: 400"

    def mock_stop():
        actions.append("stop")

    def mock_start():
        actions.append("start")

    def mock_merge():
        actions.append("merge")

    def mock_summon():
        actions.append("summon")

    def mock_archetype(val):
        actions.append(f"deck:{val}")

    bot = TelegramBotService(
        bot_token="test_token",
        chat_id="12345",
        get_status_callback=mock_status,
        stop_farm_callback=mock_stop,
        start_farm_callback=mock_start,
        single_merge_callback=mock_merge,
        single_summon_callback=mock_summon,
        set_deck_archetype_callback=mock_archetype,
    )

    # Test commands
    bot._handle_command("/stop")
    assert "stop" in actions

    bot._handle_command("/resume")
    assert "start" in actions

    bot._handle_command("/merge")
    assert "merge" in actions

    bot._handle_command("/summon")
    assert "summon" in actions

    bot._handle_command("/deck культист")
    assert "deck:CULTIST" in actions

    bot._handle_command("/deck monk")
    assert "deck:MONK" in actions

    bot._handle_command("/deck авто")
    assert "deck:AUTO" in actions
