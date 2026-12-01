import * as React from "react";
import { AnimatePresence, motion } from "motion/react";
import { Check, ChevronDown } from "lucide-react";
import { DcDropdown } from "@/components/deadcode/DcDropdown";
import { cn } from "@/lib/utils";

const SPRING = { type: "spring", stiffness: 500, damping: 34 } as const;

/* DeadCode luminous spring toggle pill */
export function DcToggle({
  checked,
  onChange,
  ariaLabel,
  disabled = false,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  ariaLabel: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onChange(!checked);
      }}
      className={cn(
        "relative inline-flex h-[18px] w-[34px] shrink-0 cursor-pointer items-center rounded-full border p-[2px] transition-colors",
        checked
          ? "border-[var(--accent-border)] bg-[var(--accent-tint)]"
          : "border-[var(--dc-border-strong)] bg-white/[0.04]",
        disabled && "cursor-not-allowed opacity-45",
      )}
    >
      <motion.span
        layout
        transition={SPRING}
        className={cn(
          "pointer-events-none block size-3 rounded-full",
          checked
            ? "ml-auto bg-[var(--dc-accent)]"
            : "mr-auto bg-[#667B76]",
        )}
        style={
          checked
            ? { boxShadow: "0 0 9px var(--accent-glow)" }
            : undefined
        }
      />
    </button>
  );
}

/* DeadCode rounded 16x16 square checkbox with spring pop */
export function DcCheckbox({
  checked,
  onChange,
  ariaLabel,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  ariaLabel: string;
}) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      aria-label={ariaLabel}
      onClick={() => onChange(!checked)}
      className={cn(
        "inline-flex size-4 shrink-0 cursor-pointer items-center justify-center rounded-[4px] border transition-colors",
        checked
          ? "border-[var(--dc-accent)] bg-[var(--dc-accent)] text-[#050808]"
          : "border-[var(--dc-border-strong)] bg-black/30 hover:border-[var(--dc-ink-300)]",
      )}
    >
      <AnimatePresence initial={false}>
        {checked ? (
          <motion.span
            initial={{ scale: 0.4, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.4, opacity: 0 }}
            transition={SPRING}
          >
            <Check className="size-3 stroke-[3]" />
          </motion.span>
        ) : null}
      </AnimatePresence>
    </button>
  );
}

export function DcSlider({
  value,
  min,
  max,
  step = 1,
  onChange,
  ariaLabel,
  className,
}: {
  value: number;
  min: number;
  max: number;
  step?: number;
  onChange: (value: number) => void;
  ariaLabel: string;
  className?: string;
}) {
  return (
    <input
      type="range"
      aria-label={ariaLabel}
      min={min}
      max={max}
      step={step}
      value={value}
      onChange={(e) => onChange(Number(e.target.value))}
      className={cn(
        "h-1.5 w-24 cursor-pointer appearance-none rounded-full bg-white/[0.08] accent-[var(--dc-accent)] sm:w-28",
        className,
      )}
    />
  );
}

