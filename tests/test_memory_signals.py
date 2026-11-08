"""Pure parsing rules for the match signals (wave counter and endless timer).

The live probe that proved these labels is in docs/MEMORY.md; these tests pin
the parser so a translation or a ".02:30" prefix cannot break it silently.
"""

from __future__ import annotations

from memory.signals import MatchSignals, SignalReader, parse_wave_text


def test_wave_counter_reads_number_and_total():
    # Live PVEDungeonWavesView._wavesCountText on build 2026-10.
    assert parse_wave_text("Волна 13/25") == (13, 25)
    assert parse_wave_text("Волна 12/25") == (12, 25)
    assert parse_wave_text("Wave 7/40") == (7, 40)
    # Different spacing / no total.
    assert parse_wave_text("Волна  3 / 25") == (3, 25)
    assert parse_wave_text("Wave 1") == (1, None)
    assert parse_wave_text("") == (None, None)
    assert parse_wave_text(None) == (None, None)


def test_endless_timer_parses_seconds_with_or_without_a_prefix():
    # Live PVEDungeonEndlessWaveView._timeText reads ".02:30" (leading dot).
    assert MatchSignals(time_left="02:30").time_left_sec == 150.0
    assert MatchSignals(time_left=".02:30").time_left_sec == 150.0
    assert MatchSignals(time_left=".00:05").time_left_sec == 5.0
    assert MatchSignals(time_left="1:05").time_left_sec == 65.0
    assert MatchSignals(time_left="").time_left_sec is None
    assert MatchSignals().time_left_sec is None


def test_boss_clock_is_separate_from_the_round_clock():
    # Live PVEDungeonEndlessWaveView: _timeText = ".05:42", _bossTimeText = ".00:05".
    signals = MatchSignals(time_left=".05:42", boss_time=".00:05")
    assert signals.time_left_sec == 342.0
    assert signals.boss_time_sec == 5.0
    assert MatchSignals(boss_time="").boss_time_sec is None


def test_freshness_uses_the_snapshot_stamp():
    import time

    old = MatchSignals(stamp=time.monotonic() - 10.0)
    assert old.fresh(1.5) is False
    assert MatchSignals(stamp=time.monotonic()).fresh(1.5) is True


def test_match_token_is_the_live_screen_address():
    """Readers drop per-match caches when this value changes."""
    reader = SignalReader(None)
    assert reader.match_token == 0

    reader._screen = 0x1234
    assert reader.match_token == 0x1234

    reader.forget()
    assert reader.match_token == 0


def test_cooldown_estimator_calculation():
    from memory.signals import CooldownEstimator

    est = CooldownEstimator(default_cooldown_sec=30.0)
    assert est.update(None, 100.0) is None
    # 100% charge = ready (0.0 sec)
    assert est.update(1.0, 100.0) == 0.0

    # Half charge without prior delta falls back to (1 - 0.5) * 30 = 15.0s
    assert est.update(0.5, 100.0) == 15.0

    # Charge progresses by 0.05 over 1.0 sec => smoothed rate adapts
    cd = est.update(0.55, 101.0)
    assert cd is not None and 5.0 <= cd <= 20.0

    # Ready resets to 0
    assert est.update(0.995, 110.0) == 0.0


def test_opponent_signals_and_cooldown_on_match_signals():
    sig = MatchSignals(
        mana=250,
        opponent_mana=420,
        opponent_hero_charge=0.75,
        opponent_hero_ready=False,
        opponent_hero_cooldown_sec=7.5,
        my_hero_cooldown_sec=0.0,
        hero_ready=True,
    )
    assert sig.mana == 250
    assert sig.opponent_mana == 420
    assert sig.opponent_hero_charge == 0.75
    assert sig.opponent_hero_ready is False
    assert sig.opponent_hero_cooldown_sec == 7.5
    assert sig.my_hero_cooldown_sec == 0.0
    assert sig.hero_ready is True
