"""
Rush Royale Self-Play & Interactive Match Simulation Engine.

Simulates match progression, mana economy, wave scaling, and bosses
with full integration of AI #2 (MoveEvaluator, BoardSimulator, BossAdvisor).
Can run in:
1. Interactive Visual / Real-Time Mode: watch AI play and make decisions on live board.
2. Fast Monte-Carlo Training Mode: simulate 100+ matches in seconds to measure win rates and calibrate strategy.
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai.board_simulator import BoardSimulator
from ai.boss_advisor import BossAdvisor
from ai.move_evaluator import MoveEvaluator
from ai.move_generator import MoveGenerator
from ai.recommendation_engine import AIConfidenceState, RecommendationEngine
from game.board import Board
from game.cell import Cell
from game.game_state import GameState
from vision.mock_generator import MockFrameGenerator, UNIT_PALETTE


class MatchSimulationGame:
    """Complete discrete Rush Royale game simulator."""

    def __init__(
        self,
        deck: Optional[List[str]] = None,
        evaluator: Optional[MoveEvaluator] = None,
    ):
        self.deck = deck or ["Clock", "ColdMage", "Priestess", "Shaman", "Witch"]
        self.rec_engine = RecommendationEngine()
        self.evaluator = evaluator or self.rec_engine.evaluator
        self.simulator = BoardSimulator()
        self.boss_advisor = BossAdvisor()
        self.frame_gen = MockFrameGenerator()
        self.reset()

    def reset(self) -> None:
        self.board = Board()
        self.mana = 500
        self.summon_count = 0
        self.wave = 1
        self.wave_timer = 30.0
        self.total_damage_dealt = 0.0
        self.match_over = False
        self.victory = False
        self.loss_reason = ""
        self.history: List[str] = []
        self.bosses = ["Tribunal", "Bedlam", "Warlock", "Puppeteer"]
        self.current_boss = "Tribunal"

        # Initial summons (4 units)
        for _ in range(4):
            self.summon()

    @property
    def summon_cost(self) -> int:
        return 100 + self.summon_count * 10

    def summon(self) -> bool:
        free_cells = self.board.free_cells
        if not free_cells or self.mana < self.summon_cost:
            return False

        cell = random.choice(free_cells)
        unit = random.choice(self.deck)
        cell.occupied = True
        cell.unit_type = unit
        cell.rank = 1
        cell.confidence = 0.98

        cost_paid = self.summon_cost
        self.mana -= cost_paid
        self.summon_count += 1
        self.history.append(f"Summoned {unit} (Rank 1) at {cell.label} (Cost: {cost_paid})")
        return True

    def calculate_board_dps(self) -> float:
        """Computes current DPS of the board."""
        total_dps = 0.0
        clock_count = 0
        coldmage_count = 0

        # Base DPS values per unit
        base_dps = {
            "Clock": 40.0,
            "ColdMage": 85.0,
            "Priestess": 70.0,
            "Shaman": 110.0,
            "Witch": 95.0,
            "Inquisitor": 250.0,
            "Cultist": 220.0,
            "BladeDancer": 230.0,
            "Monk": 240.0,
            "DemonHunter": 210.0,
        }

        occupied_cells = [c for c in self.board.cells if not c.is_empty and c.rank > 0]
        for c in occupied_cells:
            unit = c.unit_type
            mult = 2.0 ** (c.rank - 1)
            dps = base_dps.get(unit, 60.0) * mult
            total_dps += dps
            if unit == "Clock":
                clock_count += 1
            elif unit == "ColdMage":
                coldmage_count += 1

        # Synergy bonuses
        if clock_count >= 1:
            total_dps *= (1.0 + 0.08 * min(4, clock_count))
        if coldmage_count >= 1:
            total_dps *= 1.15  # Slow down allows more hits

        return total_dps

    def required_dps_for_wave(self, wave: int) -> float:
        """Required DPS to pass wave without leaking monsters."""
        return 220.0 * (1.35 ** (wave - 1))

    def step(self) -> Dict[str, Any]:
        """Execute one simulation step (AI decision + combat resolution)."""
        if self.match_over:
            return {"status": "MATCH_OVER", "victory": self.victory}

        # Build GameState
        state = GameState(
            board=self.board,
            mana=self.mana,
            wave=self.wave,
            summon_cost=self.summon_cost,
            upcoming_boss=self.current_boss,
            boss_timer_sec=self.wave_timer,
            danger_level=min(1.0, self.required_dps_for_wave(self.wave) / max(1.0, self.calculate_board_dps())),
        )

        # 1. AI Decision: Evaluate best available move
        recs = self.rec_engine.get_top_recommendations(
            state, confidence_state=AIConfidenceState.READY, top_n=3
        )
        best_move = recs[0] if recs else None

        executed_action = None

        # Logic: If best move is a profitable merge, execute it
        if best_move and best_move.action_type.value == "MERGE" and best_move.score > 2.5:
            if best_move.source_cell and best_move.target_cell:
                c1 = self.board.get_cell_by_label(best_move.source_cell)
                c2 = self.board.get_cell_by_label(best_move.target_cell)
                if c1 and c2 and c1.is_mergeable_with(c2):
                    target_rank = min(7, c1.rank + 1)
                    new_unit = random.choice(self.deck)
                    c2.unit_type = new_unit
                    c2.rank = target_rank
                    c1.occupied = False
                    c1.unit_type = "EMPTY"
                    c1.rank = 0
                    executed_action = f"MERGE {best_move.source_cell} -> {best_move.target_cell} => {new_unit} R{target_rank} (Score: {best_move.score:.1f})"
                    self.history.append(executed_action)

        if not executed_action and self.mana >= self.summon_cost and self.board.free_cells:
            # Summon if affordable and no urgent merge
            cost_before = self.summon_cost
            if self.summon():
                executed_action = f"SUMMON (Cost {cost_before} Mana)"

        # 2. Combat resolution
        dps = self.calculate_board_dps()
        req_dps = self.required_dps_for_wave(self.wave)
        self.mana += int(15 + self.wave * 4)  # Mana from creep kills

        self.wave_timer -= 2.0
        if self.wave_timer <= 0.0:
            # Wave Boss check
            if dps >= req_dps * 0.85:
                # Wave cleared!
                self.wave += 1
                self.wave_timer = 30.0
                boss_idx = (self.wave - 1) % len(self.bosses)
                self.current_boss = self.bosses[boss_idx]
                self.history.append(f"=== WAVE {self.wave - 1} CLEARED! Advancing to Wave {self.wave} (Boss: {self.current_boss}) ===")
                if self.wave >= 8:
                    self.match_over = True
                    self.victory = True
            else:
                # Overwhelmed
                self.match_over = True
                self.victory = False
                self.loss_reason = f"Overwhelmed on Wave {self.wave} (DPS: {dps:.0f} vs Req: {req_dps:.0f})"
                self.history.append(f"*** DEFEAT: {self.loss_reason} ***")

        return {
            "wave": self.wave,
            "mana": self.mana,
            "dps": dps,
            "req_dps": req_dps,
            "action": executed_action,
            "best_move": best_move.action_summary if best_move else "Hold",
            "score": best_move.score if best_move else 0.0,
            "state": state,
        }

    def render_frame(self, state: GameState, last_action: str = "") -> np.ndarray:
        """Renders live simulated game view with overlay."""
        frame = self.frame_gen.generate_frame(state)
        # Position banner at the TOP (below WAVE bar at y=60, inside track area)
        h, w = frame.shape[:2]
        banner_y1 = 68
        banner_y2 = 126
        cv2.rectangle(frame, (12, banner_y1), (w - 12, banner_y2), (25, 20, 35), -1)
        cv2.rectangle(frame, (12, banner_y1), (w - 12, banner_y2), (0, 240, 255), 2)

        txt = last_action[:45] if last_action else "AI: Evaluating board..."
        cv2.putText(frame, f"AI ACTION: {txt}", (20, banner_y1 + 24), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (255, 255, 255), 1)
        dps_txt = f"DPS: {self.calculate_board_dps():.0f} | Target: {self.required_dps_for_wave(self.wave):.0f} | Boss: {self.current_boss}"
        cv2.putText(frame, dps_txt, (20, banner_y1 + 48), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (100, 255, 100), 1)
        return frame


def run_visual_simulation(delay_ms: int = 500, deck: Optional[List[str]] = None):
    """Runs an interactive graphical demo window showing AI self-play."""
    game = MatchSimulationGame(deck=deck)
    print("=" * 65)
    print("  RUSH ROYALE AI INTERACTIVE SELF-PLAY GAME SIMULATOR")
    print(f"  Deck: {', '.join(game.deck)}")
    print("  Controls: Press [SPACE] to pause/step, [R] to restart, [Q/ESC] to exit.")
    print("=" * 65)

    window_name = "Rush Royale AI - Live Game Simulation"
    cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)

    step_count = 0
    paused = False
    last_action = "Match Started"

    try:
        while True:
            # Check if user closed the window with the mouse [X] button
            try:
                if cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1:
                    break
            except Exception:
                break

            if not paused and not game.match_over:
                res = game.step()
                last_action = res.get("action") or "Holding board (No profitable merge)"
                step_count += 1
                print(f"Step {step_count:03d} | Wave {game.wave} | Mana {game.mana} | DPS {game.calculate_board_dps():.0f} | {last_action}", flush=True)

            # Render frame
            state = GameState(
                board=game.board,
                mana=game.mana,
                wave=game.wave,
                summon_cost=game.summon_cost,
                upcoming_boss=game.current_boss,
                boss_timer_sec=game.wave_timer,
            )
            frame = game.render_frame(state, last_action)

            if game.match_over:
                msg = "VICTORY! ALL WAVES CLEARED" if game.victory else f"DEFEAT: {game.loss_reason}"
                color = (0, 255, 0) if game.victory else (0, 0, 255)
                cv2.putText(frame, msg, (30, 220), cv2.FONT_HERSHEY_DUPLEX, 0.65, color, 2)

            cv2.imshow(window_name, frame)
            key = cv2.waitKey(delay_ms if not paused else 50) & 0xFF

            # Exit immediately on ESC, Q, Enter
            if key in (27, ord("q"), ord("Q"), 13):
                break
            elif key == ord(" "):
                paused = not paused
                print(f"Simulation {'PAUSED' if paused else 'RESUMED'}", flush=True)
            elif key in (ord("r"), ord("R")):
                game.reset()
                step_count = 0
                paused = False
                last_action = "Restarted"
                print("Simulation restarted!", flush=True)
    finally:
        cv2.destroyAllWindows()
        for _ in range(5):
            cv2.waitKey(1)


def run_batch_simulation(num_matches: int = 100, deck: Optional[List[str]] = None):
    """Fast Monte-Carlo simulation to evaluate win rate and strategy."""
    print("=" * 65)
    print(f"  RUNNING HIGH-SPEED BATCH SIMULATION ({num_matches} MATCHES)")
    print("=" * 65)

    game = MatchSimulationGame(deck=deck)
    victories = 0
    waves_reached = []
    start_t = time.time()

    for m in range(1, num_matches + 1):
        game.reset()
        steps = 0
        while not game.match_over and steps < 200:
            game.step()
            steps += 1

        if game.victory:
            victories += 1
        waves_reached.append(game.wave)

        if m % (max(1, num_matches // 10)) == 0 or m == num_matches:
            cur_wr = (victories / m) * 100
            print(f"  Match {m:04d}/{num_matches} | Win Rate: {cur_wr:.1f}% | Avg Wave: {np.mean(waves_reached):.2f}")

    elapsed = time.time() - start_t
    print("-" * 65)
    print(f"  Batch complete in {elapsed:.2f}s ({num_matches / elapsed:.1f} matches/sec)")
    print(f"  Overall Win Rate: {victories}/{num_matches} ({victories / num_matches * 100:.1f}%)")
    print(f"  Average Wave: {np.mean(waves_reached):.2f} (Max: {max(waves_reached)}, Min: {min(waves_reached)})")
    print("=" * 65)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Rush Royale Self-Play & Interactive Simulator")
    parser.add_argument("--batch", type=int, default=0, help="Run N fast batch matches without GUI")
    parser.add_argument("--speed", type=int, default=400, help="Step delay in milliseconds (default: 400ms)")
    args = parser.parse_args()

    if args.batch > 0:
        run_batch_simulation(num_matches=args.batch)
    else:
        run_visual_simulation(delay_ms=args.speed)
