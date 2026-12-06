import { AnimatePresence, motion } from "motion/react";
import {
  Activity,
  Flame,
  Keyboard,
  Layers,
  Send,
  Shield,
  SlidersHorizontal,
  Sparkles,
  Swords,
  Zap,
} from "lucide-react";
import { AnalyticsRoom } from "@/components/analytics/AnalyticsRoom";
import { AsciiReaper } from "@/components/deadcode/AsciiReaper";
import {
  DcBoolRow,
  DcChipGroupRow,
  DcCodeCard,
  DcKeybindRow,
  DcSelectRow,
  DcSliderRow,
  DcToggle,
} from "@/components/deadcode/CodeControls";
import { GlitchText } from "@/components/deadcode/GlitchText";
import { LiveArenaView } from "@/components/deadcode/LiveArenaView";
import { ThemeView } from "@/components/deadcode/ThemeView";
import { FarmRoom } from "@/components/farm/FarmRoom";
import { ToolsRoom } from "@/components/tools/ToolsRoom";
import { DEADCODE_MODULES } from "@/data/deadcodeCatalog";
import {
  type DeckArchetype,
  HOTKEYS_TABLE,
  type VisibilityToggles,
} from "@/data/mockGameData";
import { getStrings, type UiLanguage } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { AssistantStore, CaptureSource, DensityMode } from "@/state/useAssistantState";

const TARGET_CLASSES = [
  { id: "cultist", label: "Культист" },
  { id: "dryad", label: "Дриада" },
  { id: "harlequin", label: "Арлекин" },
  { id: "scrapper", label: "Утильщик" },
  { id: "sword", label: "Мечи" },
  { id: "shaman", label: "Шаман" },
];

const VISIBILITY_LABELS: { key: keyof VisibilityToggles; label: string }[] = [
  { key: "telemetryStrip", label: "Лента телеметрии" },
  { key: "threatBar", label: "Шкала угрозы" },
  { key: "dpsSparkline", label: "Спарклайн DPS" },
  { key: "opponentPanel", label: "Строка соперника" },
  { key: "aiReasons", label: "Причины совета ИИ" },
  { key: "aiAlternatives", label: "Альтернативные ходы" },
  { key: "lastMoveEval", label: "Оценка прошлого хода" },
  { key: "automationPanel", label: "Блок автоматизации" },
  { key: "quickActions", label: "Кнопки F8 / F7" },
  { key: "sessionControls", label: "Старт / Пауза / Стоп" },
  { key: "debugOverlayControl", label: "Переключатель отладки" },
];

