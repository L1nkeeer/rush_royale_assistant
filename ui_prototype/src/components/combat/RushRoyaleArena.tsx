import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Flame,
  Heart,
  MonitorOff,
  Play,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Swords,
  Zap,
} from "lucide-react";
import { DcDropdown } from "@/components/deadcode/DcDropdown";
import {
  type BoardCell,
  type EspArrowKind,
  UNIT_META,
  type UnitKind,
} from "@/data/mockGameData";
import { getStrings } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

const ARROW_COLORS: Record<EspArrowKind, string> = {
  dryad: "#8FE8CC",
  harlequin: "#A78BFA",
  scrapper: "#F472B6",
  shaman: "#FBBF24",
  standard: "#8FE8CC",
};

const SPRITE_SLUG_ALIAS: Record<string, string> = {
  enchantedsword: "sword",
  mysticalsword: "sword",
  genie: "gin",
  ridinghood: "redhood",
  blade_dancer: "bladedancer",
  demon_hunter: "demonhunter",
  knight_statue: "knightstatue",
  portal_keeper: "portalkeeper",
  portalmage: "portalkeeper",
  herodragon: "herodragon",
  dragon: "herodragon",
  pawnherodragon: "herodragon",
  ice_mage: "coldmage",
  icemage: "coldmage",
  cold_mage: "coldmage",
  plague_doctor: "plaguedoctor",
  wind_archer: "windarcher",
};

function resolveSpriteSlug(slug: string | undefined, kind: UnitKind): string {
  const raw = (slug || kind || "").trim().toLowerCase().replace(/[^a-z0-9_]/g, "");
  return SPRITE_SLUG_ALIAS[raw] ?? SPRITE_SLUG_ALIAS[raw.replace(/_/g, "")] ?? raw.replace(/_/g, "");
}

function UnitMedallion({
  kind,
  slug,
  name,
  color,
  centerCross,
}: {
  kind: UnitKind;
  slug?: string;
  name?: string;
  color: string;
  centerCross?: boolean;
}) {
  const spriteSlug = resolveSpriteSlug(slug, kind);
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    setImgFailed(false);
  }, [spriteSlug]);

  const showSprite = Boolean(spriteSlug && spriteSlug !== "empty" && !imgFailed);

  return (
    <div
      className={cn(
        "relative flex size-7 2xl:size-9 shrink-0 items-center justify-center overflow-hidden rounded-[7px] border",
        centerCross ? "border-[#E05252]/75 shadow-[0_0_8px_rgba(224,82,82,0.3)]" : "border-white/15",
      )}
      style={{
        backgroundColor: `${color}16`,
      }}
    >
      {showSprite ? (
        <img
          src={`./unit_icons/${spriteSlug}.png`}
          alt={name || spriteSlug}
          draggable={false}
          onError={() => setImgFailed(true)}
          className="size-6 2xl:size-8 select-none object-contain"
        />
      ) : kind === "cultist" ? (
        <svg viewBox="0 0 32 32" className="size-4 2xl:size-6" aria-hidden="true">
          <path
            d="M16 4L25 24H7L16 4Z"
            fill={color}
            fillOpacity="0.28"
            stroke={color}
            strokeWidth="1.8"
            strokeLinejoin="round"
          />
          <path d="M16 9V21M11.5 15.5H20.5" stroke={color} strokeWidth="1.6" strokeLinecap="round" />
          <circle cx="16" cy="15.5" r="2.2" fill="#E6F0EC" />
        </svg>
      ) : kind === "dryad" ? (
        <svg viewBox="0 0 32 32" className="size-4 2xl:size-6" aria-hidden="true">
          <path
            d="M16 4C22.5 7.5 25 14 22.5 22C19 24.5 13 24.5 9.5 22C7 14 9.5 7.5 16 4Z"
            fill={color}
            fillOpacity="0.24"
            stroke={color}
            strokeWidth="1.8"
          />
          <path
            d="M16 9V25M16 15L20.5 11.5M16 18L11.5 14.5"
            stroke="#E6F0EC"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
        </svg>
      ) : kind === "harlequin" ? (
        <svg viewBox="0 0 32 32" className="size-4 2xl:size-6" aria-hidden="true">
          <path
            d="M6 11L16 5L26 11L22 24H10L6 11Z"
            fill={color}
            fillOpacity="0.24"
            stroke={color}
            strokeWidth="1.8"
            strokeLinejoin="round"
          />
          <circle cx="12.5" cy="14" r="1.5" fill="#E6F0EC" />
          <circle cx="19.5" cy="14" r="1.5" fill="#E6F0EC" />
        </svg>
      ) : kind === "scrapper" ? (
        <svg viewBox="0 0 32 32" className="size-4 2xl:size-6" aria-hidden="true">
          <circle
            cx="16"
            cy="16"
            r="7.5"
            fill={color}
            fillOpacity="0.24"
            stroke={color}
            strokeWidth="1.8"
          />
          <circle cx="16" cy="16" r="2.6" fill="#E6F0EC" />
          <path
            d="M16 5V9M16 23V27M5 16H9M23 16H27"
            stroke={color}
            strokeWidth="2"
            strokeLinecap="round"
          />
        </svg>
      ) : kind === "sword" ? (
        <svg viewBox="0 0 32 32" className="size-4 2xl:size-6" aria-hidden="true">
          <path
            d="M8 24L23 7M24 24L9 7"
            stroke={color}
            strokeWidth="2.1"
            strokeLinecap="round"
          />
          <circle cx="16" cy="15.5" r="2.3" fill="#E6F0EC" />
        </svg>
      ) : (
        <svg viewBox="0 0 32 32" className="size-4 2xl:size-6" aria-hidden="true">
          <rect
            x="8"
            y="8"
            width="16"
            height="16"
            rx="4"
            fill={color}
            fillOpacity="0.24"
            stroke={color}
            strokeWidth="1.8"
          />
        </svg>
      )}
    </div>
  );
}

