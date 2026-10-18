"""
Learning Engine: aggregates match logs, compares recommended vs player choices,
and tunes heuristic parameters and player profiles.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ai.move_evaluator import MoveEvaluator
from ai.player_model import PlayerStyle
from data.database import Database
from data.mappers import db_row_to_action_record
from game.action import ActionLifecycleState, ActionRecord


class LearningEngine:
    def __init__(self, database: Database, evaluator: Optional[MoveEvaluator] = None):
        self.db = database
        self.evaluator = evaluator or MoveEvaluator()
        self.player_style = PlayerStyle()
        self._load_current_profile()

    def _load_current_profile(self) -> None:
        """Loads existing profile from database if present."""
        prof = self.db.get_player_profile()
        if prof:
            for k, v in prof.items():
                if hasattr(self.player_style, k) and v is not None:
                    setattr(self.player_style, k, v)

    def process_match_completion(
        self, match_id: str, match_result: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Processes recorded actions, recommendations, and outcomes of a completed match.
        Updates player profile in SQLite and returns learning summary comparing profile before and after (Phase 9 & Addendum 3).
        """
        player_profile_before = self.player_style.to_dict()

        raw_actions = self.db.get_match_actions(match_id)
        if not raw_actions:
            return {
                "match_id": match_id,
                "actions_analyzed": 0,
                "player_profile_before": player_profile_before,
                "player_profile_after": player_profile_before,
                "player_profile": player_profile_before,
                "match_result": match_result or "UNKNOWN",
            }

        # Lossless domain conversion via data.mappers
        actions = [db_row_to_action_record(a) for a in raw_actions]

        # Filter ONLY genuine confirmed player actions
        player_actions = [
            a for a in actions
            if a.is_player_action and a.lifecycle_state in (ActionLifecycleState.CONFIRMED, ActionLifecycleState.COMMITTED)
        ]

        # Use evaluator to compute missing action scores
        for a in player_actions:
            if (a.score is None or a.score == 0.0) and a.state_before:
                try:
                    from game.game_state import GameState
                    st = GameState.from_dict(a.state_before) if isinstance(a.state_before, dict) else a.state_before
                    if isinstance(st, GameState):
                        from ai.move_generator import CandidateAction
                        cand = CandidateAction(
                            action_type=a.action,
                            source_cell=a.source_cell,
                            target_cell=a.target_cell,
                            unit_type=a.unit_type,
                            rank=a.rank_before or 1,
                        )
                        a.score = self.evaluator.evaluate(cand, st, player_profile=player_profile_before)[0]
                except Exception:
                    pass

        # Update player profile based strictly on confirmed actions
        self.player_style.update_from_actions(player_actions)
        player_profile_after = self.player_style.to_dict()
        self.db.update_player_profile(player_profile_after)

        # Build training / analysis record
        recs = self.db.get_match_recommendations(match_id)
        comps = self.db.get_shadow_evaluations(match_id)

        # Resolve match result (WIN, LOSS, DRAW, ABANDONED, UNKNOWN) - Phase 24 & 27
        res = match_result
        if res is None and self.db:
            m = self.db.get_match(match_id)
            if m:
                res = m.get("result", "UNKNOWN")
        if res not in ("WIN", "LOSS", "DRAW", "ABANDONED"):
            res = "UNKNOWN"

        vic_val = 1 if res == "WIN" else (0 if res == "LOSS" else None)

        summary = {
            "match_id": match_id,
            "match_result": res,
            "actions_analyzed": len(player_actions),
            "recommendations_count": len(recs),
            "comparisons_count": len(comps),
            "player_profile_before": player_profile_before,
            "player_profile_after": player_profile_after,
            "player_profile": player_profile_after,
        }

        # Store outcome summary in DB (Never default victory to 1 on unknown outcome)
        self.db.log_outcome(match_id, {
            "total_score": sum((a.score or 0.0) for a in player_actions),
            "survival_waves": max((a.wave for a in actions if a.wave is not None), default=0),
            "victory": vic_val,
            "analysis_summary": f"Analyzed {len(player_actions)} confirmed actions. Observed matches: {self.player_style.total_matches_observed}",
        })

        return summary

    def evaluate_decision_difference(
        self, player_action: ActionRecord, recommended_action: str
    ) -> Dict[str, float]:
        """Calculates concordance between AI recommendation and player execution."""
        matched = 1.0 if player_action.action.value == recommended_action else 0.0
        return {"concordance": matched}
