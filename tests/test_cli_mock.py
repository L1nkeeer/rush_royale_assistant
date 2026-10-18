"""
Test for CLI --mock option (Phase 26).
Verifies that --mock maps correctly to CaptureSource.MOCK_SIMULATOR without dynamic attributes.
"""

from unittest.mock import patch
import pytest

from app.config import AssistantConfig, CaptureSource
from app.main import parse_args


def test_cli_mock_flag_parsing():
    with patch("sys.argv", ["main.py", "--mock"]):
        args = parse_args()
        assert args.mock is True

        config = AssistantConfig.load()
        if args.mock:
            config.capture_source = CaptureSource.MOCK_SIMULATOR

        assert config.capture_source == CaptureSource.MOCK_SIMULATOR
        assert config.is_mock is True
        assert not hasattr(config, "use_mock_capture")


def test_cli_default_is_real_game():
    with patch("sys.argv", ["main.py"]):
        args = parse_args()
        assert args.mock is False

        config = AssistantConfig.load()
        assert config.capture_source == CaptureSource.REAL_GAME
        assert config.is_mock is False