/** Cell centers in isotropic 500x300 (5:3) SVG space so curves & arrowheads stay circular. */
function cellCenter500(coord: string): { x: number; y: number } {
  const rowChar = coord[0] ?? "A";
  const colNum = Number(coord.slice(1)) || 1;
  const row = rowChar === "A" ? 0 : rowChar === "B" ? 1 : 2;
  const col = Math.max(0, Math.min(4, colNum - 1));
  return {
    x: (col + 0.5) * 100,
    y: (row + 0.5) * 100,
  };
}

function buildCurvedArrowPath500(
  fromCoord: string,
  toCoord: string,
): { d: string; sx: number; sy: number } {
  const a = cellCenter500(fromCoord);
  const b = cellCenter500(toCoord);
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const dist = Math.hypot(dx, dy) || 1;
  const ux = dx / dist;
  const uy = dy / dist;

  const trimStart = Math.min(28, dist * 0.24);
  const trimEnd = Math.min(32, dist * 0.27);
  const x1 = a.x + ux * trimStart;
  const y1 = a.y + uy * trimStart;
  const x2 = b.x - ux * trimEnd;
  const y2 = b.y - uy * trimEnd;

  let nx = -uy;
  let ny = ux;
  if (ny > 0.25) {
    nx = -nx;
    ny = -ny;
  }
  const arc = Math.max(10, Math.min(26, dist * 0.14));
  const cx = 0.5 * (x1 + x2) + nx * arc;
  const cy = 0.5 * (y1 + y2) + ny * arc;

  return {
    d: `M ${x1.toFixed(1)} ${y1.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}`,
    sx: x1,
    sy: y1,
  };
}

function RankPips({ rank, color }: { rank: number; color: string }) {
  const pips = Math.min(7, rank);
  return (
    <div className="flex items-center gap-0.5" aria-label={`Ранг ${rank}`}>
      {Array.from({ length: pips }).map((_, i) => (
        <span
          key={i}
          className="size-1 rounded-full"
          style={{ backgroundColor: color }}
        />
      ))}
    </div>
  );
}

