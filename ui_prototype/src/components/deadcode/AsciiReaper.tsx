import * as React from "react";
import { getStrings, type UiLanguage } from "@/lib/i18n";

/**
 * DeadCode v7.0.8 Sculptural Halftone ASCII Reaper (1:1 proportion & shading parity)
 * - Tall slender hooded cowl (~43 rows x 78 cols rendered as tight 6.8px halftone matrix)
 * - 3-tier tonal map matching DeadCode screenshots:
 *     1) Translucent slate-emerald cloth (`.` outer vignette -> `:` interior shading)
 *     2) Cool pale bone highlights (`0 G C L t f ! j`) on skull, chest clasps, and fingers
 *     3) Luminous mint accent hotspots (`# M @ * o` + emerald skull/palm highlights)
 * - Animated 3.6s cycle: Shrug (curved elbows + upturned palms + staggered `? ? ?`)
 *   -> smooth Mid transition -> Rest (broad triangular cloak with hands tucked inside lower hems)
 */

const W = 86;
const CENTER = 43;

type ArmPose = "shrug" | "mid" | "rest";

// Exact DeadCode Skull (21 cols x 15 rows) from User Image 1
const SKULL_PATCH = [
  "     0000000Gt       ",
  "   G000 0000  Ct     ",
  "  000  0000 0GGC j   ",
  " 0000GGGG00000000Gt  ",
  " 0000GGGGGGGGGGGGGff ",
  " 00#MMMM#00#MMMMM#MLL",
  " GGMM  MM00MM  MMLL  ",
  " CL    00:0    G!    ",
  " Cj o* 00  *o G      ",
  "  0G00  0000  0f!    ",
  "  t!CG0000  00000j   ",
  "  lltjfLG0   GGLj!l  ",
  "   Lfj COC  GLjjt    ",
  "    C  C   t  !L     ",
  "    t! 00j 00j 0!    ",
  "     tG  j..f        ",
];

// Chest vertebrae / robe clasps (15 cols x 15 rows, rows 20..34)
const CHEST_CLASPS = [
  " 0GGGG0 GGGCCC!",
  "  f   j   L    ",
  "      0j       ",
  " 0GGCj 0CCCt.  ",
  "  f  G         ",
  "               ",
  "  0GGGC CCGt   ",
  "  j    t       ",
  "      0j       ",
  "   0Gj 0Ct.    ",
  "   j C         ",
];

// Shrug upturned hands (12 cols x 9 rows) — crisp splayed fingers from f_1_t4.0 / f_3_t12.1
const SHRUG_HAND_L = [
  " !      C   ",
  "!G  tG tC   ",
  "G L.LGGG.C! ",
  "Gt0G#MM#GG!j",
  ":G#MMMMGGGG ",
  " !0GGGGLLLLj",
  "  CC!. tt   ",
];

const SHRUG_HAND_R = [
  "   C      ! ",
  "   Ct Gt  !G",
  " !C.GGGL.L G",
  "j!GG#MM#G0tG",
  " GGGGMMMM#G:",
  "jLLLLGGGG0! ",
  "   tt .!CC  ",
];

// Mid-transition lowering hands
const MID_HAND_L = [
  "    .   .   ",
  "   !C  G0t  ",
  "  C0G#MMG!  ",
  " !GGMMMG0L  ",
  "  f00GLC!   ",
  "   tt       ",
];

const MID_HAND_R = [
  "   .   .    ",
  "  t0G  C!   ",
  "  !GMM#G0C  ",
  "  L0GMMMGG! ",
  "   !CLG00f  ",
  "       tt   ",
];

// Rest resting hands tucked neatly inside lower cloak corners (exact User Image 1 silhouette)
const REST_HAND_L = [
  "     0GC   ",
  "     0C    ",
  "   00M0Gf! ",
  "  M0 0GGj  ",
  " G  00GCt  ",
  " L #C0GC!  ",
  "  W#FGGC!Gf",
  "  0 0  L C ",
  "  G  G   G ",
  " C!:0 C :0!",
  "   0L!!  j ",
  "   L    L  ",
];

const REST_HAND_R = [
  "   CCGL     ",
  "    0G      ",
  "  000C8tL   ",
  " CG0L! !CjL ",
  " CC0GjL  L  ",
  " CC0Gj !  L ",
  "WMLGGf!#L   ",
  " C   ! LL   ",
  " C   C  LL  ",
  "8! C #C8!   ",
  " C! 0LG!    ",
  "  C 0 G L   ",
  "   C  L     ",
];

