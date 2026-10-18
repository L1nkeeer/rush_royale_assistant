"""
Boss Threat Forecaster and Tactical Advisor for Rush Royale.
Provides specialized counters and timing recommendations against meta bosses:
- Tribunal: Half-board rank cut -> bank mana, spam rank 1s, avoid high merges.
- Bedlam: Full-board random reroll -> high burst priority, avoid delicate setups.
- Warlock: Meteor annihilation -> emergency merge/escape targeted tiles.
- Puppeteer: Mana drain and rank reduction -> spend mana on permanent power-ups before wave.
- Gorgon: Stone petrification -> maintain distributed multi-DPS board presence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple

from ai.move_generator import CandidateAction
from game.action import PlayerActionType
from game.game_state import GameState


class BossType(str, Enum):
    TRIBUNAL = "TRIBUNAL"
    BEDLAM = "BEDLAM"
    WARLOCK = "WARLOCK"
    PUPPETEER = "PUPPETEER"
    GORGON = "GORGON"
    TAMER = "TAMER"
    UNKNOWN = "UNKNOWN"


@dataclass
class BossAdvice:
    boss: BossType
    threat_level: float  # 0.0 to 1.0
    recommended_playstyle: str
    action_modifier: float = 0.0
    why_points: List[str] = field(default_factory=list)
    warning_message: Optional[str] = None


class BossAdvisor:
    def __init__(self):
        pass

    def identify_upcoming_boss(self, state: GameState) -> Tuple[BossType, float]:
        """
        Infers boss identity and time-to-arrival from game state text/wave indicators.
        Returns: (BossType, seconds_to_boss).
        """
        # If boss is explicitly indicated in state
        raw_boss = getattr(state, "upcoming_boss", None)
        boss_name = str(raw_boss).upper() if raw_boss else ""
        raw_timer = getattr(state, "boss_timer_sec", None)
        time_sec = float(raw_timer) if isinstance(raw_timer, (int, float)) else 30.0

        for b in BossType:
            if b.value in boss_name:
                return b, float(time_sec)

        ru_map = {
            "ТРИБУНАЛ": BossType.TRIBUNAL,
            "БЕДЛАМ": BossType.BEDLAM,
            "КОЛДУН": BossType.WARLOCK,
            "КУКЛОВОД": BossType.PUPPETEER,
            "ГОРГОНА": BossType.GORGON,
            "УКРОТИТЕЛЬ": BossType.TAMER,
        }
        for ru_key, b_type in ru_map.items():
            if ru_key in boss_name:
                return b_type, float(time_sec)

        # Infer based on wave number heuristics if boss timer is approaching
        raw_wave = getattr(state, "wave_number", None)
        if raw_wave is None:
            raw_wave = getattr(state, "wave", 1)
        wave = int(raw_wave) if isinstance(raw_wave, int) or (isinstance(raw_wave, str) and raw_wave.isdigit()) else 1
        if wave == 1:
            return BossType.TAMER, float(time_sec)
        elif wave == 2:
            return BossType.TRIBUNAL, float(time_sec)
        elif wave == 3:
            return BossType.BEDLAM, float(time_sec)
        elif wave == 4:
            return BossType.WARLOCK, float(time_sec)
        elif wave == 5:
            return BossType.PUPPETEER, float(time_sec)

        return BossType.UNKNOWN, float(time_sec)

    def advise_for_action(
        self,
        action: CandidateAction,
        state: GameState,
        targeted_tiles: Optional[List[str]] = None,
    ) -> BossAdvice:
        """
        Modifies evaluation score and provides warnings tailored to the active/upcoming boss.
        """
        boss, time_left = self.identify_upcoming_boss(state)
        advice = BossAdvice(
            boss=boss,
            threat_level=max(0.1, 1.0 - (time_left / 45.0)),
            recommended_playstyle="Normal",
        )

        is_imminent = time_left <= 15.0  # Boss will cast ability within 15 seconds
        mana = getattr(state, "mana", None) or 0

        # --- 1. TRIBUNAL ---
        if boss == BossType.TRIBUNAL:
            advice.recommended_playstyle = "Bank mana & hold cheap rank 1s as shield"
            if is_imminent:
                if action.action_type == PlayerActionType.MERGE:
                    if action.rank >= 2:
                        # Merging to rank 3+ right before Tribunal is high risk of getting cut
                        advice.action_modifier -= 5.0
                        advice.why_points.append("- caution: Tribunal imminent, avoid creating fragile high-rank units")
                        advice.warning_message = "TRIBUNAL INCOMING: Do NOT merge into high ranks!"
                    else:
                        # Merging rank 1 is fine if board is overflowing
                        advice.action_modifier -= 1.0

                elif action.action_type == PlayerActionType.SUMMON:
                    if state.free_cells_count >= 2 and mana > 300:
                        # Save mana for post-Tribunal recovery
                        advice.action_modifier -= 2.0
                        advice.why_points.append("+ bank mana to rebuild immediately after Tribunal cuts")

                elif action.action_type == PlayerActionType.WAIT:
                    advice.action_modifier += 3.0
                    advice.why_points.append("+ bank mana and wait for Tribunal wave")

        # --- 2. BEDLAM ---
        elif boss == BossType.BEDLAM:
            advice.recommended_playstyle = "Maximize immediate burst DPS before board flip"
            if is_imminent:
                if action.action_type == PlayerActionType.UPGRADE:
                    advice.action_modifier += 3.5
                    advice.why_points.append("+ upgrade weapon power to burst Bedlam before flip")
                elif action.action_type == PlayerActionType.HERO_ABILITY:
                    advice.action_modifier += 4.0
                    advice.why_points.append("+ activate hero burst against Bedlam")

        # --- 3. WARLOCK ---
        elif boss == BossType.WARLOCK:
            advice.recommended_playstyle = "Evacuate meteor targets"
            meteor_targets = targeted_tiles or []
            if action.action_type == PlayerActionType.MERGE:
                if action.source_cell in meteor_targets:
                    # Emergency merge away from targeted meteor tile!
                    advice.action_modifier += 8.0
                    advice.why_points.append("+ SAVES unit from Warlock meteor strike!")
                    advice.warning_message = f"METEOR TARGET {action.source_cell}: Evacuated!"

        # --- 4. PUPPETEER ---
        elif boss == BossType.PUPPETEER:
            advice.recommended_playstyle = "Spend unreserved mana on upgrades to prevent mana steal"
            if is_imminent:
                if action.action_type == PlayerActionType.UPGRADE:
                    advice.action_modifier += 4.0
                    advice.why_points.append("+ invest mana in permanent upgrades before Puppeteer drain")
                elif action.action_type == PlayerActionType.WAIT and mana > 200:
                    advice.action_modifier -= 3.5
                    advice.why_points.append("- Puppeteer will drain unspent mana")

        return advice
