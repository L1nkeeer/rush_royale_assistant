import * as React from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

export interface DcDropdownOption {
  value: string;
  label: string;
}

export function DcDropdown({
  value,
  options,
  onChange,
  ariaLabel,
  className,
  menuMinWidth,
  size = "md",
}: {
  value: string;
  options: DcDropdownOption[];
  onChange: (value: string) => void;
  ariaLabel: string;
  className?: string;
  menuMinWidth?: number;
  size?: "sm" | "md";
}) {
  const [open, setOpen] = React.useState(false);
  const [activeIdx, setActiveIdx] = React.useState(-1);
  const [pos, setPos] = React.useState<{
    top: number;
    left: number;
    width: number;
    maxHeight: number;
  }>({ top: 0, left: 0, width: 150, maxHeight: 260 });

  const triggerRef = React.useRef<HTMLButtonElement | null>(null);
  const menuRef = React.useRef<HTMLDivElement | null>(null);

  const selected = options.find((o) => o.value === value) ?? options[0];

  const updatePosition = React.useCallback(() => {
    const btn = triggerRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const width = Math.max(rect.width, menuMinWidth ?? 148);
    const estHeight = Math.min(260, options.length * 32 + 12);
    const spaceBelow = window.innerHeight - rect.bottom - 8;
    const spaceAbove = rect.top - 8;
    const openUp = spaceBelow < estHeight && spaceAbove > spaceBelow;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    const maxHeight = Math.max(120, Math.min(280, openUp ? spaceAbove : spaceBelow));
    const top = openUp ? Math.max(8, rect.top - Math.min(estHeight, maxHeight) - 4) : rect.bottom + 4;
    setPos({ top, left, width, maxHeight });
  }, [menuMinWidth, options.length]);

  React.useEffect(() => {
    if (!open) return;
    updatePosition();
    const curIdx = options.findIndex((o) => o.value === value);
    setActiveIdx(curIdx >= 0 ? curIdx : 0);

    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (
        triggerRef.current?.contains(target) ||
        menuRef.current?.contains(target)
      ) {
        return;
      }
      setOpen(false);
    };

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIdx((i) => (i + 1) % Math.max(1, options.length));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIdx((i) => (i - 1 + options.length) % Math.max(1, options.length));
      } else if (e.key === "Enter") {
        e.preventDefault();
        const picked = options[activeIdx];
        if (picked) {
          onChange(picked.value);
          setOpen(false);
          triggerRef.current?.focus();
        }
      }
    };

    const onViewportChange = () => updatePosition();

    window.addEventListener("mousedown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("resize", onViewportChange);
    window.addEventListener("scroll", onViewportChange, true);
    return () => {
      window.removeEventListener("mousedown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("resize", onViewportChange);
      window.removeEventListener("scroll", onViewportChange, true);
    };
  }, [activeIdx, onChange, open, options, updatePosition, value]);

  const handleTriggerKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === " " || e.key === "Enter") {
      e.preventDefault();
      setOpen((v) => !v);
    }
  };

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        role="combobox"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        data-no-outline="true"
        onClick={() => setOpen((v) => !v)}
        onKeyDown={handleTriggerKeyDown}
        className={cn(
          "inline-flex cursor-pointer items-center justify-between gap-2 rounded-[7px] border border-[var(--dc-border-strong)] bg-black/30 text-left font-sans font-medium text-[var(--dc-ink-100)] outline-none transition-colors hover:border-[var(--accent-border)] focus-visible:border-[var(--accent-border)]",
          open && "border-[var(--accent-border)] bg-white/[0.04]",
          size === "sm" ? "h-6.5 px-2 text-[11px]" : "h-7.5 px-2.5 text-[12px]",
          className,
        )}
      >
        <span className="truncate">{selected?.label ?? value}</span>
        <ChevronDown
          className={cn(
            "size-3.5 shrink-0 text-[var(--dc-ink-300)] transition-transform duration-150",
            open && "rotate-180 text-[var(--dc-accent)]",
          )}
        />
      </button>

      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={menuRef}
              role="listbox"
              aria-label={ariaLabel}
              style={{
                position: "fixed",
                top: pos.top,
                left: pos.left,
                width: pos.width,
                maxHeight: pos.maxHeight,
              }}
              className="z-[9999] overflow-y-auto rounded-[8px] border border-[var(--dc-border-strong)] bg-[#0A0F0E] p-1 shadow-[0_14px_38px_rgba(0,0,0,0.82)]"
            >
              {options.map((opt, idx) => {
                const isSelected = opt.value === value;
                const isActive = idx === activeIdx;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => {
                      onChange(opt.value);
                      setOpen(false);
                    }}
                    className={cn(
                      "flex w-full cursor-pointer items-center justify-between gap-2 rounded-[6px] px-2.5 py-1.5 text-left font-sans text-[12px] transition-colors outline-none",
                      isSelected
                        ? "bg-[var(--accent-tint)] font-medium text-[var(--dc-accent)]"
                        : isActive
                          ? "bg-white/[0.06] text-[var(--dc-ink-100)]"
                          : "text-[var(--dc-ink-200)] hover:bg-white/[0.06] hover:text-[var(--dc-ink-100)]",
                    )}
                  >
                    <span className="truncate">{opt.label}</span>
                    {isSelected ? <Check className="size-3.5 shrink-0" /> : null}
                  </button>
                );
              })}
            </div>,
            document.body,
          )
        : null}
    </>
  );
}
