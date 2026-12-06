import * as React from "react";
import { Minus, X } from "lucide-react";
import {
  desktopStartWindowDrag,
  desktopWindowClose,
  desktopWindowMinimize,
  desktopWindowToggleMaximize,
} from "@/lib/desktopBridge";
import { AsciiHexagramRenderer } from "@/lib/asciiHexagram3d";

interface StartupIntroOverlayProps {
  visible: boolean;
  isDesktop: boolean;
  onComplete: () => void;
}

type IntroPhase = "emerge" | "idle" | "exiting";

function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

function easeOutQuart(t: number): number {
  const u = 1 - clamp01(t);
  return 1 - u * u * u * u;
}

function easeOutQuint(t: number): number {
  const u = 1 - clamp01(t);
  return 1 - u * u * u * u * u;
}

function easeInOutCubic(t: number): number {
  const x = clamp01(t);
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
}

export function StartupIntroOverlay({
  visible,
  isDesktop,
  onComplete,
}: StartupIntroOverlayProps) {
  const containerRef = React.useRef<HTMLDivElement | null>(null);
  const canvasRef = React.useRef<HTMLCanvasElement | null>(null);
  const sloganRef = React.useRef<HTMLDivElement | null>(null);
  const enterBtnRef = React.useRef<HTMLButtonElement | null>(null);
  const wordmarkRef = React.useRef<HTMLDivElement | null>(null);
  const wrapperRef = React.useRef<HTMLDivElement | null>(null);

  const rendererRef = React.useRef<AsciiHexagramRenderer | null>(null);
  const phaseRef = React.useRef<IntroPhase>("emerge");
  const startTimeRef = React.useRef<number>(0);
  const exitStartRef = React.useRef<number>(0);
  const finishedRef = React.useRef<boolean>(false);
  const vpRef = React.useRef<{ w: number; h: number; dpr: number }>({
    w: 960,
    h: 600,
    dpr: 1,
  });
  const mouseTargetRef = React.useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const mouseSmoothRef = React.useRef<{ x: number; y: number }>({ x: 0, y: 0 });

  const triggerExit = React.useCallback(() => {
    if (phaseRef.current === "exiting" || finishedRef.current) return;
    const now = performance.now();
    const elapsedSec = (now - startTimeRef.current) / 1000;
    if (elapsedSec < 0.85) return;
    phaseRef.current = "exiting";
    exitStartRef.current = now;
  }, []);

  React.useEffect(() => {
    if (!visible) return;
    finishedRef.current = false;
    phaseRef.current = "emerge";
    startTimeRef.current = performance.now();
    exitStartRef.current = 0;

    if (!rendererRef.current) {
      rendererRef.current = new AsciiHexagramRenderer();
    }

    const syncSize = () => {
      const container = containerRef.current;
      const canvas = canvasRef.current;
      if (!container || !canvas) return;
      const w = Math.max(320, container.clientWidth || window.innerWidth || 960);
      const h = Math.max(240, container.clientHeight || window.innerHeight || 600);
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      vpRef.current = { w, h, dpr };
      const targetW = Math.round(w * dpr);
      const targetH = Math.round(h * dpr);
      if (canvas.width !== targetW) canvas.width = targetW;
      if (canvas.height !== targetH) canvas.height = targetH;
    };

    syncSize();
    const ro =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(syncSize)
        : null;
    if (ro && containerRef.current) {
      ro.observe(containerRef.current);
    }
    window.addEventListener("resize", syncSize);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Enter" || e.code === "Space" || e.key === "Escape") {
        e.preventDefault();
        triggerExit();
      }
    };
    window.addEventListener("keydown", onKeyDown);

    let rafId = 0;
    const tick = (now: number) => {
      if (finishedRef.current) return;
      const canvas = canvasRef.current;
      const ctx = canvas?.getContext("2d");
      const renderer = rendererRef.current;
      if (!canvas || !ctx || !renderer) {
        rafId = requestAnimationFrame(tick);
        return;
      }

      const elapsed = (now - startTimeRef.current) / 1000;
      const { w, h, dpr } = vpRef.current;

      // Smooth damped pointer parallax
      const ms = mouseSmoothRef.current;
      const mt = mouseTargetRef.current;
      ms.x += (mt.x - ms.x) * 0.08;
      ms.y += (mt.y - ms.y) * 0.08;

      let rotX = 0;
      let rotY = 0;
      let rotZ = 0;
      let twistAngle = 0;
      let scale = 1;
      let offsetX = 0;
      let offsetY = -h * 0.08;
      let starOpacity = 1;

      if (phaseRef.current === "emerge") {
        const pScale = clamp01(elapsed / 2.85);
        const pRot = clamp01(elapsed / 2.85);
        const pFade = clamp01(elapsed / 0.45);
        scale = 0.06 + 0.94 * easeOutQuart(pScale);
        starOpacity = easeOutQuart(pFade);
        const rem = 1 - easeOutQuint(pRot);
        rotX = rem * 1.45 * Math.PI + ms.y * 0.06;
        rotY = -rem * 1.65 * Math.PI + ms.x * 0.06;
        rotZ = rem * 0.85 * Math.PI;
        if (elapsed >= 2.85) {
          phaseRef.current = "idle";
        }
      } else if (phaseRef.current === "idle") {
        scale = 1.0;
        starOpacity = 1.0;
        const maxTilt = (5.5 * Math.PI) / 180;
        rotX = -ms.y * maxTilt;
        rotY = ms.x * maxTilt;
        rotZ = Math.sin(elapsed * 0.5) * 0.012;
      } else {
        // exiting phase (1.20s total)
        const ex = (now - exitStartRef.current) / 1000;
        const spinP = clamp01(ex / 0.64);
        const spinEase = easeInOutCubic(spinP);
        scale = 1.0 - 0.76 * spinEase;
        rotZ = spinEase * Math.PI;
        rotX = Math.sin(spinP * Math.PI) * 0.28;
        rotY = Math.sin(spinP * Math.PI) * -0.34;
        // Brief opposing twist between the two triangles (matching f_0175_5.83s.png)
        twistAngle = Math.sin(spinP * Math.PI) * 0.42;

        // Dock mini star slightly left of RUSHCODE wordmark at 40% height
        const targetShiftX = -Math.min(118, w * 0.12);
        offsetX = targetShiftX * spinEase;
        offsetY = -h * 0.08 + h * 0.02 * spinEase;

        const overlayFade = ex > 0.84 ? 1 - easeInOutCubic((ex - 0.84) / 0.36) : 1;
        starOpacity = clamp01(overlayFade);

        if (wrapperRef.current) {
          wrapperRef.current.style.opacity = String(overlayFade);
        }

        if (ex >= 1.2) {
          finishedRef.current = true;
          onComplete();
          return;
        }
      }

      renderer.render(ctx, {
        rotX,
        rotY,
        rotZ,
        twistAngle,
        scale,
        offsetX,
        offsetY,
        opacity: starOpacity,
        timeSec: elapsed,
        viewportW: w,
        viewportH: h,
        dpr,
      });

      // Imperative DOM choreography for zero-jank 60 FPS sub-elements
      const sloganEl = sloganRef.current;
      const enterEl = enterBtnRef.current;
      const wordmarkEl = wordmarkRef.current;

      if (phaseRef.current !== "exiting") {
        if (sloganEl) {
          const sProg = clamp01((elapsed - 3.25) / 0.78);
          const clipRight = (1 - easeOutQuart(sProg)) * 100;
          sloganEl.style.opacity = sProg > 0.01 ? "1" : "0";
          sloganEl.style.clipPath = `inset(0 ${clipRight.toFixed(1)}% 0 0)`;
        }
        if (enterEl) {
          const eProg = clamp01((elapsed - 4.15) / 0.6);
          const breathe = eProg >= 1 ? 0.72 + 0.28 * Math.sin((elapsed - 4.75) * 2.2) : 1;
          enterEl.style.opacity = (easeOutQuart(eProg) * breathe).toFixed(3);
          enterEl.style.pointerEvents = elapsed >= 3.4 ? "auto" : "none";
        }
        if (wordmarkEl) {
          wordmarkEl.style.opacity = "0";
        }
      } else {
        const ex = (now - exitStartRef.current) / 1000;
        const textOut = 1 - easeOutQuart(clamp01(ex / 0.18));
        if (sloganEl) sloganEl.style.opacity = textOut.toFixed(3);
        if (enterEl) {
          enterEl.style.opacity = textOut.toFixed(3);
          enterEl.style.pointerEvents = "none";
        }
        if (wordmarkEl) {
          const wIn = clamp01((ex - 0.38) / 0.42);
          const wEase = easeOutQuart(wIn);
          const wmOffsetX = Math.max(24, Math.min(58, w * 0.048));
          const wmYOffset = -h * 0.1;
          wordmarkEl.style.opacity = wEase.toFixed(3);
          wordmarkEl.style.transform = `translate(${wmOffsetX}px, ${wmYOffset + (1 - wEase) * 8}px)`;
        }
      }

      rafId = requestAnimationFrame(tick);
    };

    rafId = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafId);
      ro?.disconnect();
      window.removeEventListener("resize", syncSize);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [onComplete, triggerExit, visible]);

  if (!visible) return null;

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const { w, h } = vpRef.current;
    const nx = (e.clientX / Math.max(1, w) - 0.5) * 2;
    const ny = (e.clientY / Math.max(1, h) - 0.5) * 2;
    mouseTargetRef.current = {
      x: Math.max(-1, Math.min(1, nx)),
      y: Math.max(-1, Math.min(1, ny)),
    };
  };

  return (
    <div
      ref={wrapperRef}
      data-testid="startup-intro-overlay"
      onMouseMove={handleMouseMove}
      onClick={triggerExit}
      className="fixed inset-0 z-[100] select-none overflow-hidden bg-black"
    >
      {/* Frameless desktop window drag bar + minimal subtle window controls */}
      {isDesktop ? (
        <div
          onMouseDown={(e) => {
            if (e.button !== 0) return;
            const target = e.target as HTMLElement | null;
            if (target?.closest("button")) return;
            desktopStartWindowDrag();
          }}
          onDoubleClick={(e) => {
            const target = e.target as HTMLElement | null;
            if (target?.closest("button")) return;
            desktopWindowToggleMaximize();
          }}
          className="absolute inset-x-0 top-0 z-30 flex h-8 items-center justify-end px-2"
        >
          <div className="flex items-center gap-0.5 opacity-20 transition-opacity hover:opacity-85">
            <button
              type="button"
              aria-label="Свернуть заставку"
              onClick={(e) => {
                e.stopPropagation();
                desktopWindowMinimize();
              }}
              className="flex size-7 cursor-pointer items-center justify-center rounded text-white/80 hover:bg-white/10 hover:text-white"
            >
              <Minus className="size-3.5" />
            </button>
            <button
              type="button"
              aria-label="Закрыть окно заставки"
              onClick={(e) => {
                e.stopPropagation();
                desktopWindowClose();
              }}
              className="flex size-7 cursor-pointer items-center justify-center rounded text-white/80 hover:bg-white/10 hover:text-white"
            >
              <X className="size-3.5" />
            </button>
          </div>
        </div>
      ) : null}

      {/* 3D ASCII Canvas Layer */}
      <div ref={containerRef} className="relative h-full w-full">
        <canvas
          ref={canvasRef}
          width={960}
          height={600}
          className="block h-full w-full"
        />

        {/* Slogan & interactive enter prompt anchored cleanly below the star */}
        <div className="pointer-events-none absolute inset-x-0 top-[74%] flex flex-col items-center gap-5 px-4">
          <div
            ref={sloganRef}
            style={{ opacity: 0, clipPath: "inset(0 100% 0 0)" }}
            className="text-center font-sans text-[15px] font-light tracking-[0.14em] text-[#E8ECEF]"
          >
            no limit to the rush
          </div>

          <button
            ref={enterBtnRef}
            type="button"
            data-testid="intro-enter-btn"
            style={{ opacity: 0, pointerEvents: "none" }}
            onClick={(e) => {
              e.stopPropagation();
              triggerExit();
            }}
            className="cursor-pointer border-0 bg-transparent px-4 py-1.5 font-mono-num text-[11.5px] font-normal tracking-[0.20em] text-[#707680] transition-colors hover:text-white focus:outline-none"
          >
            click to enter
          </button>
        </div>

        {/* Exit reveal wordmark docked right of the spinning mini ASCII star */}
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div
            ref={wordmarkRef}
            style={{ opacity: 0 }}
            className="font-sans text-[28px] font-medium tracking-[0.08em] text-[#DCE1E8] sm:text-[34px]"
          >
            RUSHCODE
          </div>
        </div>
      </div>
    </div>
  );
}
