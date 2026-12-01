import { cn } from "@/lib/utils";

interface SwitchProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  ariaLabel: string;
  disabled?: boolean;
  tone?: "accent" | "start" | "patina";
}

export function Switch({
  checked,
  onChange,
  ariaLabel,
  disabled = false,
  tone = "accent",
}: SwitchProps) {
  const activeBg =
    tone === "start"
      ? "bg-[var(--sem-start)] border-[var(--sem-start)]"
      : tone === "patina"
        ? "bg-[var(--sem-patina)] border-[var(--sem-patina)]"
        : "bg-[var(--primary)] border-[var(--primary)]";

  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border transition-colors",
        checked
          ? activeBg
          : "border-[var(--border-strong)] bg-[var(--p-obsidian-950)]",
        disabled && "cursor-not-allowed opacity-50",
      )}
    >
      <span
        className={cn(
          "pointer-events-none block size-3.5 rounded-full transition-transform",
          checked
            ? "translate-x-4 bg-[var(--p-obsidian-950)]"
            : "translate-x-0.5 bg-[var(--p-ink-300)]",
        )}
      />
    </button>
  );
}
