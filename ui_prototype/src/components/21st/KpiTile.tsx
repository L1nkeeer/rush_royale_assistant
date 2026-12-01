"use client";

/**
 * Adapted from 21st.dev KPI Tile (#40086 by osagi)
 * Localized in Russian, styled for Warm Carbon & Copper telemetry surfaces.
 */

import { ArrowUpRight } from "lucide-react";
import { animate, motion, useMotionValue, useTransform } from "motion/react";
import {
  type ChangeEvent,
  type PointerEvent,
  type SyntheticEvent,
  useCallback,
  useEffect,
  useId,
  useState,
  useSyncExternalStore,
} from "react";
import { cn } from "@/lib/utils";

const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";
const reducesMotion = () =>
  typeof window !== "undefined" && !!window.matchMedia?.(REDUCED_MOTION).matches;

function watchMotion(change: () => void) {
  if (typeof window === "undefined") return () => {};
  const query = window.matchMedia?.(REDUCED_MOTION);
  query?.addEventListener("change", change);
  return () => query?.removeEventListener("change", change);
}

export type KpiTileProps = {
  label: string;
  value?: number;
  format?: (value: number) => string;
  delta?: number;
  deltaLabel?: string;
  lowerIsBetter?: boolean;
  trend?: readonly number[];
  trendLabels?: readonly string[];
  live?: boolean;
  loading?: boolean;
  className?: string;
};

export function deltaTone(delta: number, lowerIsBetter = false) {
  const direction = delta > 0 ? "up" : delta < 0 ? "down" : "flat";
  const tone = (direction === "up") === lowerIsBetter ? "negative" : "positive";
  return { direction, tone: direction === "flat" ? "neutral" : tone } as const;
}

const TONES = {
  negative: ["text-[var(--sem-stop)]", "bg-[var(--sem-stop-bg)]"],
  neutral: ["text-[var(--p-ink-300)]", "bg-[var(--p-obsidian-800)]"],
  positive: ["text-[var(--primary)]", "bg-[var(--accent-tint)]"],
} as const;

const TURN = { down: "rotate-90", flat: "rotate-45", up: "rotate-0" } as const;
const WORD = { down: "Снижение", flat: "Без изменений", up: "Рост" } as const;

const [W, H, PAD] = [100, 36, 3];
const EASE = [0.22, 1, 0.36, 1] as const;
const INSTANT = { duration: 0 } as const;
const tween = (duration: number) => ({ duration, ease: EASE });
const [ROLL, MORPH, DRAW] = [0.5, 0.45, 0.75].map(tween);

const ruDecimal = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });

type Point = { label: string; value: number; x: number; y: number };

function placePoints(trend: readonly number[], labels?: readonly string[]) {
  const kept = trend.flatMap((value, index) =>
    Number.isFinite(value) ? [{ label: labels?.[index] ?? "", value }] : [],
  );
  if (kept.length === 0) return [];
  const min = Math.min(...kept.map((point) => point.value));
  const span = Math.max(...kept.map((point) => point.value)) - min;
  const step = (W - PAD * 2) / Math.max(kept.length - 1, 1);
  return kept.map(
    ({ label, value }, index): Point => ({
      label: label || `${index + 1} из ${kept.length}`,
      value,
      x: PAD + index * step,
      y: span ? H - PAD - ((value - min) / span) * (H - PAD * 2) : H / 2,
    }),
  );
}

const spot = (point: Point) => ({
  left: `${(point.x / W) * 100}%`,
  top: `${(point.y / H) * 100}%`,
});