export function ModuleInspector({ store }: { store: AssistantStore }) {
  const t = getStrings(store.language);
  if (store.activeFile === "Theme.py") {
    return (
      <AnimatePresence mode="wait">
        <motion.div
          key="theme-view"
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -4 }}
          transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
          className="h-full min-h-0"
        >
          <ThemeView store={store} />
        </motion.div>
      </AnimatePresence>
    );
  }

  const mod =
    DEADCODE_MODULES.find((m) => m.id === store.activeModuleId) ??
    DEADCODE_MODULES[0]!;

  if (mod.id === "LiveArena") {
    return (
      <AnimatePresence mode="wait">
        <motion.div
          key="live-arena"
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -4 }}
          transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
          className="h-full min-h-0"
        >
          <LiveArenaView store={store} />
        </motion.div>
      </AnimatePresence>
    );
  }

  const enabled = store.isModuleEnabled(mod.id);
  const currentBind = store.getModuleBind(mod.id);
  const isBinding = store.bindingModuleId === mod.id;

  const renderHeader = () => (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <div className="font-mono-num text-[10px] font-semibold uppercase tracking-[0.14em] text-[var(--dc-comment)]">
          {mod.file.toUpperCase()} · {t.moduleSuffix}
        </div>
        <div className="mt-0.5 flex flex-wrap items-baseline gap-2.5">
          <h2 className="font-serif-dc text-[34px] font-normal leading-none tracking-tight text-[var(--dc-ink-100)]">
            <GlitchText
              text={mod.name}
              enabled={store.glitchesEnabled}
              decodeOnChange={store.decodeOnSwitchEnabled}
              decodeKey={`${mod.id}-${enabled ? 1 : 0}`}
            />
          </h2>
          <span className="font-mono-num text-[14px] text-[var(--dc-comment)]">
            {"{ "}
            {currentBind ? (
              <span className="text-[var(--dc-accent)]">@Bind("{currentBind}")</span>
            ) : (
              <span>{mod.tag}</span>
            )}
          </span>
        </div>
        <p className="mt-1.5 font-mono-num text-[11px] text-[var(--dc-comment)]">
          /** {mod.doc} */
        </p>
      </div>

      <div className="flex items-center gap-2.5 rounded-[8px] border border-[var(--dc-border)] bg-black/25 px-3 py-1.5 text-[12px]">
        <span className="font-mono-num text-[var(--dc-ink-300)]">
          {t.toggleLabel}
        </span>
        <button
          type="button"
          aria-label={`Клавиша ${mod.name}`}
          title="Нажмите для перебинда (Esc — отмена, Del — снять)"
          onClick={() => store.setBindingModuleId(isBinding ? null : mod.id)}
          className={cn(
            "cursor-pointer rounded border px-1.5 py-0.5 font-mono-num text-[11px] transition-colors",
            isBinding
              ? "border-[var(--dc-accent)] bg-[var(--accent-tint)] text-[var(--dc-accent)] animate-pulse"
              : "border-[var(--dc-border-strong)] bg-black/30 text-[var(--dc-ink-200)] hover:border-[var(--accent-border)] hover:text-[var(--dc-accent)]",
          )}
        >
          {isBinding ? "..." : currentBind ?? "—"}
        </button>
        <span
          className={cn(
            "font-mono-num text-[12px]",
            enabled ? "text-[var(--dc-accent)]" : "text-[var(--dc-ink-300)]",
          )}
        >
          {enabled ? t.moduleStateOn : t.moduleStateOff}
        </span>
        <DcToggle
          ariaLabel={`Переключить ${mod.name}`}
          checked={enabled}
          onChange={(next) => store.toggleModuleEnabled(mod.id, next)}
        />
      </div>
    </div>
  );

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={mod.id}
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -4 }}
        transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
        className="flex h-full min-h-0 flex-col gap-4 overflow-y-auto p-5"
      >
        {renderHeader()}

        {mod.noSettings ? (
          <AsciiReaper
            glitchesEnabled={store.glitchesEnabled}
            animEnabled={store.reaperAnimEnabled}
            animSpeed={store.animSpeed}
            language={store.language}
            onJumpArena={() => {
              store.setActiveFile("Combat.py");
              store.setActiveModuleId("LiveArena");
            }}
          />
        ) : mod.id === "ConfigProfiles" ? (
          <div className="flex flex-1 flex-col gap-3.5">
            <DcCodeCard title="СОХРАНЁННЫЕ КОНФИГИ" count={store.savedConfigs.length}>
              <div className="flex flex-col gap-1.5">
                {store.savedConfigs.length === 0 ? (
                  <div className="rounded-[7px] border border-dashed border-[var(--dc-border)] px-3 py-3 text-center text-[12px] text-[var(--dc-comment)]">
                    Нет сохранённых профилей — нажмите «Сохранить текущий»
                  </div>
                ) : (
                  store.savedConfigs.map((cfg) => {
                    const active = store.activeConfigId === cfg.id;
                    return (
                      <button
                        key={cfg.id}
                        type="button"
                        onClick={() => store.loadConfigProfile(cfg.id)}
                        className={cn(
                          "flex cursor-pointer items-center justify-between rounded-[7px] border px-3 py-2 text-left text-[12px] transition-colors",
                          active
                            ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-ink-100)]"
                            : "border-[var(--dc-border)] bg-[var(--dc-well)] text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
                        )}
                      >
                        <span className="font-medium">{cfg.name}</span>
                        <span className="font-mono-num text-[11px] text-[var(--dc-comment)]">
                          {cfg.updated}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2 pt-2">
                <button
                  type="button"
                  onClick={store.saveCurrentConfig}
                  className="h-8 cursor-pointer rounded-[6px] bg-[var(--dc-accent)] px-3 text-[12px] font-semibold text-[#050808]"
                >
                  Сохранить текущий
                </button>
                <button
                  type="button"
                  onClick={() => store.showToast("Создан новый профиль конфигурации")}
                  className="h-8 cursor-pointer rounded-[6px] border border-[var(--dc-border-strong)] bg-[var(--dc-well)] px-3 text-[12px] text-[var(--dc-ink-200)]"
                >
                  Новый
                </button>
                <button
                  type="button"
                  onClick={() => store.showToast("Импорт конфига из буфера обмена")}
                  className="h-8 cursor-pointer rounded-[6px] border border-[var(--dc-border-strong)] bg-[var(--dc-well)] px-3 text-[12px] text-[var(--dc-ink-200)]"
                >
                  Импорт
                </button>
              </div>
            </DcCodeCard>
          </div>
        ) : mod.file === "AutoFarm.py" ? (
          mod.id === "FarmStats" ? (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="СТАТИСТИКА ФАРМ-СЕССИИ" count="6" icon={<Activity />}>
                <div className="grid grid-cols-2 gap-2.5 py-1 font-mono-num text-[12px]">
                  <div className="rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-2">
                    <div className="text-[10px] text-[var(--dc-comment)]">Сыграно боёв</div>
                    <div className="mt-0.5 text-[18px] font-semibold text-[var(--dc-ink-100)]">
                      {store.farmStats.battles}
                      <span className="ml-1 text-[11px] text-[var(--dc-comment)]">
                        / {store.farmBattleLimit === 0 ? "∞" : store.farmBattleLimit}
                      </span>
                    </div>
                  </div>
                  <div className="rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-2">
                    <div className="text-[10px] text-[var(--dc-comment)]">Победы</div>
                    <div className="mt-0.5 text-[18px] font-semibold text-[var(--dc-accent)]">
                      {store.farmStats.wins}{" "}
                      <span className="text-[11px] font-normal text-[var(--dc-ink-300)]">
                        (
                        {store.farmStats.battles > 0
                          ? Math.round((store.farmStats.wins / store.farmStats.battles) * 100)
                          : 0}
                        %)
                      </span>
                    </div>
                  </div>
                  <div className="rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-2">
                    <div className="text-[10px] text-[var(--dc-comment)]">Пройдено волн</div>
                    <div className="mt-0.5 text-[18px] font-semibold text-[var(--dc-ink-100)]">
                      {store.farmStats.wavesCleared ?? 0}
                    </div>
                  </div>
                  <div className="rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-2">
                    <div className="text-[10px] text-[var(--dc-comment)]">Средняя волна</div>
                    <div className="mt-0.5 text-[18px] font-semibold text-[var(--dc-ink-100)]">
                      {store.farmStats.avgWave.toFixed(1)}
                    </div>
                  </div>
                  <div className="rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-2">
                    <div className="text-[10px] text-[var(--dc-comment)]">В бесконечном</div>
                    <div className="mt-0.5 text-[18px] font-semibold text-[var(--dc-accent)]">
                      {(store.farmStats.endlessMin ?? 0).toFixed(1)} мин
                    </div>
                  </div>
                  <div className="rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-3 py-2">
                    <div className="text-[10px] text-[var(--dc-comment)]">Общее время</div>
                    <div className="mt-0.5 text-[18px] font-semibold text-[var(--dc-ink-100)]">
                      {store.farmStats.elapsedMin} мин
                    </div>
                  </div>
                </div>
              </DcCodeCard>

              <DcCodeCard title="КОНТРОЛЬ СЕРИИ И ВИНРЕЙТА" count="3" icon={<Shield />}>
                <DcSliderRow
                  line={10}
                  label="Лимит матчей (0 = ∞)"
                  value={store.farmBattleLimit}
                  min={0}
                  max={50}
                  step={1}
                  unit=""
                  onChange={store.setFarmBattleLimit}
                />
                <DcBoolRow
                  line={11}
                  label="Автоподтверждение наград"
                  checked={store.farmAutoAccept}
                  onChange={store.setFarmAutoAccept}
                />
                <DcBoolRow
                  line={12}
                  label="Стоп при 3 поражениях подряд"
                  checked={store.farmStopLowRate}
                  onChange={store.setFarmStopLowRate}
                />
              </DcCodeCard>
            </div>
          ) : (
            <div className="min-h-0 flex-1">
              <FarmRoom store={store} />
            </div>
          )
        ) : mod.file === "Analytics.py" ? (
          <div className="min-h-0 flex-1">
            <AnalyticsRoom store={store} />
          </div>
        ) : mod.file === "Tools.py" ? (
          <div className="min-h-0 flex-1">
            <ToolsRoom store={store} />
          </div>
        ) : mod.file === "Combat.py" ? (
          mod.id === "AiAdvisor" ? (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="СОВЕТЧИК SHADOWAI" count="5" icon={<Zap />}>
                <DcSliderRow
                  line={10}
                  label={store.language === "en" ? "Min AI move confidence" : "Мин. уверенность ИИ"}
                  value={store.minConfidencePct}
                  min={35}
                  max={95}
                  step={5}
                  unit="%"
                  onChange={store.setMinConfidencePct}
                />
                <DcBoolRow
                  line={11}
                  label="Показывать причины ИИ"
                  checked={store.visibility.aiReasons}
                  onChange={() => store.toggleVisibility("aiReasons")}
                />
                <DcBoolRow
                  line={12}
                  label="Альтернативные ходы"
                  checked={store.visibility.aiAlternatives}
                  onChange={() => store.toggleVisibility("aiAlternatives")}
                />
                <DcBoolRow
                  line={13}
                  label="Оценка прошлого хода"
                  checked={store.visibility.lastMoveEval}
                  onChange={() => store.toggleVisibility("lastMoveEval")}
                />
                <DcKeybindRow
                  line={14}
                  label={store.language === "en" ? "Execute best move" : "Выполнить лучший ход"}
                  hotkey="F8 / Пробел"
                  onAction={store.executeBestMove}
                />
              </DcCodeCard>

              <DcCodeCard title="АРХЕТИП И ПРИОРИТЕТЫ" count="3" icon={<Swords />}>
                <DcSelectRow
                  line={15}
                  label="Архетип колоды"
                  value={store.deckArchetype}
                  options={[
                    "Авто",
                    "Культист",
                    "Танцовщица",
                    "Инквизитор",
                    "Монах",
                    "ДХ",
                    "Универсал",
                  ].map((a) => ({ value: a, label: a }))}
                  onChange={(v) => store.setDeckArchetype(v as DeckArchetype)}
                />
                <DcChipGroupRow
                  line={16}
                  label="Приоритетные классы"
                  items={TARGET_CLASSES}
                  selected={store.selectedTargetClasses}
                  onToggle={store.toggleTargetClass}
                />
                <DcBoolRow
                  line={17}
                  label="Защита ДПС ранга Р3+"
                  checked={store.rankGuardEnabled}
                  onChange={store.setRankGuardEnabled}
                />
              </DcCodeCard>
            </div>
          ) : mod.id === "AutoMerge" ? (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="РЕЖИМ И СКОРОСТЬ СЛИЯНИЙ" count="5" icon={<Zap />}>
                <DcSelectRow
                  line={10}
                  label="Режим слияния"
                  value={store.mergeMode}
                  options={[
                    { value: "manual", label: "Ручной" },
                    { value: "hotkey", label: "По кнопке F8" },
                    { value: "autopilot", label: "Авто-пилот F9" },
                  ]}
                  onChange={(v) => store.setMergeMode(v as typeof store.mergeMode)}
                />
                <DcSliderRow
                  line={11}
                  label="Пауза перед кликом"
                  value={store.mergeDelaySec}
                  min={0.1}
                  max={1.5}
                  step={0.02}
                  unit="s"
                  onChange={store.setMergeDelaySec}
                />
                <DcSliderRow
                  line={12}
                  label="Мин. уверенность ИИ"
                  value={store.minConfidencePct}
                  min={35}
                  max={95}
                  step={5}
                  unit="%"
                  onChange={store.setMinConfidencePct}
                />
                <DcKeybindRow
                  line={13}
                  label="Выполнить лучший ход"
                  hotkey="F8 / Пробел"
                  onAction={store.executeBestMove}
                />
                <DcKeybindRow
                  line={14}
                  label="АВАРИЙНЫЙ СТОП"
                  hotkey="F10 / Esc"
                  onAction={store.emergencyStop}
                />
              </DcCodeCard>

              <DcCodeCard title="БОЧКА ИВЕНТА И КОЛОДА" count="4" icon={<Flame />}>
                <DcBoolRow
                  line={15}
                  label={store.language === "en" ? "Event barrel on full board" : "Бочка ивента при 15/15"}
                  checked={store.eventBarrel}
                  onChange={store.setEventBarrel}
                />
                <DcSliderRow
                  line={16}
                  label="КД корма ивент-бочки"
                  value={store.eventBarrelCooldownSec}
                  min={1.5}
                  max={12}
                  step={0.5}
                  unit="s"
                  onChange={store.setEventBarrelCooldownSec}
                />
                <DcSliderRow
                  line={17}
                  label="Пауза при 15/15 поле"
                  value={store.eventBarrelFullDelaySec}
                  min={0.5}
                  max={5}
                  step={0.5}
                  unit="s"
                  onChange={store.setEventBarrelFullDelaySec}
                />
                <DcSelectRow
                  line={18}
                  label="Архетип колоды"
                  value={store.deckArchetype}
                  options={[
                    "Авто",
                    "Культист",
                    "Танцовщица",
                    "Инквизитор",
                    "Монах",
                    "ДХ",
                    "Универсал",
                  ].map((a) => ({ value: a, label: a }))}
                  onChange={(v) => store.setDeckArchetype(v as DeckArchetype)}
                />
              </DcCodeCard>
            </div>
          ) : mod.id === "AutoSummon" ? (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="ПРИЗЫВ И МОДИФИКАТОРЫ" count="4" icon={<Sparkles />}>
                <DcBoolRow
                  line={10}
                  label="Авто-призыв пешек"
                  checked={store.autoSummon}
                  onChange={store.setAutoSummon}
                />
                <DcSliderRow
                  line={11}
                  label="Пауза между призывами"
                  value={store.summonCooldownSec}
                  min={0.4}
                  max={3.5}
                  step={0.1}
                  unit="s"
                  onChange={store.setSummonCooldownSec}
                />
                <DcBoolRow
                  line={12}
                  label="Авто-выбор лучшего бафа"
                  checked={store.autoModifier}
                  onChange={store.setAutoModifier}
                />
                <DcKeybindRow
                  line={13}
                  label="Призвать пешку за ману"
                  hotkey="F7"
                  onAction={store.summonPawn}
                />
              </DcCodeCard>

              <DcCodeCard title="УМНАЯ ПРОКАЧКА МАНОЙ (L1–L5)" count="5" icon={<Flame />}>
                <DcBoolRow
                  line={14}
                  label="Авто-прокачка маной (L1–L5)"
                  checked={store.autoUpgrade}
                  onChange={store.setAutoUpgrade}
                />
                <DcSelectRow
                  line={15}
                  label="Логика авто-прокачки"
                  value={store.upgradePriority}
                  options={[
                    { value: "dps_only", label: "Только основной ДПС" },
                    { value: "selected_slots", label: "Выбранные слоты 1–5" },
                    { value: "dps_first", label: "ДПС приоритет" },
                    { value: "cheapest", label: "Дешёвые первые" },
                    { value: "even", label: "Равномерно" },
                  ]}
                  onChange={(v) => store.setUpgradePriority(v as typeof store.upgradePriority)}
                />
                <div className="flex items-center justify-between gap-2 py-1.5 text-[12px]">
                  <div className="flex items-center gap-2.5">
                    <span className="w-5 text-right font-mono-num text-[11px] text-[var(--dc-gutter)]">
                      16
                    </span>
                    <span className="text-[var(--dc-ink-200)]">
                      Слоты колоды (пусто = авто ДПС)
                    </span>
                  </div>
                  <div className="flex items-center gap-1">
                    {[0, 1, 2, 3, 4].map((slotIdx) => {
                      const active = store.upgradeSlots.includes(slotIdx);
                      return (
                        <button
                          key={slotIdx}
                          type="button"
                          onClick={() => store.toggleUpgradeSlot(slotIdx)}
                          className={cn(
                            "h-6 min-w-7 cursor-pointer rounded border px-1.5 font-mono-num text-[11px] font-semibold transition-colors",
                            active
                              ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                              : "border-[var(--dc-border)] bg-[var(--dc-well)] text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
                          )}
                        >
                          #{slotIdx + 1}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <DcSliderRow
                  line={17}
                  label="Макс. уровень прокачки"
                  value={store.autoUpgradeMaxLevel}
                  min={1}
                  max={5}
                  step={1}
                  unit=" Lvl"
                  onChange={store.setAutoUpgradeMaxLevel}
                />
                <DcSliderRow
                  line={18}
                  label="Резерв маны на призыв"
                  value={store.upgradeManaReserve}
                  min={0}
                  max={800}
                  step={50}
                  unit=""
                  onChange={store.setUpgradeManaReserve}
                />
              </DcCodeCard>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="АВТО-ЗАКЛИНАНИЕ БОЯ" count="2" icon={<Flame />}>
                <DcBoolRow
                  line={10}
                  label="Авто-заклинание"
                  checked={store.autoSpell}
                  onChange={store.setAutoSpell}
                />
                <DcSliderRow
                  line={11}
                  label="Порог угрозы заклинания"
                  value={store.spellThreatThreshold}
                  min={0}
                  max={95}
                  step={5}
                  unit="%"
                  onChange={store.setSpellThreatThreshold}
                />
              </DcCodeCard>

              <DcCodeCard title="ГЕРОЙ И ЗАЩИТА" count="4" icon={<Shield />}>
                <DcBoolRow
                  line={12}
                  label="Авто-способность героя"
                  checked={store.autoHero}
                  onChange={store.setAutoHero}
                />
                <DcSelectRow
                  line={13}
                  label="Логика способности героя"
                  value={store.heroTriggerMode}
                  options={[
                    { value: "always", label: "По КД" },
                    { value: "danger_55", label: "Угроза ≥ 55%" },
                    { value: "boss_crit", label: "Босс / крит ≥ 75%" },
                  ]}
                  onChange={(v) => store.setHeroTriggerMode(v as typeof store.heroTriggerMode)}
                />
                <DcSliderRow
                  line={14}
                  label="Мин. КД между нажатиями"
                  value={store.heroMinCooldownSec}
                  min={4}
                  max={45}
                  step={1}
                  unit="s"
                  onChange={store.setHeroMinCooldownSec}
                />
                <DcKeybindRow
                  line={15}
                  label="АВАРИЙНЫЙ СТОП"
                  hotkey="F10 / Esc"
                  onAction={store.emergencyStop}
                />
              </DcCodeCard>
            </div>
          )
        ) : mod.file === "Overlay.py" ? (
          mod.id === "EspMaster" ? (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="ГЛАВНЫЙ ОВЕРЛЕЙ ESP" count="4" icon={<Layers />}>
                <DcBoolRow
                  line={10}
                  label="Включить ESP-оверлей"
                  checked={store.espEnabled}
                  onChange={store.setEspEnabled}
                />
                <DcSliderRow
                  line={11}
                  label="Прозрачность оверлея"
                  value={store.espOpacity}
                  min={30}
                  max={100}
                  unit="%"
                  onChange={store.setEspOpacity}
                />
                <DcSliderRow
                  line={12}
                  label="Толщина стрелок и рамок"
                  value={store.espLineWidth}
                  min={1}
                  max={5}
                  step={0.2}
                  unit="px"
                  onChange={store.setEspLineWidth}
                />
                <DcSelectRow
                  line={13}
                  label="Отладка распознавания"
                  value={store.previewDebug}
                  options={[
                    { value: "off", label: "Выключено" },
                    { value: "brief", label: "Рамки пешек" },
                    { value: "detailed", label: "Точность (%)" },
                  ]}
                  onChange={(v) => store.setPreviewDebug(v as typeof store.previewDebug)}
                />
              </DcCodeCard>
            </div>
          ) : mod.id === "MergeArrows" ? (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="ВЕКТОРНЫЕ СТРЕЛКИ СЛИЯНИЙ" count="3" icon={<Zap />}>
                <DcBoolRow
                  line={10}
                  label="Стрелки слияний (5 классов)"
                  checked={store.espLayers.mergeArrows}
                  onChange={() => store.toggleEspLayer("mergeArrows")}
                />
                <DcBoolRow
                  line={11}
                  label="Золотая защита рангов Р3+"
                  checked={store.espLayers.goldProtection}
                  onChange={() => store.toggleEspLayer("goldProtection")}
                />
                <DcSliderRow
                  line={12}
                  label="Толщина векторных стрелок"
                  value={store.espLineWidth}
                  min={1}
                  max={5}
                  step={0.2}
                  unit="px"
                  onChange={store.setEspLineWidth}
                />
              </DcCodeCard>
            </div>
          ) : mod.id === "MiniHud" ? (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="ПЛАВАЮЩИЙ МИНИ-HUD" count="2" icon={<Activity />}>
                <DcBoolRow
                  line={10}
                  label="Показать плавающий Мини-HUD"
                  checked={store.miniHudVisible}
                  onChange={store.setMiniHudVisible}
                />
                <DcBoolRow
                  line={11}
                  label="Прозрачный оверлей поверх игры"
                  checked={store.espEnabled}
                  onChange={store.setEspEnabled}
                />
              </DcCodeCard>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title="МЕТКИ И СТАТУСЫ В БОЮ" count="6" icon={<Layers />}>
                <DcBoolRow
                  line={10}
                  label="Следующий ранг (Р2→Р7)"
                  checked={store.espLayers.nextRank}
                  onChange={() => store.toggleEspLayer("nextRank")}
                />
                <DcBoolRow
                  line={11}
                  label="DPS в каждой клетке"
                  checked={store.espLayers.cellDps}
                  onChange={() => store.toggleEspLayer("cellDps")}
                />
                <DcBoolRow
                  line={12}
                  label="Счётчик призывов (+N)"
                  checked={store.espLayers.summonCounter}
                  onChange={() => store.toggleEspLayer("summonCounter")}
                />
                <DcBoolRow
                  line={13}
                  label="Стеки Мечей и Утильщика"
                  checked={store.espLayers.stacks}
                  onChange={() => store.toggleEspLayer("stacks")}
                />
                <DcBoolRow
                  line={14}
                  label="Помощник уклонения УДАР"
                  checked={store.espLayers.dodgeHelper}
                  onChange={() => store.toggleEspLayer("dodgeHelper")}
                />
                <DcBoolRow
                  line={15}
                  label="Срез брони на линии врагов"
                  checked={store.espLayers.armorShred}
                  onChange={() => store.toggleEspLayer("armorShred")}
                />
              </DcCodeCard>
              <DcCodeCard title="ТАКТИЧЕСКИЕ СЛОИ HUD" count="7" icon={<Zap />}>
                <DcBoolRow
                  line={16}
                  label="Таймер босса и угроза волны"
                  checked={store.espLayers.bossThreat}
                  onChange={() => store.toggleEspLayer("bossThreat")}
                />
                <DcBoolRow
                  line={17}
                  label="Кольца КД героя и заклинания"
                  checked={store.espLayers.abilityRings}
                  onChange={() => store.toggleEspLayer("abilityRings")}
                />
                <DcBoolRow
                  line={18}
                  label="MVP-керри и живой DPS"
                  checked={store.espLayers.dpsMvp}
                  onChange={() => store.toggleEspLayer("dpsMvp")}
                />
                <DcBoolRow
                  line={19}
                  label="Шкала маны до призыва"
                  checked={store.espLayers.manaProgress}
                  onChange={() => store.toggleEspLayer("manaProgress")}
                />
                <DcBoolRow
                  line={20}
                  label="Рамка переполнения (14–15/15)"
                  checked={store.espLayers.boardPressure}
                  onChange={() => store.toggleEspLayer("boardPressure")}
                />
                <DcBoolRow
                  line={21}
                  label="Мини-разведка соперника"
                  checked={store.espLayers.opponentHud}
                  onChange={() => store.toggleEspLayer("opponentHud")}
                />
                <DcBoolRow
                  line={22}
                  label="Линии синергии архетипа"
                  checked={store.espLayers.synergyLinks}
                  onChange={() => store.toggleEspLayer("synergyLinks")}
                />
              </DcCodeCard>
            </div>
          )
        ) : mod.file === "Decks.py" ? (
          <div className="space-y-3.5">
            <DcCodeCard
              title="ЖИВАЯ КОЛОДА ИЗ ПАМЯТИ"
              count={store.detectedDeck.length}
              icon={<Layers />}
            >
              <div className="flex flex-wrap items-center justify-between gap-2 pb-2 text-[12px]">
                <span className="text-[var(--dc-ink-300)]">
                  Определено:{" "}
                  <strong className="font-medium text-[var(--dc-accent)]">
                    {store.detectedArchetype || "Ожидание памяти WinRR.exe"}
                  </strong>
                </span>
                <button
                  type="button"
                  onClick={store.autoDetectDeck}
                  className="h-7 cursor-pointer rounded-[6px] border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2.5 text-[11px] font-medium text-[var(--dc-accent)] transition-opacity hover:opacity-90"
                >
                  Включить авто-определение
                </button>
              </div>
              {store.detectedDeck.length > 0 ? (
                <div className="grid grid-cols-5 gap-2">
                  {store.detectedDeck.map((card, i) => (
                    <div
                      key={`${card.slug}-${i}`}
                      className="flex flex-col items-center gap-1 rounded-[7px] border border-[var(--dc-border)] bg-[var(--dc-well)] px-1.5 py-2 text-center"
                    >
                      <img
                        src={`./unit_icons/${card.slug}.png`}
                        alt={card.name}
                        draggable={false}
                        className="size-8 select-none object-contain"
                      />
                      <span className="w-full truncate text-[11px] text-[var(--dc-ink-100)]">
                        {card.name}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="py-2 font-mono-num text-[11px] text-[var(--dc-comment)]">
                  // Начните матч с активным чтением памяти, чтобы увидеть 5 карт руки
                </p>
              )}
            </DcCodeCard>

            <DcCodeCard title="АРХЕТИПЫ И ЛОГИКА СОВЕТА" count="7" icon={<Sparkles />}>
              <div className="flex flex-wrap gap-2 pb-2">
                {(
                  [
                    "Авто",
                    "Культист",
                    "Танцовщица",
                    "Инквизитор",
                    "Монах",
                    "ДХ",
                    "Универсал",
                  ] as DeckArchetype[]
                ).map((arch) => (
                  <button
                    key={arch}
                    type="button"
                    onClick={() => {
                      store.setDeckArchetype(arch);
                      store.showToast(`Выбран архетип колоды: ${arch}`);
                    }}
                    className={cn(
                      "h-8 cursor-pointer rounded-[6px] border px-3 text-[12px] font-medium transition-colors",
                      store.deckArchetype === arch
                        ? "border-[var(--accent-border)] bg-[var(--accent-tint)] text-[var(--dc-accent)]"
                        : "border-[var(--dc-border)] bg-black/25 text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]",
                    )}
                  >
                    {arch}
                  </button>
                ))}
              </div>
              <DcBoolRow
                line={12}
                label="Защита центрального креста"
                checked={store.rankGuardEnabled}
                onChange={store.setRankGuardEnabled}
              />
            </DcCodeCard>
          </div>
        ) : mod.file === "Hotkeys.py" ? (
          <DcCodeCard title="КАРТА ГОРЯЧИХ КЛАВИШ" count={HOTKEYS_TABLE.length} icon={<Keyboard />}>
            <div className="divide-y divide-[var(--dc-border)] font-mono-num text-[12px]">
              {HOTKEYS_TABLE.map((row, idx) => (
                <div key={row.key} className="flex items-center justify-between py-2">
                  <div className="flex items-center gap-3">
                    <span className="w-5 text-right text-[11px] text-[var(--dc-gutter)]">
                      {idx + 10}
                    </span>
                    <span className="font-sans text-[var(--dc-ink-200)]">{row.action}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-[var(--dc-comment)]">{row.scope}</span>
                    <kbd className="rounded border border-[var(--dc-border-strong)] bg-black/30 px-2 py-0.5 text-[11px] text-[var(--dc-accent)]">
                      {row.key}
                    </kbd>
                  </div>
                </div>
              ))}
            </div>
          </DcCodeCard>
        ) : mod.file === "Telegram.py" ? (
          <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
            <DcCodeCard title="ПОДКЛЮЧЕНИЕ TELEGRAM-БОТА" count="4" icon={<Send />}>
              <label className="flex flex-col gap-1 text-[12px]">
                <span className="text-[var(--dc-ink-300)]">Токен бота</span>
                <input
                  type="password"
                  value={store.tgToken}
                  onChange={(e) => store.setTgToken(e.target.value)}
                  className="h-8 rounded-[6px] border border-[var(--dc-border)] bg-black/30 px-2.5 font-mono-num text-[12px] text-[var(--dc-ink-100)]"
                />
              </label>
              <label className="flex flex-col gap-1 text-[12px]">
                <span className="text-[var(--dc-ink-300)]">ID чата</span>
                <input
                  type="text"
                  value={store.tgChatId}
                  onChange={(e) => store.setTgChatId(e.target.value)}
                  className="h-8 rounded-[6px] border border-[var(--dc-border)] bg-black/30 px-2.5 font-mono-num text-[12px] text-[var(--dc-ink-100)]"
                />
              </label>
              <label className="flex flex-col gap-1 text-[12px]">
                <span className="text-[var(--dc-ink-300)]">Прокси (опционально)</span>
                <input
                  type="text"
                  placeholder="socks5://127.0.0.1:1080"
                  value={store.tgProxy}
                  onChange={(e) => store.setTgProxy(e.target.value)}
                  className="h-8 rounded-[6px] border border-[var(--dc-border)] bg-black/30 px-2.5 font-mono-num text-[12px] text-[var(--dc-ink-100)]"
                />
              </label>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={store.testTelegram}
                  className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[6px] bg-[var(--dc-accent)] px-3 text-[12px] font-semibold text-[#050808]"
                >
                  <Send className="size-3.5" />
                  Проверить отправку
                </button>
                {store.tgTestResult ? (
                  <span className="text-[11px] text-[var(--dc-accent)]">
                    {store.tgTestResult}
                  </span>
                ) : null}
              </div>
            </DcCodeCard>

            <DcCodeCard title="СЦЕНАРИИ УВЕДОМЛЕНИЙ" count="2" icon={<Activity />}>
              <DcBoolRow
                line={10}
                label="Отчёты после каждого матча"
                checked={store.tgNotifyMatches}
                onChange={store.setTgNotifyMatches}
              />
              <DcBoolRow
                line={11}
                label="Тревоги (угроза >80%, сбой фарма)"
                checked={store.tgSmartAlerts}
                onChange={store.setTgSmartAlerts}
              />
            </DcCodeCard>
          </div>
        ) : mod.id === "MenuConfig" ? (
          <div className="flex flex-col gap-3.5">
            {/* Top Quick-Preset Bar for GUI & Animations */}
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-[var(--dc-border)] bg-[var(--dc-card-bg)] px-3.5 py-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono-num text-[11px] font-medium uppercase tracking-[0.09em] text-[var(--dc-comment)]">
                  {t.presetsLabel}
                </span>
                <button
                  type="button"
                  onClick={() => store.applyVisualPreset("standard")}
                  className="h-7 cursor-pointer rounded-[6px] border border-[var(--accent-border)] bg-[var(--accent-tint)] px-2.5 font-mono-num text-[11px] font-medium text-[var(--dc-accent)] transition-opacity hover:opacity-90"
                >
                  {t.presetStd}
                </button>
                <button
                  type="button"
                  onClick={() => store.applyVisualPreset("max")}
                  className="h-7 cursor-pointer rounded-[6px] border border-[var(--dc-border-strong)] bg-black/30 px-2.5 font-mono-num text-[11px] text-[var(--dc-ink-100)] transition-colors hover:border-[var(--accent-border)] hover:text-[var(--dc-accent)]"
                >
                  {t.presetMax}
                </button>
                <button
                  type="button"
                  onClick={() => store.applyVisualPreset("quiet")}
                  className="h-7 cursor-pointer rounded-[6px] border border-[var(--dc-border-strong)] bg-black/30 px-2.5 font-mono-num text-[11px] text-[var(--dc-ink-300)] transition-colors hover:border-[var(--dc-border)] hover:text-[var(--dc-ink-100)]"
                >
                  {t.presetQuiet}
                </button>
              </div>
              <button
                type="button"
                onClick={store.resetAllSettings}
                className="h-7 cursor-pointer rounded-[6px] border border-[var(--dc-border)] bg-transparent px-2.5 font-mono-num text-[11px] text-[var(--dc-ink-300)] transition-colors hover:border-[var(--dc-border-strong)] hover:text-[var(--dc-ink-100)]"
              >
                {t.resetAll}
              </button>
            </div>

            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
              <DcCodeCard title={t.cardGeneral} count="6">
                <DcSelectRow
                  line={1}
                  label={t.rowLanguage}
                  value={store.language}
                  options={[
                    { value: "ru", label: "Русский" },
                    { value: "en", label: "English" },
                  ]}
                  onChange={(v) => {
                    const lang = v as UiLanguage;
                    store.setLanguage(lang);
                    store.showToast(lang === "en" ? "Language: English" : "Язык: Русский");
                  }}
                />
                <DcSelectRow
                  line={2}
                  label={t.rowMenuMode}
                  value={store.menuStyleMode}
                  options={[
                    { value: "Обычный", label: t.optNormal },
                    { value: "Компактный", label: t.optCompact },
                  ]}
                  onChange={(v) => {
                    store.setMenuStyleMode(v);
                    store.setDensity(v === "Компактный" ? "compact" : "standard");
                  }}
                />
                <DcSliderRow
                  line={3}
                  label={t.rowMenuSize}
                  value={Number((store.fontScale / 100).toFixed(2))}
                  min={0.8}
                  max={1.35}
                  step={0.05}
                  unit="f"
                  onChange={(v) => store.setFontScale(Math.round(v * 100))}
                />
                <DcBoolRow
                  line={4}
                  label={t.rowLiveBg}
                  checked={store.liveBackground}
                  onChange={store.setLiveBackground}
                />
                <DcBoolRow
                  line={5}
                  label={t.rowTutorial}
                  checked={store.tutorialActive}
                  onChange={(next) =>
                    next ? store.startTutorial() : store.skipTutorial()
                  }
                />
                <DcBoolRow
                  line={6}
                  label={t.rowDisableDxgi}
                  checked={store.disableDxgi}
                  onChange={store.setDisableDxgi}
                />
              </DcCodeCard>

              <DcCodeCard title={t.cardAtmosphere} count="6">
                <DcBoolRow
                  line={7}
                  label={t.rowNoise}
                  checked={store.noiseEnabled}
                  onChange={store.setNoiseEnabled}
                />
                <DcSliderRow
                  line={8}
                  label={t.rowNoiseStrength}
                  value={store.noiseStrength}
                  min={0}
                  max={60}
                  onChange={store.setNoiseStrength}
                />
                <DcBoolRow
                  line={9}
                  label={t.rowScanlines}
                  checked={store.scanlinesEnabled}
                  onChange={store.setScanlinesEnabled}
                />
                <DcBoolRow
                  line={10}
                  label={t.rowCursorWake}
                  checked={store.cursorWakeEnabled}
                  onChange={store.setCursorWakeEnabled}
                />
                <DcSliderRow
                  line={11}
                  label={t.rowAuroraSpeed}
                  value={Number(store.auroraSpeed.toFixed(1))}
                  min={0.3}
                  max={2.0}
                  step={0.1}
                  unit="x"
                  onChange={store.setAuroraSpeed}
                />
                <DcSliderRow
                  line={12}
                  label={t.rowTintDepth}
                  value={store.themeTint}
                  min={0}
                  max={55}
                  step={1}
                  unit="%"
                  onChange={store.setThemeTint}
                />
              </DcCodeCard>

              <DcCodeCard title={t.cardAnimations} count="8">
                <DcBoolRow
                  line={13}
                  label={t.rowTextGlitches}
                  checked={store.glitchesEnabled}
                  onChange={store.setGlitchesEnabled}
                />
                <DcBoolRow
                  line={14}
                  label={t.rowCrtTears}
                  checked={store.crtTearEnabled}
                  onChange={store.setCrtTearEnabled}
                />
                <DcBoolRow
                  line={15}
                  label={t.rowDecodeSwitch}
                  checked={store.decodeOnSwitchEnabled}
                  onChange={store.setDecodeOnSwitchEnabled}
                />
                <DcBoolRow
                  line={16}
                  label={t.rowEcgPulse}
                  checked={store.ecgPulseEnabled}
                  onChange={store.setEcgPulseEnabled}
                />
                <DcBoolRow
                  line={17}
                  label={t.rowCompileBar}
                  checked={store.compileBarEnabled}
                  onChange={store.setCompileBarEnabled}
                />
                <DcBoolRow
                  line={18}
                  label={t.rowReaperAnim}
                  checked={store.reaperAnimEnabled}
                  onChange={store.setReaperAnimEnabled}
                />
                <DcBoolRow
                  line={19}
                  label={t.rowStartupIntro}
                  checked={store.startupIntroEnabled}
                  onChange={store.setStartupIntroEnabled}
                />
                <DcKeybindRow
                  line={20}
                  label={t.rowReplayIntro}
                  hotkey={t.runLabel}
                  onAction={store.replayIntro}
                />
              </DcCodeCard>

              <DcCodeCard title={t.cardInterface} count="5">
                <DcBoolRow
                  line={19}
                  label={t.rowUiTransitions}
                  checked={store.uiTransitionsEnabled}
                  onChange={store.setUiTransitionsEnabled}
                />
                <DcSliderRow
                  line={20}
                  label={t.rowAnimSpeed}
                  value={Number(store.animSpeed.toFixed(1))}
                  min={0.5}
                  max={2.0}
                  step={0.1}
                  unit="x"
                  onChange={store.setAnimSpeed}
                />
                <DcBoolRow
                  line={21}
                  label={t.rowFooterHints}
                  checked={store.footerHintsEnabled}
                  onChange={store.setFooterHintsEnabled}
                />
                <DcSelectRow
                  line={22}
                  label={t.rowQuality}
                  value={store.menuQuality}
                  options={[
                    { value: "Высокий", label: t.optHigh },
                    { value: "Средний", label: t.optMedium },
                    { value: "Низкий", label: t.optLow },
                  ]}
                  onChange={store.setMenuQuality}
                />
                <DcKeybindRow
                  line={23}
                  label={t.rowRestartTour}
                  hotkey={t.runLabel}
                  onAction={store.startTutorial}
                />
              </DcCodeCard>
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
            <DcCodeCard title="СИСТЕМА И ЗАХВАТ" count="5" icon={<SlidersHorizontal />}>
              <DcSliderRow
                line={10}
                label="Масштаб шрифта"
                value={store.fontScale}
                min={80}
                max={135}
                step={5}
                unit="%"
                onChange={store.setFontScale}
              />
              <DcSelectRow
                line={11}
                label="Плотность интерфейса"
                value={store.density}
                options={[
                  { value: "compact", label: "Плотная" },
                  { value: "standard", label: "Стандарт" },
                  { value: "spacious", label: "Свободная" },
                ]}
                onChange={(v) => store.setDensity(v as DensityMode)}
              />
              <DcSelectRow
                line={12}
                label="Источник доски 3×5"
                value={store.captureSource}
                options={[
                  { value: "memory", label: "Память WinRR.exe" },
                  { value: "cv", label: "DXGI + CV" },
                  { value: "hybrid", label: "Гибрид" },
                ]}
                onChange={(v) => store.setCaptureSource(v as CaptureSource)}
              />
              <DcBoolRow
                line={13}
                label="Отключить DXGI (только память)"
                checked={store.disableDxgi}
                onChange={store.setDisableDxgi}
              />
              <div className="flex flex-wrap gap-2 border-t border-[var(--dc-border)] pt-2">
                <button
                  type="button"
                  onClick={() => {
                    store.setActiveFile("Theme.py");
                    store.setActiveModuleId("ThemeSelector");
                  }}
                  className="h-7 cursor-pointer rounded-[6px] border border-[var(--accent-border)] bg-[var(--accent-tint)] px-3 text-[11px] font-medium text-[var(--dc-accent)]"
                >
                  Открыть Theme.py (11 тем)
                </button>
                <button
                  type="button"
                  onClick={store.resetAllSettings}
                  className="h-7 cursor-pointer rounded-[6px] border border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] px-3 text-[11px] font-medium text-[var(--sem-stop)]"
                >
                  Сбросить всё
                </button>
              </div>
            </DcCodeCard>

            <DcCodeCard title="ВИДИМЫЕ БЛОКИ НА ЭКРАНЕ БОЯ" count="11">
              {VISIBILITY_LABELS.map((item, i) => (
                <DcBoolRow
                  key={item.key}
                  line={14 + i}
                  label={item.label}
                  checked={store.visibility[item.key]}
                  onChange={() => store.toggleVisibility(item.key)}
                />
              ))}
            </DcCodeCard>
          </div>
        )}
      </motion.div>
    </AnimatePresence>
  );
}
