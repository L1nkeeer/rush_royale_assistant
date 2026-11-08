"""
Shadow AI Engine for Rush Royale.
Runs in parallel with the player's real game:
1. Determines AIConfidenceState based on real recorded data.
2. Computes AI's recommended Top-3 actions with structured explanations.
3. Compares player's real move against AI's recommendation and logs learning metrics.

Design notes:
- Validation (_validate_state) and recommendation (_compute) are PURE: they never
  write to `self`, so on_player_action can evaluate a historical "before" state
  without clobbering the live recommendations shown in the UI.  Everything they
  need from the database is passed in by the caller.
- All mutable shared state is guarded by an RLock. Heavy computation runs
  OUTSIDE the lock; only the final commit happens inside it.
- DB reads (profile / learning counts) are cached with a short TTL.  Once a
  value has been loaded, an expired TTL triggers a BACKGROUND refresh: the
  caller immediately gets the previous value instead of paying for a JOIN on
  the capture/AI thread every few seconds.  The very first read still blocks,
  because there is nothing to fall back to.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field, is_dataclass
from enum import Enum
from typing import Any, Deque, Dict, List, NamedTuple, Optional, Tuple

from ai.move_evaluator import MoveEvaluator
from ai.move_generator import CandidateAction
from ai import merge_policy
from ai.recommendation_engine import (
    ActionRecommendation,
    AIConfidenceState,
    RecommendationEngine,
)
from data.database import Database
from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState

logger = logging.getLogger("ShadowAI")

# ---- Tunable constants ------------------------------------------------------
MIN_ACTIONS_FOR_LEARNING = 50
MIN_MATCHES_FOR_LEARNING = 3
ACTIONS_FOR_READY = 300
MIN_UNIT_QUALITY = 0.50
MAX_RECENT_COMPARISONS = 50
DB_CACHE_TTL_SEC = 5.0
TOP_N = 3

STATUS_WAITING = "WAITING FOR VALID STATE"
STATUS_WAITING_UNITS = "WAITING FOR VERIFIED UNITS"
STATUS_ACTIVE = "ACTIVE"
STATUS_ERROR = "ERROR"


@dataclass
class ShadowExplanation:
    best_action: str
    confidence_pct: int
    confidence_state: AIConfidenceState
    why_points: List[str] = field(default_factory=list)
    alternatives: List[Dict[str, Any]] = field(default_factory=list)

    def to_display_text(self) -> str:
        lines = [f"BEST MOVE:\n  {self.best_action}"]
        lines.append(f"\nCONFIDENCE:\n  {self.confidence_pct}% ({self.confidence_state.value})")
        if self.why_points:
            lines.append("\nWHY:")
            lines.extend(f"  {pt}" for pt in self.why_points)
        if self.alternatives:
            lines.append("\nTOP ALTERNATIVES:")
            for alt in self.alternatives:
                lines.append(f"  - {alt['action']} (Score: {alt['score']}, Conf: {alt['conf']}%)")
        return "\n".join(lines)


@dataclass
class ShadowComparison:
    timestamp: float
    state_id: Optional[int]
    player_action_type: str
    player_action_detail: str
    ai_action_type: str
    ai_action_detail: str
    ai_confidence_pct: int
    player_outcome_power: float
    ai_estimated_power: float
    power_difference: float
    concordance: bool  # True if player made the same move AI ranked #1
    explanation: Optional[ShadowExplanation] = None
    state_hash: Optional[str] = None
    recommendation_timestamp: Optional[float] = None
    rationale: str = ""
    match_id: Optional[str] = None
    action_id: Optional[str] = None
    in_top3: bool = False  # True if player's move was anywhere in AI's top-3
    comparison_uid: str = field(default_factory=lambda: f"comp_{uuid.uuid4().hex}")

    @property
    def matched(self) -> bool:
        return self.concordance

    @property
    def difference(self) -> float:
        return self.power_difference

    @property
    def player_action(self) -> str:
        return self.player_action_detail

    @property
    def ai_action(self) -> str:
        return self.ai_action_detail

    @property
    def comparison_id(self) -> str:
        return self.comparison_uid

    def to_display_text(self) -> str:
        diff_sign = "+" if self.power_difference >= 0 else ""
        text = (
            f"PLAYER ACTION: {self.player_action_detail}\n"
            f"AI ACTION:     {self.ai_action_detail}\n"
            f"AI CONFIDENCE: {self.ai_confidence_pct}%\n"
            f"PLAYER ESTIMATE: {self.player_outcome_power:+.1f} points\n"
            f"AI ESTIMATE:     {self.ai_estimated_power:+.1f} points\n"
            f"DIFFERENCE:    {diff_sign}{self.power_difference:.1f}\n"
            f"MATCHED AI:    {'YES' if self.concordance else 'NO'}\n"
            f"IN AI TOP-3:   {'YES' if self.in_top3 else 'NO'}"
        )
        if self.explanation:
            text += f"\n\n--- SHADOW EXPLANATION ---\n{self.explanation.to_display_text()}"
        return text


class _Reject(NamedTuple):
    status: str
    explanation: Optional[ShadowExplanation]


class ShadowAI:
    def __init__(self, database: Optional[Database] = None, quality_threshold: float = 0.40):
        self.db = database
        self.quality_threshold = quality_threshold
        self.recommendation_engine = RecommendationEngine()
        self.move_evaluator = MoveEvaluator()

        self._lock = threading.RLock()

        # Public state (always written together under the lock via _publish)
        self.status: str = STATUS_WAITING
        self.last_predicted_state: Optional[GameState] = None
        self.last_recommendations: List[ActionRecommendation] = []
        self.last_explanation: Optional[ShadowExplanation] = None

        # NOTE: deque supports append/clear/len/iteration/[-1], but NOT slicing.
        self.recent_comparisons: Deque[ShadowComparison] = deque(maxlen=MAX_RECENT_COMPARISONS)
        self.concordance_count: int = 0
        self.top3_count: int = 0
        self.total_compared: int = 0

        self._last_state_hash: Optional[str] = None
        self._last_cache_key: Optional[Tuple[str, AIConfidenceState]] = None
        self._last_recommendation_timestamp: Optional[float] = None

        # DB caches: value + timestamp of last fetch attempt
        self._profile_cache: Dict[str, Any] = {}
        self._profile_ts: float = 0.0
        self._counts_cache: Dict[str, Any] = {}
        self._counts_ts: float = 0.0
        # "Loaded at least once" flags.  An empty profile / empty counts row is
        # a perfectly valid answer, so `{}` cannot double as "never fetched" -
        # without these flags every call would look cold and block on SQLite.
        self._profile_loaded: bool = False
        self._counts_loaded: bool = False
        self._profile_refreshing: bool = False
        self._counts_refreshing: bool = False
        # Bumped whenever the profile is replaced.  The profile feeds ranking,
        # so it is part of the recommendation cache key: a refreshed profile
        # must not keep serving recommendations computed with the old one.
        self._profile_version: int = 0
        # Threshold actually used for the LIVE board.  Comparisons against a
        # historical "before" state reuse it, so both sides of the agreement
        # rate are judged by the same rule.
        self._last_quality_threshold: float = quality_threshold
        # Monotonic counter: only the newest computation is allowed to publish.
        self._gen: int = 0

    # ------------------------------------------------------------------ utils
    def reset(self) -> None:
        with self._lock:
            self.status = STATUS_WAITING
            self.last_predicted_state = None
            self.last_recommendations = []
            self.last_explanation = None
            self.recent_comparisons.clear()
            self.concordance_count = 0
            self.top3_count = 0
            self.total_compared = 0
            self._last_state_hash = None
            self._last_cache_key = None
            self._last_recommendation_timestamp = None
            self._profile_ts = 0.0
            self._counts_ts = 0.0
            self._profile_loaded = False
            self._counts_loaded = False
            self._profile_version = 0
            self._last_quality_threshold = self.quality_threshold
            # A reset match must not have a pending computation publish into it.
            self._gen += 1

    def invalidate_db_cache(self) -> None:
        """Call after writing new actions/matches so counts refresh immediately."""
        with self._lock:
            self._profile_ts = 0.0
            self._counts_ts = 0.0
            # Kick the refresh now instead of waiting for the next update_state
            # to notice the stale TTL.
            if self._profile_loaded:
                self._start_profile_refresh_locked()
            if self._counts_loaded:
                self._start_counts_refresh_locked()

    def get_snapshot(self) -> Tuple[str, List[ActionRecommendation], Optional[ShadowExplanation]]:
        """Consistent (status, recommendations, explanation) triple for the UI thread."""
        with self._lock:
            return self.status, list(self.last_recommendations), self.last_explanation

    def _publish(
        self,
        status: str,
        recs: List[ActionRecommendation],
        explanation: Optional[ShadowExplanation],
    ) -> None:
        with self._lock:
            self.status = status
            self.last_recommendations = recs
            self.last_explanation = explanation

    @staticmethod
    def _safe_hash(state: GameState) -> str:
        try:
            return state.compute_state_hash()
        except Exception:
            logger.exception("compute_state_hash failed")
            return ""

    @staticmethod
    def _damage_signature(state: GameState):
        """Cache-key component for per-pawn damage, via merge_policy."""
        try:
            return merge_policy.damage_signature(state)
        except Exception:
            logger.exception("damage_signature failed")
            return ("damage", "error")

    @staticmethod
    def _json_default(obj: Any) -> Any:
        """Deterministic JSON fallback: never emit an object's memory address.

        `default=str` turned an unknown object into "<Cell object at 0x7f...>",
        which changes on every run.  A hash persisted in the DB could then never
        be matched again in a later session, silently disabling cross-session
        comparison.
        """
        if isinstance(obj, Enum):
            return obj.value
        if is_dataclass(obj) and not isinstance(obj, type):
            return asdict(obj)
        to_dict = getattr(obj, "to_dict", None)
        if callable(to_dict):
            try:
                return to_dict()
            except Exception:
                logger.debug("to_dict() failed inside _stable_hash", exc_info=True)
        state = getattr(obj, "__dict__", None)
        if isinstance(state, dict):
            return {k: v for k, v in state.items() if not k.startswith("_")}
        return f"<{type(obj).__module__}.{type(obj).__qualname__}>"

    @classmethod
    def _stable_hash(cls, obj: Any) -> str:
        """Deterministic hash (unlike built-in hash(), not randomized per process)."""
        payload = json.dumps(obj, sort_keys=True, default=cls._json_default).encode("utf-8")
        return hashlib.sha1(payload).hexdigest()

    # --------------------------------------------------------------- DB access
    @staticmethod
    def _read_profile(database: Optional[Database]) -> Dict[str, Any]:
        if database is None:
            return {}
        try:
            return database.get_player_profile() or {}
        except Exception:
            logger.exception("get_player_profile failed")
            return {}

    @staticmethod
    def _read_counts(database: Optional[Database]) -> Dict[str, Any]:
        if database is None:
            return {}
        try:
            return database.get_verified_learning_counts() or {}
        except Exception:
            logger.exception("get_verified_learning_counts failed")
            return {}

    def _store_profile_locked(self, profile: Dict[str, Any]) -> None:
        """Caller must hold `self._lock`."""
        self._profile_cache = profile
        self._profile_ts = time.monotonic()
        self._profile_loaded = True
        self._profile_version += 1

    def _store_counts_locked(self, stats: Dict[str, Any]) -> None:
        """Caller must hold `self._lock`."""
        self._counts_cache = stats
        self._counts_ts = time.monotonic()
        self._counts_loaded = True

    def _start_profile_refresh_locked(self) -> None:
        """Caller must hold `self._lock`."""
        if self._profile_refreshing:
            return
        self._profile_refreshing = True
        threading.Thread(
            target=self._profile_refresh_worker,
            name="ShadowProfileRefresh",
            daemon=True,
        ).start()

    def _start_counts_refresh_locked(self) -> None:
        """Caller must hold `self._lock`."""
        if self._counts_refreshing:
            return
        self._counts_refreshing = True
        threading.Thread(
            target=self._counts_refresh_worker,
            name="ShadowCountsRefresh",
            daemon=True,
        ).start()

    def _profile_refresh_worker(self) -> None:
        try:
            profile = self._read_profile(self.db)
        except Exception:
            logger.exception("Background profile refresh failed")
            profile = None
        with self._lock:
            self._profile_refreshing = False
            if profile is not None:
                self._store_profile_locked(profile)

    def _counts_refresh_worker(self) -> None:
        try:
            stats = self._read_counts(self.db)
        except Exception:
            logger.exception("Background learning-count refresh failed")
            stats = None
        with self._lock:
            self._counts_refreshing = False
            if stats is not None:
                self._store_counts_locked(stats)

    def _profile_snapshot(self) -> Tuple[Dict[str, Any], int]:
        """Profile plus the version it belongs to, read atomically.

        The version is part of the recommendation cache key, so it has to
        describe the same profile the computation used: a background refresh
        landing mid-call must not tag old recommendations with a new version,
        or the cache would keep serving them until the board changed.
        """
        if self.db is None:
            return {}, self._profile_version
        now = time.monotonic()
        with self._lock:
            if self._profile_loaded:
                if now - self._profile_ts < DB_CACHE_TTL_SEC:
                    return self._profile_cache, self._profile_version
                stale = self._profile_cache
                version = self._profile_version
                self._start_profile_refresh_locked()
                return stale, version

        profile = self._read_profile(self.db)
        with self._lock:
            self._store_profile_locked(profile)
            return self._profile_cache, self._profile_version

    def _player_profile(self) -> Dict[str, Any]:
        """Current profile, refreshed in the background once it goes stale.

        The first call blocks (there is nothing to serve yet); every later TTL
        expiry returns the cached value immediately and refreshes off-thread, so
        a COUNT/JOIN over the actions table never stalls a capture frame.
        """
        return self._profile_snapshot()[0]

    def _learning_counts(self) -> Dict[str, Any]:
        """Learning counts, with the same cold-blocking / warm-async policy."""
        if self.db is None:
            return {}
        now = time.monotonic()
        with self._lock:
            if self._counts_loaded:
                if now - self._counts_ts < DB_CACHE_TTL_SEC:
                    return self._counts_cache
                stale = self._counts_cache
                self._start_counts_refresh_locked()
                return stale

        stats = self._read_counts(self.db)
        with self._lock:
            self._store_counts_locked(stats)
        return self._counts_cache

    def get_confidence_state(self) -> AIConfidenceState:
        """
        - INSUFFICIENT_DATA: < 50 actions or < 3 matches
        - LEARNING: 50 - 300 actions
        - READY: > 300 actions
        """
        if self.db is None:
            return AIConfidenceState.INSUFFICIENT_DATA

        stats = self._learning_counts()

        total_actions = stats.get("actions", 0)
        total_matches = stats.get("matches", 0)
        if total_actions < MIN_ACTIONS_FOR_LEARNING or total_matches < MIN_MATCHES_FOR_LEARNING:
            return AIConfidenceState.INSUFFICIENT_DATA
        if total_actions <= ACTIONS_FOR_READY:
            return AIConfidenceState.LEARNING
        return AIConfidenceState.READY

    # ---------------------------------------------------------------- scoring
    def score_player_action(
        self,
        action,
        state,
        player_profile: Optional[Dict[str, Any]] = None,
    ):
        rank = getattr(action, "rank_before", None) or 1
        merge_kind = getattr(action, "merge_kind", None) or "standard"
        board = getattr(state, "board", None)
        if board and action.action == PlayerActionType.MERGE and action.source_cell and action.target_cell:
            c_src = board.get_cell_by_label(action.source_cell)
            c_tgt = board.get_cell_by_label(action.target_cell)
            if c_src and c_src.rank > 0:
                rank = c_src.rank
            if merge_kind == "standard" and c_src and c_tgt:
                u_src = (c_src.unit_type or "").strip().lower().replace("_", "")
                u_tgt = (c_tgt.unit_type or "").strip().lower().replace("_", "")
                if u_src == "dryad" and u_tgt != "dryad":
                    merge_kind = "dryad_upgrade"
                elif u_src == "harlequin" and u_tgt != "harlequin":
                    merge_kind = "harlequin_copy"
                elif u_src == "scrapper" or u_tgt == "scrapper":
                    merge_kind = "scrapper_consume"

        candidate = CandidateAction(
            action_type=action.action,
            source_cell=action.source_cell,
            target_cell=action.target_cell,
            unit_type=action.unit_type,
            rank=rank,
            merge_kind=merge_kind,
        )
        return self.move_evaluator.evaluate(
            candidate,
            state,
            player_profile=(
                player_profile if player_profile is not None else self._player_profile()
            ),
        )[0]

    def _score_recommendation(
        self,
        rec: ActionRecommendation,
        state: GameState,
        player_profile: Optional[Dict[str, Any]] = None,
    ) -> float:
        """
        Score the AI's pick through the SAME evaluator as the player's move so the
        two numbers are on one scale. Falls back to the engine's own score.
        """
        try:
            # `if not rank` also covers rank == 0, which used to be accepted as
            # "known" and skipped the board lookup below.
            rank = getattr(rec, "rank", None)
            if not rank:
                board = getattr(state, "board", None)
                if board and rec.source_cell:
                    c_src = board.get_cell_by_label(rec.source_cell)
                    if c_src and c_src.rank > 0:
                        rank = c_src.rank
            if not rank:
                rank = 1

            candidate = CandidateAction(
                action_type=rec.action_type,
                source_cell=rec.source_cell,
                target_cell=rec.target_cell,
                unit_type=getattr(rec, "unit_type", None),
                rank=rank,
                merge_kind=getattr(rec, "merge_kind", "standard"),
            )
            return self.move_evaluator.evaluate(
                candidate,
                state,
                player_profile=(
                    player_profile
                    if player_profile is not None
                    else self._player_profile()
                ),
            )[0]
        except Exception:
            logger.exception("Re-scoring AI recommendation failed; using engine score")
            return rec.score

    # ------------------------------------------------------------- validation
    @staticmethod
    def _extract_quality(state: GameState) -> float:
        sq = getattr(state, "state_quality", None)
        if isinstance(sq, (int, float)):
            return float(sq)
        if sq is not None:
            for attr in ("overall_quality", "overall"):
                v = getattr(sq, attr, None)
                if isinstance(v, (int, float)) and v > 0:
                    return float(v)
            fn = getattr(sq, "compute_overall", None)
            if callable(fn):
                try:
                    v = fn()
                    if isinstance(v, (int, float)) and v > 0:
                        return float(v)
                except Exception:
                    logger.exception("state_quality.compute_overall failed")
        oc = getattr(state, "overall_confidence", 0.0)
        return float(oc) if isinstance(oc, (int, float)) and oc > 0 else 0.0

    def _validate_state(
        self,
        state: GameState,
        conf_state: AIConfidenceState,
        thresh: float,
        is_stable: bool = True,
        strict: bool = True,
    ) -> Optional[_Reject]:
        """
        PURE check. Returns None if the state is usable, else a _Reject.
        strict=False is for historical states restored from dicts: those usually
        lost live quality/stability metadata, so only the screen check applies.
        """
        if getattr(state, "game_screen_state", "IN_MATCH") != "IN_MATCH":
            return _Reject(STATUS_WAITING, None)

        if not strict:
            return None

        if not is_stable or not getattr(state, "is_stable", True):
            return _Reject(STATUS_WAITING, None)

        if self._extract_quality(state) < thresh:
            return _Reject(STATUS_WAITING, None)

        # Strong screen/board/HUD score cannot compensate for unidentified units.
        sq = getattr(state, "state_quality", None)
        unit_quality = getattr(sq, "unit_quality", None) if sq is not None else None
        cells = getattr(getattr(state, "board", None), "cells", []) or []
        occupied = [c for c in cells if c.occupied]
        known = [c for c in occupied if c.is_known]
        enough_known = not occupied or len(known) * 2 >= len(occupied)
        low_unit_quality = unit_quality is not None and (0.0 < unit_quality < MIN_UNIT_QUALITY)

        if low_unit_quality or not enough_known:
            # Two different reasons share this rejection, and the old text always
            # blamed the cell count: a fully identified board with poor unit
            # quality showed the nonsensical "Only 10 of 10 occupied cells are
            # verified".
            why_points: List[str] = []
            if not enough_known:
                why_points.append(
                    f"Only {len(known)} of {len(occupied)} occupied cells are verified."
                )
            if low_unit_quality:
                why_points.append(
                    f"Unit recognition quality is {float(unit_quality):.0%}, "
                    f"below the {MIN_UNIT_QUALITY:.0%} minimum."
                )
            why_points.append("Advice is paused until the board identity is reliable.")
            return _Reject(
                STATUS_WAITING_UNITS,
                ShadowExplanation(
                    best_action="WAIT FOR VERIFIED BOARD",
                    confidence_pct=0,
                    confidence_state=conf_state,
                    why_points=why_points,
                    alternatives=[],
                ),
            )
        return None

    # ----------------------------------------------------------- recommending
    def _compute(
        self,
        state: GameState,
        conf_state: AIConfidenceState,
        player_profile: Optional[Dict[str, Any]] = None,
    ) -> Tuple[List[ActionRecommendation], ShadowExplanation]:
        """PURE: builds recommendations and explanation without touching self state."""
        recs = self.recommendation_engine.get_top_recommendations(
            state,
            confidence_state=conf_state,
            top_n=TOP_N,
            player_profile=player_profile,
        )
        if recs:
            best = recs[0]
            alts = [
                {
                    "action": r.action_summary,
                    "score": r.score,
                    "conf": r.confidence_pct,
                    # Copy: handing out the recommendation's own list let a
                    # consumer that sorts/trims it rewrite the live record.
                    "why": list(r.why_points or []),
                }
                for r in recs[1:]
            ]
            expl = ShadowExplanation(
                best_action=best.action_summary,
                confidence_pct=best.confidence_pct,
                confidence_state=conf_state,
                why_points=list(best.why_points or []),
                alternatives=alts,
            )
        else:
            # A valid, stable board can legitimately have no useful action.
            expl = ShadowExplanation(
                best_action="NO SAFE ACTION",
                confidence_pct=0,
                confidence_state=conf_state,
                why_points=["No legal high-confidence action is available on this board."],
                alternatives=[],
            )
        return recs, expl

    def update_state(
        self,
        state: GameState,
        is_stable: bool = True,
        quality_threshold: Optional[float] = None,
    ) -> List[ActionRecommendation]:
        """
        Calculates Top-3 moves for the LIVE state (cached by state hash + confidence state).
        Gated by screen state, stability and quality; otherwise status = WAITING.
        """
        thresh = quality_threshold if quality_threshold is not None else self.quality_threshold
        conf_state = self.get_confidence_state()

        reject = self._validate_state(state, conf_state, thresh, is_stable=is_stable, strict=True)
        if reject:
            self._publish(reject.status, [], reject.explanation)
            return []

        state_hash = self._safe_hash(state)
        damage_sig = self._damage_signature(state)
        profile, profile_version = self._profile_snapshot()

        with self._lock:
            # Remember the threshold this board was judged by, so the historical
            # "before" state of a player action is judged identically.
            self._last_quality_threshold = thresh
            # The threshold is part of the key: raising it must not reuse
            # recommendations that were computed under a laxer gate.
            key = (state_hash, conf_state, damage_sig, profile_version, thresh)
            # Cache hit also covers "valid board with no actions" (empty result).
            if state_hash and key == self._last_cache_key and self.status == STATUS_ACTIVE:
                return self.last_recommendations
            # Claim a generation number before leaving the lock.  Two threads
            # can compute at once (capture thread outside a match, AI worker
            # inside one); without this check a slower older computation could
            # commit AFTER a newer one and put a stale hint back on screen.
            self._gen += 1
            my_gen = self._gen

        try:
            recs, expl = self._compute(state, conf_state, profile)
        except Exception:
            logger.exception("Recommendation computation failed")
            with self._lock:
                # Same rule as a successful commit: a failed OLD computation
                # must not replace a newer recommendation with ERROR.
                if my_gen == self._gen:
                    self._last_cache_key = None
                    self.status = STATUS_ERROR
                    self.last_recommendations = []
                    self.last_explanation = None
            return []

        with self._lock:
            if my_gen != self._gen:
                # A newer state is already being computed; do not overwrite it.
                return recs
            self._last_state_hash = state_hash or None
            self._last_cache_key = key if state_hash else None
            self._last_recommendation_timestamp = time.time()
            self.last_predicted_state = state
            self.status = STATUS_ACTIVE
            self.last_recommendations = recs
            self.last_explanation = expl
        return recs

    # ----------------------------------------------------------- comparisons
    @staticmethod
    def _norm_unit(value: Any) -> str:
        """Unit identity for comparison: 'Blade Dancer' == 'blade_dancer'."""
        return str(value or "").strip().lower().replace("_", "").replace(" ", "")

    @staticmethod
    def _action_matches(action: ActionRecord, rec: ActionRecommendation) -> bool:
        # NOTE: A1->B2 and B2->A1 are treated as different moves (direction matters).
        if action.action == PlayerActionType.SUMMON:
            # The summon button drops the pawn on a random cell, so the player's
            # target_cell is where it landed, not what they aimed at.  Comparing
            # it against a recommendation would report "no match" almost always
            # and drag the agreement rate down for a correct play.
            return rec.action_type == PlayerActionType.SUMMON
        matches_action_type = (
            action.action == rec.action_type
            or (
                action.action in (PlayerActionType.HERO_ABILITY, PlayerActionType.ABILITY)
                and rec.action_type in (PlayerActionType.HERO_ABILITY, PlayerActionType.ABILITY)
            )
        )
        return (
            matches_action_type
            and (rec.source_cell is None or action.source_cell == rec.source_cell)
            and (rec.target_cell is None or action.target_cell == rec.target_cell)
            and (
                action.action != PlayerActionType.UPGRADE
                # Case/underscore-insensitive: recognition and the upgrade map
                # can spell the same unit differently ("Cultist" vs "cultist").
                or ShadowAI._norm_unit(action.unit_type)
                == ShadowAI._norm_unit(rec.unit_type)
            )
        )

    @staticmethod
    def _format_player_action(action: ActionRecord) -> str:
        kind = action.action
        if kind == PlayerActionType.SUMMON:
            return f"Summon on {action.target_cell or '?'}"
        if kind == PlayerActionType.UPGRADE:
            return f"Upgrade {action.unit_type or '?'}"
        label = str(kind.value).capitalize()
        detail = label
        if action.source_cell and action.target_cell:
            detail = f"{label} {action.source_cell} -> {action.target_cell}"
        if action.unit_type:
            detail += f" ({action.unit_type})"
        return detail

    def _recommendations_for(
        self, before: GameState, strict: bool
    ) -> Optional[Tuple[List[ActionRecommendation], Optional[ShadowExplanation], str, float]]:
        """Recommendations for a (possibly historical) state WITHOUT touching live UI state."""
        state_hash = self._safe_hash(before)
        conf_state = self.get_confidence_state()
        damage_sig = self._damage_signature(before)
        profile, profile_version = self._profile_snapshot()

        with self._lock:
            thresh = self._last_quality_threshold
            key = (state_hash, conf_state, damage_sig, profile_version, thresh)
            if state_hash and key == self._last_cache_key and self.last_recommendations:
                return (
                    list(self.last_recommendations),
                    self.last_explanation,
                    state_hash,
                    self._last_recommendation_timestamp or time.time(),
                )

        # Same threshold the live board was judged by (update_state stores it),
        # so a state cannot pass one gate for the hint and fail the other for
        # the comparison.
        reject = self._validate_state(before, conf_state, thresh, strict=strict)
        if reject:
            logger.debug("Comparison skipped: before-state rejected (%s)", reject.status)
            return None

        try:
            recs, expl = self._compute(before, conf_state, profile)
        except Exception:
            logger.exception("Recommendation for before-state failed")
            return None
        return recs, expl, state_hash, time.time()

    def on_player_action(
        self,
        action: ActionRecord,
        match_id: Optional[str] = None,
        actual_score: Optional[float] = None,
        annotate_action: bool = True,
    ) -> Optional[ShadowComparison]:
        """
        Compares a real player action with the AI's recommendation for the action's
        BEFORE state. Does not modify the live recommendations shown in the UI.
        """
        if not action.is_player_action:
            return None

        before = action.state_before
        strict = True
        if isinstance(before, dict):
            try:
                before = GameState.from_dict(before)
                strict = False  # restored states lack live quality metadata
            except Exception:
                logger.exception("GameState.from_dict failed")
                before = None
        if not isinstance(before, GameState):
            # Scoring an action against the *current* board (the old fallback
            # to last_predicted_state) produced a confident comparison of the
            # player's move with a board it never happened on.
            logger.debug("Shadow comparison skipped: no pre-action state")
            return None

        result = self._recommendations_for(before, strict)
        if result is None:
            return None
        recs, expl, state_hash, rec_ts = result
        if not recs:
            return None

        best_ai = recs[0]
        concordance = self._action_matches(action, best_ai)
        in_top3 = concordance or any(self._action_matches(action, r) for r in recs[1:])

        # Both scores go through the same evaluator: one scale, neither is measured damage.
        # `_score_recommendation` already has this guard; the player half did not,
        # so one unusual action could raise straight out of the action-recording
        # path and cost the whole comparison.
        try:
            player_power = self.score_player_action(action, before)
        except Exception:
            logger.exception("Scoring player action failed; comparison skipped")
            return None
        ai_power = self._score_recommendation(best_ai, before)
        diff = round(ai_power - player_power, 2)

        if not state_hash:
            raw = action.state_before
            if isinstance(raw, dict):
                state_hash = self._stable_hash(raw)

        action_ident = (
            getattr(action, "action_id", None)
            or getattr(action, "id", None)
            or f"act_{uuid.uuid4().hex}"
        )
        mid = getattr(action, "match_id", None) or match_id

        comparison = ShadowComparison(
            timestamp=time.time(),
            state_id=None,
            player_action_type=action.action.value,
            player_action_detail=self._format_player_action(action),
            ai_action_type=best_ai.action_type.value,
            ai_action_detail=best_ai.action_summary,
            ai_confidence_pct=best_ai.confidence_pct,
            player_outcome_power=player_power,
            ai_estimated_power=ai_power,
            power_difference=diff,
            concordance=concordance,
            explanation=expl,
            state_hash=state_hash,
            recommendation_timestamp=rec_ts,
            rationale="Heuristic comparison on the pre-action state; not measured damage. "
            + (best_ai.reason or ""),
            match_id=mid,
            action_id=action_ident,
            in_top3=in_top3,
        )

        with self._lock:
            self.total_compared += 1
            if concordance:
                self.concordance_count += 1
            if in_top3:
                self.top3_count += 1
            self.recent_comparisons.append(comparison)

        # Annotate only once the comparison is complete: the score describes a
        # comparison that actually happened, not one that was still being built.
        if annotate_action:
            action.score = player_power
        return comparison

    # ----------------------------------------------------------------- stats
    @property
    def agreement_rate(self) -> float:
        with self._lock:
            if self.total_compared == 0:
                return 0.0
            return round(self.concordance_count / self.total_compared * 100.0, 1)

    @property
    def top3_agreement_rate(self) -> float:
        with self._lock:
            if self.total_compared == 0:
                return 0.0
            return round(self.top3_count / self.total_compared * 100.0, 1)