const QUESTION_MARKS = [
  ["  00Gt ", " G!  fL", "   .0G ", "   0f  ", "   .   ", "   t   "],
  [" @00jf0Gf ", " GFt!  fL ", "     fG.  ", "    0Gt   ", "    .     ", "    t     "],
  [" GGt1 ", "G1  fC", "   0L ", "  t!  ", "   .  ", "  0L  "],
];

const SHIMMER_CHARS = "0GCtLf!";

function stamp(
  grid: string[][],
  lines: string[],
  startX: number,
  startY: number,
  keepSpaces = false,
) {
  for (let sy = 0; sy < lines.length; sy++) {
    const ty = startY + sy;
    if (ty < 0 || ty >= grid.length) continue;
    const row = lines[sy]!;
    for (let sx = 0; sx < row.length; sx++) {
      const ch = row[sx]!;
      if (!keepSpaces && ch === " ") continue;
      const tx = startX + sx;
      if (tx >= 0 && tx < W) {
        grid[ty]![tx] = ch;
      }
    }
  }
}

function buildReaperGrid(
  pose: ArmPose,
  skullDx: number,
  skullDy: number,
): string[] {
  const H = 45;
  const grid: string[][] = Array.from({ length: H }, () =>
    Array<string>(W).fill(" "),
  );

  const fillSpan = (y: number, leftX: number, rightX: number, edgeFade = 2) => {
    if (y < 0 || y >= H) return;
    const lx = Math.max(0, Math.round(leftX));
    const rx = Math.min(W - 1, Math.round(rightX));
    for (let x = lx; x <= rx; x++) {
      const distEdge = Math.min(x - lx, rx - x);
      grid[y]![x] = distEdge < edgeFade ? "." : ":";
    }
  };

  // 1. Tall Deep-Halo Rounded Cowl (rows 0..18, 5 rows of hood peak above skull + pinch at neck rows 17-18)
  const hoodHalfWidths = [
    4, 8, 12, 15, 17, 19, 20, 21, 21, 21, 21, 20, 19, 18, 17, 15, 13, 11, 10,
  ];
  for (let y = 0; y < hoodHalfWidths.length; y++) {
    const hw = hoodHalfWidths[y]!;
    fillSpan(y, CENTER - hw, CENTER + hw, y < 3 ? hw : 2);
  }

  // 2. Torso & Flowing Skirt (rows 19..44)
  for (let y = 19; y < H; y++) {
    const t = (y - 19) / (H - 20); // 0..1
    let hw: number;
    if (pose === "rest") {
      // Broad smooth A-frame cape wrapping completely outside both resting hands (10 -> 33)
      hw = 10 + Math.pow(t, 0.88) * 23;
    } else if (pose === "mid") {
      hw = 10 + Math.pow(t, 0.96) * 20;
    } else {
      // Shrug: graceful flared A-frame cloak matching Video 193526 f_6/f_7
      hw = 10 + Math.pow(t, 1.0) * 18;
    }
    const bottomFade = y >= H - 3 ? 3 : 2;
    fillSpan(y, CENTER - hw, CENTER + hw, bottomFade);

    // Subtle soft vertical inner-cloak crease folds on lower robe
    if (y >= 21 && y <= H - 3) {
      grid[y]![CENTER - 9] = y % 2 === 0 ? ":" : ".";
      grid[y]![CENTER + 9] = y % 2 === 0 ? ":" : ".";
    }
    if (y >= H - 2) {
      for (let x = CENTER - Math.round(hw); x <= CENTER + Math.round(hw); x++) {
        if ((x + y) % 3 === 0) grid[y]![x] = " ";
        else if (grid[y]![x] === ":") grid[y]![x] = ".";
      }
    }
  }

  // 3. Sleeves connecting shoulders cleanly to wide outstretched palms
  if (pose === "shrug") {
    const sleeveRows: [number, number, number][] = [
      [23, 14, 32],
      [24, 11, 32],
      [25, 9, 32],
      [26, 7, 32],
      [27, 6, 32],
      [28, 7, 31],
      [29, 10, 30],
      [30, 14, 30],
      [31, 19, 30],
    ];
    for (const [y, lMin, lMax] of sleeveRows) {
      fillSpan(y, lMin, lMax, 2);
      fillSpan(y, W - 1 - lMax, W - 1 - lMin, 2);
    }
  } else if (pose === "mid") {
    for (let y = 23; y <= 33; y++) {
      const k = (y - 23) / 10;
      const lx = Math.round(29 - k * 12);
      const lw = 8;
      fillSpan(y, lx, lx + lw, 2);
      fillSpan(y, W - 1 - (lx + lw), W - 1 - lx, 2);
    }
  }

  // 4. Carve subtle dark cavity around skull & chest panel before stamping highlights
  for (let y = 4; y <= 19; y++) {
    for (let x = CENTER - 11; x <= CENTER + 11; x++) {
      if (grid[y]![x] === ":" && Math.abs(x - CENTER) <= 8 && y >= 5 && y <= 18) {
        grid[y]![x] = Math.abs(x - CENTER) >= 7 ? "." : " ";
      }
    }
  }
  for (let y = 22; y <= 33; y++) {
    for (let x = CENTER - 8; x <= CENTER + 8; x++) {
      grid[y]![x] = " ";
    }
  }

  // 5. Stamp Skull centered inside deep hood (5 rows below cowl peak)
  stamp(grid, SKULL_PATCH, CENTER - 10 + skullDx, 5 + skullDy, false);

  // 6. Stamp Chest Clasps
  stamp(grid, CHEST_CLASPS, CENTER - 7, 22, false);

  // 7. Stamp Hands per Pose
  if (pose === "shrug") {
    stamp(grid, SHRUG_HAND_L, 2, 21, false);
    stamp(grid, SHRUG_HAND_R, W - 14, 21, false);
  } else if (pose === "mid") {
    stamp(grid, MID_HAND_L, 11, 26, false);
    stamp(grid, MID_HAND_R, W - 23, 26, false);
  } else {
    stamp(grid, REST_HAND_L, CENTER - 20, 30, false);
    stamp(grid, REST_HAND_R, CENTER + 9, 30, false);
  }

  return grid.map((r) => r.join(""));
}

