import * as React from "react";

interface AnimatedAtmosphereProps {
  liveBackground: boolean;
  noiseEnabled: boolean;
  noiseStrength: number;
  scanlinesEnabled?: boolean;
  cursorWakeEnabled?: boolean;
  auroraSpeed?: number;
  crtTearEnabled?: boolean;
  glitchesEnabled?: boolean;
  accentHex: string;
  tintPct: number;
  themeMode: "dark" | "light";
  quality?: string;
}

interface TearBand {
  topPct: number;
  heightPx: number;
  shiftPx: number;
  coral: boolean;
}

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "").trim();
  const full =
    clean.length === 3
      ? clean
          .split("")
          .map((ch) => ch + ch)
          .join("")
      : clean.padEnd(6, "0").slice(0, 6);
  const num = Number.parseInt(full, 16);
  if (Number.isNaN(num)) return [143, 232, 204];
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
}

/**
 * DeadCode-accurate Dual-Layer Living Background & Screen-Space Pixel Grain:
 * 1) Fluid organic harmonic aurora field (primary accent mist + cool slate lobe + warm ember corner)
 *    with smooth damped inertial mouse wake / attraction across the entire shell.
 * 2) Native 1:1 pixel static + crisp 2px horizontal scanlines via seamless repeating pattern tiles
 *    (zero chunky low-res canvas stretching) reacting directly to `Шум` & `Сила шума`.
 */
