import {
  BarChart3,
  Bot,
  Crosshair,
  Settings,
  SlidersHorizontal,
  Swords,
} from "lucide-react";
import { CommandPalette, type CommandItem } from "@/components/21st/CommandPalette";
import type { RoomId } from "@/data/mockGameData";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

const ROOM_TABS: { id: RoomId; label: string; icon: React.ReactNode }[] = [
  { id: "combat", label: "Бой", icon: <Swords className="size-4" /> },
  { id: "farm", label: "Авто-фарм", icon: <Bot className="size-4" /> },
  { id: "analytics", label: "Матчи и ИИ", icon: <BarChart3 className="size-4" /> },
  { id: "tools", label: "Инструменты", icon: <SlidersHorizontal className="size-4" /> },
];

interface TopBarProps {
  store: AssistantStore;
  commandItems: CommandItem[];
  onCommandSelect: (item: CommandItem) => void;
  paletteOpen: boolean;
  onPaletteOpenChange: (open: boolean) => void;
}

export function TopBar({
  store,
  commandItems,
  onCommandSelect,
  paletteOpen,
  onPaletteOpenChange,
}: TopBarProps) {
  const isIdle = store.scenario === "idle";
  const isAutopilot = store.mergeMode === "autopilot";
  const isThreat = store.threatPct >= 70;

  return (
    <header className="flex h-[52px] shrink-0 items-center justify-between gap-4 border-b border-[var(--border)] bg-[var(--p-obsidian-950)] px-4">
      {/* Left: Minimal Brand Mark + Subtle Borderless Connection Status */}
      <div className="flex min-w-0 items-center gap-4">
        <div className="flex select-none items-center gap-2">
          <span className="flex size-7 items-center justify-center rounded-md bg-[var(--accent-tint)] text-[var(--primary)]">
            <Crosshair className="size-4" />
          </span>
          <span className="font-display text-sm font-bold tracking-tight text-[var(--p-ink-100)] whitespace-nowrap">
            RUSH AI
          </span>
        </div>

        <button
          type="button"
          onClick={() => store.setRoom("tools")}
          title="Выбрать окно игры и проверить диагностику захвата"
          className="inline-flex cursor-pointer select-none items-center gap-2 rounded-md border-0 bg-transparent px-2 py-1 font-mono-num text-[12px] text-[var(--p-ink-300)] transition-colors hover:bg-[var(--p-obsidian-900)] hover:text-[var(--p-ink-100)] whitespace-nowrap"
        >
          <span
            className={cn(
              "size-2 rounded-full",
              isIdle
                ? "bg-[var(--p-ink-400)]"
                : isThreat
                  ? "bg-[var(--sem-stop)]"
                  : isAutopilot
                    ? "bg-[var(--sem-pause)]"
                    : "bg-[var(--sem-start)]",
            )}
          />
          <span>
            {isIdle ? "Окно не выбрано" : "WinRR.exe · 60 FPS"}
          </span>
        </button>
      </div>

      {/* Center: Clean Borderless Desktop Tabs with Bottom Copper Accent Indicator */}
      <nav
        aria-label="Рабочие пространства"
        className="flex h-full items-center gap-1"
      >
        {ROOM_TABS.map((tab) => {
          const active = store.room === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => store.setRoom(tab.id)}
              aria-current={active ? "page" : undefined}
              className={cn(
                "relative flex h-full cursor-pointer select-none items-center gap-2 border-0 px-3.5 text-[13px] font-medium transition-colors whitespace-nowrap",
                active
                  ? "bg-[var(--p-obsidian-900)]/70 text-[var(--p-ink-100)]"
                  : "bg-transparent text-[var(--p-ink-300)] hover:bg-[var(--p-obsidian-900)]/40 hover:text-[var(--p-ink-100)]",
              )}
            >
              <span
                className={cn(
                  "shrink-0",
                  active ? "text-[var(--primary)]" : "text-[var(--p-ink-400)]",
                )}
              >
                {tab.icon}
              </span>
              <span>{tab.label}</span>
              {active ? (
                <span
                  aria-hidden="true"
                  className="absolute right-2 bottom-0 left-2 h-[2px] rounded-full bg-[var(--primary)]"
                />
              ) : null}
            </button>
          );
        })}
      </nav>

      {/* Right: Command Palette Trigger + Icon-Only Settings Button */}
      <div className="flex items-center gap-1.5">
        <CommandPalette
          items={commandItems}
          open={paletteOpen}
          onOpenChange={onPaletteOpenChange}
          onSelect={onCommandSelect}
          triggerLabel="Поиск"
          shortcutLabel="Ctrl+K"
        />

        <button
          type="button"
          onClick={() => store.setSettingsOpen(true)}
          aria-label="Настройки"
          title="Настройки (Ctrl+,)"
          className="inline-flex size-8 cursor-pointer items-center justify-center rounded-[var(--radius-control)] border-0 bg-[var(--p-obsidian-900)] text-[var(--p-ink-300)] transition-colors hover:bg-[var(--p-obsidian-800)] hover:text-[var(--p-ink-100)]"
        >
          <Settings className="size-4" />
        </button>
      </div>
    </header>
  );
}