type Tone = "space" | "cloth" | "bone" | "accent" | "eye";

interface CharRun {
  tone: Tone;
  text: string;
}

function classifyChar(ch: string, rowIdx: number, col: number): Tone {
  if (ch === " ") return "space";
  if (ch === "." || ch === ":") return "cloth";
  if (ch === "*" || ch === "o") return "eye";
  // Selective DeadCode mint highlights: skull forehead (#M), center eyes/nose sheen, palm cores
  if (
    ch === "#" ||
    ch === "M" ||
    ch === "W" ||
    ch === "@" ||
    (rowIdx >= 8 && rowIdx <= 10 && col >= 33 && col <= 52 && ch === "G") ||
    (rowIdx >= 32 && rowIdx <= 37 && (col <= 32 || col >= 53) && (ch === "C" || ch === "G"))
  ) {
    return "accent";
  }
  return "bone";
}

function groupLineRuns(
  line: string,
  rowIdx: number,
  tick: number,
  glitchesEnabled: boolean,
): CharRun[] {
  const runs: CharRun[] = [];
  for (let col = 0; col < line.length; col++) {
    let ch = line[col]!;
    if (
      glitchesEnabled &&
      (ch === "G" || ch === "0" || ch === "L" || ch === "f") &&
      (tick * 17 + rowIdx * 31 + col * 13) % 149 === 0
    ) {
      ch = SHIMMER_CHARS[(tick + rowIdx + col) % SHIMMER_CHARS.length]!;
    }
    const tone = classifyChar(ch, rowIdx, col);
    const prev = runs[runs.length - 1];
    if (prev && prev.tone === tone) {
      prev.text += ch;
    } else {
      runs.push({ tone, text: ch });
    }
  }
  return runs;
}