function resolveBossSlug(bossName: string): string {
  const b = (bossName || "").trim().toLowerCase();
  if (!b || b === "unknown" || b === "—") return "";
  if (b.includes("warlock") || b.includes("колдун") || b.includes("sorcerer")) return "warlock";
  if (b.includes("assassin") || b.includes("ассасин")) return "assassin";
  if (b.includes("tribunal") || b.includes("трибунал")) return "tribunal";
  if (b.includes("bedlam") || b.includes("бедлам")) return "bedlam";
  if (b.includes("puppeteer") || b.includes("кукловод")) return "puppeteer";
  if (b.includes("priest") || b.includes("священник") || b.includes("grandmaster") || b.includes("грандмастер")) return "darkpriest";
  if (b.includes("virus") || b.includes("вирус")) return "virus";
  if (b.includes("gorgon") || b.includes("горгон")) return "gorgon";
  if (b.includes("pudding") || b.includes("пудинг")) return "pudding";
  return "";
}

function BossIconBadge({ bossName }: { bossName: string }) {
  const slug = resolveBossSlug(bossName);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setFailed(false);
  }, [slug]);

  if (!slug || failed) {
    return <Flame className="size-3" />;
  }
  return (
    <img
      src={`./boss_icons/${slug}.png`}
      alt={bossName}
      draggable={false}
      onError={() => setFailed(true)}
      className="size-3.5 shrink-0 select-none rounded-[3px] object-contain"
    />
  );
}

