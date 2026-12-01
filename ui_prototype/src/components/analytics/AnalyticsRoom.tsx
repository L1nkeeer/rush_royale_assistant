import { useState } from "react";
import { Brain, ChevronLeft, ChevronRight, Database, Filter, Sparkles } from "lucide-react";
import { KpiTile } from "@/components/21st/KpiTile";
import { type BoardCell, UNIT_META } from "@/data/mockGameData";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

function MiniBoard({
  board,
  changedCoords,
  title,
}: {
  board: BoardCell[];
  changedCoords: string[];
  title: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[11px] font-medium text-[var(--p-ink-300)]">{title}</span>
      <div className="grid grid-cols-5 gap-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] p-1.5">
        {board.map((cell) => {
          const meta = UNIT_META[cell.unit];
          const changed = changedCoords.includes(cell.coord);
          return (
            <div
              key={cell.coord}
              className={cn(
                "flex h-11 flex-col items-center justify-center rounded border text-center",
                changed ? "border-[var(--primary)]" : "border-[var(--border)]",
              )}
              style={{ backgroundColor: meta.bg }}
            >
              <span className="font-mono-num text-[9px] text-[var(--p-ink-400)]">
                {cell.coord}
              </span>
              <span
                className="font-mono-num text-[10px] font-semibold"
                style={{ color: meta.color }}
              >
                {cell.unit === "empty" ? "—" : `${meta.short} Р${cell.rank}`}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function AnalyticsRoom({ store }: { store: AssistantStore }) {
  const [replayIdx, setReplayIdx] = useState(0);
  const [feedFilter, setFeedFilter] = useState<"all" | "merge" | "summon" | "system">("all");

  const replay = store.replays[replayIdx] ?? store.replays[0]!;
  const filteredFeed = store.feed.filter((item) =>
    feedFilter === "all" ? true : item.type === feedFilter,
  );

  const mm = String(Math.floor(store.matchStats.durationSec / 60)).padStart(2, "0");
  const ss = String(store.matchStats.durationSec % 60).padStart(2, "0");

  return (
    <div className="mx-auto flex h-full w-full max-w-6xl flex-col gap-3 overflow-y-auto pr-1">
      {/* Row 1: 21st.dev KpiTiles (#40086) */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <KpiTile
          label="Пиковый DPS за волну"
          value={store.totalDps}
          format={(v) => `${(v / 1000).toFixed(1)}k`}
          delta={6.8}
          deltaLabel="к средней за 10 волн"
          trend={store.dpsHistory}
          live={store.sessionState === "running"}
        />
        <KpiTile
          label="Индекс угрозы"
          value={store.threatPct}
          format={(v) => `${Math.round(v)}%`}
          delta={-4.2}
          lowerIsBetter
          deltaLabel="стабилизация линии"
          trend={store.threatHistory}
        />
        <KpiTile
          label="Согласие с ShadowAI"
          value={store.recommendation.lastMoveEval.agreementPct}
          format={(v) => `${Math.round(v)}%`}
          delta={3.4}
          deltaLabel="совпадение с топ-ходом"
          trend={store.agreementHistory}
        />
      </div>

      {/* Row 2: Compact Match Telemetry Summary + AI Training */}
      <div className="grid grid-cols-1 gap-3 2xl:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        <div className="grid grid-cols-2 divide-x divide-[var(--border)] rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] sm:grid-cols-4">
          <div className="p-3">
            <span className="text-[11px] text-[var(--p-ink-400)]">Длительность</span>
            <div className="font-mono-num text-base font-semibold whitespace-nowrap text-[var(--p-ink-100)]">
              {mm}:{ss}
            </div>
          </div>
          <div className="p-3">
            <span className="text-[11px] text-[var(--p-ink-400)]">Состояния / Действия</span>
            <div className="font-mono-num text-base font-semibold whitespace-nowrap text-[var(--p-ink-100)]">
              {store.matchStats.statesCount} / {store.matchStats.actionsCount}
            </div>
          </div>
          <div className="p-3">
            <span className="text-[11px] text-[var(--p-ink-400)]">Слияния / Улучш. / Спос.</span>
            <div className="font-mono-num text-base font-semibold whitespace-nowrap text-[var(--p-ink-100)]">
              {store.matchStats.mergesCount} / {store.matchStats.upgradesCount} /{" "}
              {store.matchStats.abilitiesCount}
            </div>
          </div>
          <div className="p-3">
            <span className="text-[11px] text-[var(--p-ink-400)]">Буфер / Очередь БД</span>
            <div className="font-mono-num text-base font-semibold whitespace-nowrap text-[var(--p-ink-100)]">
              {store.matchStats.replayBuffer} ·{" "}
              <span className="whitespace-nowrap text-[var(--sem-start)]">
                {store.matchStats.dbQueue} ош.{store.matchStats.dbErrors}
              </span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] px-4 py-3">
          <div className="flex min-w-[200px] flex-1 items-center gap-2.5">
            <Brain className="size-5 shrink-0 text-[var(--primary)]" />
            <div className="min-w-0">
              <div className="text-xs font-semibold text-[var(--p-ink-100)]">
                {store.modelVersion}
              </div>
              <div className="text-[11px] text-[var(--p-ink-400)]">
                {store.trainingProgress !== null
                  ? `Идёт дообучение: ${store.trainingProgress}%`
                  : "Готово к дообучению по записанным реплеям"}
              </div>
            </div>
          </div>
          <button
            type="button"
            disabled={store.trainingProgress !== null}
            onClick={store.startTraining}
            className="inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-[var(--radius-control)] bg-[var(--primary)] px-3 text-xs font-semibold whitespace-nowrap text-[var(--primary-foreground)] transition-opacity hover:opacity-90 disabled:opacity-60"
          >
            <Sparkles className="size-3.5" />
            <span>Обучить ИИ по матчам</span>
          </button>
        </div>
      </div>

      {/* Row 3: Before / After Replay Viewer + Action Feed */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        {/* Replay Viewer */}
        <div className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                Разбор реплея: До и После хода
              </h2>
              <p className="text-xs text-[var(--p-ink-300)]">{replay.title}</p>
            </div>

            <div className="flex items-center gap-1.5">
              {store.isDesktop ? (
                <button
                  type="button"
                  onClick={() => store.openNativeTool("open_replay")}
                  className="mr-1 h-7 cursor-pointer rounded border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2 text-[11px] font-medium text-[var(--dc-accent)]"
                >
                  Окно реплеев
                </button>
              ) : null}
              <button
                type="button"
                aria-label="Предыдущий шаг реплея"
                onClick={() => setReplayIdx((i) => Math.max(0, i - 1))}
                disabled={replayIdx === 0}
                className="inline-flex size-7 cursor-pointer items-center justify-center rounded border border-[var(--border)] bg-[var(--p-obsidian-950)] text-[var(--p-ink-200)] disabled:opacity-40"
              >
                <ChevronLeft className="size-4" />
              </button>
              <span className="font-mono-num text-xs text-[var(--p-ink-200)]">
                {replayIdx + 1} / {store.replays.length}
              </span>
              <button
                type="button"
                aria-label="Следующий шаг реплея"
                onClick={() =>
                  setReplayIdx((i) => Math.min(store.replays.length - 1, i + 1))
                }
                disabled={replayIdx === store.replays.length - 1}
                className="inline-flex size-7 cursor-pointer items-center justify-center rounded border border-[var(--border)] bg-[var(--p-obsidian-950)] text-[var(--p-ink-200)] disabled:opacity-40"
              >
                <ChevronRight className="size-4" />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <MiniBoard
              title={`До (${replay.time}) · DPS ${(replay.dpsBefore / 1000).toFixed(1)}k`}
              board={replay.beforeBoard}
              changedCoords={replay.changedCoords}
            />
            <MiniBoard
              title={`После · DPS ${(replay.dpsAfter / 1000).toFixed(1)}k`}
              board={replay.afterBoard}
              changedCoords={replay.changedCoords}
            />
          </div>

          <div className="flex items-center justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 py-2 text-xs text-[var(--p-ink-300)]">
            <span>{replay.note}</span>
            <span className="shrink-0 font-mono-num text-[var(--primary)]">
              Точность {replay.confidence}%
            </span>
          </div>
        </div>

        {/* Action Feed */}
        <div className="flex min-h-0 flex-col gap-2.5 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 whitespace-nowrap">
              <Database className="size-4 text-[var(--sem-patina)]" />
              <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                Лента действий матча
              </h2>
            </div>

            <div className="flex items-center gap-1">
              <Filter className="size-3 text-[var(--p-ink-400)]" />
              {(
                [
                  { id: "all", label: "Все" },
                  { id: "merge", label: "Слияния" },
                  { id: "summon", label: "Призыв" },
                  { id: "system", label: "Система" },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setFeedFilter(tab.id)}
                  className={cn(
                    "cursor-pointer rounded px-2 py-0.5 text-[11px]",
                    feedFilter === tab.id
                      ? "bg-[var(--p-obsidian-800)] text-[var(--p-ink-100)]"
                      : "text-[var(--p-ink-400)] hover:text-[var(--p-ink-200)]",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto pr-1">
            {filteredFeed.map((entry) => (
              <div
                key={entry.id}
                className="flex flex-col gap-0.5 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 py-2 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-[var(--p-ink-100)]">{entry.text}</span>
                  <span className="shrink-0 font-mono-num text-[10px] text-[var(--p-ink-400)]">
                    В{entry.wave} · {entry.time}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2 text-[11px] text-[var(--p-ink-400)]">
                  <span>
                    {entry.actor} · {entry.detail}
                  </span>
                  {entry.deltaDps ? (
                    <span className="font-mono-num text-[var(--sem-start)]">
                      +{(entry.deltaDps / 1000).toFixed(1)}k DPS
                    </span>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
