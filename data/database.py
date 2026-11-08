"""
SQLite database layer for Rush Royale Assistant.
Stores matches, game states, recorded player actions, evaluations, and player profiles.
Integrates data.mappers for robust, lossless domain-to-database bidirectional conversion.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Database")

from data.mappers import (
    action_record_to_db_row,
    db_row_to_action_record,
    db_row_to_game_state,
    game_state_to_db_row,
    outcome_to_db_row,
    recommendation_to_db_row,
)
from game.action import ActionRecord, PlayerActionType
from game.game_state import GameState


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


class Database:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            logger.warning(f"Could not create database directory {self.db_path.parent}: {e}")
        try:
            self._init_db()
        except sqlite3.DatabaseError as e:
            if not self._looks_corrupt(e):
                # "database is locked" / "disk I/O error" / "unable to open"
                # are availability problems, not corruption.  Renaming the file
                # here used to move a perfectly good history out from under a
                # second running instance (or OneDrive) and start an empty DB.
                logger.error(
                    "Database unavailable at %s: %s. Leaving the file untouched.",
                    self.db_path,
                    e,
                )
                raise
            logger.error(f"Database error initializing {self.db_path}: {e}. Attempting recovery...")
            self._recover_corrupted_db()

    @staticmethod
    def _looks_corrupt(exc: Exception) -> bool:
        """True only for messages that actually indicate a damaged file."""
        message = str(exc).lower()
        markers = (
            "malformed",
            "not a database",
            "file is encrypted",
            "corrupt",
        )
        return any(marker in message for marker in markers)

    def _recover_corrupted_db(self) -> None:
        """Backs up a corrupted database file and reinitializes a fresh database."""
        timestamp = int(time.time())
        corrupt_backup = self.db_path.with_name(f"{self.db_path.name}.corrupt.{timestamp}.bak")
        for suffix in ("", "-wal", "-shm"):
            src = Path(str(self.db_path) + suffix)
            if src.exists():
                dst = Path(str(corrupt_backup) + suffix)
                try:
                    src.replace(dst)
                except Exception as ex:
                    logger.error(f"Failed to move corrupted db file {src} to {dst}: {ex}")
        try:
            self._init_db()
            logger.info(f"Reinitialized fresh database after backing up corrupted file to {corrupt_backup}")
        except Exception as ex:
            logger.exception(f"Failed to reinitialize database after corruption recovery: {ex}")
            raise

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, factory=ClosingConnection)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.row_factory = sqlite3.Row
            return conn
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            raise

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            # Matches table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS matches (
                    match_id TEXT PRIMARY KEY,
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    duration_sec REAL,
                    result TEXT DEFAULT 'UNKNOWN',
                    total_actions INTEGER DEFAULT 0,
                    player_style_snapshot TEXT
                );
            """)

            match_cols = {row["name"] for row in conn.execute("PRAGMA table_info(matches)")}
            if "capture_source" not in match_cols:
                conn.execute("ALTER TABLE matches ADD COLUMN capture_source TEXT DEFAULT 'UNKNOWN'")

            # Game states table (periodic snapshots)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS game_states (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT NOT NULL,
                    frame_idx INTEGER NOT NULL,
                    timestamp REAL NOT NULL,
                    board_json TEXT NOT NULL,
                    mana INTEGER,
                    wave INTEGER,
                    danger_level REAL,
                    free_cells_count INTEGER,
                    overall_confidence REAL,
                    damage_rate REAL,
                    damage_rate_hits INTEGER,
                    hero TEXT,
                    hero_ability TEXT,
                    upgrade_levels_json TEXT,
                    FOREIGN KEY(match_id) REFERENCES matches(match_id) ON DELETE CASCADE
                );
            """)

            # Migrations for existing game_states table
            existing_gs_cols = [r["name"] for r in conn.execute("PRAGMA table_info(game_states);").fetchall()]
            for col_name, col_type in [
                ("hero", "TEXT"),
                ("hero_ability", "TEXT"),
                ("upgrade_levels_json", "TEXT"),
                ("danger_level", "REAL"),
                ("free_cells_count", "INTEGER"),
                ("overall_confidence", "REAL"),
                ("damage_rate", "REAL"),
                ("damage_rate_hits", "INTEGER"),
            ]:
                if col_name not in existing_gs_cols:
                    try:
                        conn.execute(f"ALTER TABLE game_states ADD COLUMN {col_name} {col_type};")
                    except Exception:
                        pass

            # Actions table (player transitions: merge, upgrade, etc.)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT NOT NULL,
                    action_id TEXT,
                    timestamp REAL NOT NULL,
                    action_type TEXT NOT NULL,
                    event_category TEXT DEFAULT 'PLAYER_ACTION',
                    lifecycle_state TEXT DEFAULT 'CONFIRMED',
                    source_cell TEXT,
                    target_cell TEXT,
                    unit_type TEXT,
                    rank_before INTEGER,
                    rank_after INTEGER,
                    upgrade_before INTEGER,
                    upgrade_after INTEGER,
                    upgrade_level INTEGER,
                    confidence REAL DEFAULT 1.0,
                    mana_before INTEGER,
                    mana_after INTEGER,
                    wave INTEGER,
                    enemy_state TEXT,
                    hero_state TEXT,
                    state_before TEXT,
                    state_after TEXT,
                    result TEXT,
                    score REAL DEFAULT 0.0,
                    screenshot_before TEXT,
                    screenshot_after TEXT,
                    FOREIGN KEY(match_id) REFERENCES matches(match_id) ON DELETE CASCADE
                );
            """)

            # Migrations for existing actions table
            existing_action_cols = [r["name"] for r in conn.execute("PRAGMA table_info(actions);").fetchall()]
            for col_name, col_type in [
                ("action_id", "TEXT"),
                ("event_category", "TEXT DEFAULT 'PLAYER_ACTION'"),
                ("lifecycle_state", "TEXT DEFAULT 'CONFIRMED'"),
                ("upgrade_before", "INTEGER"),
                ("upgrade_after", "INTEGER"),
                ("confidence", "REAL DEFAULT 1.0"),
                ("state_before", "TEXT"),
                ("state_after", "TEXT"),
            ]:
                if col_name not in existing_action_cols:
                    try:
                        conn.execute(f"ALTER TABLE actions ADD COLUMN {col_name} {col_type};")
                    except Exception:
                        pass

            # Recommendations table (for Coach mode)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS recommendations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT NOT NULL,
                    state_id INTEGER,
                    state_hash TEXT,
                    timestamp REAL,
                    top1_action TEXT,
                    top2_action TEXT,
                    top3_action TEXT,
                    confidence REAL,
                    rationale TEXT,
                    player_action TEXT,
                    followed_recommendation INTEGER DEFAULT 0,
                    FOREIGN KEY(match_id) REFERENCES matches(match_id) ON DELETE CASCADE
                );
            """)

            # Migrations for existing recommendations table
            existing_rec_cols = [r["name"] for r in conn.execute("PRAGMA table_info(recommendations);").fetchall()]
            for col_name, col_type in [
                ("state_hash", "TEXT"),
                ("timestamp", "REAL"),
                ("confidence", "REAL"),
                ("rationale", "TEXT"),
            ]:
                if col_name not in existing_rec_cols:
                    try:
                        conn.execute(f"ALTER TABLE recommendations ADD COLUMN {col_name} {col_type};")
                    except Exception:
                        pass

            # Outcomes / Match analysis table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS outcomes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT UNIQUE NOT NULL,
                    total_score REAL DEFAULT 0.0,
                    survival_waves INTEGER DEFAULT 0,
                    victory INTEGER DEFAULT 0,
                    analysis_summary TEXT,
                    FOREIGN KEY(match_id) REFERENCES matches(match_id) ON DELETE CASCADE
                );
            """)

            # Shadow evaluations table (Phase 7, 8 & Addendum 2)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS shadow_evaluations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT,
                    action_id TEXT,
                    state_id INTEGER,
                    state_hash TEXT,
                    recommendation_timestamp REAL,
                    recommended_action TEXT,
                    ai_confidence INTEGER,
                    player_action TEXT,
                    predicted_score REAL,
                    actual_outcome REAL,
                    outcome_score REAL,
                    ai_score REAL,
                    difference REAL,
                    rationale TEXT,
                    concordance INTEGER,
                    created_at REAL
                );
            """)

            # Migrations for existing shadow_evaluations table
            existing_shadow_cols = [r["name"] for r in conn.execute("PRAGMA table_info(shadow_evaluations);").fetchall()]
            for col_name, col_type in [
                ("state_hash", "TEXT"),
                ("recommendation_timestamp", "REAL"),
                ("predicted_score", "REAL"),
                ("actual_outcome", "REAL"),
                ("difference", "REAL"),
                ("rationale", "TEXT"),
            ]:
                if col_name not in existing_shadow_cols:
                    try:
                        conn.execute(f"ALTER TABLE shadow_evaluations ADD COLUMN {col_name} {col_type};")
                    except Exception:
                        pass

            # Player profile table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS player_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    updated_at REAL NOT NULL,
                    merge_aggressiveness REAL DEFAULT 0.5,
                    upgrade_priority REAL DEFAULT 0.5,
                    ability_usage REAL DEFAULT 0.5,
                    risk_tolerance REAL DEFAULT 0.5,
                    space_management REAL DEFAULT 0.5,
                    total_matches_observed INTEGER DEFAULT 0
                );
            """)

            # Seed player profile if empty
            conn.execute("""
                INSERT OR IGNORE INTO player_profile (
                    id, updated_at, merge_aggressiveness, upgrade_priority,
                    ability_usage, risk_tolerance, space_management, total_matches_observed
                ) VALUES (1, ?, 0.62, 0.71, 0.48, 0.35, 0.82, 0);
            """, (time.time(),))

            # Indexes for high-performance timeline retrieval
            conn.execute("CREATE INDEX IF NOT EXISTS idx_states_match ON game_states(match_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_actions_match ON actions(match_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recs_match ON recommendations(match_id);")

    # Match Operations
    def create_match(self, match_id: str, capture_source: str = "UNKNOWN") -> None:
        with self._get_connection() as conn:
            conn.execute(
                "INSERT INTO matches (match_id, started_at, capture_source) VALUES (?, ?, ?);",
                (match_id, time.time(), capture_source),
            )

    def finish_match(self, match_id: str, result: str = "COMPLETED") -> None:
        with self._get_connection() as conn:
            row = conn.execute("SELECT started_at FROM matches WHERE match_id = ?", (match_id,)).fetchone()
            if row:
                started_at = row["started_at"]
                ended_at = time.time()
                duration = ended_at - started_at
                action_count = conn.execute(
                    "SELECT COUNT(*) as cnt FROM actions WHERE match_id = ? AND event_category = 'PLAYER_ACTION' AND action_type != 'OTHER'", (match_id,)
                ).fetchone()["cnt"]

                conn.execute(
                    """
                    UPDATE matches
                    SET ended_at = ?, duration_sec = ?, result = ?, total_actions = ?
                    WHERE match_id = ?;
                    """,
                    (ended_at, duration, result, action_count, match_id),
                )

    # State logging
    def log_game_state(self, match_id: str, state: GameState) -> int:
        row = game_state_to_db_row(state, match_id)
        with self._get_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO game_states (
                    match_id, frame_idx, timestamp, board_json, mana, wave,
                    danger_level, free_cells_count, overall_confidence,
                    hero, hero_ability, upgrade_levels_json,
                    damage_rate, damage_rate_hits
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    row["match_id"],
                    row["frame_idx"],
                    row["timestamp"],
                    row["board_json"],
                    row["mana"],
                    row["wave"],
                    row["danger_level"],
                    row["free_cells_count"],
                    row["overall_confidence"],
                    row.get("hero", "UNKNOWN"),
                    row.get("hero_ability", "UNKNOWN"),
                    row.get("upgrade_levels_json", "{}"),
                    row.get("damage_rate"),
                    row.get("damage_rate_hits", 0),
                ),
            )
            return cur.lastrowid or 0

    # Action logging
    def log_action(self, match_id: str, record: ActionRecord) -> int:
        row = action_record_to_db_row(record, match_id)
        with self._get_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO actions (
                    match_id, action_id, timestamp, action_type, event_category,
                    lifecycle_state, source_cell, target_cell, unit_type,
                    rank_before, rank_after, upgrade_before, upgrade_after,
                    upgrade_level, confidence, mana_before, mana_after, wave,
                    enemy_state, hero_state, state_before, state_after,
                    result, score, screenshot_before, screenshot_after
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    row["match_id"],
                    row["action_id"],
                    row["timestamp"],
                    row["action_type"],
                    row["event_category"],
                    row["lifecycle_state"],
                    row["source_cell"],
                    row["target_cell"],
                    row["unit_type"],
                    row["rank_before"],
                    row["rank_after"],
                    row["upgrade_before"],
                    row["upgrade_after"],
                    row["upgrade_level"],
                    row["confidence"],
                    row["mana_before"],
                    row["mana_after"],
                    row["wave"],
                    row["enemy_state"],
                    row["hero_state"],
                    row["state_before"],
                    row["state_after"],
                    row["result"],
                    row["score"],
                    row["screenshot_before"],
                    row["screenshot_after"],
                ),
            )
            return cur.lastrowid or 0

    # Recommendation logging
    def log_recommendation(
        self,
        match_id: str,
        rec: Any,
        state_id: Optional[int] = None,
        state_hash: str = "",
        player_action: Optional[str] = None,
        followed: bool = False,
    ) -> int:
        row = recommendation_to_db_row(rec, match_id, state_id, state_hash, player_action, followed)
        with self._get_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO recommendations (
                    match_id, state_id, state_hash, timestamp, top1_action,
                    top2_action, top3_action, confidence, rationale,
                    player_action, followed_recommendation
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    row["match_id"],
                    row["state_id"],
                    row["state_hash"],
                    row["timestamp"],
                    row["top1_action"],
                    row["top2_action"],
                    row["top3_action"],
                    row["confidence"],
                    row["rationale"],
                    row["player_action"],
                    row["followed_recommendation"],
                ),
            )
            return cur.lastrowid or 0

    # Outcome logging
    def log_outcome(self, match_id: str, outcome_data: Dict[str, Any]) -> int:
        row = outcome_to_db_row(outcome_data, match_id)
        with self._get_connection() as conn:
            cur = conn.execute(
                """
                INSERT OR REPLACE INTO outcomes (
                    match_id, total_score, survival_waves, victory, analysis_summary
                ) VALUES (?, ?, ?, ?, ?);
                """,
                (
                    row["match_id"],
                    row["total_score"],
                    row["survival_waves"],
                    row["victory"],
                    row["analysis_summary"],
                ),
            )
            return cur.lastrowid or 0

    # Queries
    def get_match(self, match_id: str) -> Optional[dict]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM matches WHERE match_id = ?", (match_id,)).fetchone()
            return dict(row) if row else None

    def get_match_actions(self, match_id: str) -> List[dict]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM actions WHERE match_id = ? ORDER BY timestamp ASC", (match_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_match_action_records(self, match_id: str) -> List[ActionRecord]:
        raw_rows = self.get_match_actions(match_id)
        return [db_row_to_action_record(r) for r in raw_rows]

    def get_match_game_states(self, match_id: str) -> List[GameState]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM game_states WHERE match_id = ? ORDER BY frame_idx ASC", (match_id,)
            ).fetchall()
            return [db_row_to_game_state(r) for r in rows]

    def get_match_recommendations(self, match_id: str) -> List[dict]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM recommendations WHERE match_id = ? ORDER BY id ASC", (match_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_player_profile(self) -> dict:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM player_profile WHERE id = 1").fetchone()
            return dict(row) if row else {}

    def update_player_profile(self, updates: Dict[str, Any]) -> None:
        allowed_cols = {
            "merge_aggressiveness",
            "upgrade_priority",
            "ability_usage",
            "risk_tolerance",
            "space_management",
            "total_matches_observed",
        }
        filtered = {k: v for k, v in (updates or {}).items() if k in allowed_cols and v is not None}
        if not filtered:
            return
        with self._get_connection() as conn:
            set_clauses = [f"{k} = ?" for k in filtered.keys()]
            vals = list(filtered.values())
            vals.append(time.time())
            sql = f"UPDATE player_profile SET {', '.join(set_clauses)}, updated_at = ? WHERE id = 1;"
            conn.execute(sql, vals)

    def log_shadow_evaluation(
        self,
        action_id: Any = None,
        recommended_action: str = "",
        ai_confidence: int = 0,
        player_action: str = "",
        outcome_score: float = 0.0,
        ai_score: float = 0.0,
        concordance: Optional[bool] = None,
        match_id: Optional[str] = None,
        state_id: Optional[int] = None,
        state_hash: Optional[str] = None,
        recommendation_timestamp: Optional[float] = None,
        predicted_score: Optional[float] = None,
        actual_outcome: Optional[float] = None,
        difference: Optional[float] = None,
        rationale: Optional[str] = None,
        **kwargs,
    ) -> None:
        if action_id is None and "eval_id" in kwargs:
            action_id = kwargs["eval_id"]
        if not player_action and "actual_action" in kwargs:
            player_action = kwargs["actual_action"]
        if concordance is None and "matched" in kwargs:
            concordance = bool(kwargs["matched"])
        concordance_bool = bool(concordance) if concordance is not None else False

        pred_score = predicted_score if predicted_score is not None else kwargs.get("predicted_score", ai_score)
        act_outcome = actual_outcome
        player_estimate = outcome_score
        pred_num = float(pred_score or 0.0)
        est_num = float(player_estimate or 0.0)
        diff = difference if difference is not None else kwargs.get("difference", round(pred_num - est_num, 1))
        st_hash = state_hash if state_hash is not None else kwargs.get("state_hash", "")
        rec_ts = recommendation_timestamp if recommendation_timestamp is not None else kwargs.get("recommendation_timestamp", time.time())
        rat = rationale if rationale is not None else kwargs.get("rationale", "")

        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO shadow_evaluations (
                    match_id, action_id, state_id, state_hash, recommendation_timestamp,
                    recommended_action, ai_confidence, player_action, predicted_score,
                    actual_outcome, outcome_score, ai_score, difference, rationale,
                    concordance, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    match_id,
                    str(action_id or ""),
                    state_id,
                    st_hash or "",
                    rec_ts or time.time(),
                    recommended_action,
                    ai_confidence,
                    player_action,
                    pred_score,
                    act_outcome,
                    player_estimate,
                    pred_score,
                    diff,
                    rat or "",
                    1 if concordance_bool else 0,
                    time.time(),
                ),
            )

    def get_shadow_evaluations(self, match_id: str) -> List[dict]:
        """Retrieves all shadow comparisons / evaluations for a match."""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM shadow_evaluations WHERE match_id = ? ORDER BY id ASC", (match_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_verified_learning_counts(self):
        with self._get_connection() as conn:
            row = conn.execute("""
                SELECT COUNT(*) AS actions, COUNT(DISTINCT a.match_id) AS matches
                FROM actions a JOIN matches m ON m.match_id = a.match_id
                WHERE m.capture_source = 'REAL_GAME' AND a.event_category = 'PLAYER_ACTION'
                  AND a.lifecycle_state IN ('CONFIRMED', 'COMMITTED') AND a.action_type != 'OTHER'
                  AND a.screenshot_before IS NOT NULL AND a.screenshot_after IS NOT NULL
            """).fetchone()
            return dict(row)

    def get_observation_statistics(self) -> Dict[str, Any]:
        """Returns comprehensive observation statistics."""
        with self._get_connection() as conn:
            matches_count = conn.execute("SELECT COUNT(*) as c FROM matches;").fetchone()["c"]
            states_count = conn.execute("SELECT COUNT(*) as c FROM game_states;").fetchone()["c"]
            actions_count = conn.execute("SELECT COUNT(*) as c FROM actions WHERE event_category = 'PLAYER_ACTION' AND action_type != 'OTHER';").fetchone()["c"]

            merges = conn.execute("SELECT COUNT(*) as c FROM actions WHERE action_type = 'MERGE';").fetchone()["c"]
            upgrades = conn.execute("SELECT COUNT(*) as c FROM actions WHERE action_type = 'UPGRADE';").fetchone()["c"]
            abilities = conn.execute("SELECT COUNT(*) as c FROM actions WHERE action_type IN ('ABILITY', 'HERO_ABILITY');").fetchone()["c"]
            summons = conn.execute("SELECT COUNT(*) as c FROM actions WHERE action_type = 'SUMMON';").fetchone()["c"]

            unknown_states = conn.execute(
                "SELECT COUNT(*) as c FROM game_states WHERE board_json LIKE '%UNKNOWN%' OR mana IS NULL;"
            ).fetchone()["c"]

            avg_conf_row = conn.execute("SELECT AVG(overall_confidence) as a FROM game_states;").fetchone()
            avg_conf = round((avg_conf_row["a"] or 0.0) * 100.0, 1)

            try:
                eval_total = conn.execute("SELECT COUNT(*) as c FROM shadow_evaluations;").fetchone()["c"]
                if eval_total > 0:
                    agreed = conn.execute("SELECT COUNT(*) as c FROM shadow_evaluations WHERE concordance = 1;").fetchone()["c"]
                    agreement_rate = round(agreed / eval_total * 100.0, 1)
                else:
                    agreement_rate = 0.0
            except Exception:
                agreement_rate = 0.0

            # damage_rate (step 4): only rows where the popup feed actually
            # measured something count. NULL means "not measured", never
            # zero damage, so it must not drag the average or correlations.
            try:
                dr_rows = conn.execute(
                    "SELECT damage_rate, wave, danger_level FROM game_states "
                    "WHERE damage_rate IS NOT NULL;"
                ).fetchall()
            except Exception:
                dr_rows = []
            damage_samples = len(dr_rows)
            avg_damage_rate = (
                round(sum(float(r["damage_rate"]) for r in dr_rows) / damage_samples, 1)
                if damage_samples else 0.0
            )
            max_damage_rate = (
                max(float(r["damage_rate"]) for r in dr_rows) if damage_samples else 0.0
            )

            def _pearson(xs, ys):
                n = len(xs)
                if n < 2:
                    return None
                mx = sum(xs) / n
                my = sum(ys) / n
                sxx = sum((x - mx) ** 2 for x in xs)
                syy = sum((y - my) ** 2 for y in ys)
                if sxx <= 0 or syy <= 0:
                    return None
                sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
                return round(sxy / (sxx * syy) ** 0.5, 3)

            wave_pairs = [
                (float(r["wave"]), float(r["damage_rate"]))
                for r in dr_rows if r["wave"] is not None
            ]
            danger_pairs = [
                (float(r["danger_level"]), float(r["damage_rate"]))
                for r in dr_rows if r["danger_level"] is not None
            ]
            damage_wave_corr = _pearson(
                [p[0] for p in wave_pairs], [p[1] for p in wave_pairs]
            )
            damage_danger_corr = _pearson(
                [p[0] for p in danger_pairs], [p[1] for p in danger_pairs]
            )

            return {
                "matches_recorded": matches_count,
                "states_recorded": states_count,
                "actions_recorded": actions_count,
                "merges": merges,
                "summons": summons,
                "upgrades": upgrades,
                "abilities": abilities,
                "unknown_states": unknown_states,
                "detection_accuracy": avg_conf,
                "ai_player_agreement": agreement_rate,
                "damage_rate_samples": damage_samples,
                "avg_damage_rate": avg_damage_rate,
                "max_damage_rate": max_damage_rate,
                "damage_rate_wave_correlation": damage_wave_corr,
                "damage_rate_danger_correlation": damage_danger_corr,
            }

    def close(self) -> None:
        """Explicitly closes database resources and checkpoints WAL (Phase 20)."""
        try:
            with self._get_connection() as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception:
            pass

