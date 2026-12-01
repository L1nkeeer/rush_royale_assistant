"use client";

/**
 * Adapted from 21st.dev Command Palette (#47829 by infiniterraetincelle)
 * Warm Carbon & Copper edition: ZERO backdrop-filter blur, pure Russian labels.
 */

import * as React from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { Search } from "lucide-react";
import { cn } from "@/lib/utils";

const subscribe = () => () => {};

function useHydratedReducedMotion() {
  const reduce = useReducedMotion() ?? false;
  const mounted = React.useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );
  return mounted ? reduce : false;
}

const EASE: [number, number, number, number] = [0.22, 1, 0.36, 1];

export type CommandItem = {
  id: string;
  label: string;
  description?: string;
  group: string;
  icon?: React.ReactNode;
  shortcut?: string;
  keywords?: string[];
};

export type CommandPaletteProps = Omit<React.ComponentProps<"div">, "onSelect"> & {
  items: CommandItem[];
  triggerLabel?: string;
  placeholder?: string;
  emptyLabel?: string;
  shortcutLabel?: string;
  defaultOpen?: boolean;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  hotkey?: boolean;
  hideTrigger?: boolean;
  onSelect?: (item: CommandItem) => void;
  footerNote?: React.ReactNode;
};

function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <kbd className="rounded bg-[var(--p-obsidian-800)] px-1.5 py-0.5 font-mono-num text-[11px] font-medium text-[var(--p-ink-300)]">
      {children}
    </kbd>
  );
}

