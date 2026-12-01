import { motion } from "motion/react";
import { DcCodeCard, DcSlider } from "@/components/deadcode/CodeControls";
import { GlitchText } from "@/components/deadcode/GlitchText";
import {
  DEADCODE_ACCENT_SWATCHES,
  DEADCODE_SURFACE_SWATCHES,
  DEADCODE_THEMES,
} from "@/data/deadcodeThemes";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

export function ThemeView({ store }: { store: AssistantStore }) {
  const currentTheme =
    DEADCODE_THEMES.find((t) => t.id === store.activeThemeId) ??
    DEADCODE_THEMES[0]!;

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-y-auto p-5">
      {/* Header matching DeadCode Theme.java */}
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="font-mono-num text-[10px] font-semibold uppercase tracking-[0.14em] text-[var(--dc-comment)]">
            THEME.PY · ACTIVE
          </div>
          <div className="mt-0.5 flex items-baseline gap-2.5">
            <h2 className="font-serif-dc text-[36px] font-normal leading-none tracking-tight text-[var(--dc-ink-100)]">
              <GlitchText text={currentTheme.name} enabled={store.glitchesEnabled} />
            </h2>
            <span className="font-mono-num text-[14px] text-[var(--dc-comment)]">
              {"{ "}
              <span className="text-[var(--dc-accent)]">@Active</span>
            </span>
          </div>
          <p className="mt-1.5 font-mono-num text-[11px] text-[var(--dc-comment)]">
            /** accent {store.themeAccent.toUpperCase()} · surface{" "}
            {store.themeSurface.toUpperCase()} · {store.themeMode} */
          </p>
        </div>

        <span className="font-mono-num text-[11px] font-medium text-[var(--dc-accent)]">
          live
        </span>
      </div>

      {/* 2-Column DeadCode Theme Studio */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.08fr)_minmax(0,1fr)]">
        {/* Left column: # ПРЕВЬЮ + # ГЛУБИНА */}
        <div className="flex flex-col gap-4">
          <DcCodeCard title="ПРЕВЬЮ">
            <div
              className="grid grid-cols-[118px_minmax(0,1fr)] gap-3 rounded-[8px] border border-[var(--dc-border)] p-3"
              style={{
                backgroundColor: store.themeSurface,
                backgroundImage: `radial-gradient(ellipse at 50% 0%, color-mix(in srgb, ${store.themeAccent} ${Math.round(store.themeTint * 0.7)}%, transparent), transparent 72%)`,
              }}
            >
              {/* Mini Explorer */}
              <div className="flex flex-col gap-1 border-r border-[var(--dc-border)] pr-2.5 font-mono-num text-[11px]">
                <div className="rounded bg-white/[0.06] px-2 py-1 text-[var(--dc-ink-100)]">
                  Combat.py
                </div>
                <div className="px-2 py-1 text-[var(--dc-ink-300)]">Overlay.py</div>
                <div className="px-2 py-1 text-[var(--dc-ink-300)]">AutoFarm.py</div>
              </div>

              {/* Mini Module Rows + Slider */}
              <div className="flex flex-col gap-2 font-mono-num text-[11px]">
                <div className="flex items-center justify-between">
                  <span className="text-[var(--dc-ink-100)]">
                    <span className="mr-1.5 text-[var(--dc-gutter)]">1</span>
                    <span
                      className="mr-1.5 inline-block size-1.5 rounded-full"
                      style={{ backgroundColor: store.themeAccent }}
                    />
                    LiveArena
                  </span>
                  <span
                    className="inline-block h-3 w-6 rounded-full p-0.5"
                    style={{ backgroundColor: store.themeAccent }}
                  >
                    <span className="ml-auto block size-2 rounded-full bg-[#050808]" />
                  </span>
                </div>

                <div className="flex items-center justify-between text-[var(--dc-ink-300)]">
                  <span>
                    <span className="mr-1.5 text-[var(--dc-gutter)]">2</span>
                    AiAdvisor
                  </span>
                  <span className="inline-block h-3 w-6 rounded-full bg-white/10 p-0.5">
                    <span className="block size-2 rounded-full bg-[#5D706B]" />
                  </span>
                </div>

                <div className="flex items-center justify-between">
                  <span className="text-[var(--dc-ink-100)]">
                    <span className="mr-1.5 text-[var(--dc-gutter)]">3</span>
                    <span
                      className="mr-1.5 inline-block size-1.5 rounded-full"
                      style={{ backgroundColor: store.themeAccent }}
                    />
                    EspMaster
                  </span>
                  <span
                    className="inline-block h-3 w-6 rounded-full p-0.5"
                    style={{ backgroundColor: store.themeAccent }}
                  >
                    <span className="ml-auto block size-2 rounded-full bg-[#050808]" />
                  </span>
                </div>

                <div className="flex items-center justify-between gap-2 pt-1">
                  <span className="text-[10px] text-[var(--dc-ink-300)]">
                    range ={" "}
                    <span style={{ color: store.themeAccent }}>3.2f;</span>
                  </span>
                  <div className="h-1 flex-1 rounded-full bg-white/10">
                    <div
                      className="h-full w-3/5 rounded-full"
                      style={{ backgroundColor: store.themeAccent }}
                    />
                  </div>
                </div>

                <div className="pt-0.5 text-[10px] text-[var(--dc-comment)]">
                  // {store.themeMode} theme preview
                </div>
              </div>
            </div>
          </DcCodeCard>

          <DcCodeCard title="ГЛУБИНА">
            <div className="flex items-center justify-between font-mono-num text-[12px]">
              <span className="text-[var(--dc-ink-200)]">
                tint <span className="text-[var(--dc-comment)]">=</span>
              </span>
              <span className="text-[var(--dc-accent)]">{store.themeTint}%;</span>
            </div>
            <DcSlider
              ariaLabel="Глубина акцента в поверхностях"
              value={store.themeTint}
              min={0}
              max={55}
              onChange={store.setThemeTint}
              className="!w-full"
            />
            <div className="font-mono-num text-[11px] text-[var(--dc-comment)]">
              // акцент в поверхностях
            </div>
          </DcCodeCard>
        </div>

        {/* Right column: # АКЦЕНТ + # ОСНОВА */}
        <div className="flex flex-col gap-4">
          <DcCodeCard
            title="АКЦЕНТ"
            count={store.themeAccent.toUpperCase()}
          >
            <div className="flex flex-wrap gap-2.5 py-1">
              {DEADCODE_ACCENT_SWATCHES.map((hex) => {
                const selected =
                  store.themeAccent.toLowerCase() === hex.toLowerCase();
                return (
                  <button
                    key={hex}
                    type="button"
                    aria-label={`Цвет акцента ${hex}`}
                    onClick={() => store.setCustomAccentColor(hex)}
                    className={cn(
                      "relative size-6 cursor-pointer rounded-full border-0 transition-transform hover:scale-110",
                      selected && "scale-110",
                    )}
                    style={{
                      backgroundColor: hex,
                      boxShadow: selected
                        ? `0 0 0 2px #050808, 0 0 0 4px ${hex}`
                        : undefined,
                    }}
                  />
                );
              })}
            </div>
          </DcCodeCard>

          <DcCodeCard title="ОСНОВА" count={store.themeMode}>
            <div className="flex flex-wrap gap-2.5 py-1">
              {DEADCODE_SURFACE_SWATCHES.map((sw) => {
                const selected =
                  store.themeSurface.toLowerCase() === sw.color.toLowerCase();
                return (
                  <motion.button
                    key={sw.color}
                    whileTap={{ scale: 0.92 }}
                    type="button"
                    aria-label={`Поверхность ${sw.color} (${sw.mode})`}
                    onClick={() => store.setCustomSurfaceColor(sw.color, sw.mode)}
                    className="size-6 cursor-pointer rounded-full border border-[var(--dc-border-strong)] transition-transform hover:scale-110"
                    style={{
                      backgroundColor: sw.color,
                      boxShadow: selected
                        ? "0 0 0 2px #050808, 0 0 0 4px var(--dc-accent)"
                        : undefined,
                    }}
                  />
                );
              })}
            </div>
          </DcCodeCard>
        </div>
      </div>
    </div>
  );
}
