import * as React from "react";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

interface ModalDialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  maxWidthClass?: string;
}

export function ModalDialog({
  open,
  onClose,
  title,
  children,
  maxWidthClass = "max-w-4xl",
}: ModalDialogProps) {
  React.useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      {/* Solid dark scrim: NO backdrop-filter blur (PyQt6 parity) */}
      <button
        type="button"
        aria-label="Закрыть окно"
        onClick={onClose}
        tabIndex={-1}
        className="absolute inset-0 cursor-default bg-black/78"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={cn(
          "relative z-10 flex max-h-[88vh] w-full flex-col overflow-hidden rounded-[var(--radius-panel)] border border-[var(--border-strong)] bg-[var(--p-obsidian-900)] text-[var(--p-ink-100)] shadow-[0_24px_72px_rgba(0,0,0,0.7)]",
          maxWidthClass,
        )}
      >
        <div className="flex items-center justify-between border-b border-[var(--border)] bg-[var(--p-obsidian-950)] px-5 py-3">
          <h2 className="font-display text-base font-semibold tracking-tight text-[var(--p-ink-100)]">
            {title}
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Закрыть"
            className="inline-flex size-7 cursor-pointer items-center justify-center rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-900)] text-[var(--p-ink-300)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--p-ink-100)]"
          >
            <X className="size-4" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
      </div>
    </div>
  );
}
