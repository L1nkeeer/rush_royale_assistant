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
import { DcDropdown } from "@/components/deadcode/DcDropdown";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/SegmentedControl";
import { Switch } from "@/components/ui/Switch";
import {
  type DeckArchetype,
  type MergeMode,
} from "@/data/mockGameData";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

const MERGE_MODE_OPTIONS: SegmentedOption<MergeMode>[] = [
  { value: "manual", label: "Ручной" },
  { value: "hotkey", label: "По кнопке F8" },
  { value: "autopilot", label: "Авто-пилот F9" },
];

const ARCHETYPES: DeckArchetype[] = [
  "Авто",
  "Культист",
  "Танцовщица",
  "Инквизитор",
  "Монах",
  "ДХ",
  "Универсал",
];

function MiniSparkline({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(1, max - min);
  const d = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * 68;
      const y = 18 - ((v - min) / span) * 14;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg viewBox="0 0 68 20" className="h-5 w-16 shrink-0" aria-hidden="true">
      <path
        d={d}
        fill="none"
        stroke="var(--primary)"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function CombatRoom({ store }: { store: AssistantStore }) {
  const threatTone =
    store.threatPct >= 70
      ? { color: "var(--sem-stop)", label: "Критическая" }
      : store.threatPct >= 40
        ? { color: "var(--sem-pause)", label: "Повышенная" }
        : { color: "var(--sem-start)", label: "Низкая" };

  const isAutopilot = store.mergeMode === "autopilot";
  const maxSummons = Math.floor(store.mana / store.summonCost);

  return (
    <div className="grid h-full min-h-0 grid-cols-1 gap-3 lg:grid-cols-[minmax(0,68fr)_minmax(350px,32fr)]">
      {/* LEFT STAGE (68%): Unified Telemetry Strip + Rush Royale Arena */}
      <section className="flex min-h-0 flex-col gap-2.5">
        {store.visibility.telemetryStrip ? (
          <div className="grid grid-cols-2 divide-x divide-[var(--border)] rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] sm:grid-cols-5">
            {/* Wave & Timer */}
            <div className="flex flex-col justify-center px-3.5 py-2.5">
              <span className="text-[12px] text-[var(--p-ink-400)]">Волна и таймер</span>
              <div className="mt-0.5 flex items-baseline gap-1.5 font-mono-num">
                <span className="text-[21px] font-semibold leading-none text-[var(--p-ink-100)]">
                  {store.wave}
                </span>
                <span className="text-[12px] text-[var(--p-ink-300)]">
                  {store.waveTimerSec} с
                </span>
              </div>
            </div>

            {/* Mana & Summons */}
            <div className="flex flex-col justify-center px-3.5 py-2.5">
              <span className="text-[12px] text-[var(--p-ink-400)]">Мана · Призыв</span>
              <div className="mt-0.5 flex items-baseline gap-1.5 font-mono-num">
                <span className="text-[21px] font-semibold leading-none text-[var(--p-ink-100)]">
                  {store.mana}
                </span>
                <span className="text-[12px] text-[var(--primary)]">
                  +{maxSummons} шт
                </span>
              </div>
            </div>

            {/* Board N/15 */}
            <div className="flex flex-col justify-center px-3.5 py-2.5">
              <span className="text-[12px] text-[var(--p-ink-400)]">Стол</span>
              <div className="mt-0.5 flex items-baseline gap-1.5 font-mono-num">
                <span className="text-[21px] font-semibold leading-none text-[var(--p-ink-100)]">
                  {store.boardCount}/15
                </span>
                <span className="text-[12px] text-[var(--p-ink-300)]">
                  {15 - store.boardCount} своб.
                </span>
              </div>
            </div>

            {/* Threat % with Bullet Bar */}
            {store.visibility.threatBar ? (
              <div className="flex flex-col justify-center px-3.5 py-2.5">
                <div className="flex items-center justify-between text-[12px]">
                  <span className="text-[var(--p-ink-400)]">Угроза</span>
                  <span
                    className="font-mono-num font-semibold"
                    style={{ color: threatTone.color }}
                  >
                    {store.threatPct}% · {threatTone.label}
                  </span>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[var(--p-obsidian-950)]">
                  <div
                    className="h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${Math.min(100, store.threatPct)}%`,
                      backgroundColor: threatTone.color,
                    }}
                  />
                </div>
              </div>
            ) : (
              <div className="flex flex-col justify-center px-3.5 py-2.5">
                <span className="text-[12px] text-[var(--p-ink-400)]">Герой</span>
                <span className="mt-0.5 font-mono-num text-[16px] font-semibold text-[var(--p-ink-100)]">
                  {store.heroReadyInSec === 0 ? "Готов" : `КД ${store.heroReadyInSec}с`}
                </span>
              </div>
            )}

            {/* Total Board DPS + Inline Sparkline */}
            <div className="col-span-2 flex items-center justify-between gap-2 px-3.5 py-2.5 sm:col-span-1">
              <div className="min-w-0">
                <span className="block text-[12px] text-[var(--p-ink-400)]">
                  Суммарный DPS
                </span>
                <span className="mt-0.5 block font-mono-num text-[21px] font-semibold leading-none text-[var(--p-ink-100)]">
                  {(store.totalDps / 1000).toFixed(1)}k
                </span>
              </div>
              {store.visibility.dpsSparkline ? (
                <MiniSparkline values={store.dpsHistory} />
              ) : null}
            </div>
          </div>
        ) : null}

        <RushRoyaleArena store={store} />
      </section>

      {/* RIGHT TACTICAL CONSOLE (32%): De-boxed, clear visual hierarchy */}
      <aside className="flex min-h-0 flex-col overflow-y-auto rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)]">
        {/* SECTION 1: HERO AI ADVISOR (Elevated matte surface #1E1D21 for instant focal scan) */}
        <div className="flex flex-col gap-3 bg-[#1E1D21] p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12px] font-medium text-[var(--p-ink-300)]">
              Совет ИИ · ShadowAI
            </span>
            <span className="rounded bg-[var(--accent-tint)] px-2 py-0.5 font-mono-num text-[11px] font-semibold text-[var(--primary)]">
              Уверенность {store.recommendation.confidence}%
            </span>
          </div>

          <div className="flex items-center justify-between gap-2">
            <h2 className="font-display text-[22px] font-bold leading-tight tracking-tight text-[var(--p-ink-100)]">
              {store.recommendation.title}
            </h2>
            {store.recommendation.fromName && store.recommendation.toName ? (
              <span className="inline-flex shrink-0 items-center gap-1 rounded bg-[var(--p-obsidian-950)] px-2.5 py-1 font-mono-num text-[12px] font-medium text-[var(--p-ink-200)]">
                Р{store.recommendation.fromRank}
                <ArrowRight className="size-3.5 text-[var(--primary)]" />
                Р{store.recommendation.resultRank}
              </span>
            ) : null}
          </div>

          {store.visibility.aiReasons ? (
            <ul className="flex flex-col gap-1.5 text-[13px] leading-snug text-[var(--p-ink-200)]">
              {store.recommendation.reasons.slice(0, 3).map((reason, idx) => (
                <li key={idx} className="flex items-start gap-2">
                  <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-[var(--primary)]" />
                  <span>{reason}</span>
                </li>
              ))}
            </ul>
          ) : null}

          {store.visibility.aiAlternatives ? (
            <div className="flex flex-col gap-1 border-t border-[var(--border)]/70 pt-2.5">
              <span className="text-[11px] font-medium text-[var(--p-ink-400)]">
                Альтернативные ходы
              </span>
              {store.recommendation.alternatives.map((alt) => (
                <div
                  key={alt.label}
                  className="flex items-center justify-between text-[12px] text-[var(--p-ink-300)]"
                >
                  <span className="truncate">{alt.label}</span>
                  <span className="ml-2 shrink-0 font-mono-num font-medium text-[var(--p-ink-200)]">
                    {alt.score}
                  </span>
                </div>
              ))}
            </div>
          ) : null}

          {store.visibility.lastMoveEval ? (
            <div className="flex items-center justify-between border-t border-[var(--border)]/70 pt-2 text-[12px]">
              <span className="truncate text-[var(--p-ink-300)]">
                Прошлый ход:{" "}
                <strong className="font-medium text-[var(--p-ink-100)]">
                  {store.recommendation.lastMoveEval.verdict}
                </strong>
              </span>
              <span className="shrink-0 font-mono-num font-medium text-[var(--sem-start)]">
                Согласие {store.recommendation.lastMoveEval.agreementPct}%
              </span>
            </div>
          ) : null}

          {store.visibility.quickActions ? (
            <div className="grid grid-cols-2 gap-2 pt-0.5">
              <button
                type="button"
                onClick={store.executeBestMove}
                className="inline-flex h-9 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] bg-[var(--primary)] px-3 text-[13px] font-semibold text-[var(--primary-foreground)] transition-opacity hover:opacity-90"
              >
                <Zap className="size-4" />
                <span>Слить [F8]</span>
              </button>
              <button
                type="button"
                onClick={store.summonPawn}
                className="inline-flex h-9 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border-0 bg-[var(--p-obsidian-800)] px-3 text-[13px] font-medium text-[var(--p-ink-100)] transition-colors hover:bg-[var(--p-obsidian-700)]"
              >
                <Sparkles className="size-4 text-[var(--primary)]" />
                <span>Призвать [F7]</span>
              </button>
            </div>
          ) : null}
        </div>

        {/* SECTION 2: AUTOMATION */}
        {store.visibility.automationPanel ? (
          <div className="flex flex-col gap-3 border-t border-[var(--border)] p-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12px] font-medium text-[var(--p-ink-300)]">
                Автоматизация и колода
              </span>
              <DcDropdown
                ariaLabel="Архетип колоды"
                value={store.deckArchetype}
                options={ARCHETYPES.map((arch) => ({ value: arch, label: arch }))}
                onChange={(v) => store.setDeckArchetype(v as DeckArchetype)}
                className="h-7 min-w-[130px] bg-[var(--p-obsidian-950)]"
                menuMinWidth={150}
              />
            </div>

            <SegmentedControl
              ariaLabel="Режим слияния"
              options={MERGE_MODE_OPTIONS}
              value={store.mergeMode}
              onChange={(mode) => {
                store.setMergeMode(mode);
                if (mode === "autopilot") {
                  store.showToast("Авто-пилот включён (Аварийный стоп: F10 / Esc)");
                }
              }}
              size="sm"
              tone={isAutopilot ? "danger" : "default"}
              fullWidth
            />

            {isAutopilot ? (
              <div className="flex items-center justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] px-3 py-2">
                <div className="flex items-center gap-2 text-[12px] font-medium text-[var(--p-ink-100)]">
                  <AlertOctagon className="size-4 shrink-0 text-[var(--sem-stop)]" />
                  <span>Авто-пилот управляет полем</span>
                </div>
                <button
                  type="button"
                  onClick={store.emergencyStop}
                  className="h-7 shrink-0 cursor-pointer rounded bg-[var(--sem-stop)] px-2.5 font-mono-num text-[11px] font-bold text-white transition-opacity hover:opacity-90"
                >
                  СТОП F10
                </button>
              </div>
            ) : null}

            <div className="flex flex-col gap-2.5 text-[13px]">
              <div className="flex items-center justify-between">
                <span className="text-[var(--p-ink-200)]">Авто-призыв пешек</span>
                <Switch
                  ariaLabel="Авто-призыв пешек"
                  checked={store.autoSummon}
                  onChange={store.setAutoSummon}
                />
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[var(--p-ink-200)]">Авто-способность героя</span>
                <Switch
                  ariaLabel="Авто-способность героя"
                  checked={store.autoHero}
                  onChange={store.setAutoHero}
                />
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[var(--p-ink-200)]">Авто-заклинание</span>
                <Switch
                  ariaLabel="Авто-заклинание"
                  checked={store.autoSpell}
                  onChange={store.setAutoSpell}
                />
              </div>
            </div>
          </div>
        ) : null}

        {/* SECTION 3: FIXED SEMANTIC TRANSPORT + OVER-GAME SURFACES */}
        <div className="mt-auto flex flex-col gap-2.5 border-t border-[var(--border)] bg-[var(--p-obsidian-950)]/70 p-4">
          {store.visibility.sessionControls ? (
            <div className="grid grid-cols-3 gap-2">
              <button
                type="button"
                onClick={() => store.setSessionState("running")}
                className={cn(
                  "inline-flex h-9 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border text-[13px] font-semibold transition-colors",
                  store.sessionState === "running"
                    ? "border-[var(--sem-start-border)] bg-[var(--sem-start-bg)] text-[var(--sem-start)]"
                    : "border-transparent bg-[var(--p-obsidian-900)] text-[var(--p-ink-200)] hover:bg-[var(--p-obsidian-800)]",
                )}
              >
                <Play className="size-3.5" />
                <span>Старт</span>
              </button>
              <button
                type="button"
                onClick={() => store.setSessionState("paused")}
                className={cn(
                  "inline-flex h-9 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border text-[13px] font-semibold transition-colors",
                  store.sessionState === "paused"
                    ? "border-[var(--sem-pause-border)] bg-[var(--sem-pause-bg)] text-[var(--sem-pause)]"
                    : "border-transparent bg-[var(--p-obsidian-900)] text-[var(--p-ink-200)] hover:bg-[var(--p-obsidian-800)]",
                )}
              >
                <Pause className="size-3.5" />
                <span>Пауза</span>
              </button>
              <button
                type="button"
                onClick={() => store.setSessionState("stopped")}
                className={cn(
                  "inline-flex h-9 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border text-[13px] font-semibold transition-colors",
                  store.sessionState === "stopped"
                    ? "border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] text-[var(--sem-stop)]"
                    : "border-transparent bg-[var(--p-obsidian-900)] text-[var(--p-ink-200)] hover:bg-[var(--p-obsidian-800)]",
                )}
              >
                <Square className="size-3.5" />
                <span>Стоп</span>
              </button>
            </div>
          ) : null}

          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => store.setMiniHudVisible(!store.miniHudVisible)}
              className={cn(
                "inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border px-2 text-[12px] font-medium transition-colors",
                store.miniHudVisible
                  ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--p-ink-100)]"
                  : "border-transparent bg-[var(--p-obsidian-900)] text-[var(--p-ink-300)] hover:bg-[var(--p-obsidian-800)] hover:text-[var(--p-ink-100)]",
              )}
            >
              <Eye className="size-3.5" />
              <span>Мини-HUD</span>
            </button>
            <button
              type="button"
              onClick={() => store.setEspEnabled(!store.espEnabled)}
              className={cn(
                "inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border px-2 text-[12px] font-medium transition-colors",
                store.espEnabled
                  ? "border-[var(--sem-patina)] bg-[var(--sem-patina-bg)] text-[var(--p-ink-100)]"
                  : "border-transparent bg-[var(--p-obsidian-900)] text-[var(--p-ink-300)] hover:bg-[var(--p-obsidian-800)] hover:text-[var(--p-ink-100)]",
              )}
            >
              <Layers className="size-3.5" />
              <span>ESP-оверлей</span>
            </button>
          </div>
        </div>
      </aside>
    </div>
  );
}
