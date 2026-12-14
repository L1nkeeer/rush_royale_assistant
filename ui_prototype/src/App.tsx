import { useEffect, useMemo, useRef, useState } from "react";
import { MotionConfig } from "motion/react";
import {
  AlertOctagon,
  BarChart3,
  Bot,
  Eye,
  Layers,
  Pause,
  Play,
  Settings,
  SlidersHorizontal,
  Sparkles,
  Swords,
  Zap,
} from "lucide-react";
import type { CommandItem } from "@/components/21st/CommandPalette";
import { AnimatedAtmosphere } from "@/components/deadcode/AnimatedAtmosphere";
import { DeadCodeTopBar } from "@/components/deadcode/DeadCodeTopBar";
import { ExplorerRail } from "@/components/deadcode/ExplorerRail";
import { ModuleInspector } from "@/components/deadcode/ModuleInspector";
import { ModuleListPane } from "@/components/deadcode/ModuleListPane";
import { OnboardingTour } from "@/components/deadcode/OnboardingTour";
import { StartupIntroOverlay } from "@/components/deadcode/StartupIntroOverlay";
import { StatusFooter } from "@/components/deadcode/StatusFooter";
import { SystemNoticeModal } from "@/components/deadcode/SystemNoticeModal";
import { MiniHud } from "@/components/overlays/MiniHud";
import { SettingsModal } from "@/components/settings/SettingsModal";
import { cn } from "@/lib/utils";
import { useAssistantState } from "@/state/useAssistantState";

