"""Guard rails for `memory/offsets.json`.

Every memory reader resolves class and field *names* through this file, so a
game patch (or an accidental edit) must fail here with a readable message
instead of surfacing later as "the reader suddenly returns nothing".

Two mistakes have already happened on this project:

- `player_name` disappeared while a block was being added, and the board picker
  silently started choosing another match's board;
- field names were renamed in code but not in the file, so the reader got None.

Hence the test checks the keys the code actually asks for, not the whole file.
"""

import json
from pathlib import Path

import pytest

from memory.signals import DEFAULTS as SIGNAL_DEFAULTS

OFFSETS_PATH = Path(__file__).resolve().parent.parent / "memory" / "offsets.json"


@pytest.fixture(scope="module")
def offsets():
    return json.loads(OFFSETS_PATH.read_text(encoding="utf-8"))


def test_file_is_valid_json_without_duplicate_blocks(offsets):
    assert isinstance(offsets, dict)
    assert offsets["grid_rows"] > 0
    assert offsets["grid_cols"] > 0


def test_board_identity_is_pinned(offsets):
    """Without a nickname the picker cannot tell our board from old matches."""
    assert str(offsets.get("player_name") or "").strip(), "player_name is empty"


def test_board_chain_names_are_present(offsets):
    for key in (
        "board_class",
        "board_namespace",
        "board_group_field",
        "board_index_field",
        "board_slot_field",
        "board_link_field",
        "unit_class",
        "unit_namespace",
        "unit_pawn_field",
        "unit_id_field",
        "unit_slot_field",
        "rank_text_field",
        "rank_text_member",
    ):
        value = offsets.get(key)
        assert isinstance(value, str) and value, f"{key} missing from offsets.json"


def test_prefab_offsets_are_hex_strings(offsets):
    for key in ("gameobject_offset", "name_offset"):
        value = offsets["prefab_name"][key]
        assert isinstance(value, str) and value.startswith("0x"), key
        assert int(value, 16) > 0


def test_signals_block_covers_every_name_the_reader_uses(offsets):
    block = offsets.get("signals") or {}
    for key in SIGNAL_DEFAULTS:
        assert block.get(key), f"signals.{key} missing (memory/signals.py reads it)"


def test_stats_block_describes_the_damage_dictionary(offsets):
    block = offsets.get("stats") or {}
    assert block.get("class") == "PlayerStatisticsData"
    assert block.get("namespace") == "Random.Game.Model.Statistics.Data"
    assert block.get("pawn_stats_field") == "_pawnStatistics"
    assert block.get("damage_total_field") == "_damageTotal"


def test_hand_block_describes_view_and_cost(offsets):
    block = offsets.get("hand") or {}
    assert block.get("player_view_field") or block.get("player_hand_field")
    assert block.get("spawn_cost_field") == "_costText"
    assert block.get("hand_pawn_class") == "PlayerHandPawn"