export function KpiTile({
  label,
  value,
  format = ruDecimal.format,
  delta,
  deltaLabel,
  lowerIsBetter = false,
  trend = [],
  trendLabels,
  live = false,
  loading = false,
  className,
}: KpiTileProps) {
  const reduced = useSyncExternalStore(watchMotion, reducesMotion, () => false);
  const id = useId();
  const [active, setActive] = useState<number | null>(null);
  const points = placePoints(trend, trendLabels);
  const last = points.length - 1;

  if (active !== null && (loading || last < 1)) {
    setActive(null);
  }

  const at = active === null || last < 1 ? null : Math.min(active, last);
  const point = at === null ? undefined : points[at];
  const end = points[last];
  const isEmpty = value === undefined || !Number.isFinite(value);
  const hasDelta = delta !== undefined && Number.isFinite(delta) && !isEmpty;
  const { direction, tone } = deltaTone(hasDelta ? delta : 0, lowerIsBetter);
  const [toneText, toneTint] = TONES[tone];

  const target = isEmpty ? 0 : value;
  const shown = useMotionValue(target);
  const text = useTransform(() => {
    const now = format(shown.get());
    return point ? format(point.value) : isEmpty ? "—" : now;
  });

  useEffect(() => {
    const roll = animate(shown, target, reduced ? INSTANT : ROLL);
    return () => roll.stop();
  }, [reduced, shown, target]);

  const pick = useCallback(
    (event: PointerEvent<SVGSVGElement>) => {
      const box = event.currentTarget.getBoundingClientRect();
      const x = ((event.clientX - box.left) / Math.max(box.width, 1)) * W;
      const index = Math.round(((x - PAD) / (W - PAD * 2)) * last);
      setActive(last < 1 ? null : Math.min(Math.max(index, 0), last));
    },
    [last],
  );

  const letGo = useCallback((event: SyntheticEvent) => {
    const other = event.type === "blur" ? ":hover" : ":focus-within";
    const tile = event.currentTarget.closest("article");
    return tile?.matches(other) || setActive(null);
  }, []);

  const onRange = useCallback(
    (event: ChangeEvent<HTMLInputElement>) =>
      setActive(Number(event.target.value)),
    [],
  );

  const onFocus = useCallback(() => setActive((now) => now ?? last), [last]);

  useEffect(() => {
    const dismiss = ({ key }: globalThis.KeyboardEvent) =>
      key === "Escape" && setActive(null);
    document.addEventListener("keydown", dismiss);
    return () => document.removeEventListener("keydown", dismiss);
  }, []);

  const line = points.map((p, i) => `${i ? "L" : "M"}${p.x} ${p.y}`).join(" ");
  const area = end ? `${line} L${end.x} ${H} L${PAD} ${H} Z` : "";
  const read = point ?? end;

  return (
    <article
      aria-busy={loading || undefined}
      aria-labelledby={`${id}-label`}
      className={cn(
        "flex min-w-0 flex-col gap-2.5 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-3.5 text-[var(--p-ink-100)]",
        className,
      )}
      data-slot="kpi-tile"
      onPointerLeave={letGo}
    >
      <p
        className="truncate text-xs font-medium text-[var(--p-ink-300)]"
        id={`${id}-label`}
      >
        {label}
      </p>

      {loading ? (
        ["h-7 w-24", "h-3 w-20", "h-9"].map((size) => (
          <span
            className={cn(
              "block animate-pulse rounded bg-[var(--p-obsidian-800)] motion-reduce:animate-none",
              size,
            )}
            key={size}
          />
        ))
      ) : (
        <>
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <motion.span
              aria-hidden="true"
              className={cn(
                "font-mono-num text-2xl font-semibold leading-none tracking-tight text-[var(--p-ink-100)]",
                isEmpty && !point && "text-[var(--p-ink-400)]",
              )}
              data-slot="kpi-value"
            >
              {text}
            </motion.span>
            {isEmpty ? null : <span className="sr-only">{format(value)}</span>}
            {hasDelta ? (
              <span
                className={cn(
                  "inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-mono-num text-[11px] font-medium",
                  toneTint,
                  toneText,
                )}
              >
                <span className="sr-only">{`${WORD[direction]} `}</span>
                <ArrowUpRight
                  aria-hidden="true"
                  className={cn(
                    "size-3 transition-transform duration-300 motion-reduce:transition-none",
                    TURN[direction],
                  )}
                />
                {`${Math.abs(delta).toFixed(1)}%`}
              </span>
            ) : null}
          </div>

          <p className="-mt-1 min-h-4 truncate text-[11px] text-[var(--p-ink-400)]">
            {point ? point.label : isEmpty ? "Нет данных" : deltaLabel}
          </p>

          <div
            className={cn(
              "relative h-9 rounded-sm",
              hasDelta ? toneText : "text-[var(--primary)]",
            )}
          >
            <svg
              aria-hidden="true"
              className="block size-full touch-pan-y overflow-visible"
              onPointerDown={pick}
              onPointerMove={pick}
              preserveAspectRatio="none"
              viewBox={`0 0 ${W} ${H}`}
            >
              <defs>
                <linearGradient id={`${id}-fill`} x1="0" x2="0" y1="0" y2="1">
                  <stop offset="0" stopColor="currentColor" stopOpacity={0.22} />
                  <stop offset="1" stopColor="currentColor" stopOpacity={0} />
                </linearGradient>
                <clipPath id={`${id}-clip`}>
                  <motion.rect
                    animate={{ width: W + PAD * 2 }}
                    height={H + PAD * 2}
                    initial={{ width: 0 }}
                    key={String(reduced)}
                    transition={reduced ? INSTANT : DRAW}
                    x={-PAD}
                    y={-PAD}
                  />
                </clipPath>
              </defs>
              {points.length < 2 ? (
                <path
                  className="stroke-current opacity-40 [stroke-dasharray:3_4]"
                  d={`M${PAD} ${H / 2} H${W - PAD}`}
                  vectorEffect="non-scaling-stroke"
                />
              ) : (
                <g clipPath={`url(#${id}-clip)`}>
                  <motion.path
                    animate={{ d: area }}
                    fill={`url(#${id}-fill)`}
                    initial={false}
                    key={`area-${points.length}-${reduced}`}
                    transition={reduced ? INSTANT : MORPH}
                  />
                  <motion.path
                    animate={{ d: line }}
                    fill="none"
                    initial={false}
                    key={`line-${points.length}-${reduced}`}
                    stroke="currentColor"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={1.75}
                    transition={reduced ? INSTANT : MORPH}
                    vectorEffect="non-scaling-stroke"
                  />
                </g>
              )}
            </svg>

            {live && points.length > 1 && end ? (
              <span
                className="pointer-events-none absolute size-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-current"
                style={spot(end)}
              />
            ) : null}

            {point ? (
              <span
                className="pointer-events-none absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[var(--p-obsidian-900)] bg-current"
                style={spot(point)}
              />
            ) : null}

            {points.length > 1 && read ? (
              <input
                aria-label={`Динамика: ${label}`}
                aria-valuetext={`${read.label}: ${format(read.value)}`}
                className="sr-only"
                max={last}
                onBlur={letGo}
                onChange={onRange}
                onFocus={onFocus}
                type="range"
                value={at ?? last}
              />
            ) : null}
          </div>
        </>
      )}
    </article>
  );
}

export default KpiTile;
