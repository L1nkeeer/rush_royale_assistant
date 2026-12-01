import * as React from "react";
import { Bot, Crosshair, GripVertical, Maximize2, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

export function MiniHud({ store }: { store: AssistantStore }) {
  const [pos, setPos] = React.useState({ x: 18, y: 12 });
  const dragRef = React.useRef<{
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  } | null>(null);

  const visible = store.miniHudVisible || (store.tutorialActive && store.tutorialStep === 8);
  if (!visible) return null;

  const threatColor =
    store.threatPct >= 70
      ? "var(--sem-stop)"
      : store.threatPct >= 40
        ? "var(--sem-pause)"
        : "var(--primary)";

  return (
    <div
      style={{ left: pos.x, top: pos.y }}
      className={cn(
        "fixed z-40 flex select-none items-center gap-2.5 rounded-[7px] border bg-[var(--p-obsidian-900)] px-2.5 py-1.5 font-mono-num text-[11px] text-[var(--dc-ink-100)] shadow-[0_12px_32px_rgba(0,0,0,0.68)] transition-shadow",
        store.tutorialActive && store.tutorialStep === 8
          ? "border-[var(--dc-accent)] ring-2 ring-[var(--dc-accent)]"
          : "border-[var(--dc-border-strong)]",
      )}
      role="region"
      aria-label="Плавающий Мини-HUD"
    >
      <div
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          dragRef.current = {
            startX: e.clientX,
            startY: e.clientY,
            origX: pos.x,
            origY: pos.y,
          };
        }}
        onPointerMove={(e) => {
          if (!dragRef.current) return;
          const dx = e.clientX - dragRef.current.startX;
          const dy = e.clientY - dragRef.current.startY;
          setPos({
            x: Math.max(8, Math.min(window.innerWidth - 360, dragRef.current.origX + dx)),
            y: Math.max(8, Math.min(window.innerHeight - 48, dragRef.current.origY + dy)),
          });
        }}
        onPointerUp={() => {
          dragRef.current = null;
        }}
        className="flex cursor-grab items-center gap-1.5 active:cursor-grabbing"
        title="Перетащите Мини-HUD"
      >
        <GripVertical className="size-3 text-[var(--dc-comment)]" />
        <Crosshair className="size-3.5 text-[var(--primary)]" />
        <span className="font-serif-dc text-[13px] font-bold tracking-wide text-[var(--dc-ink-100)]">
          RUSHCODE
        </span>
      </div>

      <span className="text-[var(--dc-gutter)]">|</span>

      <div className="flex items-center gap-2.5">
        <span>
          <span className="text-[var(--dc-comment)]">В</span>
          <strong>{store.wave}</strong>
        </span>
        <span>
          <span className="text-[var(--dc-comment)]">Угр </span>
          <strong style={{ color: threatColor }}>{store.threatPct}%</strong>
        </span>
        <span>
          <strong>{(store.totalDps / 1000).toFixed(0)}k</strong>
          <span className="text-[var(--dc-comment)]"> DPS</span>
        </span>
      </div>

      <button
        type="button"
        onClick={store.executeBestMove}
        className="cursor-pointer rounded bg-[var(--accent-tint)] px-1.5 py-0.5 font-semibold text-[var(--primary)] hover:bg-[var(--primary)] hover:text-[#0B1110]"
      >
        {store.recommendation.title}
      </button>

      <button
        type="button"
        onClick={() => store.setFarmRunning(!store.farmRunning)}
        title="Авто-фарм"
        className="inline-flex size-5 cursor-pointer items-center justify-center rounded border border-[var(--dc-border)] bg-[#141D1B] text-[var(--dc-ink-300)] hover:text-[var(--primary)]"
      >
        <Bot className="size-3" />
      </button>

      <button
        type="button"
        onClick={() => {
          store.setActiveFile("Combat.py");
          store.setActiveModuleId("LiveArena");
        }}
        title="Перейти к живой арене"
        className="inline-flex size-5 cursor-pointer items-center justify-center rounded border border-[var(--dc-border)] bg-[#141D1B] text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]"
      >
        <Maximize2 className="size-3" />
      </button>

      <button
        type="button"
        onClick={() => store.setMiniHudVisible(false)}
        aria-label="Скрыть Мини-HUD"
        className="inline-flex size-5 cursor-pointer items-center justify-center rounded text-[var(--dc-comment)] hover:text-[var(--dc-ink-100)]"
      >
        <X className="size-3" />
      </button>
    </div>
  );
}
