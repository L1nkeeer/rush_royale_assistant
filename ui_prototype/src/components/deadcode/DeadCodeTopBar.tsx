import * as React from "react";
import { Minus, Search, Square, Wifi, WifiOff, X } from "lucide-react";
import { CommandPalette, type CommandItem } from "@/components/21st/CommandPalette";
import { DcDropdown } from "@/components/deadcode/DcDropdown";
import {
  desktopStartWindowDrag,
  desktopWindowClose,
  desktopWindowMinimize,
  desktopWindowToggleMaximize,
} from "@/lib/desktopBridge";
import { getStrings } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

interface DeadCodeTopBarProps {
  store: AssistantStore;
  commandItems: CommandItem[];
  onCommandSelect: (item: CommandItem) => void;
  paletteOpen: boolean;
  onPaletteOpenChange: (open: boolean) => void;
  grepInputRef: React.RefObject<HTMLInputElement | null>;
}

export function DeadCodeTopBar({
  store,
  commandItems,
  onCommandSelect,
  paletteOpen,
  onPaletteOpenChange,
  grepInputRef,
}: DeadCodeTopBarProps) {
  const isIdle = store.scenario === "idle";
  const t = getStrings(store.language);

  const configOptions = React.useMemo(() => {
    const items =
      store.savedConfigs.length > 0
        ? store.savedConfigs.map((cfg) => ({ value: cfg.id, label: cfg.name }))
        : [{ value: "__default__", label: t.configDefault }];
    items.push({ value: "__save__", label: t.configSaveCurrent });
    items.push({ value: "__manage__", label: t.configManage });
    return items;
  }, [store.savedConfigs, t.configDefault, t.configManage, t.configSaveCurrent]);

  const activeConfigValue =
    store.savedConfigs.some((c) => c.id === store.activeConfigId)
      ? store.activeConfigId
      : "__default__";

  const handleHeaderMouseDown = (e: React.MouseEvent<HTMLElement>) => {
    if (!store.isDesktop || e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, input, select, a, [role='button']")) return;
    desktopStartWindowDrag();
  };

  const handleHeaderDoubleClick = (e: React.MouseEvent<HTMLElement>) => {
    if (!store.isDesktop) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, input, select, a, [role='button']")) return;
    desktopWindowToggleMaximize();
  };

  return (
    <header
      onMouseDown={handleHeaderMouseDown}
      onDoubleClick={handleHeaderDoubleClick}
      className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-[var(--dc-border)] bg-[var(--dc-well)] px-3.5"
    >
      {/* Left: Authentic DeadCode grep search bar */}
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <div
          className={cn(
            "flex h-8 w-full max-w-[360px] items-center gap-2 rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well-deep)] px-2.5 focus-within:border-[var(--accent-border)] transition-shadow",
            store.tutorialActive &&
              store.tutorialStep === 6 &&
              "ring-2 ring-[var(--dc-accent)]",
          )}
        >
          <Search className="size-3.5 shrink-0 text-[var(--dc-comment)]" />
          <input
            ref={grepInputRef}
            data-no-outline="true"
            type="text"
            aria-label={t.grepPlaceholder}
            placeholder={t.grepPlaceholder}
            value={store.grepQuery}
            onChange={(e) => store.setGrepQuery(e.target.value)}
            className="w-full bg-transparent font-mono-num text-[12px] text-[var(--dc-ink-100)] outline-none placeholder:text-[var(--dc-comment)]"
          />
          <button
            type="button"
            onClick={() => store.setGrepCaseSensitive(!store.grepCaseSensitive)}
            title={t.grepCaseTitle}
            className={cn(
              "inline-flex h-5 cursor-pointer items-center rounded px-1.5 font-mono-num text-[11px] font-medium transition-colors",
              store.grepCaseSensitive
                ? "bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                : "text-[var(--dc-comment)] hover:text-[var(--dc-ink-200)]",
            )}
          >
            Aa
          </button>
          <button
            type="button"
            onClick={() => store.setGrepRegex(!store.grepRegex)}
            title="Регулярное выражение (.*)"
            className={cn(
              "inline-flex h-5 cursor-pointer items-center rounded px-1.5 font-mono-num text-[11px] font-medium transition-colors",
              store.grepRegex
                ? "bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                : "text-[var(--dc-comment)] hover:text-[var(--dc-ink-200)]",
            )}
          >
            .*
          </button>
          {store.grepQuery ? (
            <button
              type="button"
              onClick={() => store.setGrepQuery("")}
              className="cursor-pointer font-mono-num text-[11px] text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]"
            >
              ×
            </button>
          ) : null}
        </div>
      </div>

      {/* Right: Connection indicator + Deck Profile selector + Ctrl+K Command Palette */}
      <div
        className={cn(
          "flex items-center gap-2 rounded-[8px] transition-shadow",
          store.tutorialActive &&
            store.tutorialStep === 7 &&
            "ring-2 ring-[var(--dc-accent)] p-0.5",
        )}
      >
        <button
          type="button"
          onClick={() => {
            store.setActiveFile("Tools.py");
            store.setActiveModuleId("WindowCapture");
          }}
          className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-[7px] border border-[var(--dc-border)] bg-black/25 px-2.5 font-mono-num text-[11px] text-[var(--dc-ink-300)] transition-colors hover:border-[var(--dc-border-strong)] hover:text-[var(--dc-ink-100)]"
        >
          {isIdle ? (
            <WifiOff className="size-3.5 text-[var(--dc-coral)]" />
          ) : (
            <Wifi className="size-3.5 text-[var(--dc-accent)]" />
          )}
          <span>{store.isDesktop ? store.connectionLabel : isIdle ? t.offlineLabel : "WinRR.exe · 60 FPS"}</span>
        </button>

        <DcDropdown
          ariaLabel="Активный конфиг"
          value={activeConfigValue}
          options={configOptions}
          onChange={(val) => {
            if (val === "__save__") {
              store.saveCurrentConfig();
            } else if (val === "__manage__") {
              store.setActiveFile("Config.py");
              store.setActiveModuleId("ConfigProfiles");
            } else if (val !== "__default__") {
              store.loadConfigProfile(val);
            }
          }}
          className="h-8 min-w-[148px] max-w-[220px] bg-black/25"
          menuMinWidth={200}
        />

        <CommandPalette
          items={commandItems}
          open={paletteOpen}
          onOpenChange={onPaletteOpenChange}
          onSelect={onCommandSelect}
          hideTrigger
        />

        {store.isDesktop ? (
          <div className="ml-1 flex items-center gap-1 border-l border-[var(--dc-border)] pl-2">
            <button
              type="button"
              aria-label="Свернуть окно"
              title={t.winMinimize}
              onClick={desktopWindowMinimize}
              className="inline-flex size-7 cursor-pointer items-center justify-center rounded-[6px] text-[var(--dc-ink-300)] transition-colors hover:bg-white/[0.06] hover:text-[var(--dc-ink-100)]"
            >
              <Minus className="size-3.5" />
            </button>
            <button
              type="button"
              aria-label={store.windowMaximized ? "Восстановить окно" : "Развернуть окно"}
              title={store.windowMaximized ? t.winRestore : t.winMaximize}
              onClick={desktopWindowToggleMaximize}
              className="inline-flex size-7 cursor-pointer items-center justify-center rounded-[6px] text-[var(--dc-ink-300)] transition-colors hover:bg-white/[0.06] hover:text-[var(--dc-ink-100)]"
            >
              <Square className="size-3" />
            </button>
            <button
              type="button"
              aria-label="Закрыть окно"
              title={t.winClose}
              onClick={desktopWindowClose}
              className="inline-flex size-7 cursor-pointer items-center justify-center rounded-[6px] text-[var(--dc-ink-300)] transition-colors hover:bg-[rgba(229,115,115,0.16)] hover:text-[#E57373]"
            >
              <X className="size-3.5" />
            </button>
          </div>
        ) : null}
      </div>
    </header>
  );
}