export function AsciiReaper({
  glitchesEnabled = true,
  animEnabled = true,
  animSpeed = 1.0,
  language = "ru",
  onJumpArena,
}: {
  glitchesEnabled?: boolean;
  animEnabled?: boolean;
  animSpeed?: number;
  language?: UiLanguage;
  onJumpArena?: () => void;
}) {
  const t = getStrings(language);
  const mountRef = React.useRef<number>(performance.now());
  const [tick, setTick] = React.useState(0);
  const [forcedShrugUntil, setForcedShrugUntil] = React.useState(0);

  React.useEffect(() => {
    if (!animEnabled) return;
    const stepMs = Math.max(40, Math.round(90 / Math.max(0.4, animSpeed)));
    const id = window.setInterval(() => {
      setTick(Math.floor((performance.now() - mountRef.current) / stepMs));
    }, stepMs);
    return () => window.clearInterval(id);
  }, [animEnabled, animSpeed]);

  const cycle = tick % 40;
  const pose: ArmPose = !animEnabled
    ? "rest"
    : tick < forcedShrugUntil
      ? "shrug"
      : cycle < 18
        ? "shrug"
        : cycle < 21 || cycle >= 37
          ? "mid"
          : "rest";

  const skullDx =
    animEnabled && pose === "shrug" ? Math.round(Math.sin(tick * 0.22)) : 0;
  const skullDy =
    animEnabled && pose === "shrug" && (cycle % 10 === 4 || cycle % 10 === 5)
      ? 1
      : 0;

  const fullRows = React.useMemo(
    () => buildReaperGrid(pose, skullDx, skullDy),
    [pose, skullDx, skullDy],
  );

  const qVisibility = !animEnabled
    ? 0
    : pose === "shrug"
      ? Math.min(1, cycle < 3 ? (cycle + 1) / 3 : cycle > 15 ? (18 - cycle) / 3 : 1)
      : pose === "mid"
        ? 0.24
        : 0;

  return (
    <div
      onMouseEnter={() => {
        if (animEnabled) setForcedShrugUntil(tick + 14);
      }}
      className="flex flex-1 flex-col items-center justify-center py-2 select-none"
    >
      {/* Staggered floating ASCII '?  ?  ?' marks */}
      <div
        aria-hidden="true"
        className="mb-1 flex h-[46px] items-end justify-center gap-8 font-mono-num"
      >
        {QUESTION_MARKS.map((rows, qi) => {
          const staggerOp =
            qVisibility *
            Math.max(
              0,
              Math.min(1, 0.55 + 0.45 * Math.sin(tick * 0.25 + qi * 1.4)),
            );
          const bobY =
            Math.sin(tick * 0.22 + qi * 1.3) * 3.2 +
            (qi === 1 ? -5 : qi === 2 ? 4 : -1);
          return (
            <pre
              key={qi}
              className="m-0 font-mono-num text-[7.5px] font-semibold leading-[1.0] text-[var(--dc-accent)] transition-opacity duration-200"
              style={{
                opacity: Number(staggerOp.toFixed(2)),
                transform: `translateY(${bobY.toFixed(1)}px)`,
                textShadow: "0 0 8px var(--accent-glow)",
              }}
            >
              {rows.join("\n")}
            </pre>
          );
        })}
      </div>

      {/* Sculptural Halftone ASCII Reaper Figure */}
      <pre
        aria-hidden="true"
        className="m-0 font-mono-num text-[6.8px] leading-[0.96] tracking-[0.02em]"
      >
        {fullRows.map((line, rowIdx) => {
          const wave = Math.sin(tick * 0.22 - rowIdx * 0.26);
          const clothOpacity = (0.28 + (wave + 1) * 0.06).toFixed(2);
          const boneOpacity = (0.72 + (wave + 1) * 0.1).toFixed(2);
          const runs = groupLineRuns(line, rowIdx, tick, glitchesEnabled);

          return (
            <div key={rowIdx}>
              {runs.map((run, rIdx) => {
                if (run.tone === "space") return run.text;
                if (run.tone === "eye") {
                  return (
                    <span
                      key={rIdx}
                      style={{
                        color: "var(--dc-accent)",
                        fontWeight: 700,
                        textShadow: "0 0 6px var(--accent-glow)",
                      }}
                    >
                      {run.text}
                    </span>
                  );
                }
                if (run.tone === "accent") {
                  return (
                    <span
                      key={rIdx}
                      style={{
                        color: "var(--dc-accent)",
                        opacity: 0.92,
                        fontWeight: 600,
                      }}
                    >
                      {run.text}
                    </span>
                  );
                }
                if (run.tone === "bone") {
                  return (
                    <span
                      key={rIdx}
                      style={{
                        color: "#C4DDD5",
                        opacity: boneOpacity,
                      }}
                    >
                      {run.text}
                    </span>
                  );
                }
                return (
                  <span
                    key={rIdx}
                    style={{
                      color: "#98B4AC",
                      opacity: clothOpacity,
                    }}
                  >
                    {run.text}
                  </span>
                );
              })}
            </div>
          );
        })}
      </pre>

      <div className="mt-3 text-center">
        <div className="text-[13px] font-medium text-[var(--dc-ink-100)]">
          {t.noSettingsTitle}
        </div>
        <div className="mt-0.5 font-mono-num text-[11px] text-[var(--dc-comment)]">
          {t.noSettingsSubtitle}
        </div>

        {onJumpArena ? (
          <button
            type="button"
            onClick={onJumpArena}
            className="mt-2.5 h-7 cursor-pointer rounded-[6px] border border-[var(--dc-border-strong)] bg-[var(--dc-well)] px-3 font-mono-num text-[11px] text-[var(--dc-ink-200)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--dc-accent)]"
          >
            ← {t.backToArena}
          </button>
        ) : null}
      </div>
    </div>
  );
}
