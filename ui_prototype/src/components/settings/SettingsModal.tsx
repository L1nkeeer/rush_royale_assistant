import { useState } from "react";
import {
  Camera,
  Eye,
  Keyboard,
  Layers,
  Palette,
  Send,
  Wrench,
} from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Slider } from "@/components/ui/Slider";
import { Switch } from "@/components/ui/Switch";
import {
  type EspLayers,
  HOTKEYS_TABLE,
  THEME_PRESETS,
  type VisibilityToggles,
} from "@/data/mockGameData";
import { cn } from "@/lib/utils";
import type { AssistantStore, CaptureSource, DensityMode } from "@/state/useAssistantState";

type SettingsSection =
  | "appearance"
  | "visibility"
  | "hotkeys"
  | "esp"
  | "capture"
  | "misc";

const SECTIONS: { id: SettingsSection; label: string; icon: React.ReactNode }[] = [
  { id: "appearance", label: "Внешний вид", icon: <Palette className="size-4" /> },
  { id: "visibility", label: "Видимые блоки", icon: <Eye className="size-4" /> },
  { id: "hotkeys", label: "Горячие клавиши", icon: <Keyboard className="size-4" /> },
  { id: "esp", label: "Оверлей (ESP)", icon: <Layers className="size-4" /> },
  { id: "capture", label: "Захват и Telegram", icon: <Camera className="size-4" /> },
  { id: "misc", label: "Прочее", icon: <Wrench className="size-4" /> },
];

const VISIBILITY_LABELS: { key: keyof VisibilityToggles; label: string }[] = [
  { key: "telemetryStrip", label: "Лента телеметрии над ареной" },
  { key: "threatBar", label: "Шкала угрозы волны" },
  { key: "dpsSparkline", label: "Спарклайн DPS" },
  { key: "opponentPanel", label: "Строка соперника" },
  { key: "aiReasons", label: "Причины совета ИИ" },
  { key: "aiAlternatives", label: "Альтернативные ходы" },
  { key: "lastMoveEval", label: "Оценка прошлого хода" },
  { key: "automationPanel", label: "Блок автоматизации и архетипа" },
  { key: "quickActions", label: "Кнопки «Слить [F8] / Призвать [F7]»" },
  { key: "sessionControls", label: "Кнопки «Старт / Пауза / Стоп»" },
  { key: "debugOverlayControl", label: "Переключатель отладки на превью" },
];

const ESP_LAYER_LABELS: { key: keyof EspLayers; label: string }[] = [
  { key: "mergeArrows", label: "Стрелки слияний (Дриада / Арлекин / Утильщик / Шаман)" },
  { key: "goldProtection", label: "Золотая защита ДПС-клеток (Р3+)" },
  { key: "nextRank", label: "Подсказка следующего ранга (Р2 → Р7)" },
  { key: "cellDps", label: "Текущий DPS на каждой клетке" },
  { key: "summonCounter", label: "Счётчик доступных призывов (+N)" },
  { key: "dodgeHelper", label: "Помощник уклонения (УДАР босса)" },
  { key: "stacks", label: "Стеки Мечей и Утильщика" },
  { key: "armorShred", label: "Срез брони на линии врагов" },
  { key: "bossThreat", label: "Таймер босса и шкала угрозы волны" },
  { key: "abilityRings", label: "Неоновые кольца зарядки Героя и Заклинания" },
  { key: "dpsMvp", label: "MVP-керри (% доли) и общий живой DPS" },
  { key: "manaProgress", label: "Микро-шкала маны до следующего призыва" },
  { key: "boardPressure", label: "Индикатор переполнения доски (14–15/15)" },
  { key: "opponentHud", label: "Мини-разведка соперника (мана и герой)" },
  { key: "synergyLinks", label: "Неоновые линии синергии архетипа" },
];

