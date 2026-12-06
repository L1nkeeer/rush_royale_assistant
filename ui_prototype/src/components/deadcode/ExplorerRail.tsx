import { motion } from "motion/react";
import { Contrast, Eye } from "lucide-react";
import { GlitchText } from "@/components/deadcode/GlitchText";
import { DEADCODE_FILES, DEADCODE_MODULES } from "@/data/deadcodeCatalog";
import { getStrings } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

const SPRING = { type: "spring", stiffness: 450, damping: 35 } as const;

export function ExplorerRail({ store }: { store: AssistantStore }) {
  const t = getStrings(store.language);
  const modulesFiles = DEADCODE_FILES.filter((f) => f.group === "МОДУЛИ");
  const clientFiles = DEADCODE_FILES.filter((f) => f.group === "КЛИЕНТ");

  const renderGroup = (title: string, files: typeof DEADCODE_FILES) => (
    <div className="flex flex-col gap-0.5">
      <div className="px-3 pb-1 pt-2 font-mono-num text-[10px] font-medium uppercase tracking-[0.14em] text-[var(--dc-comment)]">
        {title}
      </div>
      {files.map((file) => {
        const list = DEADCODE_MODULES.filter((m) => m.file === file.id);
        const enabledCount = list.filter((m) => store.isModuleEnabled(m.id)).length;
        const active = store.activeFile === file.id && !store.grepQuery.trim();

        return (
          <button
            key={file.id}
            type="button"
            onClick={() => {
              store.setGrepQuery("");
              store.setActiveFile(file.id);
              const first = list[0];
              if (first) store.setActiveModuleId(first.id);
            }}
            className={cn(
              "relative flex h-7 cursor-pointer select-none items-center justify-between rounded-[7px] border-0 px-2.5 text-left transition-colors",
              active
                ? "text-[var(--dc-ink-100)]"
                : "text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
            )}
          >
            {active ? (
              <motion.span
                layoutId="dc-rail-pill"
                transition={SPRING}
                className="absolute inset-0 rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-raised)]"
              />
            ) : null}

            <span className="relative z-10 flex min-w-0 items-center gap-2">
              <span
                className={cn(
                  "flex size-4 shrink-0 items-center justify-center rounded-[4px] font-mono-num text-[9px] font-semibold",
                  active
                    ? "bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                    : "bg-white/[0.04] text-[var(--dc-comment)]",
                )}
              >
                {file.badge}
              </span>
              <span className="truncate font-mono-num text-[12px] font-normal">
                {file.id}
              </span>
            </span>

            {file.group === "МОДУЛИ" ? (
              <span
                className={cn(
                  "relative z-10 shrink-0 font-mono-num text-[11px]",
                  active ? "text-[var(--dc-accent)]" : "text-[var(--dc-gutter)]",
                )}
              >
                {enabledCount}/{list.length}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );

  const isTourTarget = store.tutorialActive && store.tutorialStep === 2;

  return (
    <aside
      className={cn(
        "flex w-[210px] min-h-0 shrink-0 flex-col border-r border-[var(--dc-border)] bg-[var(--dc-rail-bg)] transition-shadow",
        isTourTarget && "ring-2 ring-[var(--dc-accent)] ring-inset",
      )}
    >
      {/* Top Serif Brand Mark */}
      <div className="flex h-12 shrink-0 items-baseline gap-2 border-b border-[var(--dc-border)] px-4">
        <span
          className={cn(
            "font-serif-dc text-[20px] font-medium tracking-[0.06em] text-[var(--dc-ink-100)]",
          )}
        >
          <GlitchText text="RUSHCODE" enabled={store.glitchesEnabled} />
        </span>
        <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
          v7.0.8
        </span>
      </div>

      {/* Scrollable Nav so Bottom Profile Card NEVER clips */}
      <nav
        aria-label="Файлы модулей"
        className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto p-2"
      >
        {renderGroup(t.modulesGroup, modulesFiles)}
        {renderGroup(t.clientGroup, clientFiles)}
      </nav>

      {/* Bottom Profile Card with Theme.py quick switch (half-moon icon) & Mini-HUD eye */}
      <div className="shrink-0 p-2.5 pt-1">
        <div className="flex items-center justify-between gap-2 rounded-[10px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-2.5 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex size-7 shrink-0 items-center justify-center rounded-full border border-[var(--accent-border)] bg-[var(--accent-tint)] font-mono-num text-[11px] font-semibold text-[var(--dc-accent)]">
              {store.deckArchetype.slice(0, 2).toUpperCase()}
            </span>
            <div className="min-w-0 leading-tight">
              <div className="truncate text-[12px] font-medium text-[var(--dc-ink-100)]">
                {store.deckArchetype === "Авто" && store.detectedArchetype
                  ? `Авто · ${store.detectedArchetype}`
                  : store.deckArchetype}
              </div>
              <div className="truncate font-mono-num text-[10px] text-[var(--dc-comment)]">
                {store.mergeMode === "autopilot" ? t.modeAutopilot : t.operator}
              </div>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1">
            <button
              type="button"
              onClick={() => store.setMiniHudVisible(!store.miniHudVisible)}
              title={store.miniHudVisible ? "Скрыть Мини-HUD" : "Показать Мини-HUD"}
              aria-label="Переключить Мини-HUD"
              className={cn(
                "inline-flex size-6 cursor-pointer items-center justify-center rounded-full border transition-colors",
                store.miniHudVisible
                  ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                  : "border-[var(--dc-border)] bg-black/25 text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
              )}
            >
              <Eye className="size-3" />
            </button>
            <button
              type="button"
              onClick={() => {
                store.setGrepQuery("");
                store.setActiveFile("Theme.py");
                store.setActiveModuleId("ThemeSelector");
              }}
              title="Темы и оформление (Theme.py)"
              aria-label="Открыть Theme.py"
              className={cn(
                "inline-flex size-6 cursor-pointer items-center justify-center rounded-full border transition-colors",
                store.activeFile === "Theme.py"
                  ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                  : "border-[var(--dc-border)] bg-black/25 text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
              )}
            >
              <Contrast className="size-3" />
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}