/* DeadCode recessed translucent obsidian code card with smooth accordion motion */
export function DcCodeCard({
  title,
  count,
  icon,
  children,
  className,
  defaultCollapsed = false,
}: {
  title: string;
  count?: number | string;
  icon?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  defaultCollapsed?: boolean;
}) {
  const [collapsed, setCollapsed] = React.useState(defaultCollapsed);

  return (
    <section
      className={cn(
        "flex flex-col overflow-hidden rounded-[10px] border border-[var(--dc-border)] bg-[var(--dc-card-bg)]",
        className,
      )}
    >
      <button
        type="button"
        onClick={() => setCollapsed((c) => !c)}
        className="flex cursor-pointer select-none items-center justify-between border-0 bg-[var(--dc-card-header)] px-3.5 py-2.5 text-left transition-colors hover:bg-white/[0.03]"
      >
        <div className="flex items-center gap-2">
          {icon ? (
            <span className="text-[var(--dc-accent)] [&_svg]:size-3.5">
              {icon}
            </span>
          ) : (
            <span className="font-mono-num text-[11px] font-semibold text-[var(--dc-comment)]">
              #
            </span>
          )}
          <span className="font-mono-num text-[11px] font-medium uppercase tracking-[0.09em] text-[var(--dc-ink-100)]">
            {title}
          </span>
        </div>
        <div className="flex items-center gap-2 text-[var(--dc-ink-300)]">
          {count !== undefined ? (
            <span className="font-mono-num text-[11px] text-[var(--dc-comment)]">
              {count}
            </span>
          ) : null}
          <motion.span
            animate={{ rotate: collapsed ? -90 : 0 }}
            transition={{ duration: 0.18 }}
          >
            <ChevronDown className="size-3.5" />
          </motion.span>
        </div>
      </button>

      <AnimatePresence initial={false}>
        {!collapsed ? (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            className="overflow-hidden border-t border-[var(--dc-border)]"
          >
            <div className="flex flex-col gap-2 p-3.5">{children}</div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </section>
  );
}

function CodeRowFrame({
  line,
  label,
  right,
}: {
  line: number;
  label: string;
  right: React.ReactNode;
}) {
  return (
    <div className="flex min-h-[28px] items-center justify-between gap-2 text-[12px]">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="w-5 shrink-0 select-none text-right font-mono-num text-[11px] text-[var(--dc-gutter)]">
          {line}
        </span>
        <span className="truncate text-[var(--dc-ink-200)]">
          {label} <span className="font-mono-num text-[var(--dc-comment)]">=</span>
        </span>
      </div>
      <div className="flex shrink-0 items-center gap-2.5">{right}</div>
    </div>
  );
}

export function DcBoolRow({
  line,
  label,
  checked,
  onChange,
}: {
  line: number;
  label: string;
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <CodeRowFrame
      line={line}
      label={label}
      right={
        <>
          <span
            className={cn(
              "font-mono-num text-[12px] transition-colors",
              checked ? "text-[var(--dc-accent)]" : "text-[var(--dc-bool-false)]",
            )}
          >
            {checked ? "true;" : "false;"}
          </span>
          <DcCheckbox ariaLabel={label} checked={checked} onChange={onChange} />
        </>
      }
    />
  );
}

export function DcSliderRow({
  line,
  label,
  value,
  min,
  max,
  step = 1,
  unit = "",
  onChange,
}: {
  line: number;
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  unit?: string;
  onChange: (value: number) => void;
}) {
  return (
    <CodeRowFrame
      line={line}
      label={label}
      right={
        <>
          <span className="font-mono-num text-[12px] text-[var(--dc-accent)]">
            {value}
            {unit};
          </span>
          <DcSlider
            ariaLabel={label}
            value={value}
            min={min}
            max={max}
            step={step}
            onChange={onChange}
          />
        </>
      }
    />
  );
}

export function DcSelectRow({
  line,
  label,
  value,
  options,
  onChange,
}: {
  line: number;
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <CodeRowFrame
      line={line}
      label={label}
      right={
        <DcDropdown
          ariaLabel={label}
          value={value}
          options={options}
          onChange={onChange}
          className="h-7 min-w-[144px]"
          menuMinWidth={168}
        />
      }
    />
  );
}

export function DcChipGroupRow({
  line,
  label,
  items,
  selected,
  onToggle,
}: {
  line: number;
  label: string;
  items: { id: string; label: string }[];
  selected: string[];
  onToggle: (id: string) => void;
}) {
  return (
    <div className="flex flex-col gap-1.5 py-0.5 text-[12px]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <span className="w-5 shrink-0 select-none text-right font-mono-num text-[11px] text-[var(--dc-gutter)]">
            {line}
          </span>
          <span className="text-[var(--dc-ink-200)]">
            {label} <span className="font-mono-num text-[var(--dc-comment)]">=</span>
          </span>
        </div>
        <span className="font-mono-num text-[11px] text-[var(--dc-comment)]">
          ( {selected.length} из {items.length} )
        </span>
      </div>
      <div className="flex flex-wrap gap-1.5 pl-7">
        {items.map((item) => {
          const active = selected.includes(item.id);
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onToggle(item.id)}
              className={cn(
                "h-6 cursor-pointer rounded-[5px] border px-2 text-[11px] font-medium transition-colors",
                active
                  ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                  : "border-[var(--dc-border)] bg-black/25 text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
              )}
            >
              {item.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function DcKeybindRow({
  line,
  label,
  hotkey,
  onAction,
}: {
  line: number;
  label: string;
  hotkey: string;
  onAction?: () => void;
}) {
  return (
    <CodeRowFrame
      line={line}
      label={label}
      right={
        <button
          type="button"
          onClick={onAction}
          className="h-6 cursor-pointer rounded-[5px] border border-[var(--dc-border-strong)] bg-black/30 px-2.5 font-mono-num text-[11px] font-medium text-[var(--dc-ink-200)] hover:border-[var(--dc-accent)] hover:text-[var(--dc-accent)]"
        >
          {hotkey}
        </button>
      }
    />
  );
}
