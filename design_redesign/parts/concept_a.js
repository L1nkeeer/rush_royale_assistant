window.CONCEPTS = window.CONCEPTS || {};

window.CONCEPTS.A = {
  id: 'A',
  label: 'Концепт A',
  title: 'Швейцарский тактильный инструмент',
  defaultHue: 14,
  css: `
.concept-a {
  --ca-hue: 14;
  --ca-sat: 100%;
  --ca-lum: 55%;
  --ca-scale: 1;
  --ca-canvas: #141311;
  --ca-chassis: #1C1B18;
  --ca-module: #262420;
  --ca-module-hi: #2E2B26;
  --ca-well: #100F0D;
  --ca-seam: #302D27;
  --ca-seam-hi: #3D3931;
  --ca-text: #F3EFE6;
  --ca-muted: #9C968B;
  --ca-dim: #6B665D;
  --ca-accent: hsl(var(--ca-hue), var(--ca-sat), var(--ca-lum));
  --ca-accent-dim: hsla(var(--ca-hue), var(--ca-sat), var(--ca-lum), 0.14);
  --ca-accent-border: hsla(var(--ca-hue), var(--ca-sat), var(--ca-lum), 0.65);
  --ca-start: #198754;
  --ca-pause: #D99326;
  --ca-stop: #D63B3B;
  --ca-gold: #E0A82E;
  --ca-violet: #9B6BFF;
  --ca-magenta: #D9468F;
  --ca-font: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;
  --ca-mono: 'JetBrains Mono', 'Cascadia Mono', 'Consolas', monospace;
  --ca-gap: 8px;
  --ca-pad: 10px;
  --ca-radius: 6px;
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  min-width: 0;
  display: flex;
  background: var(--ca-canvas);
  color: var(--ca-text);
  font-family: var(--ca-font);
  font-size: calc(12px * var(--ca-scale));
  line-height: 1.35;
  overflow: hidden;
  user-select: none;
}

.concept-a.ca-compact {
  --ca-gap: 6px;
  --ca-pad: 8px;
}

.concept-a.ca-bg-grid {
  background-image:
    linear-gradient(to right, rgba(243, 239, 230, 0.025) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(243, 239, 230, 0.025) 1px, transparent 1px);
  background-size: 24px 24px;
}

.concept-a *,
.concept-a *::before,
.concept-a *::after {
  box-sizing: border-box;
}

.concept-a ::-webkit-scrollbar {
  width: 5px;
  height: 5px;
}

.concept-a ::-webkit-scrollbar-track {
  background: var(--ca-well);
}

.concept-a ::-webkit-scrollbar-thumb {
  background: var(--ca-seam-hi);
  border-radius: 2px;
}

.concept-a .ca-mono {
  font-family: var(--ca-mono);
  font-variant-numeric: tabular-nums;
}

/* ===== Левая тактильная рельса (56px) ===== */
.concept-a .ca-rail {
  width: 56px;
  flex: 0 0 56px;
  background: var(--ca-chassis);
  border-right: 1px solid var(--ca-seam);
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 8px 5px;
  gap: 6px;
  z-index: 4;
}

.concept-a .ca-brand-mark {
  width: 44px;
  height: 30px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  margin-bottom: 2px;
}

.concept-a .ca-brand-code {
  font-family: var(--ca-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ca-text);
  line-height: 1;
}

.concept-a .ca-brand-sub {
  font-family: var(--ca-mono);
  font-size: 7px;
  letter-spacing: 0.1em;
  color: var(--ca-accent);
  margin-top: 2px;
  line-height: 1;
}

.concept-a .ca-rail-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  width: 100%;
  flex: 1 1 auto;
  min-height: 0;
}

.concept-a .ca-rail-key {
  position: relative;
  width: 100%;
  min-height: 50px;
  padding: 5px 2px 4px;
  background: var(--ca-module);
  border: 1px solid var(--ca-seam-hi);
  border-bottom: 3px solid #0C0B09;
  border-radius: 5px;
  color: var(--ca-muted);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  transition: background 0.1s ease, color 0.1s ease, transform 0.06s ease;
}

.concept-a .ca-rail-key:hover {
  background: var(--ca-module-hi);
  color: var(--ca-text);
}

.concept-a .ca-rail-key:active {
  transform: translateY(1px);
  border-bottom-width: 2px;
}

.concept-a .ca-rail-key.is-active {
  background: var(--ca-well);
  border-color: var(--ca-accent-border);
  border-bottom: 2px solid var(--ca-accent);
  color: var(--ca-text);
}

.concept-a .ca-rail-num {
  position: absolute;
  top: 2px;
  left: 4px;
  font-family: var(--ca-mono);
  font-size: 7px;
  color: var(--ca-dim);
}

.concept-a .ca-rail-key.is-active .ca-rail-num {
  color: var(--ca-accent);
}

.concept-a .ca-rail-led {
  position: absolute;
  top: 3px;
  right: 4px;
  width: 5px;
  height: 5px;
  border-radius: 1px;
  background: var(--ca-seam-hi);
}

.concept-a .ca-rail-key.is-active .ca-rail-led {
  background: var(--ca-accent);
}

.concept-a .ca-rail-lbl {
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.01em;
  line-height: 1.05;
  text-align: center;
}

.concept-a .ca-rail-foot {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-top: 6px;
  border-top: 1px solid var(--ca-seam);
}

.concept-a .ca-rail-mini {
  width: 100%;
  padding: 6px 2px;
  background: var(--ca-module);
  border: 1px solid var(--ca-seam-hi);
  border-bottom: 2px solid #0C0B09;
  border-radius: 4px;
  color: var(--ca-muted);
  font-family: var(--ca-mono);
  font-size: 8px;
  font-weight: 700;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
}

.concept-a .ca-rail-mini.is-on {
  border-color: var(--ca-accent-border);
  color: var(--ca-text);
}

.concept-a .ca-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 1px;
  background: var(--ca-dim);
  flex-shrink: 0;
}

.concept-a .ca-dot.is-start { background: var(--ca-start); }
.concept-a .ca-dot.is-pause { background: var(--ca-pause); }
.concept-a .ca-dot.is-stop { background: var(--ca-stop); }
.concept-a .ca-dot.is-accent { background: var(--ca-accent); }

/* ===== Основной корпус справа от рельсы ===== */
.concept-a .ca-shell {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--ca-canvas);
}

/* Верхняя аппаратная шина телеметрии */
.concept-a .ca-topbar {
  height: 40px;
  flex: 0 0 40px;
  background: var(--ca-chassis);
  border-bottom: 1px solid var(--ca-seam);
  padding: 0 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}

.concept-a .ca-top-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.concept-a .ca-room-badge {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  white-space: nowrap;
}

.concept-a .ca-room-idx {
  font-family: var(--ca-mono);
  font-size: 10px;
  font-weight: 700;
  color: var(--ca-accent);
}

.concept-a .ca-room-name {
  font-size: 11px;
  font-weight: 700;
  color: var(--ca-text);
}

.concept-a .ca-state-pill {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border-radius: 4px;
  border: 1px solid var(--ca-seam-hi);
  background: var(--ca-module);
  font-family: var(--ca-mono);
  font-size: 10px;
  font-weight: 600;
  color: var(--ca-text);
  white-space: nowrap;
}

.concept-a .ca-state-pill.st-live { border-color: var(--ca-start); }
.concept-a .ca-state-pill.st-idle { border-color: var(--ca-seam-hi); color: var(--ca-muted); }
.concept-a .ca-state-pill.st-autopilot { border-color: var(--ca-stop); color: #F7B7B7; }
.concept-a .ca-state-pill.st-danger { border-color: var(--ca-stop); background: #2D1716; color: #FFD2D2; }

.concept-a .ca-pipe-strip {
  display: flex;
  align-items: center;
  gap: 3px;
  padding: 3px 6px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  overflow: hidden;
}

.concept-a .ca-pipe-node {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 1px 5px;
  font-family: var(--ca-mono);
  font-size: 9px;
  color: var(--ca-muted);
  border-radius: 2px;
  white-space: nowrap;
}

.concept-a .ca-pipe-node.is-ok {
  color: var(--ca-text);
}

.concept-a .ca-pipe-node.is-hot {
  color: var(--ca-text);
  background: var(--ca-accent-dim);
}

.concept-a .ca-top-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.concept-a .ca-tel-chip {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 3px 7px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  font-family: var(--ca-mono);
  font-size: 10px;
  white-space: nowrap;
}

.concept-a .ca-tel-k {
  color: var(--ca-muted);
  font-size: 9px;
}

.concept-a .ca-tel-v {
  color: var(--ca-text);
  font-weight: 700;
}

.concept-a .ca-tel-v.is-danger { color: #F26B6B; }
.concept-a .ca-tel-v.is-warn { color: var(--ca-pause); }
.concept-a .ca-tel-v.is-ok { color: #47B881; }

/* Контейнер рабочей комнаты */
.concept-a .ca-stage {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  padding: var(--ca-pad);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.concept-a .ca-room {
  display: none;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}

.concept-a .ca-room.is-active {
  display: flex;
  flex-direction: column;
  gap: var(--ca-gap);
}

/* Общие аппаратные модули и кнопки */
.concept-a .ca-module {
  background: var(--ca-chassis);
  border: 1px solid var(--ca-seam);
  border-radius: var(--ca-radius);
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

.concept-a .ca-mod-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  background: var(--ca-module);
  border-bottom: 1px solid var(--ca-seam);
  border-radius: var(--ca-radius) var(--ca-radius) 0 0;
  flex-shrink: 0;
}

.concept-a .ca-mod-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--ca-text);
  white-space: nowrap;
}

.concept-a .ca-mod-tag {
  font-family: var(--ca-mono);
  font-size: 9px;
  color: var(--ca-muted);
  padding: 1px 5px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 3px;
  white-space: nowrap;
}

.concept-a .ca-mod-body {
  padding: 8px 10px;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
}

/* Тактильные механические клавиши */
.concept-a .ca-key {
  appearance: none;
  background: var(--ca-module);
  color: var(--ca-text);
  border: 1px solid var(--ca-seam-hi);
  border-bottom: 3px solid #0C0B09;
  border-radius: 5px;
  padding: 6px 10px;
  font-family: var(--ca-font);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  white-space: nowrap;
  transition: background 0.1s ease, border-color 0.1s ease, transform 0.06s ease;
}

.concept-a .ca-key:hover {
  background: var(--ca-module-hi);
}

.concept-a .ca-key:active {
  transform: translateY(1px);
  border-bottom-width: 2px;
}

.concept-a .ca-key.is-sm {
  padding: 4px 8px;
  font-size: 10px;
  border-bottom-width: 2px;
}

.concept-a .ca-key.is-accent {
  background: var(--ca-accent);
  border-color: var(--ca-accent-border);
  border-bottom-color: #5C1A08;
  color: #141311;
  font-weight: 700;
}

.concept-a .ca-key.is-accent:hover {
  filter: brightness(1.06);
}

.concept-a .ca-key.is-start {
  background: var(--ca-start);
  border-color: #26A66B;
  border-bottom-color: #0D4B2E;
  color: #F3EFE6;
}

.concept-a .ca-key.is-pause {
  background: var(--ca-pause);
  border-color: #E8AC46;
  border-bottom-color: #7D5211;
  color: #141311;
  font-weight: 700;
}

.concept-a .ca-key.is-stop {
  background: var(--ca-stop);
  border-color: #EB5757;
  border-bottom-color: #701B1B;
  color: #F3EFE6;
}

.concept-a .ca-key.is-active {
  background: var(--ca-well);
  border-color: var(--ca-accent-border);
  color: var(--ca-text);
}

.concept-a .ca-kbd {
  font-family: var(--ca-mono);
  font-size: 9px;
  padding: 1px 4px;
  background: rgba(16, 15, 13, 0.55);
  border: 1px solid rgba(243, 239, 230, 0.18);
  border-radius: 3px;
  color: inherit;
}

/* Сегментированный переключатель */
.concept-a .ca-seg {
  display: inline-flex;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 5px;
  padding: 2px;
  gap: 2px;
}

.concept-a .ca-seg-btn {
  appearance: none;
  background: transparent;
  border: 1px solid transparent;
  color: var(--ca-muted);
  font-family: var(--ca-font);
  font-size: 10px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 3px;
  cursor: pointer;
  white-space: nowrap;
}

.concept-a .ca-seg-btn:hover {
  color: var(--ca-text);
}

.concept-a .ca-seg-btn.is-active {
  background: var(--ca-module);
  border-color: var(--ca-seam-hi);
  color: var(--ca-text);
}

/* Рокер-тумблер (Hardware Rocker Switch) */
.concept-a .ca-rocker-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 5px 8px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  cursor: pointer;
}

.concept-a .ca-rocker-row:hover {
  border-color: var(--ca-seam-hi);
}

.concept-a .ca-rocker-lbl {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--ca-text);
  min-width: 0;
}

.concept-a .ca-rocker {
  position: relative;
  width: 38px;
  height: 18px;
  flex: 0 0 38px;
  background: #1A1916;
  border: 1px solid var(--ca-seam-hi);
  border-radius: 3px;
  padding: 2px;
  display: flex;
  align-items: center;
}

.concept-a .ca-rocker-knob {
  width: 16px;
  height: 12px;
  border-radius: 2px;
  background: var(--ca-muted);
  background-image: repeating-linear-gradient(
    90deg,
    rgba(20, 19, 17, 0.35) 0 1px,
    transparent 1px 3px
  );
  transition: transform 0.12s ease, background-color 0.12s ease;
}

.concept-a .ca-rocker.is-on {
  border-color: var(--ca-accent-border);
}

.concept-a .ca-rocker.is-on .ca-rocker-knob {
  transform: translateX(16px);
  background-color: var(--ca-accent);
}

/* Селекты и инпуты */
.concept-a .ca-select,
.concept-a .ca-input {
  background: var(--ca-well);
  color: var(--ca-text);
  border: 1px solid var(--ca-seam-hi);
  border-radius: 4px;
  padding: 4px 8px;
  font-family: var(--ca-font);
  font-size: 11px;
  outline: none;
  min-width: 0;
}

.concept-a .ca-select:focus,
.concept-a .ca-input:focus {
  border-color: var(--ca-accent);
}

.concept-a .ca-range {
  accent-color: var(--ca-accent);
  cursor: pointer;
}

/* ===== КОМНАТА 1: БОЙ (Асимметричный пульт) ===== */
.concept-a .ca-battle-grid {
  flex: 1 1 auto;
  min-height: 0;
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.38fr) minmax(320px, 0.92fr);
  gap: var(--ca-gap);
}

.concept-a .ca-arena-module {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
}

.concept-a .ca-banner-alert {
  display: none;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  font-family: var(--ca-mono);
  font-size: 10px;
  font-weight: 700;
  border-bottom: 1px solid var(--ca-seam);
  flex-shrink: 0;
}

.concept-a .ca-banner-alert.is-autopilot {
  display: flex;
  background: #2C1E12;
  border-bottom-color: var(--ca-pause);
  color: #F6CF88;
}

.concept-a .ca-banner-alert.is-danger {
  display: flex;
  background: #331515;
  border-bottom-color: var(--ca-stop);
  color: #FFC6C6;
}

.concept-a .ca-arena-screen {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  background: var(--ca-well);
  margin: 8px;
  border: 1px solid var(--ca-seam-hi);
  border-radius: 5px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 8px;
  gap: 6px;
  overflow: hidden;
}

.concept-a .ca-arena-screen.is-danger-frame {
  border-color: var(--ca-stop);
}

.concept-a .ca-arena-toprow {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-shrink: 0;
}

.concept-a .ca-opp-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 3px 8px;
  background: #171512;
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  font-family: var(--ca-mono);
  font-size: 10px;
  color: var(--ca-muted);
  white-space: nowrap;
}

.concept-a .ca-opp-box strong {
  color: var(--ca-text);
}

.concept-a .ca-boss-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 3px 8px;
  background: #171512;
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  font-family: var(--ca-mono);
  font-size: 10px;
  min-width: 0;
}

.concept-a .ca-hp-track {
  width: 96px;
  height: 7px;
  background: #0A0908;
  border: 1px solid var(--ca-seam);
  border-radius: 2px;
  overflow: hidden;
  flex-shrink: 0;
}

.concept-a .ca-hp-fill {
  height: 100%;
  background: var(--ca-stop);
}

.concept-a .ca-armor-pill {
  padding: 1px 5px;
  background: #2C2214;
  border: 1px solid var(--ca-pause);
  border-radius: 3px;
  color: #F4C77B;
  font-size: 9px;
  font-weight: 700;
  white-space: nowrap;
}

/* Сцена арены (SVG дорожка врагов + сетка 3×5 + оверлей ESP) */
.concept-a .ca-arena-stage {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
}

.concept-a .ca-track-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.concept-a .ca-board-wrap {
  position: relative;
  width: min(82%, 440px);
  aspect-ratio: 5 / 3.1;
  max-height: 100%;
  background: #171512;
  border: 1px solid var(--ca-seam-hi);
  border-radius: 5px;
  padding: 6px;
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  grid-template-rows: repeat(3, minmax(0, 1fr));
  gap: 5px;
  z-index: 2;
}

.concept-a .ca-cell {
  position: relative;
  background: #201E1A;
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  padding: 2px;
  min-width: 0;
  min-height: 0;
  transition: border-color 0.1s ease, background 0.1s ease;
}

.concept-a .ca-cell:hover {
  border-color: var(--ca-muted);
  background: #282520;
}

.concept-a .ca-cell.is-selected {
  border-color: var(--ca-accent);
  background: #2A231C;
}

.concept-a .ca-cell.is-source {
  border-color: var(--ca-accent);
}

.concept-a .ca-cell.is-target {
  border-color: var(--ca-start);
}

.concept-a .ca-cell.is-keystone {
  box-shadow: inset 0 0 0 1px var(--ca-gold);
  border-color: var(--ca-gold);
}

.concept-a .ca-cell.is-dodge {
  border-color: var(--ca-stop);
  background: #2D1817;
}

.concept-a .ca-cell-coord {
  position: absolute;
  top: 2px;
  left: 3px;
  font-family: var(--ca-mono);
  font-size: 8px;
  color: var(--ca-dim);
  line-height: 1;
}

.concept-a .ca-cell-rank {
  position: absolute;
  top: 2px;
  right: 3px;
  font-family: var(--ca-mono);
  font-size: 8px;
  font-weight: 700;
  color: var(--ca-text);
  line-height: 1;
}

.concept-a .ca-cell-name {
  font-size: 9px;
  font-weight: 600;
  color: var(--ca-text);
  line-height: 1;
  margin-top: 1px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}

.concept-a .ca-cell-stars {
  display: flex;
  gap: 1px;
  margin-top: 2px;
}

.concept-a .ca-star-pip {
  width: 4px;
  height: 4px;
  border-radius: 1px;
  background: var(--ca-gold);
}

/* ESP-элементы поверх клеток */
.concept-a .ca-esp-badge-rank {
  position: absolute;
  top: -5px;
  right: -4px;
  padding: 1px 4px;
  background: var(--ca-start);
  color: #F3EFE6;
  border: 1px solid #0C0B09;
  border-radius: 3px;
  font-family: var(--ca-mono);
  font-size: 8px;
  font-weight: 700;
  z-index: 4;
}

.concept-a .ca-esp-badge-dodge {
  position: absolute;
  top: -5px;
  left: 50%;
  transform: translateX(-50%);
  padding: 1px 4px;
  background: var(--ca-stop);
  color: #F3EFE6;
  border: 1px solid #0C0B09;
  border-radius: 3px;
  font-family: var(--ca-mono);
  font-size: 8px;
  font-weight: 700;
  z-index: 5;
}

.concept-a .ca-esp-dps {
  position: absolute;
  bottom: 2px;
  left: 3px;
  font-family: var(--ca-mono);
  font-size: 8px;
  font-weight: 700;
  color: #D7D0C3;
  background: rgba(16, 15, 13, 0.85);
  padding: 0 3px;
  border-radius: 2px;
}

.concept-a .ca-esp-stacks {
  position: absolute;
  bottom: 2px;
  right: 3px;
  padding: 0 3px;
  border-radius: 2px;
  font-family: var(--ca-mono);
  font-size: 8px;
  font-weight: 700;
  background: #1B2C3E;
  color: #96CEFF;
  border: 1px solid #35587B;
}

.concept-a .ca-esp-stacks.is-scrapper {
  background: #331B2A;
  color: #F5A3D0;
  border-color: #7A325C;
}

.concept-a .ca-esp-shred-cell {
  position: absolute;
  top: 12px;
  right: 2px;
  font-family: var(--ca-mono);
  font-size: 7px;
  font-weight: 700;
  color: #F4C77B;
}

.concept-a .ca-esp-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 6;
}

@keyframes ca-dash-flow {
  from { stroke-dashoffset: 24; }
  to { stroke-dashoffset: 0; }
}

.concept-a .ca-esp-pulse {
  stroke-dasharray: 6 6;
  animation: ca-dash-flow 1.1s linear infinite;
}

/* Нижняя панель арены (Мана, Призыв, Герой, Заклинание) */
.concept-a .ca-arena-foot {
  display: grid;
  grid-template-columns: auto 1fr 1fr 1fr;
  gap: 6px;
  align-items: center;
  flex-shrink: 0;
}

.concept-a .ca-mana-orb {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 4px 9px;
  background: #171512;
  border: 1px solid var(--ca-seam-hi);
  border-radius: 4px;
}

.concept-a .ca-mana-disc {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #234C78;
  border: 2px solid #63A4E8;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--ca-mono);
  font-size: 9px;
  font-weight: 700;
  color: #F3EFE6;
  flex-shrink: 0;
}

.concept-a .ca-arena-act {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 5px 8px;
  background: var(--ca-module);
  border: 1px solid var(--ca-seam-hi);
  border-bottom: 2px solid #0C0B09;
  border-radius: 4px;
  cursor: pointer;
  color: var(--ca-text);
  font-size: 10px;
  font-weight: 600;
}

.concept-a .ca-arena-act:hover {
  background: var(--ca-module-hi);
}

.concept-a .ca-summon-badge {
  position: absolute;
  top: -7px;
  right: 6px;
  padding: 1px 5px;
  background: var(--ca-accent);
  color: #141311;
  border: 1px solid #0C0B09;
  border-radius: 3px;
  font-family: var(--ca-mono);
  font-size: 9px;
  font-weight: 700;
}

/* Пустое состояние арены в Ожидании */
.concept-a .ca-idle-overlay {
  position: absolute;
  inset: 0;
  background: var(--ca-well);
  z-index: 10;
  display: none;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 20px;
  gap: 10px;
}

.concept-a .ca-idle-overlay.is-visible {
  display: flex;
}

.concept-a .ca-idle-frame {
  width: 64px;
  height: 64px;
  border: 1px dashed var(--ca-seam-hi);
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--ca-muted);
}

/* Правый столбец комнаты Бой: Физический блок решения ИИ + пульт */
.concept-a .ca-console-col {
  display: flex;
  flex-direction: column;
  gap: var(--ca-gap);
  min-width: 0;
  min-height: 0;
}

.concept-a .ca-ai-screen {
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.concept-a .ca-move-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.concept-a .ca-move-coord {
  font-family: var(--ca-mono);
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ca-text);
  line-height: 1;
}

.concept-a .ca-move-coord .ca-arrow-txt {
  color: var(--ca-accent);
  margin: 0 3px;
}

.concept-a .ca-rank-pill {
  padding: 4px 8px;
  background: var(--ca-accent-dim);
  border: 1px solid var(--ca-accent-border);
  border-radius: 4px;
  font-family: var(--ca-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--ca-text);
  white-space: nowrap;
}

.concept-a .ca-move-sub {
  font-size: 11px;
  color: var(--ca-muted);
}

/* Сегментированный индикатор уверенности */
.concept-a .ca-vu-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.concept-a .ca-vu-bars {
  display: flex;
  gap: 2px;
  flex: 1 1 auto;
}

.concept-a .ca-vu-seg {
  flex: 1 1 0;
  height: 7px;
  background: #23211D;
  border-radius: 1px;
}

.concept-a .ca-vu-seg.is-on {
  background: var(--ca-accent);
}

.concept-a .ca-vu-seg.is-high {
  background: var(--ca-start);
}

.concept-a .ca-reason-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 11px;
  color: var(--ca-text);
}

.concept-a .ca-alt-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-top: 5px;
  border-top: 1px solid var(--ca-seam);
}

.concept-a .ca-alt-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 3px 6px;
  background: #181613;
  border: 1px solid var(--ca-seam);
  border-radius: 3px;
  font-size: 10px;
  color: var(--ca-muted);
  cursor: pointer;
}

.concept-a .ca-alt-item:hover {
  border-color: var(--ca-seam-hi);
  color: var(--ca-text);
}

.concept-a .ca-player-eval {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 5px 8px;
  background: #171512;
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  font-size: 10px;
}

.concept-a .ca-deck-grid {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.concept-a .ca-btn-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}

.concept-a .ca-btn-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.concept-a .ca-rockers-3 {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

/* ===== КОМНАТА 2: АВТО-ФАРМ ===== */
.concept-a .ca-farm-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: 1.05fr 1fr;
  gap: var(--ca-gap);
}

.concept-a .ca-kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
}

.concept-a .ca-kpi-tile {
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  padding: 7px 8px;
}

.concept-a .ca-kpi-k {
  font-size: 9px;
  color: var(--ca-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.concept-a .ca-kpi-v {
  font-family: var(--ca-mono);
  font-size: 16px;
  font-weight: 700;
  color: var(--ca-text);
  margin-top: 2px;
}

.concept-a .ca-cycle-steps {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 5px;
}

.concept-a .ca-cycle-step {
  padding: 6px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  font-size: 10px;
  color: var(--ca-muted);
  text-align: center;
}

.concept-a .ca-cycle-step.is-active {
  border-color: var(--ca-accent);
  color: var(--ca-text);
  background: var(--ca-accent-dim);
}

.concept-a .ca-log-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-family: var(--ca-mono);
  font-size: 10px;
}

.concept-a .ca-log-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 5px 8px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
}

/* ===== КОМНАТА 3: МАТЧИ И ИИ ===== */
.concept-a .ca-matches-top {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 6px;
  flex-shrink: 0;
}

.concept-a .ca-matches-body {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: 0.95fr 1.25fr;
  gap: var(--ca-gap);
}

.concept-a .ca-action-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  cursor: pointer;
  font-size: 11px;
}

.concept-a .ca-action-item:hover {
  border-color: var(--ca-seam-hi);
}

.concept-a .ca-action-item.is-selected {
  border-color: var(--ca-accent);
  background: var(--ca-accent-dim);
}

.concept-a .ca-replay-pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.concept-a .ca-mini-board-box {
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  padding: 6px;
}

.concept-a .ca-mini-grid {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 3px;
  margin-top: 5px;
}

.concept-a .ca-mini-cell {
  aspect-ratio: 1.15;
  background: #1C1B18;
  border: 1px solid var(--ca-seam);
  border-radius: 2px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--ca-mono);
  font-size: 8px;
  color: var(--ca-muted);
}

.concept-a .ca-mini-cell.is-hi {
  border-color: var(--ca-accent);
  color: var(--ca-text);
  background: var(--ca-accent-dim);
}

/* ===== КОМНАТА 4: ЛАБОРАТОРИЯ ===== */
.concept-a .ca-lab-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: 1fr 1.15fr;
  grid-template-rows: minmax(0, 1fr) minmax(0, 1fr);
  gap: var(--ca-gap);
}

.concept-a .ca-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 10px;
}

.concept-a .ca-table th {
  text-align: left;
  padding: 4px 6px;
  color: var(--ca-muted);
  font-weight: 600;
  border-bottom: 1px solid var(--ca-seam);
  background: var(--ca-module);
  position: sticky;
  top: 0;
}

.concept-a .ca-table td {
  padding: 4px 6px;
  border-bottom: 1px solid var(--ca-seam);
  color: var(--ca-text);
}

.concept-a .ca-table tr {
  cursor: pointer;
}

.concept-a .ca-table tbody tr:hover {
  background: var(--ca-module);
}

.concept-a .ca-table tbody tr.is-picked {
  background: var(--ca-accent-dim);
}

/* ===== КОМНАТА 5: ESP ===== */
.concept-a .ca-esp-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: 1.28fr 0.92fr;
  gap: var(--ca-gap);
}

.concept-a .ca-legend-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 8px;
  background: var(--ca-well);
  border: 1px solid var(--ca-seam);
  border-radius: 4px;
  font-size: 10px;
}

.concept-a .ca-swatch {
  width: 14px;
  height: 4px;
  border-radius: 1px;
  flex-shrink: 0;
}

/* ===== КОМНАТА 6: НАСТРОЙКИ ===== */
.concept-a .ca-settings-wrap {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: var(--ca-gap);
}

.concept-a .ca-settings-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--ca-gap);
}

.concept-a .ca-form-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 5px 0;
  border-bottom: 1px solid var(--ca-seam);
}

.concept-a .ca-form-row:last-child {
  border-bottom: none;
}

/* ===== Плавающий Мини-HUD ===== */
.concept-a .ca-minihud {
  position: absolute;
  right: 16px;
  bottom: 16px;
  z-index: 30;
  height: 36px;
  background: var(--ca-chassis);
  border: 1px solid var(--ca-accent-border);
  border-radius: 5px;
  padding: 0 8px;
  display: none;
  align-items: center;
  gap: 10px;
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.55);
  cursor: move;
}

.concept-a .ca-minihud.is-visible {
  display: flex;
}

.concept-a .ca-minihud-item {
  font-family: var(--ca-mono);
  font-size: 10px;
  white-space: nowrap;
  color: var(--ca-text);
}

.concept-a .ca-minihud-item span {
  color: var(--ca-muted);
}

/* ===== Встроенное модальное окно разметки клетки ===== */
.concept-a .ca-modal-back {
  position: absolute;
  inset: 0;
  background: rgba(12, 11, 9, 0.78);
  z-index: 40;
  display: none;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.concept-a .ca-modal-back.is-open {
  display: flex;
}

.concept-a .ca-modal {
  width: 360px;
  max-width: 100%;
  background: var(--ca-chassis);
  border: 1px solid var(--ca-seam-hi);
  border-radius: 6px;
  overflow: hidden;
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.65);
}

/* ===== Адаптив для 1000×650 и компактных экранов ===== */
@media (max-width: 1120px), (max-height: 700px) {
  .concept-a {
    --ca-gap: 6px;
    --ca-pad: 7px;
  }
  .concept-a .ca-topbar {
    height: 36px;
    flex-basis: 36px;
    padding: 0 8px;
  }
  .concept-a .ca-pipe-strip {
    display: none;
  }
  .concept-a .ca-battle-grid {
    grid-template-columns: minmax(0, 1.28fr) minmax(290px, 0.95fr);
  }
  .concept-a .ca-arena-screen {
    margin: 6px;
    padding: 6px;
  }
  .concept-a .ca-move-coord {
    font-size: 20px;
  }
  .concept-a .ca-mod-head {
    padding: 5px 8px;
  }
  .concept-a .ca-mod-body {
    padding: 6px 8px;
  }
  .concept-a .ca-rocker-row {
    padding: 4px 7px;
  }
  .concept-a .ca-matches-top {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .concept-a .ca-settings-grid {
    grid-template-columns: 1fr;
  }
}
`,
  mount(rootEl, api) {
    const safeApi = api || {};
    const notify = typeof safeApi.toast === 'function' ? safeApi.toast : () => {};

    const ROOMS = [
      { id: 'battle', num: '01', label: 'Бой', title: 'Боевой пульт', icon: 'M12 3v4M12 17v4M3 12h4M17 12h4M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z' },
      { id: 'farm', num: '02', label: 'Фарм', title: 'Авто-фарм', icon: 'M4 12a8 8 0 0 1 13.7-5.6L20 4v6h-6l2.3-2.3A6 6 0 1 0 18 12h2a8 8 0 0 1-16 0z' },
      { id: 'matches', num: '03', label: 'Матчи', title: 'Матчи и ИИ', icon: 'M4 6h16v12H4zM8 10h8M8 14h5' },
      { id: 'lab', num: '04', label: 'Лаб.', title: 'Лаборатория', icon: 'M9 3h6M10 3v5l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3' },
      { id: 'esp', num: '05', label: 'ESP', title: 'Тактический ESP', icon: 'M12 3l9 5-9 5-9-5 9-5zm0 9l9 5-9 5-9-5 9-5z' },
      { id: 'settings', num: '06', label: 'Опции', title: 'Настройки', icon: 'M4 7h10M18 7h2M4 17h4M12 17h8M14 5v4M8 15v4' }
    ];

    const PAWN_CATALOG = {
      cultist: { name: 'Культист', short: 'Культ.', color: '#D64545', svg: '<path d="M12 3l4 6-4 12-4-12 4-6zm-5 8h10"/>' },
      dryad: { name: 'Дриада', short: 'Дриада', color: '#2FA36B', svg: '<path d="M12 20V9m0 0C9 9 6 7 6 4c3 0 5 2 6 5zm0 0c3 0 6-2 6-5-3 0-5 2-6 5z"/>' },
      harlequin: { name: 'Арлекин', short: 'Арлек.', color: '#9B6BFF', svg: '<path d="M12 4l6 8-6 8-6-8 6-8zm0 4v8"/>' },
      scrapper: { name: 'Утильщик', short: 'Утиль.', color: '#D9468F', svg: '<circle cx="12" cy="12" r="5"/><path d="M12 3v3m0 12v3M3 12h3m12 0h3"/>' },
      sword: { name: 'Меч', short: 'Меч', color: '#5DA9E9', svg: '<path d="M17 4l3 3-9 9-3-3 9-9zm-9 9l-3 3m1 1l2 2"/>' },
      shaman: { name: 'Шаман', short: 'Шаман', color: '#D99326', svg: '<path d="M12 3l5 4-2 6h-6L7 7l5-4zm-4 13h8v4H8z"/>' },
      mime: { name: 'Мим', short: 'Мим', color: '#B3AA9B', svg: '<rect x="5" y="5" width="14" height="14" rx="2"/><circle cx="9.5" cy="10.5" r="1.2"/><circle cx="14.5" cy="10.5" r="1.2"/><path d="M9 15h6"/>' }
    };

    const COORDS = [
      'A1', 'A2', 'A3', 'A4', 'A5',
      'B1', 'B2', 'B3', 'B4', 'B5',
      'C1', 'C2', 'C3', 'C4', 'C5'
    ];

    const initialBoard = {
      A1: { unit: 'dryad', rank: 2, upg: 3, conf: 98, dps: '24K', method: 'Память' },
      A2: { unit: 'cultist', rank: 2, upg: 4, conf: 97, dps: '48K', method: 'Память' },
      A3: { unit: 'cultist', rank: 3, upg: 4, conf: 99, dps: '112K', stacks: 'МАКС', keystone: true, method: 'Память' },
      A4: { unit: 'harlequin', rank: 2, upg: 2, conf: 95, dps: '19K', dodge: true, method: 'Память' },
      A5: { unit: 'scrapper', rank: 2, upg: 3, conf: 96, dps: '21K', stacks: '3/4', scrapper: true, method: 'Память' },
      B1: { unit: 'sword', rank: 1, upg: 3, conf: 94, dps: '18K', method: 'Память' },
      B2: { unit: 'cultist', rank: 2, upg: 4, conf: 98, dps: '52K', method: 'Память' },
      B3: { unit: 'cultist', rank: 4, upg: 4, conf: 99, dps: '164K', stacks: '8/10', keystone: true, shred: '-15%', method: 'Память' },
      B4: { unit: 'cultist', rank: 3, upg: 4, conf: 98, dps: '108K', keystone: true, method: 'Память' },
      B5: null,
      C1: { unit: 'shaman', rank: 1, upg: 2, conf: 93, dps: '14K', method: 'Зрение' },
      C2: { unit: 'harlequin', rank: 2, upg: 2, conf: 96, dps: '20K', method: 'Память' },
      C3: { unit: 'cultist', rank: 3, upg: 4, conf: 99, dps: '118K', keystone: true, method: 'Память' },
      C4: { unit: 'mime', rank: 1, upg: 1, conf: 92, dps: '11K', method: 'Зрение' },
      C5: null
    };

    const ESP_LAYERS = [
      { key: 'pulse', label: 'Световой импульс стрелок' },
      { key: 'keystone', label: 'Золотая аура ДПС-пешек (ранг ≥ 3)' },
      { key: 'rank', label: 'Индикатор будущего ранга (Р2–Р7)' },
      { key: 'dps', label: 'Поклеточный урон (DPS)' },
      { key: 'summon', label: 'Счётчик призывов (+N)' },
      { key: 'dodge', label: 'Помощник уклонения (УДАР)' },
      { key: 'stacks', label: 'Стаки Меча и Утильщика' },
      { key: 'armor', label: 'Срез брони босса и пешек (%)' }
    ];

    const ESP_ARROWS = [
      { id: 'std', type: 'Стандарт', from: 'A2', to: 'B2', color: 'var(--ca-accent)', future: 'Р3', note: 'Основное слияние ИИ' },
      { id: 'dryad', type: 'Дриада', from: 'A1', to: 'B3', color: '#198754', future: 'Р5', note: 'Подъём ключевого ДПС' },
      { id: 'hq', type: 'Арлекин', from: 'C2', to: 'C3', color: '#9B6BFF', future: 'Р3', note: 'Копия Культиста' },
      { id: 'scrap', type: 'Утильщик', from: 'A5', to: 'C4', color: '#D9468F', future: '+1', note: 'Поглощение лишней пешки' },
      { id: 'shaman', type: 'Шаман', from: 'C1', to: 'B1', color: '#D99326', future: 'Р2', note: 'Слияние поддержки' },
      { id: 'dodge', type: 'Уклонение', from: 'A4', to: 'B4', color: '#D63B3B', future: 'УДАР', note: 'Спасение от цели босса', isDodge: true }
    ];

    const REPLAY_ACTIONS = [
      { id: 'A-48', time: '04:32', title: 'Слияние A2 → B2 (Культист Р3)', score: '+1.8', outcome: 'Успех', mana: '1 480 → 1 480', wave: 'Волна 4/5', hero: 'Тренер: готов', beforeHi: ['A2', 'B2'], afterHi: ['B2'], resultCell: 'B2: Культ. Р3' },
      { id: 'A-47', time: '04:19', title: 'Призыв пешки (B1: Меч Р1)', score: '+0.9', outcome: 'Успех', mana: '1 680 → 1 480', wave: 'Волна 4/5', hero: 'Тренер: 4 с', beforeHi: ['B1'], afterHi: ['B1'], resultCell: 'B1: Меч Р1' },
      { id: 'A-46', time: '03:54', title: 'Навык героя: Свисток Тренера', score: '+2.1', outcome: 'Успех', mana: '1 310 → 1 310', wave: 'Волна 4/5', hero: 'Перезарядка 18 с', beforeHi: ['B3', 'A3', 'C3'], afterHi: ['B3', 'A3', 'C3'], resultCell: '+35% урона' },
      { id: 'A-45', time: '03:28', title: 'Улучшение за ману: Культист У4', score: '+1.4', outcome: 'Успех', mana: '2 010 → 1 310', wave: 'Волна 3/5', hero: 'Готов', beforeHi: ['A3', 'B3', 'C3'], afterHi: ['A3', 'B3', 'C3'], resultCell: 'Культист У4' },
      { id: 'A-44', time: '02:51', title: 'Утильщик A5 → C4 (поглощение)', score: '+0.7', outcome: 'Успех', mana: '1 790 → 1 840', wave: 'Волна 3/5', hero: '12 с', beforeHi: ['A5', 'C4'], afterHi: ['A5'], resultCell: 'Заряд 3/4' }
    ];

    const AUTOLABEL_QUEUE = [
      { cell: 'B3', unit: 'cultist', rank: 4, uConf: 99, rConf: 99 },
      { cell: 'A1', unit: 'dryad', rank: 2, uConf: 97, rConf: 98 },
      { cell: 'A5', unit: 'scrapper', rank: 2, uConf: 95, rConf: 96 },
      { cell: 'C1', unit: 'shaman', rank: 1, uConf: 91, rConf: 94 },
      { cell: 'C4', unit: 'mime', rank: 1, uConf: 88, rConf: 93 }
    ];

    const WINDOWS_LIST = [
      { proc: 'WinRR.exe', pid: '8412', hwnd: '0x001A09C2', size: '1920×1080', title: 'Rush Royale', auto: true },
      { proc: 'explorer.exe', pid: '3120', hwnd: '0x00020118', size: '2560×1440', title: 'Рабочий стол', auto: false },
      { proc: 'obs64.exe', pid: '9204', hwnd: '0x000F0410', size: '1280×720', title: 'OBS Studio', auto: false }
    ];

    const state = {
      room: 'battle',
      appState: safeApi.state || 'live',
      hue: typeof safeApi.hue === 'number' ? safeApi.hue : 14,
      sat: 100,
      lum: 55,
      scale: 1,
      compact: false,
      bgGrid: false,
      miniHud: false,
      espOn: true,
      debugGrid: 'compact',
      mergeMode: 'semi',
      archetype: 'Культист (Кресты)',
      autoSummon: true,
      autoHero: false,
      autoSpell: false,
      farmEnabled: false,
      farmMode: 'Кооп: Глава 6',
      farmLimit: '∞ (без лимита)',
      farmMatches: 14,
      farmCycleIdx: 2,
      farmLog: [
        { t: '14:52:10', msg: 'Матч #14 завершён · Волна 31 · Победа' },
        { t: '14:46:02', msg: 'Матч #13 завершён · Волна 29 · Победа' },
        { t: '14:39:41', msg: 'Авто-сбор награды сундука выполнен' }
      ],
      selectedCell: 'B2',
      selectedActionId: 'A-48',
      settingsTab: 'appearance',
      espWidth: 3,
      espOpacity: 88,
      espLayers: {
        pulse: true,
        keystone: true,
        rank: true,
        dps: true,
        summon: true,
        dodge: true,
        stacks: true,
        armor: true
      },
      hiddenButtons: {
        dataset: true,
        calib: true,
        debug: true,
        raw: false,
        replay: false,
        scan: false
      },
      hotkeys: {
        autopilot: 'F9',
        merge: 'F8',
        summon: 'F7',
        panic: 'F10 / Esc',
        esp: 'F6'
      },
      captureMethod: 'DXGI (макс. FPS)',
      boardSource: 'Память игры (WinRR.exe)',
      classifier: 'Точная нейросеть',
      tgToken: '741290•••:AAH9k2mPq',
      tgChatId: '492817304',
      tgProxy: '',
      tgMatchAlerts: true,
      tgSmartAlerts: true,
      replayBufferOn: true,
      replaySec: 30,
      selectedWindowPid: '8412',
      calibProfile: '1920×1080 — Основной',
      calibBoardX: 412,
      calibBoardY: 298,
      calibBoardW: 610,
      calibBoardH: 378,
      autolabelIdx: 0,
      autolabelApproved: 18,
      scanStatus: 'Готово к сканированию локальных файлов игры.',
      scanStats: { files: 1240, assets: 318, units: 64, heroes: 11 },
      aiTrainedMatches: 42,
      aiTrainedMoves: 1840,
      aiTopAcc: 89.2,
      board: JSON.parse(JSON.stringify(initialBoard)),
      modalCell: null
    };

    const el = document.createElement('div');
    el.className = 'concept-a';
    rootEl.innerHTML = '';
    rootEl.appendChild(el);

    function applyCssVars() {
      el.style.setProperty('--ca-hue', String(state.hue));
      el.style.setProperty('--ca-sat', state.sat + '%');
      el.style.setProperty('--ca-lum', state.lum + '%');
      el.style.setProperty('--ca-scale', String(state.scale));
      el.classList.toggle('ca-compact', !!state.compact);
      el.classList.toggle('ca-bg-grid', !!state.bgGrid);
    }

    function cellCoordsXY(coord) {
      const idx = COORDS.indexOf(coord);
      const r = Math.floor(idx / 5);
      const c = idx % 5;
      return {
        x: 10 + c * 20,
        y: 17 + r * 33
      };
    }

    function stateMeta(st) {
      if (st === 'idle') return { text: 'Ожидание', cls: 'st-idle', dot: '' };
      if (st === 'autopilot') return { text: 'Авто-пилот [F9]', cls: 'st-autopilot', dot: 'is-stop' };
      if (st === 'danger') return { text: 'Высокая угроза 88%', cls: 'st-danger', dot: 'is-stop' };
      return { text: 'Запись · 04:38', cls: 'st-live', dot: 'is-start' };
    }

    function renderBoardCells(targetSelector, interactive) {
      const wrap = el.querySelector(targetSelector);
      if (!wrap) return;
      const isIdle = state.appState === 'idle';
      const showEsp = state.espOn || state.room === 'esp';

      let html = '';
      for (const coord of COORDS) {
        const cell = state.board[coord];
        const cls = ['ca-cell'];
        if (coord === state.selectedCell && interactive) cls.push('is-selected');
        if (!isIdle && cell) {
          if (coord === 'A2') cls.push('is-source');
          if (coord === 'B2') cls.push('is-target');
          if (showEsp && state.espLayers.keystone && cell.keystone) cls.push('is-keystone');
          if (showEsp && state.espLayers.dodge && cell.dodge) cls.push('is-dodge');
        }
        html += `<div class="${cls.join(' ')}" data-cell="${coord}">`;
        html += `<span class="ca-cell-coord">${coord}</span>`;
        if (!isIdle && cell) {
          const unit = PAWN_CATALOG[cell.unit];
          html += `<span class="ca-cell-rank">Р${cell.rank}</span>`;
          html += `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="${unit.color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${unit.svg}</svg>`;
          html += `<span class="ca-cell-name">${unit.short}</span>`;
          html += `<div class="ca-cell-stars">`;
          for (let i = 0; i < cell.rank; i += 1) {
            html += `<span class="ca-star-pip"></span>`;
          }
          html += `</div>`;
          if (showEsp) {
            if (state.espLayers.rank && coord === 'B2') {
              html += `<span class="ca-esp-badge-rank">Р3</span>`;
            }
            if (state.espLayers.dodge && cell.dodge) {
              html += `<span class="ca-esp-badge-dodge">УДАР</span>`;
            }
            if (state.espLayers.dps) {
              html += `<span class="ca-esp-dps">${cell.dps}</span>`;
            }
            if (state.espLayers.stacks && cell.stacks) {
              html += `<span class="ca-esp-stacks ${cell.scrapper ? 'is-scrapper' : ''}">${cell.stacks}</span>`;
            }
            if (state.espLayers.armor && cell.shred) {
              html += `<span class="ca-esp-shred-cell">${cell.shred}</span>`;
            }
          } else if (state.debugGrid !== 'off') {
            html += `<span class="ca-esp-dps">${state.debugGrid === 'full' ? `Р${cell.rank}/У${cell.upg}` : `${cell.conf}%`}</span>`;
          }
        }
        html += `</div>`;
      }

      if (!isIdle && showEsp) {
        const arrows = state.room === 'esp'
          ? ESP_ARROWS
          : ESP_ARROWS.filter((a) => a.id === 'std' || (a.isDodge && state.espLayers.dodge) || a.id === 'dryad');
        const defs = arrows.map((a) => (
          `<marker id="ca-arr-${a.id}-${targetSelector.replace(/\W/g, '')}" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">` +
          `<polygon points="0 0, 6 3, 0 6" fill="${a.color}"/></marker>`
        )).join('');
        const paths = arrows.map((a) => {
          if (a.isDodge && !state.espLayers.dodge) return '';
          const p1 = cellCoordsXY(a.from);
          const p2 = cellCoordsXY(a.to);
          const mx = (p1.x + p2.x) / 2;
          const my = (p1.y + p2.y) / 2 - (a.from[0] === a.to[0] ? 7 : 3);
          const mId = `ca-arr-${a.id}-${targetSelector.replace(/\W/g, '')}`;
          const pulseCls = state.espLayers.pulse ? 'ca-esp-pulse' : '';
          return `<path d="M ${p1.x} ${p1.y} Q ${mx} ${my} ${p2.x} ${p2.y}" fill="none" stroke="${a.color}" stroke-width="${Math.max(1.5, state.espWidth * 0.55)}" stroke-opacity="${state.espOpacity / 100}" marker-end="url(#${mId})" class="${pulseCls}"/>`;
        }).join('');
        html += `<svg class="ca-esp-svg" viewBox="0 0 100 100" preserveAspectRatio="none"><defs>${defs}</defs>${paths}</svg>`;
      }

      wrap.innerHTML = html;
    }

    function renderMiniReplayGrid(hiCells) {
      return COORDS.map((c) => {
        const cell = state.board[c];
        const hi = hiCells.includes(c) ? 'is-hi' : '';
        return `<div class="ca-mini-cell ${hi}">${cell ? `Р${cell.rank}` : '·'}</div>`;
      }).join('');
    }

    function renderShell() {
      const meta = stateMeta(state.appState);
      const isIdle = state.appState === 'idle';
      const activeRoom = ROOMS.find((r) => r.id === state.room) || ROOMS[0];
      const occupiedCount = Object.values(state.board).filter(Boolean).length;

      el.innerHTML = `
        <aside class="ca-rail" aria-label="Комнаты инструмента">
          <div class="ca-brand-mark">
            <span class="ca-brand-code">RR·ИИ</span>
            <span class="ca-brand-sub">КОНС·A</span>
          </div>
          <nav class="ca-rail-list">
            ${ROOMS.map((r) => `
              <button type="button" class="ca-rail-key ${state.room === r.id ? 'is-active' : ''}" data-room="${r.id}" title="${r.title}">
                <span class="ca-rail-num">${r.num}</span>
                <span class="ca-rail-led"></span>
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${r.icon}"/></svg>
                <span class="ca-rail-lbl">${r.label}</span>
              </button>
            `).join('')}
          </nav>
          <div class="ca-rail-foot">
            <button type="button" class="ca-rail-mini ${state.miniHud ? 'is-on' : ''}" data-act="toggle-minihud" title="Показать или скрыть плавающий Мини-HUD">
              <span class="ca-dot ${state.miniHud ? 'is-accent' : ''}"></span>
              <span>Мини</span>
              <span>HUD</span>
            </button>
          </div>
        </aside>

        <div class="ca-shell">
          <header class="ca-topbar">
            <div class="ca-top-left">
              <div class="ca-room-badge">
                <span class="ca-room-idx">${activeRoom.num}</span>
                <span class="ca-room-name">${activeRoom.title}</span>
              </div>
              <div class="ca-state-pill ${meta.cls}">
                <span class="ca-dot ${meta.dot}"></span>
                <span>${meta.text}</span>
              </div>
              <div class="ca-pipe-strip" title="Состояние конвейера">
                <span class="ca-pipe-node ${isIdle ? '' : 'is-ok'}"><span class="ca-dot ${isIdle ? '' : 'is-start'}"></span>Игра</span>
                <span class="ca-pipe-node ${isIdle ? '' : 'is-ok'}"><span class="ca-dot ${isIdle ? '' : 'is-start'}"></span>Захват</span>
                <span class="ca-pipe-node is-ok"><span class="ca-dot is-start"></span>Калибр.</span>
                <span class="ca-pipe-node ${isIdle ? '' : 'is-ok'}"><span class="ca-dot ${isIdle ? '' : 'is-start'}"></span>Обзор</span>
                <span class="ca-pipe-node ${isIdle ? '' : 'is-hot'}"><span class="ca-dot ${isIdle ? '' : 'is-accent'}"></span>ИИ</span>
              </div>
            </div>
            <div class="ca-top-right">
              <div class="ca-tel-chip"><span class="ca-tel-k">Волна</span><span class="ca-tel-v">${isIdle ? '—' : '4/5'}</span></div>
              <div class="ca-tel-chip"><span class="ca-tel-k">Мана</span><span class="ca-tel-v">${isIdle ? '—' : '1 480'}</span></div>
              <div class="ca-tel-chip"><span class="ca-tel-k">Поле</span><span class="ca-tel-v">${isIdle ? '—' : `${occupiedCount}/15`}</span></div>
              <div class="ca-tel-chip"><span class="ca-tel-k">Угроза</span><span class="ca-tel-v ${state.appState === 'danger' ? 'is-danger' : isIdle ? '' : 'is-ok'}">${isIdle ? '—' : (state.appState === 'danger' ? '88%' : '34%')}</span></div>
              <div class="ca-tel-chip"><span class="ca-tel-k">DPS</span><span class="ca-tel-v">${isIdle ? '—' : '542K'}</span></div>
              <button type="button" class="ca-key is-sm" data-act="goto-lab-win" title="Выбрать окно игры">Окно: WinRR.exe</button>
            </div>
          </header>

          <main class="ca-stage">
            ${renderBattleRoom(isIdle)}
            ${renderFarmRoom()}
            ${renderMatchesRoom()}
            ${renderLabRoom()}
            ${renderEspRoom()}
            ${renderSettingsRoom()}
          </main>
        </div>

        ${renderMiniHud(isIdle)}
        ${renderCellModal()}
      `;

      renderBoardCells('.ca-board-battle', true);
      renderBoardCells('.ca-board-esp', false);
      bindEvents();
    }

    function renderBattleRoom(isIdle) {
      const isAuto = state.appState === 'autopilot' || state.mergeMode === 'auto';
      const isDanger = state.appState === 'danger';
      const bannerClass = isDanger ? 'is-danger' : (isAuto ? 'is-autopilot' : '');
      const bannerText = isDanger
        ? 'КРИТИЧЕСКАЯ УГРОЗА: ПРОРЫВ НА ДОРОЖКЕ (88%) — СРОЧНОЕ СЛИЯНИЕ A2 → B2 И НАВЫК ГЕРОЯ'
        : 'АВТО-ПИЛОТ [F9] АКТИВЕН — ДЛЯ ЭКСТРЕННОЙ ОСТАНОВКИ НАЖМИТЕ [F10] ИЛИ [Esc]';

      return `
        <section class="ca-room ${state.room === 'battle' ? 'is-active' : ''}" data-room-panel="battle">
          <div class="ca-battle-grid">
            <div class="ca-module ca-arena-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title">
                  <span class="ca-dot ${isIdle ? '' : (isDanger ? 'is-stop' : 'is-start')}"></span>
                  <span>Арена Rush Royale · 3×5</span>
                  <span class="ca-mod-tag">${isIdle ? 'Нет потока' : '60 FPS · DXGI'}</span>
                </div>
                <div style="display:flex;align-items:center;gap:6px;">
                  <button type="button" class="ca-key is-sm ${state.espOn ? 'is-active' : ''}" data-act="toggle-esp">ESP: ${state.espOn ? 'вкл' : 'выкл'}</button>
                  <div class="ca-seg" title="Слой отладки на превью">
                    <button type="button" class="ca-seg-btn ${state.debugGrid === 'off' ? 'is-active' : ''}" data-dbg="off">Выкл</button>
                    <button type="button" class="ca-seg-btn ${state.debugGrid === 'compact' ? 'is-active' : ''}" data-dbg="compact">Кратко</button>
                    <button type="button" class="ca-seg-btn ${state.debugGrid === 'full' ? 'is-active' : ''}" data-dbg="full">Подробно</button>
                  </div>
                </div>
              </div>

              <div class="ca-banner-alert ${bannerClass}">
                <span>${bannerText}</span>
                <button type="button" class="ca-key is-sm is-stop" data-act="panic-stop">Стоп <span class="ca-kbd">F10 / Esc</span></button>
              </div>

              <div class="ca-arena-screen ${isDanger ? 'is-danger-frame' : ''}">
                <div class="ca-arena-toprow">
                  <div class="ca-opp-box">
                    <span>Соперник:</span>
                    <strong>Мана 620</strong>
                    <span>·</span>
                    <span>Снежинка 12 с</span>
                    <span>·</span>
                    <span>ОЗ врагов 1.4M</span>
                  </div>
                  <div class="ca-boss-bar">
                    <span style="color:var(--ca-muted);">Босс:</span>
                    <strong style="color:var(--ca-text);">Бедлам</strong>
                    <div class="ca-hp-track"><div class="ca-hp-fill" style="width:${isDanger ? '84%' : '62%'}"></div></div>
                    <span style="color:var(--ca-text);">482K ОЗ</span>
                    ${state.espOn && state.espLayers.armor ? `<span class="ca-armor-pill">Срез брони: -35%</span>` : ''}
                  </div>
                </div>

                <div class="ca-arena-stage">
                  <svg class="ca-track-svg" viewBox="0 0 600 320" preserveAspectRatio="none">
                    <path d="M 35 280 L 35 55 Q 35 30 60 30 L 540 30 Q 565 30 565 55 L 565 280" fill="none" stroke="#282520" stroke-width="26" stroke-linecap="round"/>
                    <path d="M 35 280 L 35 55 Q 35 30 60 30 L 540 30 Q 565 30 565 55 L 565 280" fill="none" stroke="#3A352E" stroke-width="2" stroke-dasharray="6 6"/>
                    <circle cx="35" cy="215" r="7" fill="#D63B3B"/>
                    <circle cx="35" cy="145" r="6" fill="#C54848"/>
                    <circle cx="52" cy="40" r="9" fill="#D99326" stroke="#141311" stroke-width="2"/>
                    <circle cx="145" cy="30" r="6" fill="#C54848"/>
                    <circle cx="265" cy="30" r="6" fill="#C54848"/>
                    ${isDanger ? `<circle cx="565" cy="210" r="9" fill="#D63B3B" stroke="#FFD2D2" stroke-width="2"/>` : ''}
                  </svg>
                  <div class="ca-board-wrap ca-board-battle"></div>
                </div>

                <div class="ca-arena-foot">
                  <div class="ca-mana-orb">
                    <div class="ca-mana-disc">М</div>
                    <div>
                      <div class="ca-mono" style="font-size:12px;font-weight:700;">1 480</div>
                      <div style="font-size:9px;color:var(--ca-muted);">Таймер 01:42</div>
                    </div>
                  </div>
                  <button type="button" class="ca-arena-act" data-act="summon">
                    ${state.espOn && state.espLayers.summon ? `<span class="ca-summon-badge">+3</span>` : ''}
                    <span>Призвать</span>
                    <span class="ca-mono" style="color:var(--ca-muted);">210</span>
                  </button>
                  <button type="button" class="ca-arena-act" data-act="hero">
                    <span>Герой: Тренер</span>
                    <span class="ca-mono" style="color:#47B881;">Готов</span>
                  </button>
                  <button type="button" class="ca-arena-act" data-act="spell">
                    <span>Заклинание</span>
                    <span class="ca-mono" style="color:var(--ca-pause);">9 с</span>
                  </button>
                </div>

                <div class="ca-idle-overlay ${isIdle ? 'is-visible' : ''}">
                  <div class="ca-idle-frame">
                    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 21h8M12 18v3"/></svg>
                  </div>
                  <div style="font-size:13px;font-weight:700;">Ожидание окна игры WinRR.exe</div>
                  <div style="font-size:11px;color:var(--ca-muted);max-width:340px;">Запустите матч в Rush Royale и нажмите «Старт», чтобы включить захват поля 3×5, расчёт DPS и советы ИИ.</div>
                  <div style="display:flex;gap:8px;">
                    <button type="button" class="ca-key is-start" data-act="start">Старт захвата</button>
                    <button type="button" class="ca-key" data-act="goto-lab-win">Выбрать окно</button>
                  </div>
                </div>
              </div>
            </div>

            <div class="ca-console-col">
              <div class="ca-module">
                <div class="ca-mod-head">
                  <div class="ca-mod-title">
                    <span class="ca-dot ${isIdle ? '' : 'is-accent'}"></span>
                    <span>Физический блок решения ИИ</span>
                  </div>
                  <span class="ca-mod-tag">${isIdle ? 'Ожидание' : 'Советник · Готов'}</span>
                </div>
                <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:7px;">
                  <div class="ca-ai-screen">
                    <div class="ca-move-hero">
                      <div class="ca-move-coord">${isIdle ? '—' : 'A2<span class="ca-arrow-txt">→</span>B2'}</div>
                      <div class="ca-rank-pill">${isIdle ? 'Р—' : 'Будущий ранг Р3'}</div>
                    </div>
                    <div class="ca-move-sub">${isIdle ? 'Тень ИИ: ожидание стабильного поля' : 'Культист Р2 + Культист Р2 → завершение левого крыла креста'}</div>
                    <div class="ca-vu-row">
                      <span style="font-size:10px;color:var(--ca-muted);">Уверенность</span>
                      <div class="ca-vu-bars">
                        ${Array.from({ length: 14 }, (_, i) => {
                          const on = !isIdle && i < (isDanger ? 13 : 12);
                          return `<span class="ca-vu-seg ${on ? (i >= 10 ? 'is-high' : 'is-on') : ''}"></span>`;
                        }).join('')}
                      </div>
                      <span class="ca-mono" style="font-size:11px;font-weight:700;">${isIdle ? '—' : (isDanger ? '96%' : '92%')}</span>
                    </div>
                    <div class="ca-reason-list">
                      ${isIdle ? `
                        <div style="color:var(--ca-muted);">+ Совет появится после стабилизации поля и маны</div>
                      ` : `
                        <div>+ Поднимает ДПС-ядро креста на линии B2–B4</div>
                        <div>+ Освобождает клетку A2 под следующий призыв</div>
                      `}
                    </div>
                    <div class="ca-alt-list">
                      <div class="ca-alt-item" data-act="alt-move" data-msg="Выбрана альтернатива: Дриада A1 → B3">
                        <span>Альт. 1: Дриада A1 → B3 (Р5)</span>
                        <span class="ca-mono">81%</span>
                      </div>
                      <div class="ca-alt-item" data-act="alt-move" data-msg="Выбрана альтернатива: Призвать пешку (F7)">
                        <span>Альт. 2: Призвать пешку (210 маны)</span>
                        <span class="ca-mono">69%</span>
                      </div>
                    </div>
                  </div>
                  <div class="ca-player-eval">
                    <span>Игрок: <strong>${isIdle ? 'ожидание хода…' : 'B1 → B2 (Меч)'}</strong></span>
                    <span class="ca-mono" style="color:${isIdle ? 'var(--ca-muted)' : '#47B881'};">${isIdle ? 'Совпад.: —' : 'Совпад.: Да (+0.4)'}</span>
                  </div>
                </div>
              </div>

              <div class="ca-module" style="flex:1 1 auto;">
                <div class="ca-mod-head">
                  <div class="ca-mod-title">
                    <span>Пульт управления</span>
                  </div>
                  <span class="ca-mod-tag">Клетка: ${state.selectedCell}</span>
                </div>
                <div class="ca-mod-body ca-deck-grid">
                  <div class="ca-btn-3">
                    <button type="button" class="ca-key is-start" data-act="start">Старт</button>
                    <button type="button" class="ca-key is-pause" data-act="pause">Пауза</button>
                    <button type="button" class="ca-key is-stop" data-act="stop">Стоп</button>
                  </div>

                  <div style="display:flex;flex-direction:column;gap:4px;">
                    <div style="display:flex;align-items:center;justify-content:space-between;font-size:10px;color:var(--ca-muted);">
                      <span>Режим слияния</span>
                      <span class="ca-mono">${state.mergeMode === 'auto' ? 'Авто [F9]' : state.mergeMode === 'semi' ? 'Кнопка [F8]' : 'Ручной'}</span>
                    </div>
                    <div class="ca-seg" style="width:100%;display:grid;grid-template-columns:repeat(3,1fr);">
                      <button type="button" class="ca-seg-btn ${state.mergeMode === 'manual' ? 'is-active' : ''}" data-merge="manual">Ручной</button>
                      <button type="button" class="ca-seg-btn ${state.mergeMode === 'semi' ? 'is-active' : ''}" data-merge="semi">По F8</button>
                      <button type="button" class="ca-seg-btn ${state.mergeMode === 'auto' ? 'is-active' : ''}" data-merge="auto">Авто F9</button>
                    </div>
                  </div>

                  <div style="display:flex;align-items:center;gap:6px;">
                    <span style="font-size:10px;color:var(--ca-muted);white-space:nowrap;">Колода:</span>
                    <select class="ca-select" style="flex:1;" data-bind="archetype">
                      ${['Авто', 'Культист (Кресты)', 'Танцовщица (Сетка)', 'Инквизитор (1/4/7/9)', 'Монах (Линии)', 'ДХ (Сумма 40)', 'Универсальная']
                        .map((a) => `<option value="${a}" ${state.archetype === a ? 'selected' : ''}>${a}</option>`).join('')}
                    </select>
                  </div>

                  <div class="ca-btn-2">
                    <button type="button" class="ca-key is-accent" data-act="merge-now">Слить <span class="ca-kbd">${state.hotkeys.merge}</span></button>
                    <button type="button" class="ca-key" data-act="summon">Призвать <span class="ca-kbd">${state.hotkeys.summon}</span></button>
                  </div>

                  <div class="ca-rockers-3">
                    ${renderRocker('autoSummon', 'Авто-призыв')}
                    ${renderRocker('autoHero', 'Авто-навык героя')}
                    ${renderRocker('autoSpell', 'Авто-заклинание')}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderFarmRoom() {
      const steps = ['Поиск матча', 'Ожидание поля', 'Ведение боя', 'Сбор и повтор'];
      return `
        <section class="ca-room ${state.room === 'farm' ? 'is-active' : ''}" data-room-panel="farm">
          <div class="ca-kpi-strip">
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Состояние</div><div class="ca-kpi-v" style="color:${state.farmEnabled ? '#47B881' : 'var(--ca-muted)'}">${state.farmEnabled ? 'Включён' : 'Выключен'}</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Сыграно матчей</div><div class="ca-kpi-v">${state.farmMatches} / ∞</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Режим</div><div class="ca-kpi-v" style="font-size:12px;">${state.farmMode}</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Время цикла</div><div class="ca-kpi-v">01:18:40</div></div>
          </div>

          <div class="ca-farm-grid">
            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span class="ca-dot ${state.farmEnabled ? 'is-start' : ''}"></span><span>Контроллер цикла авто-фарма</span></div>
                <span class="ca-mod-tag">Лимит: ${state.farmLimit}</span>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:10px;">
                <div style="display:flex;gap:8px;">
                  <button type="button" class="ca-key ${state.farmEnabled ? 'is-stop' : 'is-start'}" style="flex:1;" data-act="toggle-farm">
                    ${state.farmEnabled ? 'Остановить цикл фарма' : 'Запустить авто-фарм'}
                  </button>
                  <button type="button" class="ca-key" data-act="step-farm">Следующий шаг</button>
                </div>

                <div>
                  <div style="font-size:10px;color:var(--ca-muted);margin-bottom:5px;">Режим запуска боёв</div>
                  <div class="ca-btn-3">
                    ${['Кооп: Глава 6', 'Кооп: Бесконечный', 'PvP: Обычный бой'].map((m) => `
                      <button type="button" class="ca-key is-sm ${state.farmMode === m ? 'is-active' : ''}" data-farm-mode="${m}">${m}</button>
                    `).join('')}
                  </div>
                </div>

                <div>
                  <div style="font-size:10px;color:var(--ca-muted);margin-bottom:5px;">Лимит боёв в серии</div>
                  <div class="ca-seg" style="width:100%;display:grid;grid-template-columns:repeat(4,1fr);">
                    ${['∞ (без лимита)', '5 боёв', '10 боёв', '25 боёв'].map((l) => `
                      <button type="button" class="ca-seg-btn ${state.farmLimit === l ? 'is-active' : ''}" data-farm-limit="${l}">${l}</button>
                    `).join('')}
                  </div>
                </div>

                <div>
                  <div style="font-size:10px;color:var(--ca-muted);margin-bottom:5px;">Текущая фаза цикла</div>
                  <div class="ca-cycle-steps">
                    ${steps.map((s, i) => `<div class="ca-cycle-step ${state.farmCycleIdx === i ? 'is-active' : ''}">${i + 1}. ${s}</div>`).join('')}
                  </div>
                </div>
              </div>
            </div>

            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>Журнал цикла авто-фарма</span></div>
                <button type="button" class="ca-key is-sm" data-act="clear-farm-log">Очистить</button>
              </div>
              <div class="ca-mod-body">
                <div class="ca-log-list">
                  ${state.farmLog.length ? state.farmLog.map((r) => `
                    <div class="ca-log-row">
                      <span style="color:var(--ca-text);">${r.msg}</span>
                      <span style="color:var(--ca-muted);">${r.t}</span>
                    </div>
                  `).join('') : `<div style="color:var(--ca-muted);">Журнал цикла очищен.</div>`}
                </div>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderMatchesRoom() {
      const sel = REPLAY_ACTIONS.find((a) => a.id === state.selectedActionId) || REPLAY_ACTIONS[0];
      return `
        <section class="ca-room ${state.room === 'matches' ? 'is-active' : ''}" data-room-panel="matches">
          <div class="ca-matches-top">
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Длительность</div><div class="ca-kpi-v">04:38</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Состояний / Действ.</div><div class="ca-kpi-v">2780 / 48</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Слияния / Улучш.</div><div class="ca-kpi-v">31 / 9</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Способности</div><div class="ca-kpi-v">8</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Буфер / Очередь БД</div><div class="ca-kpi-v">30 с · 0</div></div>
            <div class="ca-kpi-tile"><div class="ca-kpi-k">Согласие / Ошибки</div><div class="ca-kpi-v">86% · 0</div></div>
          </div>

          <div class="ca-matches-body">
            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>Лента действий матча</span></div>
                <span class="ca-mod-tag">Запись: активна</span>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:5px;">
                ${REPLAY_ACTIONS.map((a) => `
                  <div class="ca-action-item ${sel.id === a.id ? 'is-selected' : ''}" data-action-id="${a.id}">
                    <div>
                      <div style="font-weight:600;color:var(--ca-text);">${a.title}</div>
                      <div class="ca-mono" style="font-size:9px;color:var(--ca-muted);">${a.time} · ${a.wave} · Оценка ${a.score}</div>
                    </div>
                    <span class="ca-mod-tag">${a.outcome}</span>
                  </div>
                `).join('')}
              </div>
            </div>

            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>Повтор «До / После» и обучение ИИ</span></div>
                <span class="ca-mod-tag">${sel.id}</span>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:8px;">
                <div class="ca-replay-pair">
                  <div class="ca-mini-board-box">
                    <div style="display:flex;justify-content:space-between;font-size:10px;color:var(--ca-muted);"><span>Кадр «До»</span><span class="ca-mono">${sel.time}</span></div>
                    <div class="ca-mini-grid">${renderMiniReplayGrid(sel.beforeHi)}</div>
                  </div>
                  <div class="ca-mini-board-box">
                    <div style="display:flex;justify-content:space-between;font-size:10px;color:var(--ca-muted);"><span>Кадр «После»</span><span class="ca-mono" style="color:var(--ca-accent);">${sel.resultCell}</span></div>
                    <div class="ca-mini-grid">${renderMiniReplayGrid(sel.afterHi)}</div>
                  </div>
                </div>

                <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;">
                  <div class="ca-kpi-tile"><div class="ca-kpi-k">Мана</div><div class="ca-kpi-v" style="font-size:12px;">${sel.mana}</div></div>
                  <div class="ca-kpi-tile"><div class="ca-kpi-k">Герой</div><div class="ca-kpi-v" style="font-size:12px;">${sel.hero}</div></div>
                  <div class="ca-kpi-tile"><div class="ca-kpi-k">Оценка хода</div><div class="ca-kpi-v" style="font-size:12px;color:#47B881;">${sel.score}</div></div>
                </div>

                <div class="ca-ai-screen" style="margin-top:auto;">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                    <div>
                      <div style="font-size:11px;font-weight:700;">Модель ИИ: ${state.aiTrainedMatches} матчей · ${state.aiTrainedMoves} ходов</div>
                      <div class="ca-mono" style="font-size:10px;color:var(--ca-muted);">Точность предсказания: ${state.aiTopAcc.toFixed(1)}% · Локальная SQLite</div>
                    </div>
                    <button type="button" class="ca-key is-accent" data-act="train-ai">Обучить ИИ по матчам</button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderLabRoom() {
      const q = AUTOLABEL_QUEUE[state.autolabelIdx % AUTOLABEL_QUEUE.length];
      const qUnit = PAWN_CATALOG[q.unit];
      return `
        <section class="ca-room ${state.room === 'lab' ? 'is-active' : ''}" data-room-panel="lab">
          <div class="ca-lab-grid">
            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>Окно игры (WinRR.exe) и датасет</span></div>
                <div style="display:flex;gap:4px;">
                  <button type="button" class="ca-key is-sm" data-act="snap-dataset">Снимок в датасет</button>
                  <button type="button" class="ca-key is-sm" data-act="raw-frame">Сырой кадр</button>
                </div>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:6px;">
                <table class="ca-table">
                  <thead><tr><th>Процесс</th><th>ID</th><th>Размер</th><th>Заголовок</th></tr></thead>
                  <tbody>
                    ${WINDOWS_LIST.map((w) => `
                      <tr class="${state.selectedWindowPid === w.pid ? 'is-picked' : ''}" data-win-pid="${w.pid}">
                        <td class="ca-mono">${w.proc}</td>
                        <td class="ca-mono">${w.pid}</td>
                        <td class="ca-mono">${w.size}</td>
                        <td>${w.title}</td>
                      </tr>
                    `).join('')}
                  </tbody>
                </table>
                <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-top:auto;">
                  <span style="font-size:10px;color:var(--ca-muted);">${state.scanStatus}</span>
                  <button type="button" class="ca-key is-sm" data-act="scan-assets">Сканер ассетов</button>
                </div>
              </div>
            </div>

            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>Диагностика FPS и таблица 15 клеток (A1–C5)</span></div>
                <span class="ca-mod-tag">Двойной клик — разметка</span>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:6px;">
                <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:4px;font-family:var(--ca-mono);font-size:9px;">
                  <div class="ca-kpi-tile" style="padding:4px 6px;"><div class="ca-kpi-k">Захват/Превью</div><div>60 / 30 FPS</div></div>
                  <div class="ca-kpi-tile" style="padding:4px 6px;"><div class="ca-kpi-k">Зрение/ИИ</div><div>24 / 12 FPS</div></div>
                  <div class="ca-kpi-tile" style="padding:4px 6px;"><div class="ca-kpi-k">Задержка/Дропы</div><div>14 мс · 0</div></div>
                  <div class="ca-kpi-tile" style="padding:4px 6px;"><div class="ca-kpi-k">Источник доски</div><div>Память</div></div>
                </div>
                <div style="flex:1 1 auto;min-height:0;overflow:auto;border:1px solid var(--ca-seam);border-radius:4px;">
                  <table class="ca-table">
                    <thead><tr><th>Клетка</th><th>Пешка</th><th>Ранг</th><th>Точн.</th><th>Метод</th></tr></thead>
                    <tbody>
                      ${COORDS.map((c) => {
                        const cell = state.board[c];
                        const uname = cell ? PAWN_CATALOG[cell.unit].name : 'Пусто';
                        return `
                          <tr data-lab-cell="${c}" title="Двойной клик для ручной разметки клетки ${c}">
                            <td class="ca-mono">${c}</td>
                            <td>${uname}</td>
                            <td class="ca-mono">${cell ? `Р${cell.rank}` : '—'}</td>
                            <td class="ca-mono">${cell ? `${cell.conf}%` : '—'}</td>
                            <td>${cell ? cell.method : '—'}</td>
                          </tr>
                        `;
                      }).join('')}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>Калибровка сетки 3×5 и профилей</span></div>
                <button type="button" class="ca-key is-sm is-accent" data-act="save-calib">Сохранить калибровку</button>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:7px;">
                <div style="display:flex;align-items:center;gap:6px;">
                  <span style="font-size:10px;color:var(--ca-muted);">Профиль:</span>
                  <select class="ca-select" style="flex:1;" data-bind="calibProfile">
                    ${['1920×1080 — Основной', '1280×720 — Оконный', '2560×1440 — Ультра'].map((p) => `<option value="${p}" ${state.calibProfile === p ? 'selected' : ''}>${p}</option>`).join('')}
                  </select>
                  <button type="button" class="ca-key is-sm" data-act="auto-viewport">Найти область</button>
                </div>
                <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:6px;">
                  <label style="font-size:10px;color:var(--ca-muted);">X <input type="number" class="ca-input ca-mono" style="width:100%;" value="${state.calibBoardX}" data-num="calibBoardX"></label>
                  <label style="font-size:10px;color:var(--ca-muted);">Y <input type="number" class="ca-input ca-mono" style="width:100%;" value="${state.calibBoardY}" data-num="calibBoardY"></label>
                  <label style="font-size:10px;color:var(--ca-muted);">Ширина <input type="number" class="ca-input ca-mono" style="width:100%;" value="${state.calibBoardW}" data-num="calibBoardW"></label>
                  <label style="font-size:10px;color:var(--ca-muted);">Высота <input type="number" class="ca-input ca-mono" style="width:100%;" value="${state.calibBoardH}" data-num="calibBoardH"></label>
                </div>
                <div class="ca-mono" style="font-size:10px;color:var(--ca-muted);">Зоны: Поле 3×5 · Мана · Волна · Герой · Дорожка врагов — Размер ОК</div>
              </div>
            </div>

            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>Офлайн-авторазметка записей</span></div>
                <span class="ca-mod-tag">Принято: ${state.autolabelApproved}</span>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:8px;">
                <div style="display:flex;align-items:center;gap:10px;background:var(--ca-well);border:1px solid var(--ca-seam);border-radius:4px;padding:7px 9px;">
                  <div style="width:40px;height:40px;background:var(--ca-module);border:1px solid var(--ca-seam-hi);border-radius:4px;display:flex;align-items:center;justify-content:center;">
                    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="${qUnit.color}" stroke-width="2">${qUnit.svg}</svg>
                  </div>
                  <div style="flex:1;">
                    <div style="font-size:11px;font-weight:700;">Клетка ${q.cell} · ${qUnit.name} · Р${q.rank}</div>
                    <div class="ca-mono" style="font-size:10px;color:var(--ca-muted);">Точность пешки: ${q.uConf}% · Точность ранга: ${q.rConf}%</div>
                  </div>
                </div>
                <div class="ca-btn-3">
                  <button type="button" class="ca-key is-sm is-start" data-act="al-accept">Подтвердить <span class="ca-kbd">Enter</span></button>
                  <button type="button" class="ca-key is-sm is-stop" data-act="al-reject">Отклонить <span class="ca-kbd">Del</span></button>
                  <button type="button" class="ca-key is-sm is-accent" data-act="al-95">Принять ≥ 95%</button>
                </div>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderEspRoom() {
      return `
        <section class="ca-room ${state.room === 'esp' ? 'is-active' : ''}" data-room-panel="esp">
          <div class="ca-esp-grid">
            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span class="ca-dot is-accent"></span><span>Предпросмотр тактического оверлея ESP</span></div>
                <span class="ca-mod-tag">5 типов стрелок · 8 слоёв</span>
              </div>
              <div class="ca-arena-screen">
                <div class="ca-arena-toprow">
                  <div class="ca-opp-box"><span>Слой наложений:</span><strong>Активен поверх WinRR.exe</strong></div>
                  ${state.espLayers.armor ? `<span class="ca-armor-pill">Срез брони босса: -35%</span>` : `<span class="ca-mod-tag">Срез брони скрыт</span>`}
                </div>
                <div class="ca-arena-stage">
                  <div class="ca-board-wrap ca-board-esp" style="width:min(90%, 470px);"></div>
                </div>
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                  <div class="ca-mana-orb">
                    <div class="ca-mana-disc">М</div>
                    <span class="ca-mono" style="font-size:11px;font-weight:700;">1 480 маны</span>
                  </div>
                  <div class="ca-arena-act" style="pointer-events:none;">
                    ${state.espLayers.summon ? `<span class="ca-summon-badge">+3</span>` : ''}
                    <span>Кнопка призыва · 210 маны</span>
                  </div>
                </div>
              </div>
            </div>

            <div class="ca-module">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>8 слоёв и 5 типов стрелок</span></div>
                <button type="button" class="ca-key is-sm ${state.espOn ? 'is-accent' : ''}" data-act="toggle-esp">ESP: ${state.espOn ? 'вкл' : 'выкл'}</button>
              </div>
              <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:5px;">
                ${ESP_LAYERS.map((l) => renderEspRocker(l.key, l.label)).join('')}
                <div style="margin-top:4px;padding-top:6px;border-top:1px solid var(--ca-seam);display:flex;flex-direction:column;gap:4px;">
                  <div style="font-size:10px;color:var(--ca-muted);">Легенда 5 типов стрелок слияния</div>
                  ${ESP_ARROWS.filter((a) => !a.isDodge).map((a) => `
                    <div class="ca-legend-row">
                      <div style="display:flex;align-items:center;gap:6px;">
                        <span class="ca-swatch" style="background:${a.color};"></span>
                        <strong>${a.type}</strong>
                      </div>
                      <span style="color:var(--ca-muted);">${a.from} → ${a.to} · ${a.note}</span>
                    </div>
                  `).join('')}
                </div>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderSettingsRoom() {
      const tabs = [
        { id: 'appearance', label: 'Внешний вид' },
        { id: 'buttons', label: 'Кнопки' },
        { id: 'hotkeys', label: 'Горячие клавиши' },
        { id: 'esp', label: 'Оверлей (ESP)' },
        { id: 'capture', label: 'Захват и доска' },
        { id: 'other', label: 'Прочее' }
      ];
      return `
        <section class="ca-room ${state.room === 'settings' ? 'is-active' : ''}" data-room-panel="settings">
          <div class="ca-settings-wrap">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div class="ca-seg">
                ${tabs.map((t) => `<button type="button" class="ca-seg-btn ${state.settingsTab === t.id ? 'is-active' : ''}" data-stab="${t.id}">${t.label}</button>`).join('')}
              </div>
              <button type="button" class="ca-key is-sm" data-act="toggle-minihud">${state.miniHud ? 'Скрыть Мини-HUD' : 'Показать Мини-HUD'}</button>
            </div>

            <div class="ca-module" style="flex:1 1 auto;">
              <div class="ca-mod-head">
                <div class="ca-mod-title"><span>${tabs.find((t) => t.id === state.settingsTab)?.label || ''}</span></div>
                <span class="ca-mod-tag">Сохраняется автоматически</span>
              </div>
              <div class="ca-mod-body">
                ${renderSettingsTabBody()}
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderSettingsTabBody() {
      if (state.settingsTab === 'appearance') {
        const presets = [
          { name: 'Вермилион (14°)', hue: 14 },
          { name: 'Янтарь (36°)', hue: 36 },
          { name: 'Изумруд (148°)', hue: 148 },
          { name: 'Кобальт (215°)', hue: 215 },
          { name: 'Рубин (354°)', hue: 354 }
        ];
        return `
          <div class="ca-settings-grid">
            <div>
              <div style="font-size:11px;font-weight:700;margin-bottom:6px;">Пресеты акцента (фиксированная семантика Старт/Пауза/Стоп сохраняется)</div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px;">
                ${presets.map((p) => `<button type="button" class="ca-key is-sm ${state.hue === p.hue ? 'is-accent' : ''}" data-preset-hue="${p.hue}">${p.name}</button>`).join('')}
              </div>
              <div class="ca-form-row"><span>Оттенок акцента</span><div style="display:flex;align-items:center;gap:8px;"><input type="range" class="ca-range" min="0" max="360" value="${state.hue}" data-slider="hue"><span class="ca-mono">${state.hue}°</span></div></div>
              <div class="ca-form-row"><span>Насыщенность</span><div style="display:flex;align-items:center;gap:8px;"><input type="range" class="ca-range" min="35" max="100" value="${state.sat}" data-slider="sat"><span class="ca-mono">${state.sat}%</span></div></div>
              <div class="ca-form-row"><span>Яркость акцента</span><div style="display:flex;align-items:center;gap:8px;"><input type="range" class="ca-range" min="40" max="68" value="${state.lum}" data-slider="lum"><span class="ca-mono">${state.lum}%</span></div></div>
            </div>
            <div>
              <div class="ca-form-row"><span>Масштаб (80–140%)</span><div style="display:flex;align-items:center;gap:8px;"><input type="range" class="ca-range" min="80" max="140" step="5" value="${Math.round(state.scale * 100)}" data-slider="scale"><span class="ca-mono">${Math.round(state.scale * 100)}%</span></div></div>
              <div class="ca-form-row"><span>Плотность интерфейса</span>
                <div class="ca-seg">
                  <button type="button" class="ca-seg-btn ${!state.compact ? 'is-active' : ''}" data-density="normal">Обычная</button>
                  <button type="button" class="ca-seg-btn ${state.compact ? 'is-active' : ''}" data-density="compact">Компактная</button>
                </div>
              </div>
              <div style="margin-top:8px;display:flex;flex-direction:column;gap:5px;">
                ${renderRocker('bgGrid', 'Опциональная сетка фона (выкл. по умолч.)')}
                ${renderRocker('miniHud', 'Плавающий Мини-HUD поверх окна')}
              </div>
              <div style="margin-top:10px;"><button type="button" class="ca-key is-sm" data-act="reset-theme">Сбросить оформление</button></div>
            </div>
          </div>
        `;
      }
      if (state.settingsTab === 'buttons') {
        const items = [
          ['dataset', 'Датасет (снимок кадра)'],
          ['calib', 'Калибровка поля'],
          ['debug', 'Слой отладки (Выкл / Кратко / Подробно)'],
          ['raw', 'Сырой кадр'],
          ['replay', 'Повторы матчей'],
          ['scan', 'Сканер ассетов']
        ];
        return `
          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;gap:6px;">
              <button type="button" class="ca-key is-sm" data-vis-preset="min">Минимум</button>
              <button type="button" class="ca-key is-sm" data-vis-preset="std">Стандарт</button>
              <button type="button" class="ca-key is-sm" data-vis-preset="all">Всё видно</button>
            </div>
            <div class="ca-settings-grid">
              ${items.map(([k, lbl]) => renderHiddenRocker(k, lbl)).join('')}
            </div>
          </div>
        `;
      }
      if (state.settingsTab === 'hotkeys') {
        const keys = [
          ['autopilot', 'Авто-пилот'],
          ['merge', 'Одиночное слияние'],
          ['summon', 'Одиночный призыв'],
          ['panic', 'Экстренный стоп'],
          ['esp', 'Скрыть/показать ESP']
        ];
        return `
          <div style="max-width:520px;">
            ${keys.map(([k, lbl]) => `
              <div class="ca-form-row">
                <span>${lbl}</span>
                <input type="text" class="ca-input ca-mono" style="width:130px;text-align:center;" value="${state.hotkeys[k]}" data-hotkey="${k}">
              </div>
            `).join('')}
          </div>
        `;
      }
      if (state.settingsTab === 'esp') {
        return `
          <div class="ca-settings-grid">
            <div style="display:flex;flex-direction:column;gap:5px;">
              ${ESP_LAYERS.map((l) => renderEspRocker(l.key, l.label)).join('')}
            </div>
            <div>
              <div class="ca-form-row"><span>Толщина линий</span><div style="display:flex;align-items:center;gap:8px;"><input type="range" class="ca-range" min="1" max="8" value="${state.espWidth}" data-slider="espWidth"><span class="ca-mono">${state.espWidth} пикс.</span></div></div>
              <div class="ca-form-row"><span>Прозрачность</span><div style="display:flex;align-items:center;gap:8px;"><input type="range" class="ca-range" min="20" max="100" value="${state.espOpacity}" data-slider="espOpacity"><span class="ca-mono">${state.espOpacity}%</span></div></div>
            </div>
          </div>
        `;
      }
      if (state.settingsTab === 'capture') {
        return `
          <div class="ca-settings-grid">
            <div>
              <div class="ca-form-row"><span>Метод захвата</span>
                <select class="ca-select" data-bind="captureMethod">
                  ${['Авто (рекомендуется)', 'DXGI (макс. FPS)', 'PrintWindow (для трансляций)'].map((v) => `<option value="${v}" ${state.captureMethod === v ? 'selected' : ''}>${v}</option>`).join('')}
                </select>
              </div>
              <div class="ca-form-row"><span>Источник доски</span>
                <select class="ca-select" data-bind="boardSource">
                  ${['Память игры (WinRR.exe)', 'Авто (приоритет памяти)', 'Компьютерное зрение'].map((v) => `<option value="${v}" ${state.boardSource === v ? 'selected' : ''}>${v}</option>`).join('')}
                </select>
              </div>
              <div class="ca-form-row"><span>Классификатор пешек</span>
                <select class="ca-select" data-bind="classifier">
                  ${['Быстрая нейросеть', 'Точная нейросеть'].map((v) => `<option value="${v}" ${state.classifier === v ? 'selected' : ''}>${v}</option>`).join('')}
                </select>
              </div>
            </div>
            <div>
              <div style="font-size:11px;font-weight:700;margin-bottom:4px;">Telegram-бот (удалённый контроль)</div>
              <div class="ca-form-row"><span>Токен бота</span><input type="text" class="ca-input ca-mono" style="width:170px;" value="${state.tgToken}" data-text="tgToken"></div>
              <div class="ca-form-row"><span>ID чата</span><input type="text" class="ca-input ca-mono" style="width:170px;" value="${state.tgChatId}" data-text="tgChatId"></div>
              <div class="ca-form-row"><span>Прокси</span><input type="text" class="ca-input ca-mono" style="width:170px;" placeholder="127.0.0.1:7890" value="${state.tgProxy}" data-text="tgProxy"></div>
              <div style="display:flex;flex-direction:column;gap:4px;margin-top:6px;">
                ${renderRocker('tgMatchAlerts', 'Уведомления о матчах')}
                ${renderRocker('tgSmartAlerts', 'Умные оповещения (зависание, падение FPS)')}
              </div>
              <div style="margin-top:6px;"><button type="button" class="ca-key is-sm is-accent" data-act="tg-test">Проверить связь Telegram</button></div>
            </div>
          </div>
        `;
      }
      return `
        <div class="ca-settings-grid">
          <div>
            <div style="font-size:11px;font-weight:700;margin-bottom:6px;">Повторы и буфер</div>
            ${renderRocker('replayBufferOn', 'Записывать видеоклипы действий (буфер 30 с)')}
            <div class="ca-form-row"><span>Глубина буфера</span><span class="ca-mono">${state.replaySec} с</span></div>
          </div>
          <div>
            <div style="font-size:11px;font-weight:700;margin-bottom:6px;">Служебные пути и сброс</div>
            <div class="ca-form-row"><span>Логи</span><button type="button" class="ca-key is-sm" data-act="open-path" data-msg="Открыта папка логов: ./logs">./logs</button></div>
            <div class="ca-form-row"><span>Датасет</span><button type="button" class="ca-key is-sm" data-act="open-path" data-msg="Открыта папка датасета: ./dataset">./dataset</button></div>
            <div class="ca-form-row"><span>Конфиг</span><button type="button" class="ca-key is-sm" data-act="open-path" data-msg="Открыт файл конфигурации: ./config.json">./config.json</button></div>
            <div style="margin-top:8px;"><button type="button" class="ca-key is-sm is-stop" data-act="reset-all">Сбросить все настройки</button></div>
          </div>
        </div>
      `;
    }

    function renderRocker(prop, label) {
      const on = !!state[prop];
      return `
        <div class="ca-rocker-row" data-rocker="${prop}">
          <span class="ca-rocker-lbl"><span class="ca-dot ${on ? 'is-accent' : ''}"></span><span>${label}</span></span>
          <div class="ca-rocker ${on ? 'is-on' : ''}"><div class="ca-rocker-knob"></div></div>
        </div>
      `;
    }

    function renderEspRocker(key, label) {
      const on = !!state.espLayers[key];
      return `
        <div class="ca-rocker-row" data-esp-layer="${key}">
          <span class="ca-rocker-lbl"><span class="ca-dot ${on ? 'is-accent' : ''}"></span><span>${label}</span></span>
          <div class="ca-rocker ${on ? 'is-on' : ''}"><div class="ca-rocker-knob"></div></div>
        </div>
      `;
    }

    function renderHiddenRocker(key, label) {
      const on = !!state.hiddenButtons[key];
      return `
        <div class="ca-rocker-row" data-hidden-btn="${key}">
          <span class="ca-rocker-lbl"><span class="ca-dot ${on ? 'is-accent' : ''}"></span><span>${label}</span></span>
          <div class="ca-rocker ${on ? 'is-on' : ''}"><div class="ca-rocker-knob"></div></div>
        </div>
      `;
    }

    function renderMiniHud(isIdle) {
      return `
        <div class="ca-minihud ${state.miniHud ? 'is-visible' : ''}">
          <span class="ca-dot ${state.appState === 'danger' ? 'is-stop' : isIdle ? '' : 'is-start'}"></span>
          <span class="ca-minihud-item"><span>В:</span> ${isIdle ? '—' : '4/5'}</span>
          <span class="ca-minihud-item"><span>Угр:</span> ${isIdle ? '—' : (state.appState === 'danger' ? '88%' : '34%')}</span>
          <span class="ca-minihud-item"><span>DPS:</span> ${isIdle ? '—' : '542K'}</span>
          <span class="ca-minihud-item"><span>Ход:</span> ${isIdle ? '—' : 'A2 → B2'}</span>
          <span class="ca-minihud-item"><span>Фарм:</span> ${state.farmEnabled ? 'вкл' : 'выкл'}</span>
          <button type="button" class="ca-key is-sm" data-act="close-minihud" title="Скрыть Мини-HUD">×</button>
        </div>
      `;
    }

    function renderCellModal() {
      if (!state.modalCell) return `<div class="ca-modal-back"></div>`;
      const cur = state.board[state.modalCell];
      const curUnit = cur ? cur.unit : 'cultist';
      const curRank = cur ? cur.rank : 1;
      return `
        <div class="ca-modal-back is-open">
          <div class="ca-modal">
            <div class="ca-mod-head">
              <div class="ca-mod-title"><span>Разметка пешки — клетка ${state.modalCell}</span></div>
              <button type="button" class="ca-key is-sm" data-act="modal-close">×</button>
            </div>
            <div class="ca-mod-body" style="display:flex;flex-direction:column;gap:8px;">
              <div style="font-size:11px;color:var(--ca-muted);">Укажите пешку и ранг для клетки ${state.modalCell}:</div>
              <div class="ca-form-row">
                <span>Пешка</span>
                <select class="ca-select" id="ca-modal-unit">
                  ${Object.entries(PAWN_CATALOG).map(([k, v]) => `<option value="${k}" ${curUnit === k ? 'selected' : ''}>${v.name}</option>`).join('')}
                </select>
              </div>
              <div class="ca-form-row">
                <span>Ранг (Р1–Р7)</span>
                <select class="ca-select ca-mono" id="ca-modal-rank">
                  ${[1, 2, 3, 4, 5, 6, 7].map((r) => `<option value="${r}" ${curRank === r ? 'selected' : ''}>Р${r}</option>`).join('')}
                </select>
              </div>
              <div style="display:flex;justify-content:flex-end;gap:6px;margin-top:4px;">
                <button type="button" class="ca-key is-sm" data-act="modal-close">Отмена</button>
                <button type="button" class="ca-key is-sm is-accent" data-act="modal-save">Сохранить шаблон</button>
              </div>
            </div>
          </div>
        </div>
      `;
    }

    function bindEvents() {
      el.querySelectorAll('[data-room]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.room = btn.getAttribute('data-room');
          renderShell();
        });
      });

      el.querySelectorAll('[data-dbg]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.debugGrid = btn.getAttribute('data-dbg');
          renderShell();
        });
      });

      el.querySelectorAll('[data-merge]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.mergeMode = btn.getAttribute('data-merge');
          if (state.mergeMode === 'auto') state.appState = 'autopilot';
          else if (state.appState === 'autopilot') state.appState = 'live';
          renderShell();
          notify(`Режим слияния: ${state.mergeMode === 'auto' ? 'Авто-пилот [F9]' : state.mergeMode === 'semi' ? 'По кнопке [F8]' : 'Ручной'}`);
        });
      });

      el.querySelectorAll('[data-cell]').forEach((cellEl) => {
        cellEl.addEventListener('click', () => {
          state.selectedCell = cellEl.getAttribute('data-cell');
          renderShell();
        });
        cellEl.addEventListener('dblclick', () => {
          state.modalCell = cellEl.getAttribute('data-cell');
          renderShell();
        });
      });

      el.querySelectorAll('[data-lab-cell]').forEach((row) => {
        row.addEventListener('dblclick', () => {
          state.modalCell = row.getAttribute('data-lab-cell');
          renderShell();
        });
      });

      el.querySelectorAll('[data-rocker]').forEach((r) => {
        r.addEventListener('click', () => {
          const prop = r.getAttribute('data-rocker');
          state[prop] = !state[prop];
          applyCssVars();
          renderShell();
        });
      });

      el.querySelectorAll('[data-esp-layer]').forEach((r) => {
        r.addEventListener('click', () => {
          const key = r.getAttribute('data-esp-layer');
          state.espLayers[key] = !state.espLayers[key];
          renderShell();
        });
      });

      el.querySelectorAll('[data-hidden-btn]').forEach((r) => {
        r.addEventListener('click', () => {
          const key = r.getAttribute('data-hidden-btn');
          state.hiddenButtons[key] = !state.hiddenButtons[key];
          renderShell();
        });
      });

      el.querySelectorAll('[data-stab]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.settingsTab = btn.getAttribute('data-stab');
          renderShell();
        });
      });

      el.querySelectorAll('[data-action-id]').forEach((row) => {
        row.addEventListener('click', () => {
          state.selectedActionId = row.getAttribute('data-action-id');
          renderShell();
        });
      });

      el.querySelectorAll('[data-win-pid]').forEach((row) => {
        row.addEventListener('click', () => {
          state.selectedWindowPid = row.getAttribute('data-win-pid');
          renderShell();
          notify(`Окно привязано (ID: ${state.selectedWindowPid})`);
        });
      });

      el.querySelectorAll('[data-farm-mode]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.farmMode = btn.getAttribute('data-farm-mode');
          renderShell();
        });
      });

      el.querySelectorAll('[data-farm-limit]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.farmLimit = btn.getAttribute('data-farm-limit');
          renderShell();
        });
      });

      el.querySelectorAll('[data-preset-hue]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.hue = Number(btn.getAttribute('data-preset-hue'));
          applyCssVars();
          renderShell();
        });
      });

      el.querySelectorAll('[data-density]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.compact = btn.getAttribute('data-density') === 'compact';
          applyCssVars();
          renderShell();
        });
      });

      el.querySelectorAll('[data-vis-preset]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const p = btn.getAttribute('data-vis-preset');
          const keys = Object.keys(state.hiddenButtons);
          keys.forEach((k) => {
            if (p === 'min') state.hiddenButtons[k] = false;
            else if (p === 'all') state.hiddenButtons[k] = true;
            else state.hiddenButtons[k] = k === 'dataset' || k === 'calib' || k === 'debug';
          });
          renderShell();
        });
      });

      el.querySelectorAll('[data-bind]').forEach((sel) => {
        sel.addEventListener('change', () => {
          state[sel.getAttribute('data-bind')] = sel.value;
          notify(`Сохранено: ${sel.value}`);
        });
      });

      el.querySelectorAll('[data-slider]').forEach((inp) => {
        inp.addEventListener('input', () => {
          const k = inp.getAttribute('data-slider');
          const v = Number(inp.value);
          if (k === 'scale') state.scale = v / 100;
          else state[k] = v;
          applyCssVars();
          const readout = inp.parentElement.querySelector('.ca-mono');
          if (readout) {
            readout.textContent = k === 'hue' ? `${v}°` : k === 'espWidth' ? `${v} пикс.` : `${v}%`;
          }
          if (k === 'espWidth' || k === 'espOpacity') {
            renderBoardCells('.ca-board-battle', true);
            renderBoardCells('.ca-board-esp', false);
          }
        });
      });

      el.querySelectorAll('[data-hotkey]').forEach((inp) => {
        inp.addEventListener('change', () => {
          state.hotkeys[inp.getAttribute('data-hotkey')] = inp.value;
          notify(`Клавиша обновлена: ${inp.value}`);
        });
      });

      el.querySelectorAll('[data-text]').forEach((inp) => {
        inp.addEventListener('change', () => {
          state[inp.getAttribute('data-text')] = inp.value;
        });
      });

      el.querySelectorAll('[data-num]').forEach((inp) => {
        inp.addEventListener('change', () => {
          state[inp.getAttribute('data-num')] = Number(inp.value) || 0;
        });
      });

      const actMap = {
        'toggle-minihud': () => { state.miniHud = !state.miniHud; renderShell(); },
        'close-minihud': () => { state.miniHud = false; renderShell(); },
        'toggle-esp': () => { state.espOn = !state.espOn; renderShell(); },
        'goto-lab-win': () => { state.room = 'lab'; renderShell(); },
        'start': () => { state.appState = 'live'; renderShell(); notify('Захват и анализ запущены'); },
        'pause': () => { notify('Ассистент поставлен на паузу'); },
        'stop': () => { state.appState = 'idle'; state.mergeMode = 'semi'; renderShell(); notify('Захват остановлен'); },
        'panic-stop': () => { state.appState = 'live'; state.mergeMode = 'semi'; renderShell(); notify('Экстренный стоп выполнен (Esc / F10)'); },
        'merge-now': () => { notify('Выполнено слияние: Культист A2 → B2 (Р3)'); },
        'summon': () => { notify('Призвана пешка на свободную клетку B5'); },
        'hero': () => { notify('Способность героя применена'); },
        'spell': () => { notify('Боевое заклинание ещё перезаряжается'); },
        'toggle-farm': () => {
          state.farmEnabled = !state.farmEnabled;
          state.farmLog.unshift({ t: 'сейчас', msg: state.farmEnabled ? `Цикл запущен (${state.farmMode})` : 'Цикл остановлен пользователем' });
          renderShell();
        },
        'step-farm': () => {
          state.farmCycleIdx = (state.farmCycleIdx + 1) % 4;
          if (state.farmCycleIdx === 0) state.farmMatches += 1;
          renderShell();
        },
        'clear-farm-log': () => { state.farmLog = []; renderShell(); },
        'train-ai': () => {
          state.aiTrainedMatches += 1;
          state.aiTrainedMoves += 48;
          state.aiTopAcc = Math.min(96.4, state.aiTopAcc + 0.3);
          renderShell();
          notify(`Обучение завершено: точность ${state.aiTopAcc.toFixed(1)}%`);
        },
        'snap-dataset': () => { notify('Снимок кадра и 15 клеток сохранён в датасет'); },
        'raw-frame': () => { notify('Сырой кадр сохранён: debug/raw_capture.png'); },
        'scan-assets': () => { state.scanStatus = 'Сканирование завершено: сопоставлено 64 пешки.'; renderShell(); notify(state.scanStatus); },
        'save-calib': () => { notify(`Калибровка сохранена (${state.calibProfile})`); },
        'auto-viewport': () => { state.calibBoardX = 412; state.calibBoardY = 298; state.calibBoardW = 610; state.calibBoardH = 378; renderShell(); notify('Область игры определена автоматически'); },
        'al-accept': () => { state.autolabelApproved += 1; state.autolabelIdx += 1; renderShell(); notify('Разметка клетки подтверждена'); },
        'al-reject': () => { state.autolabelIdx += 1; renderShell(); notify('Снимок отклонён'); },
        'al-95': () => { state.autolabelApproved += 3; state.autolabelIdx += 3; renderShell(); notify('Приняты все снимки с точностью ≥ 95%'); },
        'tg-test': () => { notify(`Telegram: подключён · ID чата: ${state.tgChatId}`); },
        'reset-theme': () => { state.hue = 14; state.sat = 100; state.lum = 55; state.scale = 1; state.compact = false; state.bgGrid = false; applyCssVars(); renderShell(); notify('Оформление сброшено'); },
        'reset-all': () => { state.hue = 14; state.scale = 1; state.compact = false; applyCssVars(); renderShell(); notify('Настройки возвращены к исходным'); },
        'modal-close': () => { state.modalCell = null; renderShell(); },
        'modal-save': () => {
          const u = el.querySelector('#ca-modal-unit')?.value || 'cultist';
          const r = Number(el.querySelector('#ca-modal-rank')?.value || 1);
          state.board[state.modalCell] = { unit: u, rank: r, upg: 3, conf: 100, dps: `${r * 24}K`, method: 'Ручная' };
          const savedCell = state.modalCell;
          state.modalCell = null;
          renderShell();
          notify(`Клетка ${savedCell} размечена: ${PAWN_CATALOG[u].name} Р${r}`);
        }
      };

      el.querySelectorAll('[data-act]').forEach((node) => {
        node.addEventListener('click', () => {
          const act = node.getAttribute('data-act');
          if (act === 'alt-move' || act === 'open-path') {
            notify(node.getAttribute('data-msg') || 'Готово');
            return;
          }
          if (actMap[act]) actMap[act]();
        });
      });
    }

    applyCssVars();
    renderShell();

    return {
      setState(stateKey) {
        if (!['live', 'idle', 'autopilot', 'danger'].includes(stateKey)) return;
        state.appState = stateKey;
        if (stateKey === 'autopilot') state.mergeMode = 'auto';
        else if (state.mergeMode === 'auto') state.mergeMode = 'semi';
        renderShell();
      },
      setAccentHue(deg) {
        const num = Number(deg);
        if (!Number.isFinite(num)) return;
        state.hue = ((num % 360) + 360) % 360;
        applyCssVars();
        if (state.room === 'settings' && state.settingsTab === 'appearance') {
          renderShell();
        }
      },
      destroy() {
        rootEl.innerHTML = '';
      }
    };
  }
};
