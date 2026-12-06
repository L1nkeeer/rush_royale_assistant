import {
  AlertOctagon,
  Bot,
  CheckCircle2,
  Coins,
  Play,
  ShieldCheck,
  Square,
  Swords,
  Timer,
  Trophy,
} from "lucide-react";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/SegmentedControl";
import { Switch } from "@/components/ui/Switch";
import { cn } from "@/lib/utils";
import type { AssistantStore, FarmMode } from "@/state/useAssistantState";

const FARM_MODE_OPTIONS: SegmentedOption<FarmMode>[] = [
  { value: "coop_ch6", label: "Кооп: Глава 6" },
  { value: "coop_endless", label: "Кооп: Бесконечный" },
  { value: "pvp", label: "PvP" },
];

const FARM_STAGES = [
  "Ожидание лобби",
  "Поиск и старт боя",
  "Активный бой (Авто-слияние)",
  "Экран награды и золота",
  "Пауза перед следующим циклом",
];

export function FarmRoom({ store }: { store: AssistantStore }) {
  return (
    <div className="mx-auto flex h-full w-full max-w-6xl flex-col gap-3 overflow-y-auto pr-1">
      {/* Top Hero Row */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
        <div className="flex items-center gap-3">
          <span
            className={cn(
              "flex size-10 items-center justify-center rounded-lg border",
              store.farmRunning
                ? "border-[var(--sem-start-border)] bg-[var(--sem-start-bg)] text-[var(--sem-start)]"
                : "border-[var(--border)] bg-[var(--p-obsidian-950)] text-[var(--primary)]",
            )}
          >
            <Bot className="size-5" />
          </span>
          <div>
            <h1 className="font-display text-lg font-semibold text-[var(--p-ink-100)]">
              Авто-фарм и серийные бои
            </h1>
            <p className="text-xs text-[var(--p-ink-300)]">
              Автоматический запуск матчей, контроль боёв по архетипу «{store.deckArchetype}» и сбор наград
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              store.setFarmRunning(!store.farmRunning);
              store.showToast(
                store.farmRunning ? "Цикл авто-фарма остановлен" : "Авто-фарм запущен",
              );
            }}
            className={cn(
              "inline-flex h-9 cursor-pointer items-center gap-2 rounded-[var(--radius-control)] border px-4 text-xs font-semibold transition-colors",
              store.farmRunning
                ? "border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] text-[var(--sem-stop)]"
                : "border-[var(--sem-start-border)] bg-[var(--sem-start-bg)] text-[var(--sem-start)]",
            )}
          >
            {store.farmRunning ? <Square className="size-3.5" /> : <Play className="size-3.5" />}
            <span>{store.farmRunning ? "Остановить цикл" : "Запустить авто-фарм"}</span>
          </button>

          <button
            type="button"
            onClick={store.emergencyStop}
            className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-[var(--radius-control)] border border-[var(--sem-stop-border)] bg-[var(--p-obsidian-950)] px-3 text-xs font-medium text-[var(--sem-stop)] hover:bg-[var(--sem-stop-bg)]"
          >
            <AlertOctagon className="size-3.5" />
            <span>Стоп F10</span>
          </button>
        </div>
      </div>

      {/* Main 2-column grid */}
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        {/* Left: Mode, Limit & Live Cycle Pipeline */}
        <div className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
          <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
            Режим и лимит серии
          </h2>

          <SegmentedControl
            ariaLabel="Режим авто-фарма"
            options={FARM_MODE_OPTIONS}
            value={store.farmMode}
            onChange={store.setFarmMode}
            fullWidth
          />

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] pt-3">
            <div>
              <div className="text-xs font-medium text-[var(--p-ink-100)]">
                Лимит боёв в сессии
              </div>
              <div className="text-[11px] text-[var(--p-ink-400)]">
                Укажите 0 для бесконечной серии или точное число матчей
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              {[0, 5, 10, 25].map((lim) => (
                <button
                  key={lim}
                  type="button"
                  onClick={() => store.setFarmBattleLimit(lim)}
                  className={cn(
                    "h-8 min-w-10 cursor-pointer rounded-[var(--radius-control)] border px-2.5 font-mono-num text-xs font-medium transition-colors",
                    store.farmBattleLimit === lim
                      ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--primary)]"
                      : "border-[var(--border)] bg-[var(--p-obsidian-950)] text-[var(--p-ink-300)] hover:text-[var(--p-ink-100)]",
                  )}
                >
                  {lim === 0 ? "∞" : lim}
                </button>
              ))}
            </div>
          </div>

          <div className="border-t border-[var(--border)] pt-3">
            <div className="mb-2 flex items-center justify-between text-xs">
              <span className="font-medium text-[var(--p-ink-200)]">
                Текущий шаг автомата
              </span>
              <span className="font-mono-num text-[var(--p-ink-300)]">
                {store.farmRunning ? "Цикл активен" : "Ожидает старта"}
              </span>
            </div>

            <div className="flex flex-col gap-1.5">
              {FARM_STAGES.map((stage, idx) => {
                const active = store.farmRunning && store.farmStage === idx;
                const passed = store.farmRunning && idx < store.farmStage;
                return (
                  <div
                    key={stage}
                    className={cn(
                      "flex items-center justify-between rounded-[var(--radius-control)] border px-3 py-2 text-xs",
                      active
                        ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--p-ink-100)]"
                        : "border-[var(--border)] bg-[var(--p-obsidian-950)] text-[var(--p-ink-300)]",
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <span className="font-mono-num text-[11px] text-[var(--p-ink-400)]">
                        0{idx + 1}
                      </span>
                      <span>{stage}</span>
                    </div>
                    {active ? (
                      <span className="font-mono-num text-[11px] font-semibold text-[var(--primary)]">
                        Выполняется
                      </span>
                    ) : passed ? (
                      <CheckCircle2 className="size-3.5 text-[var(--sem-start)]" />
                    ) : (
                      <span className="text-[11px] text-[var(--p-ink-500)]">—</span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* Right: Stats & Safety Rules */}
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 divide-x divide-y divide-[var(--border)] overflow-hidden rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)]">
            <div className="p-3.5">
              <div className="flex items-center gap-1.5 text-xs text-[var(--p-ink-400)]">
                <Swords className="size-3.5 text-[var(--primary)]" />
                <span>Сыграно боёв</span>
              </div>
              <div className="mt-1 font-mono-num text-2xl font-semibold text-[var(--p-ink-100)]">
                {store.farmStats.battles}
                <span className="ml-1.5 text-xs font-normal text-[var(--p-ink-400)]">
                  / {store.farmBattleLimit === 0 ? "∞" : store.farmBattleLimit}
                </span>
              </div>
            </div>

            <div className="p-3.5">
              <div className="flex items-center gap-1.5 text-xs text-[var(--p-ink-400)]">
                <Trophy className="size-3.5 text-[var(--sem-start)]" />
                <span>Победы</span>
              </div>
              <div className="mt-1 font-mono-num text-2xl font-semibold text-[var(--sem-start)]">
                {store.farmStats.wins}
                <span className="ml-1.5 text-xs font-normal text-[var(--p-ink-300)]">
                  (
                  {store.farmStats.battles > 0
                    ? Math.round((store.farmStats.wins / store.farmStats.battles) * 100)
                    : 0}
                  %)
                </span>
              </div>
            </div>

            <div className="p-3.5">
              <div className="flex items-center gap-1.5 text-xs text-[var(--p-ink-400)]">
                <Coins className="size-3.5 text-[var(--sem-pause)]" />
                <span>Пройдено волн</span>
              </div>
              <div className="mt-1 font-mono-num text-2xl font-semibold text-[var(--p-ink-100)]">
                {store.farmStats.wavesCleared ?? 0}
                <span className="ml-1.5 text-xs font-normal text-[var(--p-ink-400)]">
                  (ср. {store.farmStats.avgWave.toFixed(1)})
                </span>
              </div>
            </div>

            <div className="p-3.5">
              <div className="flex items-center gap-1.5 text-xs text-[var(--p-ink-400)]">
                <Timer className="size-3.5 text-[var(--sem-patina)]" />
                <span>В бесконечном</span>
              </div>
              <div className="mt-1 font-mono-num text-2xl font-semibold text-[var(--p-ink-100)]">
                {(store.farmStats.endlessMin ?? 0).toFixed(1)}
                <span className="ml-1.5 text-xs font-normal text-[var(--p-ink-400)]">
                  мин · всего {store.farmStats.elapsedMin}м
                </span>
              </div>
            </div>
          </div>

          <div className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
            <div className="flex items-center gap-2">
              <ShieldCheck className="size-4 text-[var(--sem-patina)]" />
              <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                Защита и паузы серии
              </h2>
            </div>

            <div className="flex items-center justify-between gap-2 text-xs">
              <div>
                <div className="text-[var(--p-ink-100)]">Автоподтверждение наград</div>
                <div className="text-[11px] text-[var(--p-ink-400)]">
                  Пропускает модальные окна сундуков и рекламы
                </div>
              </div>
              <Switch
                ariaLabel="Автоподтверждение наград"
                checked={store.farmAutoAccept}
                onChange={store.setFarmAutoAccept}
              />
            </div>

            <div className="flex items-center justify-between gap-2 border-t border-[var(--border)] pt-2.5 text-xs">
              <div>
                <div className="text-[var(--p-ink-100)]">Остановка при падении винрейта</div>
                <div className="text-[11px] text-[var(--p-ink-400)]">
                  Автопауза и уведомление в Telegram после 3 поражений подряд
                </div>
              </div>
              <Switch
                ariaLabel="Остановка при падении винрейта"
                checked={store.farmStopLowRate}
                onChange={store.setFarmStopLowRate}
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
