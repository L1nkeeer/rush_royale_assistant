import * as React from "react";
import { cn } from "@/lib/utils";

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
  icon?: React.ReactNode;
  badge?: string;
}

interface SegmentedControlProps<T extends string> {
  options: readonly SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel: string;
  size?: "sm" | "md";
  tone?: "default" | "danger";
  className?: string;
  fullWidth?: boolean;
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  size = "md",
  tone = "default",
  className,
  fullWidth = false,
}: SegmentedControlProps<T>) {
  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className={cn(
        "inline-flex select-none items-center gap-0.5 rounded-[var(--radius-control)] bg-[var(--p-obsidian-950)] p-0.5 border border-[var(--border)]",
        fullWidth && "flex w-full",
        className,
      )}
    >
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onChange(opt.value)}
            className={cn(
              "inline-flex cursor-pointer select-none items-center justify-center gap-1.5 rounded-[5px] border-0 font-medium transition-colors whitespace-nowrap",
              fullWidth && "flex-1",
              size === "sm" ? "h-7 px-2.5 text-[12px]" : "h-8 px-3 text-[13px]",
              active
                ? tone === "danger"
                  ? "bg-[var(--sem-stop-bg)] text-[var(--p-ink-100)]"
                  : "bg-[var(--p-obsidian-800)] text-[var(--p-ink-100)]"
                : "bg-transparent text-[var(--p-ink-300)] hover:bg-[var(--p-obsidian-900)] hover:text-[var(--p-ink-100)]",
            )}
          >
            {opt.icon ? (
              <span
                className={cn(
                  "shrink-0 [&_svg]:size-3.5",
                  active ? "text-[var(--primary)]" : "text-[var(--p-ink-400)]",
                )}
              >
                {opt.icon}
              </span>
            ) : null}
            <span>{opt.label}</span>
            {opt.badge ? (
              <span className="rounded bg-[var(--p-obsidian-950)] px-1.5 py-0.5 font-mono-num text-[11px] text-[var(--p-ink-300)]">
                {opt.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