export function AnimatedAtmosphere({
  liveBackground,
  noiseEnabled,
  noiseStrength,
  scanlinesEnabled = true,
  cursorWakeEnabled = true,
  auroraSpeed = 1.0,
  crtTearEnabled = true,
  accentHex,
  tintPct,
  themeMode,
  quality = "Высокий",
}: AnimatedAtmosphereProps) {
  const fluidCanvasRef = React.useRef<HTMLCanvasElement | null>(null);
  const grainCanvasRef = React.useRef<HTMLCanvasElement | null>(null);
  const containerRef = React.useRef<HTMLDivElement | null>(null);
  const [tearBands, setTearBands] = React.useState<TearBand[] | null>(null);

  // Brief ~170ms CRT horizontal tear glitch burst every ~7.5s gated by crtTearEnabled
  React.useEffect(() => {
    if (!crtTearEnabled) {
      setTearBands(null);
      return;
    }
    let offTimer: number | undefined;
    const triggerBurst = () => {
      const bands: TearBand[] = Array.from({ length: 4 }, () => ({
        topPct: 6 + Math.random() * 82,
        heightPx: 4 + Math.floor(Math.random() * 14),
        shiftPx: (Math.random() > 0.5 ? 1 : -1) * (8 + Math.random() * 18),
        coral: Math.random() > 0.55,
      }));
      setTearBands(bands);
      offTimer = window.setTimeout(() => setTearBands(null), 160);
    };
    const interval = window.setInterval(triggerBurst, 7600);
    return () => {
      window.clearInterval(interval);
      if (offTimer) window.clearTimeout(offTimer);
    };
  }, [crtTearEnabled]);

  // Smooth inertial mouse state shared across fluid shader frames
  const mouseRef = React.useRef({
    tx: 0.48,
    ty: 0.52,
    x1: 0.48,
    y1: 0.52,
    x2: 0.42,
    y2: 0.48,
    activity: 0.25,
  });

  React.useEffect(() => {
    const onMove = (e: PointerEvent) => {
      const box = containerRef.current?.getBoundingClientRect();
      if (!box || box.width <= 0 || box.height <= 0) return;
      const nx = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
      const ny = Math.max(0, Math.min(1, (e.clientY - box.top) / box.height));
      mouseRef.current.tx = nx;
      mouseRef.current.ty = ny;
      mouseRef.current.activity = Math.min(1, mouseRef.current.activity + 0.35);
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, []);

  // Layer 1: Smooth fluid organic aurora + damped cursor wake shader
  React.useEffect(() => {
    const canvas = fluidCanvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;

    const W = 104;
    const H = 64;
    canvas.width = W;
    canvas.height = H;

    if (!liveBackground) {
      ctx.clearRect(0, 0, W, H);
      return;
    }

    const img = ctx.createImageData(W, H);
    const data = img.data;
    const [ar, ag, ab] = hexToRgb(accentHex);
    const tintScale = Math.max(0.18, Math.min(2.1, tintPct / 24));
    const isLight = themeMode === "light";

    // Cool cyan-slate secondary harmonic & faint warm dark ember counter-corner
    const coolR = Math.round(ar * 0.36 + 26);
    const coolG = Math.round(ag * 0.54 + 52);
    const coolB = Math.round(ab * 0.72 + 78);
    const emberR = 64;
    const emberG = 34;
    const emberB = 26;

    const frameInterval =
      quality === "Низкий" ? 85 : quality === "Средний" ? 50 : 33;

    let rafId = 0;
    let lastDraw = 0;
    const startTs = performance.now();

    const drawFrame = (now: number) => {
      const elapsed = (now - startTs) * 0.001;
      const t = elapsed * 0.42 * auroraSpeed;

      // Damped inertial cursor followers (fast wake + trailing tail)
      const m = mouseRef.current;
      m.x1 += (m.tx - m.x1) * 0.085;
      m.y1 += (m.ty - m.y1) * 0.085;
      m.x2 += (m.tx - m.x2) * 0.028;
      m.y2 += (m.ty - m.y2) * 0.028;
      m.activity *= 0.988;

      const aspectSq = 2.2;
      let ptr = 0;

      for (let py = 0; py < H; py++) {
        const v = (py + 0.5) / H;
        for (let px = 0; px < W; px++) {
          const u = (px + 0.5) / W;

          // Organic cosine/sine domain warp producing curved ribbons & morphing lobes
          const warpX =
            Math.sin(v * 3.15 + t * 0.85) * 0.19 +
            Math.cos(u * 2.35 - t * 0.62) * 0.14;
          const warpY =
            Math.cos(u * 2.85 - t * 0.74) * 0.19 +
            Math.sin(v * 2.55 + t * 0.58) * 0.14;

          const wu = u + warpX;
          const wv = v + warpY;

          const f1 =
            0.5 +
            0.5 * Math.sin(wu * 3.25 + Math.cos(wv * 2.9 + t * 0.9) * 1.45 - t * 0.78);
          const f2 =
            0.5 +
            0.5 * Math.cos(wv * 3.05 - Math.sin(wu * 2.65 - t * 0.55) * 1.25 + t * 0.52);

          // Contrasted emerald/accent aurora clouds with true dark obsidian valleys between lobes
          const rawMist = Math.max(0, f1 * f2 - 0.16) / 0.84;
          const mistBase = Math.pow(rawMist, 1.85) * 1.1;

          // Smooth warped inertial cursor bloom + trailing wake
          const d1Sq = (u - m.x1) * (u - m.x1) * aspectSq + (v - m.y1) * (v - m.y1);
          const d2Sq = (u - m.x2) * (u - m.x2) * aspectSq + (v - m.y2) * (v - m.y2);
          const ribbonMod = 0.72 + 0.28 * Math.sin(wu * 5.2 - wv * 3.4 - t);
          const cursorBoost = cursorWakeEnabled
            ? (Math.exp(-d1Sq * 7.4) * 0.95 + Math.exp(-d2Sq * 4.4) * 0.55) *
              ribbonMod *
              (0.5 + 0.5 * m.activity)
            : 0;

          const accentEnergy = Math.min(
            1,
            (mistBase + cursorBoost * 0.92) * tintScale,
          );

          // Upper cool cyan-slate localized aurora wisp (not full-width wash)
          const rawCool = Math.max(
            0,
            Math.sin(wu * 2.35 - wv * 1.85 - t * 0.48 + Math.cos(v * 2.1 + t)) * 0.55 + 0.22,
          );
          const coolWave = Math.pow(rawCool, 1.9) * Math.max(0, 1 - v * 1.15);
          const coolEnergy = coolWave * 0.65 * tintScale;

          // Subtle lower-right dark copper ember counter-glow
          const emberMask = Math.max(0, (u - 0.42) * (v - 0.42) * 2.9);
          const emberEnergy =
            emberMask *
            (0.6 + 0.4 * Math.sin(t * 0.4 + wu * 2.0)) *
            0.48 *
            (isLight ? 0 : 1);

          if (isLight) {
            data[ptr] = ar;
            data[ptr + 1] = ag;
            data[ptr + 2] = ab;
            data[ptr + 3] = Math.min(58, Math.round(accentEnergy * 24 + coolEnergy * 12));
          } else {
            const sumW = accentEnergy * 0.95 + coolEnergy * 0.5 + emberEnergy * 0.35 + 0.001;
            const r =
              (ar * accentEnergy * 0.54 +
                coolR * coolEnergy * 0.62 +
                emberR * emberEnergy) /
              sumW;
            const g =
              (ag * accentEnergy * 0.58 +
                coolG * coolEnergy * 0.66 +
                emberG * emberEnergy) /
              sumW;
            const b =
              (ab * accentEnergy * 0.54 +
                coolB * coolEnergy * 0.72 +
                emberB * emberEnergy) /
              sumW;

            const alpha = Math.min(
              148,
              Math.round(accentEnergy * 64 + coolEnergy * 26 + emberEnergy * 16),
            );

            data[ptr] = Math.max(0, Math.min(255, Math.round(r)));
            data[ptr + 1] = Math.max(0, Math.min(255, Math.round(g)));
            data[ptr + 2] = Math.max(0, Math.min(255, Math.round(b)));
            data[ptr + 3] = alpha;
          }

          ptr += 4;
        }
      }

      ctx.putImageData(img, 0, 0);
    };

    drawFrame(performance.now());

    const loop = (now: number) => {
      if (now - lastDraw >= frameInterval) {
        lastDraw = now;
        drawFrame(now);
      }
      rafId = window.requestAnimationFrame(loop);
    };

    rafId = window.requestAnimationFrame(loop);
    return () => window.cancelAnimationFrame(rafId);
  }, [liveBackground, cursorWakeEnabled, auroraSpeed, accentHex, tintPct, themeMode, quality]);

  // Layer 2: Crisp 1:1 native screen-space pixel grain + delicate 2px horizontal scanlines
  React.useEffect(() => {
    const canvas = grainCanvasRef.current;
    const host = containerRef.current;
    if (!canvas || !host) return;
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;

    if (!noiseEnabled || noiseStrength <= 0) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      return;
    }

    const [ar, ag, ab] = hexToRgb(accentHex);
    const tileSize = 256;

    // Pre-bake 6 crisp seamless 1:1 grain + horizontal scanline pattern tiles
    const tiles: HTMLCanvasElement[] = [];
    for (let f = 0; f < 6; f++) {
      const tc = document.createElement("canvas");
      tc.width = tileSize;
      tc.height = tileSize;
      const tctx = tc.getContext("2d");
      if (!tctx) continue;

      const tImg = tctx.createImageData(tileSize, tileSize);
      const td = tImg.data;
      let p = 0;
      for (let y = 0; y < tileSize; y++) {
        const isScanDark = (y & 1) === 0;
        for (let x = 0; x < tileSize; x++) {
          const rnd = Math.random();
          if (scanlinesEnabled && isScanDark && rnd < 0.68) {
            // Crisp dark 2px horizontal scanline shadow pixel
            td[p] = 0;
            td[p + 1] = 0;
            td[p + 2] = 0;
            td[p + 3] = 28 + Math.floor(Math.random() * 24);
          } else if (rnd < 0.38) {
            // Deep obsidian film pit
            td[p] = 0;
            td[p + 1] = 0;
            td[p + 2] = 0;
            td[p + 3] = 24 + Math.floor(Math.random() * 28);
          } else if (rnd > 0.79) {
            // Delicate emerald/slate dithering crystal (not chalky grey)
            const tinted = rnd > 0.87;
            td[p] = tinted ? ar : 155;
            td[p + 1] = tinted ? ag : 178;
            td[p + 2] = tinted ? ab : 172;
            td[p + 3] = tinted
              ? 14 + Math.floor(Math.random() * 18)
              : 9 + Math.floor(Math.random() * 14);
          } else {
            td[p + 3] = 0;
          }
          p += 4;
        }
      }
      tctx.putImageData(tImg, 0, 0);
      tiles.push(tc);
    }

    const patterns = tiles
      .map((tc) => ctx.createPattern(tc, "repeat"))
      .filter((p): p is CanvasPattern => p !== null);

    let viewW = 1280;
    let viewH = 800;

    const syncSize = () => {
      const r = host.getBoundingClientRect();
      const nw = Math.max(1, Math.min(1920, Math.round(r.width)));
      const nh = Math.max(1, Math.min(1080, Math.round(r.height)));
      if (nw !== canvas.width || nh !== canvas.height) {
        canvas.width = nw;
        canvas.height = nh;
      }
      viewW = nw;
      viewH = nh;
    };

    syncSize();
    const ro = new ResizeObserver(syncSize);
    ro.observe(host);

    let idx = 0;
    const renderGrain = () => {
      if (patterns.length === 0) return;
      idx = (idx + 1) % patterns.length;
      const ox = (idx * 97 + Math.floor(Math.random() * 41)) % tileSize;
      const oy = (idx * 131 + Math.floor(Math.random() * 37)) % tileSize;

      ctx.clearRect(0, 0, viewW, viewH);
      ctx.save();
      ctx.translate(-ox, -oy);
      ctx.fillStyle = patterns[idx]!;
      ctx.fillRect(ox, oy, viewW + tileSize, viewH + tileSize);
      ctx.restore();
    };

    renderGrain();

    const grainInterval =
      quality === "Низкий" ? 85 : quality === "Средний" ? 55 : 42;
    const timer = window.setInterval(renderGrain, grainInterval);

    return () => {
      window.clearInterval(timer);
      ro.disconnect();
    };
  }, [noiseEnabled, noiseStrength, scanlinesEnabled, accentHex, quality]);

  return (
    <div
      ref={containerRef}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 z-[1] overflow-hidden"
    >
      {/* Fluid Organic Aurora Shader Layer */}
      <canvas
        ref={fluidCanvasRef}
        className="pointer-events-none absolute inset-0 h-full w-full"
        style={{
          opacity: liveBackground ? 1 : 0,
          transition: "opacity 220ms ease",
        }}
      />

      {/* Crisp 1:1 Pixel Film Grain & 2px Horizontal Scanlines Layer */}
      {noiseEnabled && noiseStrength > 0 ? (
        <canvas
          ref={grainCanvasRef}
          className="pointer-events-none absolute inset-0 h-full w-full"
          style={{
            opacity: Math.min(0.85, 0.16 + (noiseStrength / 60) * 0.62),
            imageRendering: "pixelated",
          }}
        />
      ) : null}

      {/* Periodic Electronic Glitch Tear Bands (00:01 & 00:04 CRT shatter effect) */}
      {tearBands
        ? tearBands.map((band, bi) => (
            <div
              key={bi}
              className="pointer-events-none absolute inset-x-0 z-10"
              style={{
                top: `${band.topPct}%`,
                height: `${band.heightPx}px`,
                transform: `translateX(${band.shiftPx}px)`,
                background: band.coral
                  ? "linear-gradient(90deg, transparent, rgba(217,104,106,0.16) 28%, rgba(143,232,204,0.14) 72%, transparent)"
                  : "linear-gradient(90deg, transparent, rgba(143,232,204,0.18) 35%, rgba(255,255,255,0.08) 70%, transparent)",
                borderTop: "1px solid rgba(143,232,204,0.28)",
              }}
            />
          ))
        : null}
    </div>
  );
}