export function CommandPalette({
  items,
  triggerLabel = "Поиск команд...",
  placeholder = "Введите команду, комнату или инструмент...",
  emptyLabel = "Подходящих команд не найдено",
  shortcutLabel = "Ctrl+K",
  defaultOpen = false,
  open,
  onOpenChange,
  hotkey = true,
  hideTrigger = false,
  onSelect,
  footerNote,
  className,
  ...props
}: CommandPaletteProps) {
  const reduce = useHydratedReducedMotion();
  const prefix = React.useId().replace(/[^a-zA-Z0-9-]/g, "");
  const listId = `command-list-${prefix}`;
  const dialogId = `command-dialog-${prefix}`;
  const [uncontrolledOpen, setUncontrolledOpen] = React.useState(defaultOpen);
  const isOpen = open ?? uncontrolledOpen;
  const [query, setQuery] = React.useState("");
  const [active, setActive] = React.useState(0);
  const inputRef = React.useRef<HTMLInputElement>(null);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const itemRefs = React.useRef<Record<string, HTMLButtonElement | null>>({});
  const wasOpen = React.useRef(false);

  const setOpen = React.useCallback(
    (next: boolean) => {
      if (open === undefined) setUncontrolledOpen(next);
      onOpenChange?.(next);
    },
    [onOpenChange, open],
  );

  const filtered = React.useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((item) => {
      const haystack = [
        item.label,
        item.description ?? "",
        item.group,
        ...(item.keywords ?? []),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(needle);
    });
  }, [items, query]);

  const groups = React.useMemo(() => {
    const order: string[] = [];
    const map: Record<string, CommandItem[]> = {};
    for (const item of filtered) {
      if (!map[item.group]) {
        map[item.group] = [];
        order.push(item.group);
      }
      map[item.group]!.push(item);
    }
    return order.map((name) => ({ name, items: map[name] ?? [] }));
  }, [filtered]);

  const safeActive =
    filtered.length === 0 ? -1 : Math.min(active, filtered.length - 1);
  const activeItem = safeActive >= 0 ? filtered[safeActive] : undefined;

  const optionId = (item: CommandItem) =>
    `${prefix}-option-${item.id.replace(/[^a-zA-Z0-9-_]/g, "-")}`;

  React.useEffect(() => {
    if (isOpen) {
      wasOpen.current = true;
      setQuery("");
      setActive(0);
      const timer = window.setTimeout(() => inputRef.current?.focus(), 0);
      return () => window.clearTimeout(timer);
    }
    if (wasOpen.current) {
      wasOpen.current = false;
      triggerRef.current?.focus();
    }
  }, [isOpen]);

  React.useEffect(() => {
    if (!isOpen) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, [isOpen]);

  React.useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (hotkey && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen(!isOpen);
        return;
      }
      if (isOpen && event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [hotkey, isOpen, setOpen]);

  React.useEffect(() => {
    if (!isOpen || !activeItem) return;
    itemRefs.current[activeItem.id]?.scrollIntoView({ block: "nearest" });
  }, [activeItem, isOpen]);

  const choose = (item: CommandItem) => {
    onSelect?.(item);
    setOpen(false);
  };

  const handleInputKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      setOpen(false);
      return;
    }
    if (event.key === "Tab") {
      event.preventDefault();
      return;
    }
    if (filtered.length === 0) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((safeActive + 1) % filtered.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((safeActive - 1 + filtered.length) % filtered.length);
    } else if (event.key === "Home") {
      event.preventDefault();
      setActive(0);
    } else if (event.key === "End") {
      event.preventDefault();
      setActive(filtered.length - 1);
    } else if (event.key === "Enter" && activeItem) {
      event.preventDefault();
      choose(activeItem);
    }
  };

  return (
    <div
      data-slot="command-palette"
      data-state={isOpen ? "open" : "closed"}
      className={cn("flex flex-col items-start", className)}
      {...props}
    >
      {!hideTrigger ? (
        <button
          ref={triggerRef}
          type="button"
          aria-haspopup="dialog"
          aria-expanded={isOpen}
          aria-controls={dialogId}
          onClick={() => setOpen(true)}
          className="inline-flex h-8 cursor-pointer select-none items-center gap-2 rounded-[var(--radius-control)] border-0 bg-[var(--p-obsidian-900)] px-2.5 text-[13px] text-[var(--p-ink-300)] transition-colors hover:bg-[var(--p-obsidian-800)] hover:text-[var(--p-ink-100)]"
        >
          <Search className="size-3.5 shrink-0 text-[var(--p-ink-400)]" aria-hidden="true" />
          <span className="hidden sm:inline">{triggerLabel}</span>
          <Kbd>{shortcutLabel}</Kbd>
        </button>
      ) : null}

      <AnimatePresence>
        {isOpen ? (
          <motion.div
            className="fixed inset-0 z-50 flex items-start justify-center p-4 pt-[11vh]"
            initial={reduce ? false : { opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduce ? 0 : 0.16, ease: EASE }}
          >
            {/* Solid opaque-tinted scrim for PyQt6 parity (NO backdrop-blur) */}
            <button
              type="button"
              aria-label="Закрыть палитру команд"
              onClick={() => setOpen(false)}
              className="absolute inset-0 cursor-default bg-black/78"
              tabIndex={-1}
            />

            <motion.div
              id={dialogId}
              role="dialog"
              aria-modal="true"
              aria-label="Палитра команд"
              initial={reduce ? false : { opacity: 0, scale: 0.98, y: -6 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.98, y: -4 }}
              transition={
                reduce
                  ? { duration: 0 }
                  : { duration: 0.16, ease: EASE }
              }
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  event.preventDefault();
                  setOpen(false);
                } else if (event.key === "Tab") {
                  event.preventDefault();
                  inputRef.current?.focus();
                }
              }}
              className="relative z-10 flex w-full max-w-xl flex-col overflow-hidden rounded-[12px] border border-[var(--dc-border-strong)] bg-[#080D0D] text-[var(--dc-ink-100)] shadow-[0_24px_64px_rgba(0,0,0,0.82)]"
            >
              <div className="flex items-center gap-2.5 border-b border-[var(--dc-border)] bg-[#050808] px-4">
                <Search
                  className="size-4 shrink-0 text-[var(--dc-accent)]"
                  aria-hidden="true"
                />
                <input
                  ref={inputRef}
                  data-no-outline="true"
                  role="combobox"
                  aria-expanded="true"
                  aria-controls={listId}
                  aria-autocomplete="list"
                  aria-activedescendant={
                    activeItem ? optionId(activeItem) : undefined
                  }
                  aria-label="Поиск команд"
                  value={query}
                  onChange={(event) => {
                    setQuery(event.target.value);
                    setActive(0);
                  }}
                  onKeyDown={handleInputKeyDown}
                  placeholder={placeholder}
                  autoComplete="off"
                  spellCheck={false}
                  className="h-12 w-full border-0 bg-transparent text-[13px] text-[var(--dc-ink-100)] !outline-none focus:!outline-none focus-visible:!outline-none placeholder:text-[var(--dc-comment)]"
                />
                <Kbd>Esc</Kbd>
              </div>

              <div
                id={listId}
                role="listbox"
                aria-label="Список команд"
                className="flex max-h-80 flex-col overflow-y-auto p-1.5"
              >
                {filtered.length === 0 ? (
                  <div className="flex flex-col items-center gap-2 px-4 py-10 text-center">
                    <span className="flex size-9 items-center justify-center rounded-md border border-[var(--border)] bg-[var(--p-obsidian-800)] text-[var(--p-ink-400)]">
                      <Search className="size-4" aria-hidden="true" />
                    </span>
                    <p className="text-sm font-medium text-[var(--p-ink-200)]">
                      {emptyLabel}
                    </p>
                    <p className="text-xs text-[var(--p-ink-400)]">
                      Попробуйте другой запрос или очистите строку поиска.
                    </p>
                  </div>
                ) : (
                  groups.map((group) => (
                    <div
                      key={group.name}
                      role="group"
                      aria-label={group.name}
                      className="flex flex-col"
                    >
                      <span
                        aria-hidden="true"
                        className="px-2.5 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-[var(--p-ink-400)]"
                      >
                        {group.name}
                      </span>
                      {group.items.map((item) => {
                        const index = filtered.indexOf(item);
                        const isActive = index === safeActive;
                        return (
                          <button
                            key={item.id}
                            ref={(node) => {
                              itemRefs.current[item.id] = node;
                            }}
                            type="button"
                            role="option"
                            id={optionId(item)}
                            aria-selected={isActive}
                            tabIndex={-1}
                            onMouseEnter={() => setActive(index)}
                            onClick={() => choose(item)}
                            className={cn(
                              "relative flex items-center gap-3 rounded-[8px] border-0 bg-transparent px-2.5 py-2 text-left outline-none transition-colors",
                              isActive
                                ? "text-[var(--p-ink-100)]"
                                : "text-[var(--p-ink-300)]",
                            )}
                          >
                            {isActive ? (
                              <motion.span
                                layoutId={`command-active-${prefix}`}
                                className="absolute inset-0 rounded-[8px] border border-[var(--accent-border)] bg-[var(--accent-tint)]"
                                transition={
                                  reduce
                                    ? { duration: 0 }
                                    : {
                                        type: "spring",
                                        stiffness: 520,
                                        damping: 40,
                                      }
                                }
                              />
                            ) : null}
                            <span
                              className={cn(
                                "relative z-10 flex size-5 shrink-0 items-center justify-center [&_svg]:size-4",
                                isActive
                                  ? "text-[var(--primary)]"
                                  : "text-[var(--p-ink-400)]",
                              )}
                            >
                              {item.icon}
                            </span>
                            <span className="relative z-10 flex min-w-0 flex-1 flex-col">
                              <span className="truncate text-sm font-medium text-[var(--p-ink-100)]">
                                {item.label}
                              </span>
                              {item.description ? (
                                <span className="truncate text-xs text-[var(--p-ink-400)]">
                                  {item.description}
                                </span>
                              ) : null}
                            </span>
                            {item.shortcut ? (
                              <span className="relative z-10 shrink-0 rounded border border-[var(--border)] bg-[var(--p-obsidian-950)] px-1.5 py-0.5 font-mono-num text-[10px] font-medium text-[var(--p-ink-300)]">
                                {item.shortcut}
                              </span>
                            ) : null}
                          </button>
                        );
                      })}
                    </div>
                  ))
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border)] bg-[var(--p-obsidian-950)] px-3.5 py-2 text-[11px] text-[var(--p-ink-400)]">
                <span className="flex items-center gap-1.5">
                  <Kbd>↑</Kbd>
                  <Kbd>↓</Kbd>
                  <span>выбор</span>
                  <Kbd>Enter</Kbd>
                  <span>выполнить</span>
                </span>
                {footerNote ?? (
                  <span className="flex items-center gap-1.5">
                    <Kbd>Esc</Kbd>
                    <span>закрыть</span>
                  </span>
                )}
              </div>
            </motion.div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  );
}

export default CommandPalette;