export function SettingsModal({ store }: { store: AssistantStore }) {
  const [section, setSection] = useState<SettingsSection>("appearance");

  return (
    <ModalDialog
      open={store.settingsOpen}
      onClose={() => store.setSettingsOpen(false)}
      title="Настройки консоли"
    >
      <div className="grid h-[540px] max-h-[75vh] grid-cols-1 md:grid-cols-[220px_minmax(0,1fr)]">
        {/* Left Navigation */}
        <nav
          aria-label="Разделы настроек"
          className="flex flex-row gap-1 overflow-x-auto border-b border-[var(--border)] bg-[var(--p-obsidian-950)] p-2.5 md:flex-col md:border-r md:border-b-0"
        >
          {SECTIONS.map((s) => {
            const active = section === s.id;
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => setSection(s.id)}
                className={cn(
                  "flex cursor-pointer items-center gap-2.5 rounded-[var(--radius-control)] px-3 py-2 text-left text-xs font-medium whitespace-nowrap transition-colors",
                  active
                    ? "border border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--p-ink-100)]"
                    : "border border-transparent text-[var(--p-ink-300)] hover:bg-[var(--p-obsidian-900)] hover:text-[var(--p-ink-100)]",
                )}
              >
                <span className={active ? "text-[var(--primary)]" : "text-[var(--p-ink-400)]"}>
                  {s.icon}
                </span>
                <span>{s.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Right Content */}
        <div className="overflow-y-auto p-5">
          {section === "appearance" ? (
            <div className="flex flex-col gap-5">
              <div>
                <h3 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                  Пресеты акцента
                </h3>
                <p className="mt-0.5 text-xs text-[var(--p-ink-400)]">
                  Кнопки «Старт / Пауза / Стоп» и шкала угрозы сохраняют фиксированные цвета при любом тоне акцента.
                </p>
                <div className="mt-2.5 flex flex-wrap gap-2">
                  {THEME_PRESETS.map((p) => (
                    <button
                      key={p.name}
                      type="button"
                      onClick={() => {
                        store.setAccentHue(p.h);
                        store.setAccentSat(p.s);
                        store.setAccentLight(p.l);
                      }}
                      className={cn(
                        "inline-flex h-8 cursor-pointer items-center gap-2 rounded-[var(--radius-control)] border px-3 text-xs font-medium",
                        store.accentHue === p.h
                          ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--p-ink-100)]"
                          : "border-[var(--border)] bg-[var(--p-obsidian-950)] text-[var(--p-ink-300)]",
                      )}
                    >
                      <span
                        className="size-3 rounded-full"
                        style={{ backgroundColor: `hsl(${p.h} ${p.s}% ${p.l}%)` }}
                      />
                      <span>{p.name}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4 border-t border-[var(--border)] pt-4 sm:grid-cols-2">
                <Slider
                  label="Тон акцента (Hue)"
                  min={0}
                  max={359}
                  unit="°"
                  value={store.accentHue}
                  onChange={store.setAccentHue}
                />
                <Slider
                  label="Насыщенность"
                  min={20}
                  max={95}
                  unit="%"
                  value={store.accentSat}
                  onChange={store.setAccentSat}
                />
                <Slider
                  label="Яркость акцента"
                  min={40}
                  max={75}
                  unit="%"
                  value={store.accentLight}
                  onChange={store.setAccentLight}
                />
                <Slider
                  label="Масштаб шрифта"
                  min={80}
                  max={140}
                  step={5}
                  unit="%"
                  value={store.fontScale}
                  onChange={store.setFontScale}
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] pt-4">
                <span className="text-xs font-medium text-[var(--p-ink-200)]">
                  Плотность интерфейса
                </span>
                <SegmentedControl<DensityMode>
                  ariaLabel="Плотность интерфейса"
                  options={[
                    { value: "compact", label: "Плотная" },
                    { value: "standard", label: "Стандарт" },
                    { value: "spacious", label: "Свободная" },
                  ]}
                  value={store.density}
                  onChange={store.setDensity}
                  size="sm"
                />
              </div>

              <div className="flex items-center justify-between gap-3 border-t border-[var(--border)] pt-4 text-xs">
                <div>
                  <div className="font-medium text-[var(--p-ink-100)]">
                    Декоративная подложка фона
                  </div>
                  <div className="text-[11px] text-[var(--p-ink-400)]">
                    По умолчанию выключено для максимальной читаемости цифр
                  </div>
                </div>
                <Switch
                  ariaLabel="Декоративная подложка фона"
                  checked={store.backdropPoster}
                  onChange={store.setBackdropPoster}
                />
              </div>
            </div>
          ) : null}

          {section === "visibility" ? (
            <div className="flex flex-col gap-2.5">
              <h3 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                Видимые блоки на главном экране «Бой»
              </h3>
              <div className="divide-y divide-[var(--border)] rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-950)]">
                {VISIBILITY_LABELS.map((item) => (
                  <div
                    key={item.key}
                    className="flex items-center justify-between px-3.5 py-2.5 text-xs"
                  >
                    <span className="text-[var(--p-ink-200)]">{item.label}</span>
                    <Switch
                      ariaLabel={item.label}
                      checked={store.visibility[item.key]}
                      onChange={() => store.toggleVisibility(item.key)}
                    />
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {section === "hotkeys" ? (
            <div className="flex flex-col gap-3">
              <h3 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                Карта горячих клавиш
              </h3>
              <div className="overflow-hidden rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-950)]">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[var(--border)] text-[11px] text-[var(--p-ink-400)]">
                    <tr>
                      <th className="px-3 py-2">Клавиша</th>
                      <th className="px-3 py-2">Действие</th>
                      <th className="px-3 py-2">Область</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border)]">
                    {HOTKEYS_TABLE.map((row) => (
                      <tr key={row.key}>
                        <td className="px-3 py-2">
                          <kbd className="rounded border border-[var(--border-strong)] bg-[var(--p-obsidian-800)] px-1.5 py-0.5 font-mono-num text-[11px] text-[var(--primary)]">
                            {row.key}
                          </kbd>
                        </td>
                        <td className="px-3 py-2 text-[var(--p-ink-200)]">{row.action}</td>
                        <td className="px-3 py-2 text-[var(--p-ink-400)]">{row.scope}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {section === "esp" ? (
            <div className="flex flex-col gap-4">
              <div className="flex items-center justify-between">
                <h3 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                  Слои прозрачного ESP-оверлея (8 слоёв)
                </h3>
                <Switch
                  ariaLabel="Включить ESP-оверлей"
                  checked={store.espEnabled}
                  onChange={store.setEspEnabled}
                  tone="patina"
                />
              </div>

              <div className="divide-y divide-[var(--border)] rounded-[var(--radius-panel)] border border-[var(--border)] bg-[var(--p-obsidian-950)]">
                {ESP_LAYER_LABELS.map((item) => (
                  <div
                    key={item.key}
                    className="flex items-center justify-between px-3.5 py-2.5 text-xs"
                  >
                    <span className="text-[var(--p-ink-200)]">{item.label}</span>
                    <Switch
                      ariaLabel={item.label}
                      checked={store.espLayers[item.key]}
                      onChange={() => store.toggleEspLayer(item.key)}
                      tone="patina"
                    />
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Slider
                  label="Толщина векторных стрелок"
                  min={1}
                  max={5}
                  step={0.2}
                  unit=" пкс"
                  value={store.espLineWidth}
                  onChange={store.setEspLineWidth}
                />
                <Slider
                  label="Прозрачность оверлея"
                  min={30}
                  max={100}
                  unit="%"
                  value={store.espOpacity}
                  onChange={store.setEspOpacity}
                />
              </div>
            </div>
          ) : null}

          {section === "capture" ? (
            <div className="flex flex-col gap-4 text-xs">
              <div>
                <h3 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                  Источник состояния доски 3×5
                </h3>
                <div className="mt-2">
                  <SegmentedControl<CaptureSource>
                    ariaLabel="Источник данных доски"
                    options={[
                      { value: "memory", label: "Память WinRR.exe" },
                      { value: "cv", label: "DXGI + CV" },
                      { value: "hybrid", label: "Гибрид (рекомендуется)" },
                    ]}
                    value={store.captureSource}
                    onChange={store.setCaptureSource}
                    fullWidth
                  />
                </div>
              </div>

              <div className="flex items-center justify-between border-t border-[var(--border)] pt-3">
                <div>
                  <div className="font-medium text-[var(--p-ink-100)]">
                    Отключить видеозахват DXGI (только память)
                  </div>
                  <div className="text-[11px] text-[var(--p-ink-400)]">
                    Снижает нагрузку на GPU при чтении координат из памяти процесса
                  </div>
                </div>
                <Switch
                  ariaLabel="Отключить захват DXGI"
                  checked={store.disableDxgi}
                  onChange={store.setDisableDxgi}
                />
              </div>

              <div className="flex flex-col gap-3 border-t border-[var(--border)] pt-4">
                <h3 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                  Telegram-бот и уведомления
                </h3>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <label className="flex flex-col gap-1">
                    <span className="text-[11px] text-[var(--p-ink-300)]">Токен бота</span>
                    <input
                      type="password"
                      value={store.tgToken}
                      onChange={(e) => store.setTgToken(e.target.value)}
                      className="h-8 rounded border border-[var(--border)] bg-[var(--p-obsidian-950)] px-2.5 font-mono-num text-xs text-[var(--p-ink-100)]"
                    />
                  </label>
                  <label className="flex flex-col gap-1">
                    <span className="text-[11px] text-[var(--p-ink-300)]">ID чата</span>
                    <input
                      type="text"
                      value={store.tgChatId}
                      onChange={(e) => store.setTgChatId(e.target.value)}
                      className="h-8 rounded border border-[var(--border)] bg-[var(--p-obsidian-950)] px-2.5 font-mono-num text-xs text-[var(--p-ink-100)]"
                    />
                  </label>
                </div>
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-[var(--p-ink-300)]">
                    Прокси (необязательно, например socks5://127.0.0.1:1080)
                  </span>
                  <input
                    type="text"
                    placeholder="Без прокси"
                    value={store.tgProxy}
                    onChange={(e) => store.setTgProxy(e.target.value)}
                    className="h-8 rounded border border-[var(--border)] bg-[var(--p-obsidian-950)] px-2.5 font-mono-num text-xs text-[var(--p-ink-100)]"
                  />
                </label>

                <div className="flex items-center justify-between">
                  <span className="text-[var(--p-ink-200)]">Отчёты по итогам матчей</span>
                  <Switch
                    ariaLabel="Отчёты по итогам матчей"
                    checked={store.tgNotifyMatches}
                    onChange={store.setTgNotifyMatches}
                  />
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-[var(--p-ink-200)]">
                    Умные тревоги (угроза &gt;80%, обрыв серии фарма)
                  </span>
                  <Switch
                    ariaLabel="Умные тревоги"
                    checked={store.tgSmartAlerts}
                    onChange={store.setTgSmartAlerts}
                  />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <button
                    type="button"
                    onClick={store.testTelegram}
                    className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[var(--radius-control)] bg-[var(--primary)] px-3 text-xs font-semibold text-[var(--primary-foreground)]"
                  >
                    <Send className="size-3.5" />
                    <span>Проверить отправку</span>
                  </button>
                  {store.tgTestResult ? (
                    <span className="text-[11px] text-[var(--sem-start)]">
                      {store.tgTestResult}
                    </span>
                  ) : null}
                </div>
              </div>
            </div>
          ) : null}

          {section === "misc" ? (
            <div className="flex flex-col gap-4 text-xs">
              <h3 className="font-display text-sm font-semibold text-[var(--p-ink-100)]">
                Буфер реплеев, файлы и сброс
              </h3>
              <Slider
                label="Максимальный размер буфера реплеев"
                min={500}
                max={10000}
                step={250}
                unit=" кадров"
                value={store.replayBufferCap}
                onChange={store.setReplayBufferCap}
              />

              <div className="flex flex-wrap gap-2 border-t border-[var(--border)] pt-3">
                <button
                  type="button"
                  onClick={() => store.showToast("Открыта папка логов: ./logs/")}
                  className="h-8 cursor-pointer rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 text-[var(--p-ink-200)] hover:text-[var(--p-ink-100)]"
                >
                  Открыть папку логов
                </button>
                <button
                  type="button"
                  onClick={() => store.showToast("Открыт каталог датасета: ./dataset/")}
                  className="h-8 cursor-pointer rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 text-[var(--p-ink-200)] hover:text-[var(--p-ink-100)]"
                >
                  Открыть каталог датасета
                </button>
                <button
                  type="button"
                  onClick={() => store.showToast("Открыт config.json")}
                  className="h-8 cursor-pointer rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--p-obsidian-950)] px-3 text-[var(--p-ink-200)] hover:text-[var(--p-ink-100)]"
                >
                  Конфигурация
                </button>
              </div>

              <div className="border-t border-[var(--border)] pt-4">
                <button
                  type="button"
                  onClick={store.resetAllSettings}
                  className="h-8 cursor-pointer rounded-[var(--radius-control)] border border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] px-3.5 font-medium text-[var(--sem-stop)]"
                >
                  Сбросить внешний вид к настройкам по умолчанию
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </ModalDialog>
  );
}
