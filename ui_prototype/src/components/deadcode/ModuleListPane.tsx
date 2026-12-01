import { motion } from "motion/react";
import { DcToggle } from "@/components/deadcode/CodeControls";
import { GlitchText } from "@/components/deadcode/GlitchText";
import { DEADCODE_MODULES, type DeadCodeModuleDef } from "@/data/deadcodeCatalog";
import { DEADCODE_THEMES } from "@/data/deadcodeThemes";
import { getStrings } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { AssistantStore, ModuleFilterTab } from "@/state/useAssistantState";

const SPRING = { type: "spring", stiffness: 440, damping: 34 } as const;

function matchesGrep(
  mod: DeadCodeModuleDef,
  needle: string,
  caseSensitive: boolean,
  isRegex: boolean,
): boolean {
  const hay = `${mod.file} ${mod.name} ${mod.tag} ${mod.comment} ${mod.doc}`;
  if (isRegex) {
    try {
      const re = new RegExp(needle, caseSensitive ? "" : "i");
      return re.test(hay);
    } catch {
      return false;
    }
  }
  const source = caseSensitive ? hay : hay.toLowerCase();
  const target = caseSensitive ? needle : needle.toLowerCase();
  return source.includes(target);
}

export function ModuleListPane({ store }: { store: AssistantStore }) {
  const t = getStrings(store.language);
  const rawNeedle = store.grepQuery.trim();

  // Special DeadCode Theme.py view (11 numbered themes matching Screenshot 1 & Video 00:04)
  if (store.activeFile === "Theme.py" && !rawNeedle) {
    return (
      <section className="flex w-[286px] min-h-0 shrink-0 flex-col border-r border-[var(--dc-border)] bg-[var(--dc-pane-bg)]">
        <div className="flex items-baseline justify-between gap-2 px-4 pt-3.5 pb-2.5">
          <div className="flex items-baseline gap-2">
            <h1 className="font-serif-dc text-[28px] font-normal leading-none tracking-tight text-[var(--dc-ink-100)]">
              <GlitchText text="Theme.py" enabled={store.glitchesEnabled} />
            </h1>
            <span className="font-mono-num text-[11px] text-[var(--dc-comment)]">
              {DEADCODE_THEMES.length} {t.themesCountSuffix}
            </span>
          </div>
          <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
            {t.liveTag}
          </span>
        </div>

        <div className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto px-2 pb-3">
          {DEADCODE_THEMES.map((theme, idx) => {
            const active = store.activeThemeId === theme.id;
            return (
              <button
                key={theme.id}
                type="button"
                onClick={() => store.applyDeadCodeTheme(theme)}
                className="relative flex cursor-pointer items-center justify-between gap-2 rounded-[9px] border-0 px-3 py-2 text-left transition-colors"
              >
                {active ? (
                  <motion.span
                    layoutId="dc-theme-pill"
                    transition={SPRING}
                    className="absolute inset-0 rounded-[9px] border border-[var(--dc-border)] bg-[var(--dc-raised)]"
                  />
                ) : null}

                <div className="relative z-10 flex min-w-0 flex-col">
                  <div className="flex items-center gap-1.5">
                    <span className="w-4 shrink-0 font-mono-num text-[11px] text-[var(--dc-gutter)]">
                      {idx + 1}
                    </span>
                    <span
                      className={cn(
                        "size-1.5 shrink-0 rounded-full",
                        active ? "bg-[var(--dc-accent)]" : "bg-transparent",
                      )}
                      style={
                        active
                          ? { boxShadow: "0 0 8px var(--accent-glow)" }
                          : undefined
                      }
                    />
                    <span
                      className={cn(
                        "truncate font-mono-num text-[13px]",
                        active
                          ? "font-semibold text-[var(--dc-ink-100)]"
                          : "text-[var(--dc-ink-200)]",
                      )}
                    >
                      {theme.name}
                    </span>
                    {active ? (
                      <span className="font-mono-num text-[10px] text-[var(--dc-accent)]">
                        @Active
                      </span>
                    ) : null}
                  </div>
                  <div className="pl-7 font-mono-num text-[10px] text-[var(--dc-comment)]">
                    // {theme.mode} · {theme.accent.toUpperCase()}
                  </div>
                </div>

                <div className="relative z-10 flex shrink-0 items-center gap-1.5">
                  <span
                    className="size-3 rounded-[3px] border border-[var(--dc-border-strong)]"
                    style={{ backgroundColor: theme.surface }}
                  />
                  <span
                    className="size-3 rounded-full"
                    style={{ backgroundColor: theme.accent }}
                  />
                </div>
              </button>
            );
          })}
        </div>
      </section>
    );
  }

  const baseList = rawNeedle
    ? DEADCODE_MODULES.filter((m) =>
      matchesGrep(m, rawNeedle, store.grepCaseSensitive, store.grepRegex),
    )
    : DEADCODE_MODULES.filter((m) => m.file === store.activeFile);

  const enabledCount = baseList.filter((m) => store.isModuleEnabled(m.id)).length;
  const boundCount = baseList.filter((m) => Boolean(store.getModuleBind(m.id))).length;

  const filtered = baseList.filter((m) => {
    if (store.moduleFilter === "enabled") return store.isModuleEnabled(m.id);
    if (store.moduleFilter === "bound") return Boolean(store.getModuleBind(m.id));
    return true;
  });

  const filterTabs: { id: ModuleFilterTab; label: string; count: number }[] = [
    { id: "all", label: t.filterAll, count: baseList.length },
    { id: "enabled", label: t.filterEnabled, count: enabledCount },
    { id: "bound", label: t.filterBound, count: boundCount },
  ];

  // Group results by file when grep search is active (Video 00:21-00:24)
  const groupedByFile = rawNeedle
    ? filtered.reduce<Record<string, DeadCodeModuleDef[]>>((acc, m) => {
      if (!acc[m.file]) acc[m.file] = [];
      acc[m.file]!.push(m);
      return acc;
    }, {})
    : { [store.activeFile]: filtered };

  const renderRow = (mod: DeadCodeModuleDef, idx: number) => {
    const active = store.activeModuleId === mod.id;
    const enabled = store.isModuleEnabled(mod.id);
    const currentBind = store.getModuleBind(mod.id);
    const isBinding = store.bindingModuleId === mod.id;
    return (
      <div
        key={mod.id}
        role="button"
        tabIndex={0}
        onMouseEnter={() => store.setHoveredModuleDoc(mod.doc)}
        onMouseLeave={() => store.setHoveredModuleDoc(null)}
        onMouseDown={(e) => {
          if (e.button === 1) {
            e.preventDefault();
            e.stopPropagation();
            store.setBindingModuleId(isBinding ? null : mod.id);
          }
        }}
        onClick={() => {
          store.setActiveFile(mod.file);
          store.setActiveModuleId(mod.id);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            store.setActiveFile(mod.file);
            store.setActiveModuleId(mod.id);
          }
        }}
        className="group relative flex cursor-pointer items-center justify-between gap-2 rounded-[9px] px-2.5 py-2 text-left transition-colors hover:bg-white/[0.02]"
      >
        {active ? (
          <motion.span
            layoutId="dc-module-pill"
            transition={SPRING}
            className="absolute inset-0 rounded-[9px] border border-[var(--dc-border)] bg-[var(--dc-raised)]"
          />
        ) : null}

        <div className="relative z-10 flex min-w-0 flex-col gap-0.5">
          <div className="flex items-center gap-1.5">
            <span className="w-4 shrink-0 font-mono-num text-[11px] text-[var(--dc-gutter)]">
              {idx + 1}
            </span>
            <span
              className={cn(
                "size-1.5 shrink-0 rounded-full transition-colors",
                enabled ? "bg-[var(--dc-accent)]" : "bg-white/15",
              )}
              style={
                enabled ? { boxShadow: "0 0 7px var(--accent-glow)" } : undefined
              }
            />
            <span
              className={cn(
                "truncate font-mono-num text-[12px]",
                enabled
                  ? "font-medium text-[var(--dc-ink-100)]"
                  : "text-[var(--dc-ink-300)] line-through decoration-white/20",
              )}
            >
              <GlitchText
                text={mod.name}
                enabled={store.glitchesEnabled && !enabled}
                decodeOnChange={store.decodeOnSwitchEnabled}
                skipInitialDecode
                decodeKey={`${active ? 1 : 0}-${enabled ? 1 : 0}`}
              />
            </span>
            <span className="truncate font-mono-num text-[10px] text-[var(--dc-comment)]">
              {mod.tag}
            </span>
          </div>
          <div className="truncate pl-7 font-mono-num text-[10px] text-[var(--dc-comment)]">
            {enabled ? `// ${mod.comment}` : "// unreachable"}
          </div>
        </div>

        <div className="relative z-10 flex shrink-0 items-center gap-2">
          {isBinding ? (
            <button
              type="button"
              aria-label={`Отменить бинд ${mod.name}`}
              onClick={(e) => {
                e.stopPropagation();
                store.setBindingModuleId(null);
              }}
              className="cursor-pointer rounded border border-[var(--dc-accent)] bg-[var(--accent-tint)] px-1.5 py-0.5 font-mono-num text-[10px] font-semibold text-[var(--dc-accent)] animate-pulse"
            >
              ...
            </button>
          ) : currentBind ? (
            <button
              type="button"
              aria-label={`Изменить бинд ${mod.name}`}
              title="Клик или СКМ — перебиндить (Del/Backspace — снять)"
              onClick={(e) => {
                e.stopPropagation();
                store.setBindingModuleId(mod.id);
              }}
              className="cursor-pointer rounded border border-[var(--dc-border)] bg-black/30 px-1.5 py-0.5 font-mono-num text-[10px] text-[var(--dc-ink-300)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--dc-accent)]"
            >
              {currentBind}
            </button>
          ) : (
            <button
              type="button"
              aria-label={`Назначить бинд ${mod.name}`}
              title="Назначить клавишу (или СКМ по строке)"
              onClick={(e) => {
                e.stopPropagation();
                store.setBindingModuleId(mod.id);
              }}
              className="cursor-pointer rounded border border-[var(--dc-border)] bg-black/30 px-1.5 py-0.5 font-mono-num text-[10px] text-[var(--dc-comment)] opacity-0 transition-opacity group-hover:opacity-100 focus:opacity-100 hover:border-[var(--accent-border)] hover:text-[var(--dc-accent)]"
            >
              Бинд
            </button>
          )}
          <DcToggle
            ariaLabel={`Переключить ${mod.name}`}
            checked={enabled}
            onChange={(next) => store.toggleModuleEnabled(mod.id, next)}
          />
        </div>
      </div>
    );
  };

  const isTourTarget =
    store.tutorialActive && (store.tutorialStep === 3 || store.tutorialStep === 5);

  return (
    <section
      className={cn(
        "flex w-[286px] min-h-0 shrink-0 flex-col border-r border-[var(--dc-border)] bg-[var(--dc-pane-bg)] transition-shadow",
        isTourTarget && "ring-2 ring-[var(--dc-accent)] ring-inset",
      )}
    >
      {/* File / grep Heading */}
      <div className="flex shrink-0 flex-col gap-2.5 px-4 pt-3.5 pb-2">
        <div className="flex items-baseline justify-between gap-2">
          <h1 className="font-serif-dc text-[28px] font-normal leading-none tracking-tight text-[var(--dc-ink-100)]">
            {rawNeedle ? (
              <span>«{rawNeedle}»</span>
            ) : (
              <GlitchText text={store.activeFile} enabled={store.glitchesEnabled} />
            )}
          </h1>
          <span className="font-mono-num text-[11px] text-[var(--dc-comment)]">
            {rawNeedle ? `${filtered.length}` : `${enabledCount} / ${baseList.length} live`}
          </span>
        </div>

        {!rawNeedle ? (
          <div className="flex items-center gap-1">
            {filterTabs.map((t) => {
              const active = store.moduleFilter === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => store.setModuleFilter(t.id)}
                  className={cn(
                    "inline-flex h-6 cursor-pointer select-none items-center gap-1 rounded-[6px] border px-2 text-[11px] font-medium transition-colors",
                    active
                      ? "border-[var(--dc-border)] bg-[var(--dc-raised)] text-[var(--dc-ink-100)]"
                      : "border-transparent bg-transparent text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
                  )}
                >
                  <span>{t.label}</span>
                  <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
                    {t.count}
                  </span>
                </button>
              );
            })}
          </div>
        ) : null}
      </div>

      {/* Rows or Video 00:20 Empty Grep Kaomoji */}
      <div className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto px-2 pb-3">
        {filtered.length === 0 ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 py-8 text-center">
            <span className="font-mono-num text-[22px] text-[var(--dc-comment)]">
              <GlitchText text="(>_<)" enabled={store.glitchesEnabled} />
            </span>
            <span className="font-mono-num text-[12px] text-[var(--dc-ink-300)]">
              Ничего не найдено
            </span>
          </div>
        ) : rawNeedle ? (
          Object.entries(groupedByFile).map(([fileName, mods]) => (
            <div key={fileName} className="mb-1.5 flex flex-col gap-0.5">
              <div className="flex items-center justify-between px-3 py-1 font-mono-num text-[11px] font-medium text-[var(--dc-ink-200)]">
                <span>{fileName}</span>
                <span className="text-[10px] text-[var(--dc-comment)]">
                  {mods.length}
                </span>
              </div>
              {mods.map((mod, idx) => renderRow(mod, idx))}
            </div>
          ))
        ) : (
          filtered.map((mod, idx) => renderRow(mod, idx))
        )}
      </div>
    </section>
  );
}
