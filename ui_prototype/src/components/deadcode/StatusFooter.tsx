import * as React from "react";
import { motion } from "motion/react";
import { Check } from "lucide-react";
import { DEADCODE_MODULES } from "@/data/deadcodeCatalog";
import { type ScenarioId } from "@/data/mockGameData";
import { getStrings } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

const SCENARIOS: { id: ScenarioId; label: string }[] = [
  { id: "idle", label: "Ожидание" },
  { id: "recording", label: "Запись" },
  { id: "autopilot", label: "Авто-пилот" },
  { id: "threat", label: "Угроза 84%" },
];

export function StatusFooter({ store }: { store: AssistantStore }) {
  const t = getStrings(store.language);
  const [compilingLabel, setCompilingLabel] = React.useState<string | null>(null);
  const [compileSeq, setCompileSeq] = React.useState(0);

  React.useEffect(() => {
    if (!store.compileBarEnabled) {
      setCompilingLabel(null);
      return;
    }
    const label = store.grepQuery.trim() ? "search" : store.activeFile;
    setCompilingLabel(label);
    setCompileSeq((s) => s + 1);
    const t = window.setTimeout(() => setCompilingLabel(null), 640);
    return () => window.clearTimeout(t);
  }, [store.activeFile, store.grepQuery, store.compileBarEnabled]);

  const enabled = DEADCODE_MODULES.filter((m) => store.isModuleEnabled(m.id)).length;
  const disabled = DEADCODE_MODULES.length - enabled;
  const isDanger = store.threatPct >= 70;
  const pulseColor = isDanger ? "var(--sem-stop)" : "var(--dc-accent)";

  return (
    <footer className="flex h-8 shrink-0 select-none items-center justify-between gap-2 overflow-hidden whitespace-nowrap border-t border-[var(--dc-border)] bg-[var(--dc-well)] px-3.5 font-mono-num text-[11px]">
      {/* Left: Strong Luminous ECG Pulse + Compilation Animation */}
      <div className="flex shrink-0 items-center gap-2 whitespace-nowrap">
        <svg viewBox="0 0 72 18" className="h-[18px] w-[54px] shrink-0 overflow-visible" aria-hidden="true">
          <path
            d="M0 10 H16 L21 4 L25 16 L30 2 L35 13 L39 10 H72"
            fill="none"
            stroke="var(--dc-border-strong)"
            strokeWidth="1.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M0 10 H16 L21 4 L25 16 L30 2 L35 13 L39 10 H72"
            fill="none"
            stroke={pulseColor}
            strokeWidth="2.1"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeOpacity={store.ecgPulseEnabled ? 1 : 0.4}
            className={store.ecgPulseEnabled ? "dc-ecg-pulse" : undefined}
            style={
              store.ecgPulseEnabled
                ? { filter: `drop-shadow(0 0 4px ${pulseColor})` }
                : undefined
            }
          />
        </svg>

        {compilingLabel ? (
          <span className="inline-flex items-center gap-2 text-[var(--dc-ink-200)]">
            <span>{t.compiling} {compilingLabel}</span>
            <span className="h-[2.5px] w-20 overflow-hidden rounded-full bg-white/10">
              <motion.span
                key={compileSeq}
                initial={{ scaleX: 0 }}
                animate={{ scaleX: 1 }}
                transition={{ duration: 0.58, ease: [0.22, 1, 0.36, 1] }}
                style={{
                  transformOrigin: "left",
                  boxShadow: "0 0 8px var(--accent-glow)",
                }}
                className="block h-full w-full bg-[var(--dc-accent)]"
              />
            </span>
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-[var(--dc-accent)]">
            <Check className="size-3" />
            {t.compiled}
          </span>
        )}
        <span className="text-[var(--dc-gutter)]">·</span>
        {store.errorsCount > 0 && store.lastNotice ? (
          <button
            type="button"
            onClick={store.openLastNotice}
            title={store.lastNotice.titleRu}
            className="cursor-pointer rounded px-1 py-0.5 text-[var(--dc-coral)] transition-colors hover:bg-[var(--sem-stop-bg)]"
          >
            {store.errorsCount} {t.errorsShort}
          </button>
        ) : (
          <span className="text-[var(--dc-ink-300)]">
            {store.errorsCount} {t.errorsShort}
          </span>
        )}
        <span className="text-[var(--dc-gutter)]">·</span>
        <span className="text-[var(--dc-coral)]">{disabled} {t.offShort}</span>
      </div>

      {/* Center: Hover module docstring, Real runtime status in Desktop, or Scenario Switcher in Web Demo */}
      {store.footerHintsEnabled && store.hoveredModuleDoc ? (
        <div className="hidden min-w-0 flex-1 items-center justify-center px-3 md:flex">
          <span className="truncate font-mono-num text-[11px] text-[var(--dc-ink-200)]">
            {store.hoveredModuleDoc}
          </span>
        </div>
      ) : store.isDesktop ? (
        <div className="hidden md:flex shrink-0 items-center gap-2 whitespace-nowrap text-[11px]">
          <span className="text-[var(--dc-comment)]">
            {t.captureLabel}{" "}
            <span
              className={cn(
                "font-medium",
                store.sessionState === "running"
                  ? "text-[var(--dc-accent)]"
                  : store.sessionState === "paused"
                    ? "text-[var(--sem-pause)]"
                    : "text-[var(--dc-ink-300)]",
              )}
            >
              {store.sessionState === "running"
                ? t.statusActive
                : store.sessionState === "paused"
                  ? t.statusPaused
                  : t.statusIdle}
            </span>
          </span>
          <button
            type="button"
            onClick={() =>
              store.setSessionState(store.sessionState === "running" ? "stopped" : "running")
            }
            className={cn(
              "cursor-pointer rounded px-1.5 py-0.5 text-[10px] font-medium transition-colors",
              store.sessionState === "running"
                ? "bg-[var(--sem-stop-bg)] text-[var(--sem-stop)] hover:opacity-90"
                : "bg-[var(--accent-tint)] text-[var(--dc-accent)] hover:opacity-90",
            )}
          >
            {store.sessionState === "running" ? t.stopBtn : t.startBtn}
          </button>
          <span className="text-[var(--dc-gutter)]">·</span>
          <span className="text-[var(--dc-ink-300)]">
            {store.captureSource === "memory"
              ? t.sourceMemory
              : store.captureSource === "cv"
                ? t.sourceDxgi
                : t.sourceHybrid}
          </span>
        </div>
      ) : (
        <div
          role="group"
          aria-label="Сценарии работы"
          className="hidden md:flex shrink-0 items-center gap-1 whitespace-nowrap"
        >
          <span className="mr-0.5 text-[var(--dc-comment)]">{t.standLabel}</span>
          {SCENARIOS.map((sc) => {
            const active = store.scenario === sc.id;
            return (
              <button
                key={sc.id}
                type="button"
                onClick={() => store.applyScenario(sc.id)}
                className={cn(
                  "cursor-pointer whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] transition-colors",
                  active
                    ? sc.id === "threat"
                      ? "bg-[var(--sem-stop-bg)] text-[var(--sem-stop)]"
                      : sc.id === "autopilot"
                        ? "bg-[var(--sem-pause-bg)] text-[var(--sem-pause)]"
                        : "bg-white/[0.06] text-[var(--dc-accent)]"
                    : "text-[var(--dc-comment)] hover:text-[var(--dc-ink-200)]",
                )}
              >
                {sc.label}
              </button>
            );
          })}
        </div>
      )}

      {/* Right: DeadCode keycap legend */}
      <div className="hidden xl:flex shrink-0 items-center gap-2 whitespace-nowrap text-[10px] text-[var(--dc-comment)]">
        <span>
          <kbd className="rounded border border-[var(--dc-border)] bg-[var(--dc-well-deep)] px-1 text-[var(--dc-ink-300)]">
            F8
          </kbd>{" "}
          ход
        </span>
        <span>
          <kbd className="rounded border border-[var(--dc-border)] bg-[var(--dc-well-deep)] px-1 text-[var(--dc-ink-300)]">
            F10
          </kbd>{" "}
          стоп
        </span>
        <span>
          <kbd className="rounded border border-[var(--dc-border)] bg-[var(--dc-well-deep)] px-1 text-[var(--dc-ink-300)]">
            Ctrl+F
          </kbd>{" "}
          поиск
        </span>
      </div>
    </footer>
  );
}
