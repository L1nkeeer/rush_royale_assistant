import * as React from "react";
import {
  AlertOctagon,
  AlertTriangle,
  CheckCircle2,
  Info,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

export function SystemNoticeModal({ store }: { store: AssistantStore }) {
  const notice = store.activeNotice;
  const dismiss = store.dismissNotice;

  React.useEffect(() => {
    if (!notice) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        dismiss();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [notice, dismiss]);

  if (!notice) return null;

  const isEn = store.language === "en";
  const title = isEn ? notice.titleEn : notice.titleRu;
  const message = isEn ? notice.messageEn : notice.messageRu;

  const levelMeta =
    notice.level === "error"
      ? {
          tag: "ERR",
          accent: "var(--sem-stop)",
          bg: "var(--sem-stop-bg)",
          border: "var(--sem-stop-border)",
          Icon: AlertOctagon,
        }
      : notice.level === "warning"
        ? {
            tag: "WARN",
            accent: "var(--sem-pause)",
            bg: "var(--sem-pause-bg)",
            border: "var(--sem-pause-border)",
            Icon: AlertTriangle,
          }
        : notice.level === "success"
          ? {
              tag: "OK",
              accent: "var(--sem-start)",
              bg: "var(--sem-start-bg)",
              border: "var(--sem-start-border)",
              Icon: CheckCircle2,
            }
          : {
              tag: "SYS",
              accent: "var(--dc-accent)",
              bg: "var(--accent-tint)",
              border: "var(--accent-border)",
              Icon: Info,
            };

  const { Icon } = levelMeta;
  const actions =
    notice.actions && notice.actions.length > 0
      ? notice.actions
      : [
          {
            id: "dismiss",
            labelRu: "Закрыть",
            labelEn: "Close",
            variant: "primary" as const,
          },
        ];

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
      {/* Solid dark scrim: NO backdrop-filter blur (PyQt6 parity) */}
      <button
        type="button"
        aria-label={isEn ? "Close dialog" : "Закрыть окно"}
        onClick={dismiss}
        tabIndex={-1}
        className="absolute inset-0 cursor-default bg-black/80"
      />
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="dc-notice-title"
        className="relative z-10 flex w-full max-w-[490px] flex-col overflow-hidden rounded-[10px] border border-[var(--dc-border-strong)] bg-[var(--p-obsidian-900)] text-[var(--dc-ink-100)] shadow-[0_24px_72px_rgba(0,0,0,0.82)]"
      >
        <div
          className="h-[2px] w-full shrink-0"
          style={{ backgroundColor: levelMeta.accent }}
        />

        <div className="flex items-start justify-between gap-3 border-b border-[var(--dc-border)] bg-[var(--p-obsidian-950)] px-5 py-3.5">
          <div className="flex min-w-0 items-center gap-3">
            <div
              className="flex size-9 shrink-0 items-center justify-center rounded-[8px] border"
              style={{
                backgroundColor: levelMeta.bg,
                borderColor: levelMeta.border,
                color: levelMeta.accent,
              }}
            >
              <Icon className="size-[18px]" />
            </div>
            <div className="min-w-0">
              <div
                className="font-mono-num text-[10px] font-semibold uppercase tracking-[0.14em]"
                style={{ color: levelMeta.accent }}
              >
                // {levelMeta.tag} · {notice.code}
              </div>
              <h2
                id="dc-notice-title"
                className="mt-0.5 truncate font-serif-dc text-[21px] font-normal leading-tight tracking-tight text-[var(--dc-ink-100)]"
              >
                {title}
              </h2>
            </div>
          </div>

          <button
            type="button"
            onClick={dismiss}
            aria-label={isEn ? "Close" : "Закрыть"}
            className="inline-flex size-7 shrink-0 cursor-pointer items-center justify-center rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] text-[var(--dc-ink-300)] transition-colors hover:border-[var(--dc-border-strong)] hover:text-[var(--dc-ink-100)]"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="flex flex-col gap-3 px-5 py-4">
          <p className="text-[13px] leading-relaxed text-[var(--dc-ink-200)]">
            {message}
          </p>

          {notice.detail ? (
            <div className="max-h-36 overflow-y-auto rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well-deep)] px-3 py-2 font-mono-num text-[11px] leading-relaxed whitespace-pre-wrap break-words text-[var(--dc-ink-300)]">
              {notice.detail}
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--dc-border)] bg-[var(--dc-well)] px-5 py-3">
          <span className="font-mono-num text-[10px] text-[var(--dc-comment)]">
            {notice.timestamp ? `RUSHCODE · ${notice.timestamp}` : "RUSHCODE"}
          </span>

          <div className="flex flex-wrap items-center gap-2">
            {actions.map((act) => {
              const label = isEn ? act.labelEn : act.labelRu;
              const variant = act.variant ?? "secondary";
              return (
                <button
                  key={act.id}
                  type="button"
                  onClick={() => store.handleNoticeAction(act.id)}
                  className={cn(
                    "inline-flex h-8 cursor-pointer items-center justify-center rounded-[6px] px-3.5 text-[12px] font-medium transition-all",
                    variant === "primary"
                      ? "bg-[var(--dc-accent)] font-semibold text-[#050808] hover:opacity-90"
                      : variant === "secondary"
                        ? "border border-[var(--dc-border-strong)] bg-[var(--p-obsidian-850)] text-[var(--dc-ink-100)] hover:bg-white/[0.06]"
                        : "border border-transparent text-[var(--dc-ink-300)] hover:bg-white/[0.04] hover:text-[var(--dc-ink-100)]",
                  )}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