export function RushRoyaleArena({ store }: { store: AssistantStore }) {
  const isIdle = store.scenario === "idle";
  const showEsp = store.espEnabled && !isIdle;
  const recommendedFrom = store.recommendation.fromCoord;
  const recommendedTo = store.recommendation.toCoord;

  const validArrows = (() => {
    const seenPairs = new Set<string>();
    const out: typeof store.arrows = [];
    for (const arr of store.arrows) {
      const f = store.board.find((c) => c.coord === arr.from);
      const t = store.board.find((c) => c.coord === arr.to);
      if (!f || !t || f.unit === "empty" || t.unit === "empty" || arr.from === arr.to) continue;
      const pairKey = arr.from < arr.to ? `${arr.from}|${arr.to}` : `${arr.to}|${arr.from}`;
      if (seenPairs.has(pairKey)) continue;
      seenPairs.add(pairKey);
      out.push(arr);
      if (out.length >= 2) break;
    }
    return out;
  })();

  if (isIdle) {
    const t = getStrings(store.language);
    if (store.isDesktop) {
      const hasBound = store.boundHwnd > 0;
      return (
        <div className="flex flex-1 flex-col items-center justify-center rounded-[10px] border border-dashed border-[var(--dc-border-strong)] bg-[var(--dc-card-bg)] p-6 text-center">
          <div className="mb-3 flex size-12 items-center justify-center rounded-lg border border-[var(--dc-border)] bg-[var(--dc-well)] text-[var(--dc-accent)]">
            <MonitorOff className="size-6" />
          </div>
          <h3 className="font-serif-dc text-[24px] font-normal text-[var(--dc-ink-100)]">
            {hasBound
              ? `${t.windowBoundPrefix} ${store.boundWindowTitle || "WinRR.exe"}`
              : t.windowWaitingTitle}
          </h3>
          <p className="mt-1.5 max-w-md font-mono-num text-[12px] text-[var(--dc-comment)]">
            {t.idleHint}
          </p>
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2.5">
            <button
              type="button"
              onClick={() => store.setSessionState("running")}
              className="inline-flex h-9 cursor-pointer items-center gap-2 rounded-[7px] bg-[var(--dc-accent)] px-4 text-[13px] font-semibold text-[#050808] transition-opacity hover:opacity-90"
            >
              <Play className="size-4" />
              {t.startCapture}
            </button>
            <button
              type="button"
              onClick={() => {
                store.refreshWindows();
                store.setActiveFile("Tools.py");
                store.setActiveModuleId("WindowCapture");
              }}
              className="inline-flex h-9 cursor-pointer items-center gap-2 rounded-[7px] border border-[var(--dc-border-strong)] bg-[var(--dc-well)] px-3.5 text-[13px] font-medium text-[var(--dc-ink-100)] hover:bg-white/[0.05]"
            >
              <SlidersHorizontal className="size-4" />
              {t.pickWindow}
            </button>
          </div>
        </div>
      );
    }

    return (
      <div className="flex flex-1 flex-col items-center justify-center rounded-[10px] border border-dashed border-[var(--dc-border-strong)] bg-[var(--dc-card-bg)] p-6 text-center">
        <div className="mb-3 flex size-12 items-center justify-center rounded-lg border border-[var(--dc-border)] bg-[var(--dc-well)] text-[var(--dc-ink-300)]">
          <MonitorOff className="size-6" />
        </div>
        <h3 className="font-serif-dc text-[24px] font-normal text-[var(--dc-ink-100)]">
          {t.idleDemoTitle}
        </h3>
        <p className="mt-1.5 max-w-md font-mono-num text-[12px] text-[var(--dc-comment)]">
          {t.idleDemoHint}
        </p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2.5">
          <button
            type="button"
            onClick={() => store.applyScenario("recording")}
            className="inline-flex h-9 cursor-pointer items-center gap-2 rounded-[7px] bg-[var(--dc-accent)] px-4 text-[13px] font-semibold text-[#050808] transition-opacity hover:opacity-90"
          >
            <Play className="size-4" />
            {t.startDemo}
          </button>
          <button
            type="button"
            onClick={() => {
              store.setActiveFile("Tools.py");
              store.setActiveModuleId("WindowCapture");
            }}
            className="inline-flex h-9 cursor-pointer items-center gap-2 rounded-[7px] border border-[var(--dc-border-strong)] bg-[var(--dc-well)] px-3.5 text-[13px] font-medium text-[var(--dc-ink-100)] hover:bg-white/[0.05]"
          >
            <SlidersHorizontal className="size-4" />
            {t.pickWindowManual}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden rounded-[10px] border border-[var(--dc-border)] bg-[var(--dc-card-bg)]">
      {/* Capture Frame Top Strip */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-1.5 text-[11px]">
        {store.visibility.opponentPanel ? (
          <div className="flex flex-wrap items-center gap-3 text-[var(--dc-ink-300)]">
            <span className="inline-flex items-center gap-1 font-medium text-[var(--dc-ink-200)]">
              <Swords className="size-3.5 text-[var(--dc-accent)]" />
              Соперник:
            </span>
            <span className="font-mono-num">
              Мана <strong className="text-[var(--dc-ink-100)]">{store.opponentMana}</strong>
            </span>
            <span>
              Герой <strong className="text-[var(--dc-ink-100)]">{store.opponentHero}</strong>
            </span>
            <span className="font-mono-num">
              ОЗ <strong className="text-[var(--dc-ink-100)]">{store.enemyHpRatio}%</strong>
            </span>
          </div>
        ) : (
          <span className="text-[var(--dc-comment)]">// соперник скрыт</span>
        )}

        <div className="flex items-center gap-2">
          <span className="font-mono-num text-[var(--dc-ink-300)]">
            Точность:{" "}
            <strong className="text-[var(--dc-accent)]">
              {store.recognitionConf.toFixed(1)}%
            </strong>
          </span>

          {store.visibility.debugOverlayControl ? (
            <DcDropdown
              ariaLabel="Режим отладки превью"
              size="sm"
              value={store.previewDebug}
              options={[
                { value: "off", label: "Отладка: Выкл" },
                { value: "brief", label: "Отладка: Кратко" },
                { value: "detailed", label: "Отладка: Подробно" },
              ]}
              onChange={(v) =>
                store.setPreviewDebug(v as typeof store.previewDebug)
              }
              className="h-6 bg-[var(--dc-well-deep)] text-[11px]"
              menuMinWidth={154}
            />
          ) : null}
        </div>
      </div>

      {/* Recessed Arena Interior */}
      <div className="relative flex min-h-0 flex-1 flex-col gap-2 overflow-hidden p-2.5">
        {/* Enemy Corridor */}
        <div className="flex shrink-0 items-center justify-between gap-2.5 rounded-[8px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-1.5">
          <div className="flex items-center gap-2 text-[11px]">
            <span className="inline-flex items-center gap-1 rounded bg-[#D9686A]/15 px-1.5 py-0.5 font-mono-num font-medium text-[var(--dc-coral)]">
              <BossIconBadge bossName={store.upcomingBoss} />
              Волна {store.wave}
            </span>
            <span className="text-[var(--dc-ink-300)]">
              Босс <strong className="font-mono-num text-[var(--dc-ink-100)]">{store.waveTimerSec}с</strong>
            </span>
          </div>

          <div className="hidden sm:flex flex-1 items-center gap-2 px-1">
            <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--dc-track)]">
              <div
                className="h-full rounded-full transition-all duration-300"
                style={{
                  width: `${Math.min(96, Math.max(18, store.threatPct))}%`,
                  backgroundColor:
                    store.threatPct >= 70
                      ? "var(--sem-stop)"
                      : store.threatPct >= 40
                        ? "var(--sem-pause)"
                        : "var(--dc-accent)",
                }}
              />
            </div>
            {showEsp && store.espLayers.armorShred && store.boardCount > 0 && store.bossArmorShred > 0 ? (
              <span className="inline-flex items-center gap-1 rounded border border-[var(--accent-border)] bg-[var(--accent-tint)] px-1.5 py-0.5 font-mono-num text-[10px] font-medium text-[var(--dc-accent)]">
                <Shield className="size-3" />
                −{store.bossArmorShred}%
              </span>
            ) : null}
          </div>

          <div className="flex items-center gap-1 text-[var(--dc-coral)]" title="Сердца ворот">
            <Heart className="size-3 fill-current" />
            <Heart className="size-3 fill-current" />
            <Heart className="size-3 fill-current" />
            <span className="ml-0.5 font-mono-num text-[11px] font-semibold text-[var(--dc-ink-200)]">
              3/3
            </span>
          </div>
        </div>

        {/* Center 3x5 Board (proportional 5:3 aspect ratio so cells stay balanced) */}
        <div className="relative mx-auto flex min-h-0 w-full flex-1 items-center justify-center overflow-hidden">
          <div className="relative grid aspect-[5/3] max-h-full w-full max-w-[660px] grid-cols-5 grid-rows-3 gap-1.5 overflow-hidden rounded-[10px] border border-[var(--dc-border)] bg-[var(--dc-well)] p-2">
            {store.board.map((cell: BoardCell) => {
              const meta = UNIT_META[cell.unit];
              const isEmpty = cell.unit === "empty";
              const isSelected = store.selectedCoord === cell.coord;
              const isRecFrom = recommendedFrom === cell.coord;
              const isRecTo = recommendedTo === cell.coord;
              const isProtected = showEsp && store.espLayers.goldProtection && cell.protected;
              const isBossDodge = showEsp && store.espLayers.dodgeHelper && cell.bossTarget;

              return (
                <button
                  key={cell.coord}
                  type="button"
                  onClick={() => store.setSelectedCoord(cell.coord)}
                  className={cn(
                    "group relative flex min-h-0 min-w-0 cursor-pointer flex-col items-center justify-between overflow-hidden rounded-[7px] border px-1.5 py-1 text-center transition-colors",
                    isBossDodge
                      ? "border-[var(--sem-stop)] bg-[#2B1214]/80"
                      : isSelected
                        ? "border-[var(--dc-accent)] bg-[var(--dc-raised)]"
                        : isRecFrom || isRecTo
                          ? "border-[var(--accent-border)] bg-[var(--accent-tint)]"
                          : isProtected
                            ? "border-[#EAB308]/40 bg-[var(--dc-well-deep)]"
                            : cell.centerCross
                              ? "border-[#E05252]/30 bg-[var(--dc-well-deep)]"
                              : isEmpty
                                ? "border-[var(--dc-border)] bg-transparent"
                                : "border-[var(--dc-border)] bg-[var(--dc-well-deep)] hover:border-[var(--dc-border-strong)]",
                  )}
                >
                  {/* Top Row: Coord (+ subtle detailed conf) + Rank */}
                  <div className="flex w-full items-center justify-between leading-none">
                    <span className="font-mono-num text-[10px] font-medium text-[var(--dc-comment)]">
                      {cell.coord}
                      {!isEmpty && store.previewDebug === "detailed" ? (
                        <span className="ml-1 text-[9px] text-[var(--dc-accent)]/75">
                          {cell.confidence.toFixed(0)}%
                        </span>
                      ) : null}
                    </span>
                    {!isEmpty ? (
                      <span
                        className="rounded px-1 py-0.5 font-mono-num text-[10px] font-semibold leading-none"
                        style={{
                          color: meta.color,
                          backgroundColor: `${meta.color}1A`,
                        }}
                      >
                        Р{cell.rank}
                        {showEsp &&
                        store.espLayers.nextRank &&
                        isRecTo &&
                        store.recommendation.resultRank
                          ? `→${store.recommendation.resultRank}`
                          : ""}
                      </span>
                    ) : null}
                  </div>

                  {/* Center Expressive Medallion + Title */}
                  {!isEmpty ? (
                    <div className="flex min-h-0 max-w-full flex-col items-center gap-0.5">
                      <UnitMedallion
                        kind={cell.unit}
                        slug={cell.slug}
                        name={cell.name}
                        color={meta.color}
                        centerCross={cell.centerCross}
                      />
                      <span className="max-w-full truncate text-[11px] font-medium leading-tight text-[var(--dc-ink-100)]">
                        {cell.name}
                      </span>
                      <RankPips rank={cell.rank} color={meta.color} />
                    </div>
                  ) : (
                    <span className="font-mono-num text-[10px] text-[var(--dc-gutter)]">
                      —
                    </span>
                  )}

                  {/* Bottom Row: Meaningful DPS / Stacks / Dodge */}
                  <div className="flex w-full items-center justify-between text-[10px] leading-none">
                    {!isEmpty && showEsp && store.espLayers.cellDps && cell.dps > 0 ? (
                      <span className="font-mono-num text-[var(--dc-ink-300)]">
                        {(cell.dps / 1000).toFixed(1)}k
                      </span>
                    ) : (
                      <span />
                    )}

                    {showEsp && store.espLayers.stacks && cell.stacks ? (
                      <span className="rounded bg-[var(--dc-raised)] px-1 py-0.5 font-mono-num text-[9px] text-[var(--dc-ink-100)]">
                        ×{cell.stacks}
                      </span>
                    ) : null}

                    {isBossDodge ? (
                      <span className="inline-flex items-center gap-0.5 rounded bg-[var(--sem-stop)] px-1 py-0.5 font-mono-num text-[9px] font-bold leading-none text-white">
                        <AlertTriangle className="size-2.5" />
                        УДАР
                      </span>
                    ) : null}
                  </div>

                  {!isEmpty && store.previewDebug !== "off" ? (
                    <span className="pointer-events-none absolute inset-0 rounded-[7px] border border-dashed border-[var(--accent-border)]/70" />
                  ) : null}
                </button>
              );
            })}

            {/* Click-through ESP Curved Vector Merge Arrows */}
            {showEsp && store.espLayers.mergeArrows && validArrows.length > 0 ? (
              <svg
                viewBox="0 0 500 300"
                preserveAspectRatio="xMidYMid meet"
                style={{ opacity: store.espOpacity / 100 }}
                className="pointer-events-none absolute inset-2 h-[calc(100%-16px)] w-[calc(100%-16px)]"
                aria-hidden="true"
              >
                <defs>
                  {Object.entries(ARROW_COLORS).map(([kind, color]) => (
                    <marker
                      key={kind}
                      id={`esp-arrow-${kind}`}
                      viewBox="0 0 10 10"
                      refX="8"
                      refY="5"
                      markerWidth="4.5"
                      markerHeight="4.5"
                      orient="auto"
                    >
                      <path
                        d="M 0 1.4 L 9.5 5 L 0 8.6 L 2.2 5 Z"
                        fill={color}
                        stroke="#050808"
                        strokeWidth="0.8"
                        strokeLinejoin="round"
                      />
                    </marker>
                  ))}
                </defs>
                {validArrows.map((arrow) => {
                  const curve = buildCurvedArrowPath500(arrow.from, arrow.to);
                  const strokeColor = ARROW_COLORS[arrow.kind];
                  const baseW = Math.max(2.0, Math.min(3.4, store.espLineWidth * 1.2));
                  return (
                    <g key={arrow.id}>
                      <path
                        d={curve.d}
                        fill="none"
                        stroke="#050808"
                        strokeWidth={baseW + 1.6}
                        strokeLinecap="round"
                        opacity="0.65"
                      />
                      <circle cx={curve.sx} cy={curve.sy} r={baseW * 0.55} fill={strokeColor} />
                      <path
                        d={curve.d}
                        fill="none"
                        stroke={strokeColor}
                        strokeWidth={baseW}
                        strokeLinecap="round"
                        strokeDasharray={arrow.kind === "harlequin" ? "7 4" : undefined}
                        markerEnd={`url(#esp-arrow-${arrow.kind})`}
                      />
                    </g>
                  );
                })}
              </svg>
            ) : null}
          </div>
        </div>

        {/* Bottom Capture Bar (guaranteed never overlapped) */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-[8px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-1.5 text-[11px]">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={store.summonPawn}
              className="inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-[6px] border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2.5 font-medium text-[var(--dc-ink-100)] transition-colors hover:bg-[var(--dc-accent)] hover:text-[#050808]"
            >
              <Sparkles className="size-3.5 text-[var(--dc-accent)]" />
              <span>Призыв</span>
              <span className="font-mono-num opacity-90">{store.summonCost} м</span>
              {showEsp && store.espLayers.summonCounter ? (
                <span className="rounded bg-[var(--dc-well-deep)] px-1 font-mono-num text-[10px] font-semibold text-[var(--dc-accent)]">
                  +{Math.floor(store.mana / store.summonCost)}
                </span>
              ) : null}
            </button>

            <button
              type="button"
              onClick={() => {
                if (store.heroReadyInSec === 0) {
                  store.setHeroReadyInSec(18);
                  store.showToast("Способность героя активирована");
                }
              }}
              className={cn(
                "inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-[6px] border px-2.5 font-medium transition-colors",
                store.heroReadyInSec === 0
                  ? "border-[var(--sem-start-border)] bg-[var(--sem-start-bg)] text-[var(--dc-ink-100)]"
                  : "border-[var(--dc-border)] bg-[var(--dc-well-deep)] text-[var(--dc-ink-300)]",
              )}
            >
              <Zap className="size-3.5 text-[var(--sem-start)]" />
              <span>Герой:</span>
              <span className="font-mono-num">
                {store.heroReadyInSec === 0 ? "Готов" : `КД ${store.heroReadyInSec}с`}
              </span>
            </button>
          </div>

          <div className="flex items-center gap-2.5 text-[10px] text-[var(--dc-ink-300)]">
            <span className="inline-flex items-center gap-1">
              <span className="size-1.5 rounded-full bg-[#8FE8CC]" /> Дриада
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-1.5 rounded-full bg-[#A78BFA]" /> Арлекин
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-1.5 rounded-full bg-[#F472B6]" /> Утильщик
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="size-1.5 rounded-full bg-[#EAB308]" /> Защита Р3+
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
