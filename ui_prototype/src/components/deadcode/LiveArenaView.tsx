import {
  AlertOctagon,
  ArrowRight,
  Eye,
  Layers,
  Pause,
  Play,
  Sparkles,
  Square,
  Zap,
} from "lucide-react";
import { RushRoyaleArena } from "@/components/combat/RushRoyaleArena";
import { DcCodeCard, DcToggle } from "@/components/deadcode/CodeControls";
import { GlitchText } from "@/components/deadcode/GlitchText";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/SegmentedControl";
import { type MergeMode } from "@/data/mockGameData";
import { getStrings } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

export function LiveArenaView({ store }: { store: AssistantStore }) {
  const t = getStrings(store.language);
  const mergeModes: SegmentedOption<MergeMode>[] = [
    { value: "manual", label: t.modeManual },
    { value: "hotkey", label: t.modeHotkey },
    { value: "autopilot", label: t.modeAutopilot },
  ];
  const isAutopilot = store.mergeMode === "autopilot";
  const maxSummons = Math.floor(store.mana / store.summonCost);
  const liveBind = store.getModuleBind("LiveArena");

  const threatTone =
    store.threatPct >= 70
      ? { color: "var(--sem-stop)", label: "Критическая" }
      : store.threatPct >= 40
        ? { color: "var(--sem-pause)", label: "Повышенная" }
        : { color: "var(--dc-accent)", label: "Низкая" };

  return (
    <div className="flex h-full min-h-0 flex-col gap-2.5 overflow-hidden p-3.5 2xl:p-5">
      {/* DeadCode Module Inspector Header */}
      <div className="flex shrink-0 flex-wrap items-start justify-between gap-2">
        <div>
          <div className="font-mono-num text-[10px] font-semibold uppercase tracking-[0.14em] text-[var(--dc-comment)]">
            COMBAT.PY · МОДУЛЬ
          </div>
          <div className="mt-0.5 flex flex-wrap items-baseline gap-2.5">
            <h2 className="font-serif-dc text-[28px] 2xl:text-[34px] font-normal leading-none tracking-tight text-[var(--dc-ink-100)]">
              <GlitchText
                text="LiveArena"
                enabled={store.glitchesEnabled}
                decodeOnChange={store.decodeOnSwitchEnabled}
                decodeKey={`LiveArena-${store.sessionState === "running" ? 1 : 0}`}
              />
            </h2>
            <span className="font-mono-num text-[13px] text-[var(--dc-comment)]">
              {"{ "}
              {liveBind ? (
                <span className="text-[var(--dc-accent)]">@Bind("{liveBind}")</span>
              ) : (
                <span>3×5 + DXGI</span>
              )}
            </span>
          </div>
          <p className="mt-1 font-mono-num text-[11px] text-[var(--dc-comment)]">
            /** Живой захват WinRR.exe, векторное поле 3×5 и тактический Совет ShadowAI */
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {store.visibility.sessionControls ? (
            <div className="inline-flex items-center gap-1 rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] p-0.5">
              <button
                type="button"
                onClick={() => store.setSessionState("running")}
                className={cn(
                  "inline-flex h-7 cursor-pointer items-center gap-1 rounded-[5px] px-2.5 text-[12px] font-semibold transition-colors",
                  store.sessionState === "running"
                    ? "bg-[var(--sem-start-bg)] text-[var(--sem-start)]"
                    : "text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
                )}
              >
                <Play className="size-3" />
                {t.startBtn}
              </button>
              <button
                type="button"
                onClick={() => store.setSessionState("paused")}
                className={cn(
                  "inline-flex h-7 cursor-pointer items-center gap-1 rounded-[5px] px-2.5 text-[12px] font-semibold transition-colors",
                  store.sessionState === "paused"
                    ? "bg-[var(--sem-pause-bg)] text-[var(--sem-pause)]"
                    : "text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
                )}
              >
                <Pause className="size-3" />
                {t.pauseBtn}
              </button>
              <button
                type="button"
                onClick={() => store.setSessionState("stopped")}
                className={cn(
                  "inline-flex h-7 cursor-pointer items-center gap-1 rounded-[5px] px-2.5 text-[12px] font-semibold transition-colors",
                  store.sessionState === "stopped"
                    ? "bg-[var(--sem-stop-bg)] text-[var(--sem-stop)]"
                    : "text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
                )}
              >
                <Square className="size-3" />
                {t.stopBtn}
              </button>
            </div>
          ) : null}

          <div className="flex items-center gap-2 rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-2.5 py-1 text-[12px]">
            <span className="font-mono-num text-[var(--dc-ink-300)]">
              {store.sessionState === "running" ? t.stateRunning : t.statePaused}
            </span>
            <DcToggle
              ariaLabel="Переключить LiveArena"
              checked={store.sessionState === "running"}
              onChange={(next) => store.setSessionState(next ? "running" : "paused")}
            />
          </div>
        </div>
      </div>

      {/* Sleek Telemetry Row */}
      {store.visibility.telemetryStrip ? (
        <div className="grid shrink-0 grid-cols-2 divide-x divide-[var(--dc-border)] rounded-[10px] border border-[var(--dc-border)] bg-[var(--dc-card-bg)] sm:grid-cols-5">
          <div className="px-3 py-1.5">
            <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
              wave_timer
            </span>
            <div className="font-mono-num text-[16px] 2xl:text-[18px] font-semibold text-[var(--dc-ink-100)]">
              В{store.wave}{" "}
              <span className="text-[11px] font-normal text-[var(--dc-ink-300)]">
                · {store.waveTimerSec}с
              </span>
            </div>
          </div>

          <div className="px-3 py-1.5">
            <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
              mana_pool
            </span>
            <div className="font-mono-num text-[16px] 2xl:text-[18px] font-semibold text-[var(--dc-ink-100)]">
              {store.mana}{" "}
              <span className="text-[11px] font-normal text-[var(--dc-accent)]">
                +{maxSummons}
              </span>
            </div>
          </div>

          <div className="px-3 py-1.5">
            <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
              board_slots
            </span>
            <div className="font-mono-num text-[16px] 2xl:text-[18px] font-semibold text-[var(--dc-ink-100)]">
              {store.boardCount}/15
            </div>
          </div>

          <div className="px-3 py-1.5">
            <div className="flex items-center justify-between font-mono-num text-[10px]">
              <span className="text-[var(--dc-comment)]">threat</span>
              <span style={{ color: threatTone.color }}>
                {store.threatPct}% · {threatTone.label}
              </span>
            </div>
            <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[var(--dc-track)]">
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{
                  width: `${Math.min(100, store.threatPct)}%`,
                  backgroundColor: threatTone.color,
                }}
              />
            </div>
          </div>

          <div className="col-span-2 px-3 py-1.5 sm:col-span-1">
            <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
              total_dps
            </span>
            <div className="font-mono-num text-[16px] 2xl:text-[18px] font-semibold text-[var(--dc-accent)]">
              {(store.totalDps / 1000).toFixed(1)}k
            </div>
          </div>
        </div>
      ) : null}

      {/* Main Split: Live 3x5 Arena + Right Advisor Stack (scroll-safe on compact viewports) */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1.42fr)_minmax(280px,1fr)]">
        <RushRoyaleArena store={store} />

        {/* Right DeadCode AI Advisor & Automation Stack (fits cleanly & scrolls gracefully if needed) */}
        <div className="flex min-h-0 flex-col gap-2.5 overflow-y-auto pr-0.5">
          <DcCodeCard
            title={t.aiAdviceHeader}
            count={`${store.recommendation.confidence}%`}
            icon={<Zap />}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="text-[18px] 2xl:text-[20px] font-semibold leading-tight tracking-tight text-[var(--dc-ink-100)]">
                {store.recommendation.title}
              </div>
              {store.recommendation.fromRank && store.recommendation.resultRank ? (
                <span className="inline-flex shrink-0 items-center gap-1 rounded bg-[var(--dc-well)] px-2 py-0.5 font-mono-num text-[11px] text-[var(--dc-accent)]">
                  Р{store.recommendation.fromRank}
                  <ArrowRight className="size-3" />
                  Р{store.recommendation.resultRank}
                </span>
              ) : null}
            </div>

            {store.visibility.aiReasons ? (
              <div className="flex flex-col gap-1 border-t border-[var(--dc-border)] pt-2 font-mono-num text-[11px] text-[var(--dc-ink-300)]">
                {store.recommendation.reasons.slice(0, 2).map((r, i) => (
                  <div key={i} className="leading-snug">
                    <span className="text-[var(--dc-comment)]">// </span>
                    {r}
                  </div>
                ))}
              </div>
            ) : null}

            {store.visibility.aiAlternatives ? (
              <div className="flex flex-col gap-1 border-t border-[var(--dc-border)] pt-2 text-[11px]">
                {store.recommendation.alternatives.slice(0, 2).map((a) => (
                  <div
                    key={a.label}
                    className="flex items-center justify-between text-[var(--dc-ink-300)]"
                  >
                    <span className="truncate">{a.label}</span>
                    <span className="ml-2 font-mono-num text-[var(--dc-accent)]">
                      {a.score}
                    </span>
                  </div>
                ))}
              </div>
            ) : null}

            {store.visibility.quickActions ? (
              <div className="grid grid-cols-2 gap-2 pt-1">
                <button
                  type="button"
                  onClick={store.executeBestMove}
                  className="inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[6px] bg-[var(--dc-accent)] px-3 text-[12px] font-semibold text-[#050808] hover:opacity-90"
                >
                  <Zap className="size-3.5" />
                  {t.mergeBtn} [F8]
                </button>
                <button
                  type="button"
                  onClick={store.summonPawn}
                  className="inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[6px] border border-[var(--dc-border-strong)] bg-[var(--dc-well)] px-3 text-[12px] font-medium text-[var(--dc-ink-100)] hover:bg-white/[0.04]"
                >
                  <Sparkles className="size-3.5 text-[var(--dc-accent)]" />
                  {t.summonBtn} [F7]
                </button>
              </div>
            ) : null}
          </DcCodeCard>

          <DcCodeCard title={t.modeAndSurfaces} count="3">
            <SegmentedControl
              ariaLabel="Режим слияния"
              options={mergeModes}
              value={store.mergeMode}
              onChange={store.setMergeMode}
              size="sm"
              tone={isAutopilot ? "danger" : "default"}
              fullWidth
            />

            {isAutopilot ? (
              <div className="flex items-center justify-between gap-2 rounded-[6px] border border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] px-2.5 py-1.5 text-[12px]">
                <span className="flex items-center gap-1.5 font-medium text-[var(--dc-ink-100)]">
                  <AlertOctagon className="size-4 text-[var(--sem-stop)]" />
                  Авто-пилот активен
                </span>
                <button
                  type="button"
                  onClick={store.emergencyStop}
                  className="h-6 cursor-pointer rounded bg-[var(--sem-stop)] px-2 font-mono-num text-[11px] font-bold text-white"
                >
                  СТОП F10
                </button>
              </div>
            ) : null}

            <div className="grid grid-cols-2 gap-2 pt-0.5">
              <button
                type="button"
                onClick={() => store.setMiniHudVisible(!store.miniHudVisible)}
                className={cn(
                  "inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[6px] border text-[12px] font-medium",
                  store.miniHudVisible
                    ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                    : "border-[var(--dc-border)] bg-[var(--dc-well)] text-[var(--dc-ink-300)]",
                )}
              >
                <Eye className="size-3.5" />
                {t.miniHudLabel}
              </button>
              <button
                type="button"
                onClick={() => store.setEspEnabled(!store.espEnabled)}
                className={cn(
                  "inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[6px] border text-[12px] font-medium",
                  store.espEnabled
                    ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                    : "border-[var(--dc-border)] bg-[var(--dc-well)] text-[var(--dc-ink-300)]",
                )}
              >
                <Layers className="size-3.5" />
                {t.espLayersLabel}
              </button>
            </div>
          </DcCodeCard>
        </div>
      </div>
    </div>
  );
}
