"""
Recommendation Engine for Rush Royale.
Ranks candidate moves, computes confidence scores strictly bounded by AIConfidenceState,
and produces structured explanations (+ board space, + rank improvement, etc.).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction, MoveGenerator
from game.action import PlayerActionType
from game.game_state import GameState


class AIConfidenceState(str, Enum):
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    LEARNING = "LEARNING"
    READY = "READY"


@dataclass
class ActionRecommendation:
    rank_order: int  # 1 (Best), 2, 3
    action_type: PlayerActionType
    unit_type: Optional[str] = None
    source_cell: Optional[str] = None
    target_cell: Optional[str] = None
    rank: int = 1
    reason: str = ""
    why_points: List[str] = field(default_factory=list)
    confidence_pct: int = 25
    confidence_state: AIConfidenceState = AIConfidenceState.INSUFFICIENT_DATA
    score: float = 0.0
    merge_kind: str = "standard"

    @property
    def action_summary(self) -> str:
        if self.action_type == PlayerActionType.MERGE:
            if self.merge_kind == "dryad_upgrade":
                return f"Dryad Upgrade {self.source_cell} -> {self.target_cell}"
            elif self.merge_kind == "harlequin_copy":
                return f"Harlequin Copy {self.source_cell} -> {self.target_cell}"
            elif self.merge_kind == "scrapper_consume":
                eaten = self.target_cell if (self.unit_type or "").strip().lower() == "scrapper" else self.source_cell
                return f"Scrapper Eat {eaten}"
            return f"Merge {self.source_cell} -> {self.target_cell}"
        elif self.action_type == PlayerActionType.SUMMON:
            return "Summon Unit"
        elif self.action_type == PlayerActionType.UPGRADE:
            target = f" {self.unit_type}" if self.unit_type else ""
            return f"Upgrade{target}"
        elif self.action_type == PlayerActionType.HERO_ABILITY:
            return "Activate Hero Ability"
        elif self.action_type == PlayerActionType.WAIT:
            return "Hold Action / Bank Mana"
        return self.action_type.value

    def to_display_string(self) -> str:
        lines = []
        prefix = "BEST MOVE" if self.rank_order == 1 else f"OPTION {self.rank_order}"
        lines.append(f"{prefix}: {self.action_summary}")
        lines.append(f"CONFIDENCE: {self.confidence_pct}% ({self.confidence_state.value})")
        if self.why_points:
            lines.append("WHY:")
            for pt in self.why_points:
                lines.append(f"  {pt}")
        return "\n".join(lines)


class RecommendationEngine:
    def __init__(self):
        self.generator = MoveGenerator()
        self.evaluator = MoveEvaluator()

    def get_top_recommendations(
        self,
        state: GameState,
        confidence_state: AIConfidenceState = AIConfidenceState.INSUFFICIENT_DATA,
        top_n: int = 3,
        player_profile: Optional[Dict[str, Any]] = None,
    ) -> List[ActionRecommendation]:
        candidates = self.generator.generate_all_candidates(state)
        if not candidates:
            return []

        scored: List[Tuple[float, CandidateAction, str, List[str]]] = []
        for cand in candidates:
            score, factors, reason, why_pts = self.evaluator.evaluate(
                cand, state, player_profile=player_profile
            )
            scored.append((score, cand, reason, why_pts))

        # Sort by score descending
        scored.sort(key=lambda x: x[0], reverse=True)

        recommendations: List[ActionRecommendation] = []
        for i, (score, cand, reason, why_pts) in enumerate(scored[:top_n]):
            # STRICT REQUIREMENT: AI CONFIDENCE BOUNDS
            if confidence_state == AIConfidenceState.INSUFFICIENT_DATA:
                conf = min(30, max(15, int(20 + score * 0.5)))
            elif confidence_state == AIConfidenceState.LEARNING:
                conf = min(65, max(40, int(45 + score * 1.5)))
            else:  # READY
                # Score first, then scale by how much the board itself can be
                # trusted.  The old order clamped to >=70 *before* multiplying,
                # so a state detected at 40 % confidence still reported 70 %:
                # the floor swallowed the multiplier.
                base_conf = min(96.0, max(0.0, 75.0 + score * 2.0))
                overall = max(0.0, min(1.0, float(state.overall_confidence or 0.0)))
                # No "assume full trust" fallback: a state whose board
                # confidence is 0 must not produce a 96 % recommendation.
                conf = int(min(96, max(5, round(base_conf * overall))))

            rec = ActionRecommendation(
                rank_order=i + 1,
                action_type=cand.action_type,
                unit_type=cand.unit_type,
                source_cell=cand.source_cell,
                target_cell=cand.target_cell,
                rank=getattr(cand, "rank", 1),
                reason=reason,
                why_points=why_pts,
                confidence_pct=conf,
                confidence_state=confidence_state,
                score=score,
                merge_kind=getattr(cand, "merge_kind", "standard"),
            )
            recommendations.append(rec)

        return recommendations
