import { useState } from "react";
import {
  Camera,
  Check,
  Cpu,
  Grid3X3,
  Image,
  Monitor,
  ScanSearch,
  Sparkles,
  Trash2,
} from "lucide-react";
import { DcDropdown } from "@/components/deadcode/DcDropdown";
import { SegmentedControl, type SegmentedOption } from "@/components/ui/SegmentedControl";
import { Slider } from "@/components/ui/Slider";
import {
  COORDS,
  UNIT_META,
  type UnitKind,
} from "@/data/mockGameData";
import { cn } from "@/lib/utils";
import type { AssistantStore } from "@/state/useAssistantState";

type ToolsSubTab = "capture" | "dataset" | "pipeline";

const SUB_TABS: SegmentedOption<ToolsSubTab>[] = [
  { value: "capture", label: "Захват и калибровка", icon: <Grid3X3 /> },
  { value: "dataset", label: "Датасет и авторазметка", icon: <ScanSearch /> },
  { value: "pipeline", label: "Диагностика пайплайна", icon: <Cpu /> },
];

export function ToolsRoom({ store }: { store: AssistantStore }) {
  const [subTab, setSubTab] = useState<ToolsSubTab>("capture");
  const [manualCoord, setManualCoord] = useState("B2");
  const [manualUnit, setManualUnit] = useState<UnitKind>("cultist");
  const [manualRank, setManualRank] = useState(4);

  const pendingItems = store.autoLabelQueue.filter((i) => i.status === "pending");

  return (
    <div className="mx-auto flex h-full w-full max-w-6xl flex-col gap-3 overflow-y-auto pr-1">
      {/* Header + Subview Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] px-4 py-3">
        <div>
          <h1 className="font-display text-base font-semibold text-[var(--p-ink-100)]">
            Инженерная мастерская и диагностика
          </h1>
          <p className="text-xs text-[var(--p-ink-300)]">
            Все инструменты калибровки, разметки датасета и отладки вынесены с главного боевого экрана
          </p>
        </div>

        <SegmentedControl
          ariaLabel="Разделы инструментов"
          options={SUB_TABS}
          value={subTab}
          onChange={setSubTab}
        />
      </div>

      {subTab === "capture" ? (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
          {/* Window Picker + Resolution Profiles */}
          <div className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <Monitor className="size-4 shrink-0 text-[var(--primary)]" />
                <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                  Окно игры и профиль
                </h2>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <button
                  type="button"
                  onClick={store.refreshWindows}
                  className="h-7 shrink-0 cursor-pointer rounded-[var(--radius-control)] border border-[var(--dc-border-strong)] bg-[var(--dc-well)] px-2 text-[11px] font-medium text-[var(--dc-ink-200)] hover:text-[var(--dc-ink-100)]"
                >
                  Обновить
                </button>
                {store.isDesktop ? (
                  <button
                    type="button"
                    onClick={store.autoBindWindow}
                    className="h-7 shrink-0 cursor-pointer rounded-[var(--radius-control)] border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2 text-[11px] font-medium text-[var(--dc-accent)]"
                  >
                    Автопоиск WinRR
                  </button>
                ) : null}
              </div>
            </div>

            <div className="flex max-h-[210px] flex-col gap-1.5 overflow-y-auto pr-1">
              {store.availableWindows.length === 0 ? (
                <div className="rounded-[var(--radius-control)] border border-dashed border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 py-4 text-center text-xs text-[var(--p-ink-400)]">
                  Нет доступных окон — нажмите «Обновить»
                </div>
              ) : (
                store.availableWindows.map((w) => {
                  const selected =
                    store.boundHwnd > 0
                      ? store.boundHwnd === w.hwnd
                      : store.selectedWindowId === w.id;
                  return (
                    <button
                      key={w.id}
                      type="button"
                      onClick={() => store.bindWindow(w.hwnd)}
                      className={cn(
                        "flex cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-control)] border px-3 py-2 text-left text-xs transition-colors",
                        selected
                          ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--p-ink-100)]"
                          : "border-[var(--border)] bg-[var(--p-obsidian-950)] text-[var(--p-ink-300)] hover:text-[var(--p-ink-100)]",
                      )}
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 truncate font-medium text-[var(--p-ink-100)]">
                          <span className="truncate">{w.title || w.exe}</span>
                          {w.isGame ? (
                            <span className="shrink-0 rounded bg-[var(--accent-tint)] px-1.5 py-0.5 font-mono-num text-[9px] text-[var(--dc-accent)]">
                              ИГРА
                            </span>
                          ) : null}
                        </div>
                        <div className="font-mono-num text-[11px] text-[var(--p-ink-400)]">
                          {w.exe} · PID {w.pid} · HWND {w.hwnd}
                        </div>
                      </div>
                      <span className="shrink-0 font-mono-num text-[11px] text-[var(--p-ink-200)]">
                        {w.res}
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            <div className="border-t border-[var(--border)] pt-3">
              <label className="mb-1.5 block text-xs text-[var(--p-ink-300)]">
                Профиль координатной сетки
              </label>
              <DcDropdown
                ariaLabel="Профиль калибровки"
                value={store.calibProfile}
                options={store.calibrationProfiles.map((p) => ({ value: p, label: p }))}
                onChange={store.setCalibProfile}
                className="h-8 w-full bg-[var(--p-obsidian-950)]"
                menuMinWidth={240}
              />
            </div>

            <div className="flex flex-col gap-3 border-t border-[var(--border)] pt-3">
              <Slider
                label="Смещение сетки по X"
                min={-30}
                max={30}
                unit=" пкс"
                value={store.calibOffsetX}
                onChange={store.setCalibOffsetX}
              />
              <Slider
                label="Смещение сетки по Y"
                min={-30}
                max={30}
                unit=" пкс"
                value={store.calibOffsetY}
                onChange={store.setCalibOffsetY}
              />
              <Slider
                label="Масштаб ячеек 3×5"
                min={90}
                max={110}
                unit="%"
                value={store.calibScale}
                onChange={store.setCalibScale}
              />
            </div>
          </div>

          {/* Rich Interactive DXGI Frame + 3x5 Calibration Alignment Stage */}
          <div className="flex flex-col gap-2.5 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-3.5">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                Калибровка сетки 3×5 по кадру DXGI
              </h2>
              <span className="shrink-0 rounded bg-[var(--p-obsidian-950)] px-2 py-0.5 font-mono-num text-[11px] text-[var(--primary)]">
                ΔX {store.calibOffsetX >= 0 ? `+${store.calibOffsetX}` : store.calibOffsetX} · ΔY{" "}
                {store.calibOffsetY >= 0 ? `+${store.calibOffsetY}` : store.calibOffsetY} · {store.calibScale}%
              </span>
            </div>

            <div className="relative flex flex-col items-center justify-between gap-2 overflow-hidden rounded-[var(--radius-control)] border border-[var(--border)] bg-[#060A09] px-4 py-3">
              {/* Simulated Underlying DXGI Game Frame Top Portal Telemetry */}
              <div className="pointer-events-none flex w-full items-center justify-between gap-2 rounded border border-white/10 bg-white/[0.03] px-2.5 py-1 font-mono-num text-[10px] whitespace-nowrap text-[var(--dc-ink-300)] opacity-75">
                <span>DXGI 1920×1080 · WinRR.exe</span>
                <span>Трибунал · Ворота 3/3</span>
              </div>

              {/* Center Stage: Ghost Board Behind + Draggable 3x5 ROI Mask */}
              <div className="relative flex w-full items-center justify-center py-1">
                {/* Underlying Ghost Units from Live Board */}
                <div className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-50">
                  <div className="grid w-full max-w-[430px] grid-cols-5 grid-rows-3 gap-1.5 px-2">
                    {store.board.map((cell) => {
                      const m = UNIT_META[cell.unit];
                      return (
                        <div
                          key={cell.coord}
                          className="flex h-11 flex-col items-center justify-end rounded border border-white/[0.06] bg-white/[0.02] pb-1"
                        >
                          {cell.unit !== "empty" ? (
                            <span
                              className="font-mono-num text-[9px] leading-none"
                              style={{ color: m.color }}
                            >
                              {m.short} Р{cell.rank}
                            </span>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Alignment Crosshair Lines */}
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-x-0 top-1/2 h-px bg-[var(--primary)]/20"
                />
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-y-0 left-1/2 w-px bg-[var(--primary)]/20"
                />

                {/* Movable / Scalable 3x5 ROI Calibration Overlay */}
                <div
                  className="relative z-10 grid w-full max-w-[430px] grid-cols-5 grid-rows-3 gap-1.5 rounded-md border-2 border-dashed border-[var(--primary)] bg-[var(--accent-tint)]/30 p-2 transition-transform"
                  style={{
                    transform: `translate(${store.calibOffsetX}px, ${store.calibOffsetY}px) scale(${store.calibScale / 100})`,
                  }}
                >
                  {/* 4 Corner Alignment Marks */}
                  <span className="pointer-events-none absolute -top-1.5 -left-1.5 size-3 border-t-2 border-l-2 border-[var(--primary)]" />
                  <span className="pointer-events-none absolute -top-1.5 -right-1.5 size-3 border-t-2 border-r-2 border-[var(--primary)]" />
                  <span className="pointer-events-none absolute -bottom-1.5 -left-1.5 size-3 border-b-2 border-l-2 border-[var(--primary)]" />
                  <span className="pointer-events-none absolute -bottom-1.5 -right-1.5 size-3 border-b-2 border-r-2 border-[var(--primary)]" />

                  {COORDS.map((coord) => (
                    <div
                      key={coord}
                      className="flex h-11 flex-col items-center justify-center rounded border border-[var(--accent-border)] bg-black/45 font-mono-num text-[11px] font-semibold text-[var(--p-ink-100)]"
                    >
                      <span>{coord}</span>
                      <span className="text-[9px] font-normal leading-none text-[var(--dc-accent)]">
                        ROI ok
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Simulated Bottom ROI Controls Strip */}
              <div className="pointer-events-none flex w-full items-center justify-between gap-2 px-1 font-mono-num text-[10px] whitespace-nowrap text-[var(--dc-comment)] opacity-80">
                <span>[Призыв: ROI 640×890]</span>
                <span>[Герой: ROI 820×890]</span>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => {
                  if (store.openNativeTool("open_calibration")) return;
                  store.setCalibOffsetX(0);
                  store.setCalibOffsetY(0);
                  store.setCalibScale(100);
                  store.showToast("Авто-детект сетки 3×5: точность привязки 99.4%");
                }}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[var(--radius-control)] border border-[var(--accent-border)] bg-[var(--accent-tint)] px-3 text-xs font-medium text-[var(--dc-accent)]"
              >
                <ScanSearch className="size-3.5" />
                {store.isDesktop ? "Открыть калибровку 3×5" : "Авто-детект 3×5"}
              </button>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    store.setCalibOffsetX(0);
                    store.setCalibOffsetY(0);
                    store.setCalibScale(100);
                  }}
                  className="h-8 cursor-pointer rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 text-xs text-[var(--p-ink-200)]"
                >
                  Сбросить смещение
                </button>
                <button
                  type="button"
                  onClick={() => store.showToast("Профиль калибровки 3×5 сохранён")}
                  className="h-8 cursor-pointer rounded-[var(--radius-control)] bg-[var(--primary)] px-3 text-xs font-semibold text-[var(--primary-foreground)]"
                >
                  Сохранить калибровку
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {subTab === "dataset" ? (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
          {/* Snapshot + Manual Labeling + Asset Scanner */}
          <div className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
            <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
              Сбор датасета и ручная разметка
            </h2>

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => {
                  if (store.openNativeTool("capture_snapshot")) return;
                  store.showToast("Снимок поля 3×5 сохранён в dataset/frames");
                }}
                className="inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border border-[var(--border-strong)] bg-[var(--p-obsidian-950)] px-3 text-xs font-medium text-[var(--p-ink-100)] hover:bg-[var(--p-obsidian-800)]"
              >
                <Camera className="size-3.5 text-[var(--primary)]" />
                <span>Снимок в датасет</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  if (store.openNativeTool("save_raw_frame")) return;
                  store.showToast("Сырой DXGI кадр экспортирован (PNG)");
                }}
                className="inline-flex h-8 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-control)] border border-[var(--border-strong)] bg-[var(--p-obsidian-950)] px-3 text-xs font-medium text-[var(--p-ink-100)] hover:bg-[var(--p-obsidian-800)]"
              >
                <Image className="size-3.5 text-[var(--sem-patina)]" />
                <span>Сырой кадр</span>
              </button>
            </div>

            <div className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
              <span className="text-xs font-medium text-[var(--p-ink-200)]">
                Быстрая ручная разметка клетки
              </span>
              <div className="grid grid-cols-3 gap-2">
                <DcDropdown
                  ariaLabel="Клетка"
                  value={manualCoord}
                  options={COORDS.map((c) => ({ value: c, label: c }))}
                  onChange={setManualCoord}
                  className="h-8 w-full bg-[var(--p-obsidian-950)] font-mono-num"
                  menuMinWidth={90}
                />
                <DcDropdown
                  ariaLabel="Юнит"
                  value={manualUnit}
                  options={Object.entries(UNIT_META).map(([k, m]) => ({ value: k, label: m.name }))}
                  onChange={(v) => setManualUnit(v as UnitKind)}
                  className="h-8 w-full bg-[var(--p-obsidian-950)]"
                  menuMinWidth={140}
                />
                <DcDropdown
                  ariaLabel="Ранг"
                  value={String(manualRank)}
                  options={[1, 2, 3, 4, 5, 6, 7].map((r) => ({ value: String(r), label: `Р${r}` }))}
                  onChange={(v) => setManualRank(Number(v))}
                  className="h-8 w-full bg-[var(--p-obsidian-950)] font-mono-num"
                  menuMinWidth={80}
                />
              </div>
              <button
                type="button"
                onClick={() =>
                  store.showToast(
                    `Клетка ${manualCoord} размечена: ${UNIT_META[manualUnit].name} Р${manualRank}`,
                  )
                }
                className="h-8 cursor-pointer rounded-[var(--radius-control)] bg-[var(--p-obsidian-800)] text-xs font-medium text-[var(--p-ink-100)] hover:bg-[var(--p-obsidian-700)]"
              >
                Записать метку в эталоны
              </button>
            </div>

            <div className="flex items-center justify-between gap-2 border-t border-[var(--border)] pt-3">
              <div className="text-xs">
                <div className="font-medium text-[var(--p-ink-100)]">Сканер ассетов</div>
                <div className="text-[11px] text-[var(--p-ink-400)]">
                  {store.assetScanStatus}
                </div>
              </div>
              <button
                type="button"
                onClick={store.runAssetScan}
                className="h-8 shrink-0 cursor-pointer rounded-[var(--radius-control)] border border-[var(--border-strong)] bg-[var(--p-obsidian-950)] px-3 text-xs font-medium text-[var(--p-ink-100)]"
              >
                Сканировать
              </button>
            </div>
          </div>

          {/* Offline Auto-Labeling Queue */}
          <div className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                  Офлайн-авторазметка ({pendingItems.length} в очереди)
                </h2>
                <p className="text-[11px] text-[var(--p-ink-400)]">
                  Горячие клавиши проверки: Enter — принять · Del — отклонить
                </p>
              </div>

              <button
                type="button"
                onClick={() => {
                  if (store.openNativeTool("open_autolabel")) return;
                  store.acceptHighConfidenceLabels();
                }}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[var(--radius-control)] bg-[var(--primary)] px-3 text-xs font-semibold text-[var(--primary-foreground)]"
              >
                <Sparkles className="size-3.5" />
                <span>{store.isDesktop ? "Открыть авторазметку" : "Принять все ≥95%"}</span>
              </button>
            </div>

            <div className="flex flex-col gap-1.5">
              {store.autoLabelQueue.map((item) => (
                <div
                  key={item.id}
                  className="flex items-center justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 py-2 text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    <span className="rounded bg-[var(--p-obsidian-800)] px-1.5 py-0.5 font-mono-num text-[11px] font-semibold text-[var(--p-ink-100)]">
                      {item.coord}
                    </span>
                    <div>
                      <div className="font-medium text-[var(--p-ink-100)]">
                        {item.predictedUnit} Р{item.rank}
                      </div>
                      <div className="font-mono-num text-[10px] text-[var(--p-ink-400)]">
                        {item.timestamp} · уверенность {item.confidence.toFixed(1)}%
                      </div>
                    </div>
                  </div>

                  {item.status === "pending" ? (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => store.handleAutoLabelDecision(item.id, "accepted")}
                        className="inline-flex h-7 cursor-pointer items-center gap-1 rounded border border-[var(--sem-start-border)] bg-[var(--sem-start-bg)] px-2 text-[11px] font-medium text-[var(--sem-start)]"
                      >
                        <Check className="size-3" />
                        Enter
                      </button>
                      <button
                        type="button"
                        onClick={() => store.handleAutoLabelDecision(item.id, "rejected")}
                        className="inline-flex h-7 cursor-pointer items-center gap-1 rounded border border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] px-2 text-[11px] font-medium text-[var(--sem-stop)]"
                      >
                        <Trash2 className="size-3" />
                        Del
                      </button>
                    </div>
                  ) : (
                    <span
                      className={cn(
                        "rounded px-2 py-0.5 text-[11px] font-medium",
                        item.status === "accepted"
                          ? "bg-[var(--sem-start-bg)] text-[var(--sem-start)]"
                          : "bg-[var(--sem-stop-bg)] text-[var(--sem-stop)]",
                      )}
                    >
                      {item.status === "accepted" ? "Принято" : "Отклонено"}
                    </span>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : null}

      {subTab === "pipeline" ? (
        <div className="flex flex-col gap-3">
          {/* Pipeline FPS & Latency Strip */}
          <div className="grid grid-cols-2 divide-x divide-[var(--border)] rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)] sm:grid-cols-5">
            {[
              { name: "Захват DXGI", fps: "60.0 FPS", lat: "2.1 мс" },
              { name: "Превью UI", fps: "30.0 FPS", lat: "4.4 мс" },
              { name: "Зрение / CV", fps: "14.8 FPS", lat: "18.2 мс" },
              { name: "Советник ИИ", fps: "12.0 FPS", lat: "11.5 мс" },
              { name: "Запись БД / Дропы", fps: "0 дропов", lat: "1.9 мс" },
            ].map((node) => (
              <div key={node.name} className="p-3">
                <span className="text-[11px] text-[var(--p-ink-400)]">{node.name}</span>
                <div className="font-mono-num text-sm font-semibold text-[var(--p-ink-100)]">
                  {node.fps}
                </div>
                <div className="font-mono-num text-[11px] text-[var(--sem-start)]">
                  Задержка {node.lat}
                </div>
              </div>
            ))}
          </div>

          {/* 15-cell A1-C5 Inspection Table */}
          <div className="overflow-hidden rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-900)]">
            <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-2.5 text-xs">
              <span className="font-display font-semibold text-[var(--p-ink-100)]">
                Таблица инспекции 15 клеток поля (A1–C5)
              </span>
              <span className="font-mono-num text-[var(--p-ink-300)]">
                Источник: {store.captureSource === "memory" ? "Память WinRR.exe" : store.captureSource === "cv" ? "DXGI + CV" : "Гибрид (Память + CV)"}
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-[var(--p-obsidian-950)] text-[11px] text-[var(--p-ink-400)]">
                  <tr>
                    <th className="px-3 py-2 font-medium">Клетка</th>
                    <th className="px-3 py-2 font-medium">Юнит</th>
                    <th className="px-3 py-2 font-medium">Ранг</th>
                    <th className="px-3 py-2 font-medium">DPS</th>
                    <th className="px-3 py-2 font-medium">Стеки</th>
                    <th className="px-3 py-2 font-medium">Уверенность</th>
                    <th className="px-3 py-2 font-medium">Статус</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)] font-mono-num">
                  {store.board.map((c) => (
                    <tr key={c.coord} className="hover:bg-[var(--p-obsidian-850)]">
                      <td className="px-3 py-1.5 font-semibold text-[var(--p-ink-100)]">
                        {c.coord}
                      </td>
                      <td className="px-3 py-1.5 font-sans text-[var(--p-ink-200)]">
                        {c.name}
                      </td>
                      <td className="px-3 py-1.5 text-[var(--p-ink-200)]">
                        {c.rank > 0 ? `Р${c.rank}` : "—"}
                      </td>
                      <td className="px-3 py-1.5 text-[var(--p-ink-200)]">
                        {c.dps > 0 ? c.dps.toLocaleString("ru-RU") : "0"}
                      </td>
                      <td className="px-3 py-1.5 text-[var(--p-ink-300)]">
                        {c.stacks ?? "—"}
                      </td>
                      <td className="px-3 py-1.5 text-[var(--sem-start)]">
                        {c.confidence.toFixed(1)}%
                      </td>
                      <td className="px-3 py-1.5 font-sans text-[11px]">
                        {c.bossTarget ? (
                          <span className="text-[var(--sem-stop)]">Угроза босса</span>
                        ) : c.protected ? (
                          <span className="text-[var(--sem-pause)]">Защита Р3+</span>
                        ) : (
                          <span className="text-[var(--p-ink-400)]">Штатно</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