export function App() {
  const store = useAssistantState();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const grepInputRef = useRef<HTMLInputElement | null>(null);

  const commandItems: CommandItem[] = useMemo(
    () => [
      {
        id: "mod-live",
        label: "LiveArena — Живая арена и Совет ИИ",
        description: "Combat.py · поле 3×5, телеметрия и подсказки ShadowAI",
        group: "Модули",
        icon: <Swords />,
        shortcut: "F6",
        keywords: ["бой", "арена", "главная"],
      },
      {
        id: "mod-farm",
        label: "FarmCycle — Авто-фарм",
        description: "AutoFarm.py · серийные бои Кооп и PvP",
        group: "Модули",
        icon: <Bot />,
        keywords: ["фарм", "кооп"],
      },
      {
        id: "mod-analytics",
        label: "MatchRecorder — Матчи, реплеи и обучение ИИ",
        description: "Analytics.py · KPI, До/После, лента событий",
        group: "Модули",
        icon: <BarChart3 />,
        keywords: ["аналитика", "реплей", "обучение"],
      },
      {
        id: "mod-tools",
        label: "GridCalib3x5 — Инструменты и калибровка",
        description: "Tools.py · окно, сетка 3×5, датасет и диагностика",
        group: "Модули",
        icon: <SlidersHorizontal />,
        keywords: ["калибровка", "датасет", "окно"],
      },
      {
        id: "act-merge",
        label: `Выполнить совет ИИ (${store.recommendation.title})`,
        description: "Сделать лучший рекомендованный ход",
        group: "Боевые действия",
        icon: <Zap />,
        shortcut: "F8",
        keywords: ["слить", "ход"],
      },
      {
        id: "act-summon",
        label: "Призвать пешку за ману",
        description: `Стоимость призыва: ${store.summonCost}`,
        group: "Боевые действия",
        icon: <Sparkles />,
        shortcut: "F7",
        keywords: ["призыв", "мана"],
      },
      {
        id: "act-estop",
        label: "Аварийный стоп автоматизации",
        description: "Мгновенно перевести слияния в Ручной и остановить фарм",
        group: "Безопасность",
        icon: <AlertOctagon />,
        shortcut: "F10",
        keywords: ["стоп", "авария", "отмена"],
      },
      {
        id: "act-hud",
        label: store.miniHudVisible ? "Скрыть Мини-HUD" : "Показать Мини-HUD",
        description: "Компактная плавающая плашка RUSHCODE",
        group: "Поверхности",
        icon: <Eye />,
        keywords: ["hud", "панель"],
      },
      {
        id: "act-esp",
        label: store.espEnabled ? "Выключить ESP-оверлей" : "Включить ESP-оверлей",
        description: "Векторные стрелки слияний и защита Р3+",
        group: "Поверхности",
        icon: <Layers />,
        keywords: ["esp", "оверлей", "стрелки"],
      },
      {
        id: "act-session-toggle",
        label:
          store.sessionState === "running"
            ? "Поставить сессию на паузу"
            : "Запустить сессию анализа",
        description: "Управление циклом захвата и записи",
        group: "Сессия",
        icon: store.sessionState === "running" ? <Pause /> : <Play />,
        shortcut: "F6",
        keywords: ["старт", "пауза"],
      },
      {
        id: "open-config",
        label: "Config.py — Меню, шум, глитчи и видимость",
        description: "Открыть настройки внешнего вида в инспекторе",
        group: "Клиент",
        icon: <Settings />,
        shortcut: "Ctrl+,",
        keywords: ["тема", "цвет", "telegram", "настройки", "шум"],
      },
      {
        id: "open-tutorial",
        label: "Пройти обучение по интерфейсу (1/9)",
        description: "Интерактивный гид со Жнецом по всем зонам окна",
        group: "Клиент",
        icon: <Sparkles />,
        keywords: ["обучение", "гид", "тур"],
      },
      {
        id: "replay-intro",
        label: "Повторить 3D ASCII-заставку RUSHCODE",
        description: "Запустить стартовую 3D-анимацию звезды заново",
        group: "Клиент",
        icon: <Sparkles />,
        keywords: ["заставка", "интро", "intro", "звезда"],
      },
    ],
    [store],
  );

  const handleCommandSelect = (item: CommandItem) => {
    switch (item.id) {
      case "mod-live":
        store.setActiveFile("Combat.py");
        store.setActiveModuleId("LiveArena");
        break;
      case "mod-farm":
        store.setActiveFile("AutoFarm.py");
        store.setActiveModuleId("FarmCycle");
        break;
      case "mod-analytics":
        store.setActiveFile("Analytics.py");
        store.setActiveModuleId("MatchRecorder");
        break;
      case "mod-tools":
        store.setActiveFile("Tools.py");
        store.setActiveModuleId("GridCalib3x5");
        break;
      case "act-merge":
        store.executeBestMove();
        break;
      case "act-summon":
        store.summonPawn();
        break;
      case "act-estop":
        store.emergencyStop();
        break;
      case "act-hud":
        store.setMiniHudVisible(!store.miniHudVisible);
        break;
      case "act-esp":
        store.setEspEnabled(!store.espEnabled);
        break;
      case "act-session-toggle":
        store.setSessionState(
          store.sessionState === "running" ? "paused" : "running",
        );
        break;
      case "open-config":
        store.setActiveFile("Config.py");
        store.setActiveModuleId("MenuConfig");
        break;
      case "open-tutorial":
        store.startTutorial();
        break;
      case "replay-intro":
        store.replayIntro();
        break;
    }
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (store.bindingModuleId || store.introVisible) return;
      const target = e.target as HTMLElement | null;
      const inInput =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.tagName === "SELECT";

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
        e.preventDefault();
        grepInputRef.current?.focus();
        grepInputRef.current?.select();
        return;
      }

      if ((e.ctrlKey || e.metaKey) && e.key === ",") {
        e.preventDefault();
        store.setActiveFile("Config.py");
        store.setActiveModuleId("ThemeAndVisibility");
        return;
      }

      if (
        e.key === "F10" ||
        (e.key === "Escape" &&
          !paletteOpen &&
          !store.settingsOpen &&
          !store.activeNotice &&
          store.mergeMode === "autopilot")
      ) {
        e.preventDefault();
        store.emergencyStop();
        return;
      }

      if (inInput || paletteOpen || store.settingsOpen || store.activeNotice) return;

      if (e.key === "F6") {
        e.preventDefault();
        store.setSessionState(
          store.sessionState === "running" ? "paused" : "running",
        );
      } else if (e.key === "F7") {
        e.preventDefault();
        store.summonPawn();
      } else if (
        e.key === "F8" ||
        (e.code === "Space" && store.mergeMode === "hotkey")
      ) {
        e.preventDefault();
        store.executeBestMove();
      } else if (e.key === "F9") {
        e.preventDefault();
        store.setMergeMode(
          store.mergeMode === "autopilot" ? "hotkey" : "autopilot",
        );
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [paletteOpen, store]);

  return (
    <MotionConfig reducedMotion={store.uiTransitionsEnabled ? "never" : "always"}>
      <div
        className={cn(
          "flex h-screen w-screen flex-col overflow-hidden bg-[var(--dc-outer)] text-[var(--foreground)]",
          store.isDesktop ? "p-0" : "p-1.5 sm:p-2.5",
        )}
      >
        {/* Main DeadCode IDE Window Frame with living aurora fluid shader + 1:1 pixel grain */}
        <div
          className={cn(
            "dc-shell flex min-h-0 flex-1 overflow-hidden border border-[var(--dc-border)]",
            store.isDesktop && store.windowMaximized
              ? "rounded-none border-0 shadow-none"
              : store.isDesktop
                ? "rounded-[10px] shadow-none"
                : "rounded-[12px] shadow-[0_24px_80px_rgba(0,0,0,0.82)]",
          )}
        >
          <AnimatedAtmosphere
            liveBackground={store.liveBackground}
            noiseEnabled={store.noiseEnabled}
            noiseStrength={store.noiseStrength}
            scanlinesEnabled={store.scanlinesEnabled}
            cursorWakeEnabled={store.cursorWakeEnabled}
            auroraSpeed={store.auroraSpeed}
            crtTearEnabled={store.crtTearEnabled}
            glitchesEnabled={store.glitchesEnabled}
            accentHex={store.themeAccent}
            tintPct={store.themeTint}
            themeMode={store.themeMode}
            quality={store.menuQuality}
          />
        {/* Pane 1: Explorer Rail (RUSHCODE v7.0 · МОДУЛИ / КЛИЕНТ) */}
        <ExplorerRail store={store} />

        {/* Panes 2 & 3 Container: TopBar + Middle Module List + Right Inspector + Bottom Pulse Footer */}
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <DeadCodeTopBar
            store={store}
            commandItems={commandItems}
            onCommandSelect={handleCommandSelect}
            paletteOpen={paletteOpen}
            onPaletteOpenChange={setPaletteOpen}
            grepInputRef={grepInputRef}
          />

          {store.emergencyNotice ? (
            <div
              role="alert"
              className="flex shrink-0 items-center justify-between border-b border-[var(--sem-stop-border)] bg-[var(--sem-stop-bg)] px-4 py-1.5 text-[12px] font-medium text-[var(--dc-ink-100)]"
            >
              <span className="flex items-center gap-2">
                <AlertOctagon className="size-4 text-[var(--sem-stop)]" />
                {store.emergencyNotice}
              </span>
              <span className="font-mono-num text-[11px] text-[var(--sem-stop)]">
                Режим: Ручной
              </span>
            </div>
          ) : null}

          <div className="flex min-h-0 flex-1 overflow-hidden">
            {/* Pane 2: Numbered Module List */}
            <ModuleListPane store={store} />

            {/* Pane 3: Right Live Arena or Code-Card Inspector */}
            <main
              className={cn(
                "min-w-0 flex-1 overflow-hidden transition-shadow",
                store.tutorialActive &&
                  store.tutorialStep === 4 &&
                  "ring-2 ring-[var(--dc-accent)] ring-inset",
              )}
            >
              <ModuleInspector store={store} />
            </main>
          </div>

          <StatusFooter store={store} />
        </div>
      </div>

      {!store.isDesktop ? <MiniHud store={store} /> : null}
      <SettingsModal store={store} />
      <SystemNoticeModal store={store} />
      <OnboardingTour store={store} />
      <StartupIntroOverlay
        key={store.introRunId}
        visible={store.introVisible}
        isDesktop={store.isDesktop}
        onComplete={store.dismissIntro}
      />

      {store.toast ? (
        <div
          role="status"
          className="fixed right-5 bottom-12 z-50 rounded-[7px] border border-[var(--accent-border)] bg-[#141D1B] px-3.5 py-2 font-mono-num text-[12px] font-medium text-[var(--dc-ink-100)] shadow-[0_12px_30px_rgba(0,0,0,0.65)]"
        >
          {store.toast}
        </div>
      ) : null}
      </div>
    </MotionConfig>
  );
}

export default App;
