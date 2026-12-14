import { useCallback, useEffect, useRef, useState } from "react";
import { DEADCODE_MODULES, type DeadCodeFileId } from "@/data/deadcodeCatalog";
import { DEADCODE_THEMES, type DeadCodeTheme } from "@/data/deadcodeThemes";
import {
  type DesktopNoticePayload,
  type DesktopSnapshot,
  type DesktopWindowInfo,
  type NativeToolId,
  type SavedConfigProfile,
  dispatchDesktopCommand,
  initDesktopBridge,
  isDesktopHost,
} from "@/lib/desktopBridge";
import type { UiLanguage } from "@/lib/i18n";
import {
  type ActionFeedEntry,
  type AiRecommendation,
  type AutoLabelItem,
  type BoardCell,
  COORDS,
  type DeckArchetype,
  type EspArrow,
  type EspLayers,
  type MergeMode,
  type RoomId,
  type ScenarioId,
  type SessionState,
  type VisibilityToggles,
  UNIT_META,
  WINDOWS_LIST,
  createBaseBoard,
  createReplayHistory,
  INITIAL_ARROWS,
  INITIAL_AUTOLABEL_QUEUE,
  INITIAL_FEED,
  INITIAL_RECOMMENDATION,
} from "@/data/mockGameData";

export type FarmMode = "coop_ch6" | "coop_endless" | "pvp";
export type CaptureSource = "memory" | "cv" | "hybrid";
export type DensityMode = "compact" | "standard" | "spacious";
export type DebugOverlayMode = "off" | "brief" | "detailed";
export type ModuleFilterTab = "all" | "enabled" | "bound";

/** Compute valid, non-stale ESP arrows strictly between occupied non-empty cells */
function computeValidArrows(board: BoardCell[]): EspArrow[] {
  const occupied = board.filter((c) => c.unit !== "empty");
  const out: EspArrow[] = [];

  const dryad = occupied.find((c) => c.unit === "dryad");
  const topCultist = occupied
    .filter((c) => c.unit === "cultist" && c.rank >= 2 && c.rank <= 5)
    .sort((a, b) => b.rank - a.rank)[0];
  if (dryad && topCultist && dryad.coord !== topCultist.coord) {
    out.push({
      id: "dyn-dryad",
      from: dryad.coord,
      to: topCultist.coord,
      kind: "dryad",
      label: `Повысить ${topCultist.name} ${topCultist.coord}`,
    });
  }

  const harlequin = occupied.find((c) => c.unit === "harlequin" && c.rank === 1);
  const targetR1 = occupied.find(
    (c) => (c.unit === "dryad" || c.unit === "cultist") && c.rank === 1 && c.coord !== harlequin?.coord,
  );
  if (harlequin && targetR1) {
    out.push({
      id: "dyn-hq",
      from: harlequin.coord,
      to: targetR1.coord,
      kind: "harlequin",
      label: `Скопировать ${targetR1.name} ${targetR1.coord}`,
    });
  }

  const scrapper = occupied.find((c) => c.unit === "scrapper");
  const fodder = occupied.find(
    (c) =>
      c.coord !== scrapper?.coord &&
      c.rank === 1 &&
      !c.centerCross &&
      c.unit !== "dryad" &&
      c.unit !== "scrapper",
  );
  if (scrapper && fodder) {
    out.push({
      id: "dyn-scrap",
      from: scrapper.coord,
      to: fodder.coord,
      kind: "scrapper",
      label: `Поглотить ${fodder.coord}`,
    });
  }

  // Fallback matching rank pairs if fewer than 1 arrow
  if (out.length === 0) {
    for (let i = 0; i < occupied.length; i++) {
      for (let j = i + 1; j < occupied.length; j++) {
        const a = occupied[i]!;
        const b = occupied[j]!;
        if (a.unit === b.unit && a.rank === b.rank && a.rank < 7) {
          out.push({
            id: `dyn-pair-${a.coord}-${b.coord}`,
            from: a.coord,
            to: b.coord,
            kind: "standard",
            label: `Слить ${a.coord} → ${b.coord}`,
          });
          return out;
        }
      }
    }
  }
  return out;
}

function createEmptyBoard(): BoardCell[] {
  return COORDS.map((coord, idx) => ({
    coord,
    row: Math.floor(idx / 5),
    col: idx % 5,
    unit: "empty",
    name: "Пусто",
    rank: 0,
    dps: 0,
    confidence: 0,
  }));
}

export function useAssistantState() {
  const [isDesktop] = useState<boolean>(() => isDesktopHost());
  const [windowMaximized, setWindowMaximized] = useState<boolean>(false);
  const [connectionLabel, setConnectionLabel] = useState<string>(() =>
    isDesktopHost() ? "ожидание запуска" : "WinRR.exe · 60 FPS",
  );
  const [remoteTotalDps, setRemoteTotalDps] = useState<number | null>(null);
  const applyingRemoteRef = useRef<boolean>(false);
  const localMergeLockUntilRef = useRef<number>(0);
  const localFarmLockUntilRef = useRef<number>(0);
  const localSessionLockUntilRef = useRef<number>(0);
  const localEspLockUntilRef = useRef<number>(0);
  const desktopHydratedRef = useRef<boolean>(false);
  const [boundHwnd, setBoundHwnd] = useState<number>(0);
  const [boundWindowTitle, setBoundWindowTitle] = useState<string>("");
  const [availableWindows, setAvailableWindows] = useState<DesktopWindowInfo[]>(() =>
    isDesktopHost()
      ? []
      : WINDOWS_LIST.map((w, i) => ({
          id: w.id,
          hwnd: 1000 + i,
          title: w.title,
          exe: w.exe,
          pid: w.pid,
          res: w.res,
          isGame: w.exe.toLowerCase().includes("winrr"),
        })),
  );
  const [calibrationProfiles, setCalibrationProfiles] = useState<string[]>(() =>
    isDesktopHost()
      ? ["По умолчанию"]
      : ["1920×1080 (По умолчанию)", "2560×1440 (2K Монитор)", "1280×720 (Оконный режим)"],
  );

  // DeadCode 3-pane navigation
  const [activeFile, setActiveFile] = useState<DeadCodeFileId>("Combat.py");
  const [activeModuleId, setActiveModuleId] = useState<string>("LiveArena");
  const [grepQuery, setGrepQuery] = useState("");
  const [grepCaseSensitive, setGrepCaseSensitive] = useState(false);
  const [grepRegex, setGrepRegex] = useState(false);
  const [moduleFilter, setModuleFilter] = useState<ModuleFilterTab>("all");
  const [savedConfigs, setSavedConfigs] = useState<SavedConfigProfile[]>(() =>
    isDesktopHost()
      ? []
      : [
          { id: "cfg-1", name: "Культист 1080p (Основной)", updated: "сегодня 17:40" },
          { id: "cfg-2", name: "Инквизитор Кооп Авто-фарм", updated: "вчера 22:15" },
          { id: "cfg-3", name: "Минимальный ESP · 2K", updated: "27.11 19:04" },
        ],
  );
  const [activeConfigId, setActiveConfigId] = useState(() =>
    isDesktopHost() ? "" : "cfg-1",
  );

  // DeadCode Theme Studio (Unreachable default)
  const [language, setLanguage] = useState<UiLanguage>("ru");
  const [activeThemeId, setActiveThemeId] = useState<string>("unreachable");
  const [themeAccent, setThemeAccent] = useState<string>("#8FE8CC");
  const [themeSurface, setThemeSurface] = useState<string>("#050808");
  const [themeTint, setThemeTint] = useState<number>(24);
  const [themeMode, setThemeMode] = useState<"dark" | "light">("dark");

  // DeadCode Menu atmosphere & graphics (matching Visual.java -> Menu screenshot)
  const [noiseEnabled, setNoiseEnabled] = useState<boolean>(true);
  const [noiseStrength, setNoiseStrength] = useState<number>(30);
  const [glitchesEnabled, setGlitchesEnabled] = useState<boolean>(true);
  const [decodeOnSwitchEnabled, setDecodeOnSwitchEnabled] = useState<boolean>(false);
  const [liveBackground, setLiveBackground] = useState<boolean>(true);
  const [scanlinesEnabled, setScanlinesEnabled] = useState<boolean>(true);
  const [cursorWakeEnabled, setCursorWakeEnabled] = useState<boolean>(true);
  const [auroraSpeed, setAuroraSpeed] = useState<number>(1.0);
  const [crtTearEnabled, setCrtTearEnabled] = useState<boolean>(true);
  const [ecgPulseEnabled, setEcgPulseEnabled] = useState<boolean>(true);
  const [compileBarEnabled, setCompileBarEnabled] = useState<boolean>(true);
  const [reaperAnimEnabled, setReaperAnimEnabled] = useState<boolean>(true);
  const [startupIntroEnabled, setStartupIntroEnabled] = useState<boolean>(true);
  const [introVisible, setIntroVisible] = useState<boolean>(true);
  const [introRunId, setIntroRunId] = useState<number>(1);
  const [uiTransitionsEnabled, setUiTransitionsEnabled] = useState<boolean>(true);
  const [animSpeed, setAnimSpeed] = useState<number>(1.0);
  const [footerHintsEnabled, setFooterHintsEnabled] = useState<boolean>(true);
  const [menuQuality, setMenuQuality] = useState<string>("Высокий");
  const [menuStyleMode, setMenuStyleMode] = useState<string>("Обычный");

  // DeadCode interactive 9-step Onboarding Tour with animated Guide Reaper
  const [tutorialActive, setTutorialActive] = useState<boolean>(false);
  const [tutorialStep, setTutorialStep] = useState<number>(1);
  const [hoveredModuleDoc, setHoveredModuleDoc] = useState<string | null>(null);

  // DeadCode inline per-module keybinds (@Bind("...") synced between list & inspector)
  const [moduleBinds, setModuleBinds] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const mod of DEADCODE_MODULES) {
      if (mod.bind) initial[mod.id] = mod.bind;
    }
    return initial;
  });
  const [bindingModuleId, setBindingModuleId] = useState<string | null>(null);

  // Combat tuning
  const [mergeDelaySec, setMergeDelaySec] = useState(0.6);
  const [spellThreatThreshold, setSpellThreatThreshold] = useState(0);
  const [autoUpgradeMaxLevel, setAutoUpgradeMaxLevel] = useState(5);
  const [upgradeManaReserve, setUpgradeManaReserve] = useState(0);
  const [upgradePriority, setUpgradePriority] = useState<
    "dps_only" | "selected_slots" | "dps_first" | "cheapest" | "even"
  >("dps_only");
  const [upgradeSlots, setUpgradeSlots] = useState<number[]>([]);
  const [heroMinCooldownSec, setHeroMinCooldownSec] = useState(15);
  const [heroTriggerMode, setHeroTriggerMode] = useState<"always" | "danger_55" | "boss_crit">("always");
  const [eventBarrelCooldownSec, setEventBarrelCooldownSec] = useState(4.0);
  const [eventBarrelFullDelaySec, setEventBarrelFullDelaySec] = useState(1.5);
  const [summonCooldownSec, setSummonCooldownSec] = useState(1.0);
  const [minConfidencePct, setMinConfidencePct] = useState(60);
  const [selectedTargetClasses, setSelectedTargetClasses] = useState<string[]>([
    "cultist",
    "dryad",
    "harlequin",
    "scrapper",
    "sword",
  ]);
  const [rankGuardEnabled, setRankGuardEnabled] = useState(true);
  const [farmLobbyAuto, setFarmLobbyAuto] = useState(true);

  const [room, setRoom] = useState<RoomId>("combat");
  const [scenario, setScenario] = useState<ScenarioId>(() =>
    isDesktopHost() ? "idle" : "recording",
  );
  const [sessionState, setSessionState] = useState<SessionState>(() =>
    isDesktopHost() ? "stopped" : "running",
  );
  const [mergeMode, setMergeMode] = useState<MergeMode>(() =>
    isDesktopHost() ? "manual" : "hotkey",
  );
  const [deckArchetype, setDeckArchetype] = useState<DeckArchetype>(() =>
    isDesktopHost() ? "Авто" : "Культист",
  );

  // Live telemetry
  const [wave, setWave] = useState(() => (isDesktopHost() ? 0 : 7));
  const [waveTimerSec, setWaveTimerSec] = useState(() => (isDesktopHost() ? 0 : 28));
  const [upcomingBoss, setUpcomingBoss] = useState(() => (isDesktopHost() ? "" : "WARLOCK"));
  const [mana, setMana] = useState(() => (isDesktopHost() ? 0 : 640));
  const [summonCost, setSummonCost] = useState(() => (isDesktopHost() ? 10 : 190));
  const [threatPct, setThreatPct] = useState(() => (isDesktopHost() ? 0 : 32));
  const [board, setBoard] = useState<BoardCell[]>(() =>
    isDesktopHost() ? createEmptyBoard() : createBaseBoard(),
  );
  const [arrows, setArrows] = useState<EspArrow[]>(() =>
    isDesktopHost() ? [] : INITIAL_ARROWS,
  );
  const [recommendation, setRecommendation] = useState<AiRecommendation>(() =>
    isDesktopHost()
      ? {
          id: "idle-rec",
          actionType: "hold",
          title: "Ожидание захвата",
          confidence: 0,
          reasons: ["Запустите захват или выберите окно WinRR.exe."],
          alternatives: [],
          lastMoveEval: { move: "Ожидание", verdict: "Норма", agreementPct: 0 },
        }
      : INITIAL_RECOMMENDATION,
  );
  const [dpsHistory, setDpsHistory] = useState<number[]>(() =>
    isDesktopHost()
      ? [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
      : [248000, 261000, 275000, 289000, 304000, 312000, 326000, 334000, 339200, 344800],
  );
  const [threatHistory, setThreatHistory] = useState<number[]>(() =>
    isDesktopHost() ? [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] : [18, 22, 20, 25, 29, 27, 31, 30, 34, 32],
  );
  const [agreementHistory, setAgreementHistory] = useState<number[]>(() =>
    isDesktopHost() ? [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] : [82, 85, 84, 88, 87, 90, 89, 92, 91, 91],
  );

  const [heroReadyInSec, setHeroReadyInSec] = useState(0);
  const [opponentMana, setOpponentMana] = useState(() => (isDesktopHost() ? 0 : 520));
  const [opponentHero, setOpponentHero] = useState(() =>
    isDesktopHost() ? "—" : "Снежинка (КД 9с)",
  );
  const [enemyHpRatio, setEnemyHpRatio] = useState(() => (isDesktopHost() ? 0 : 64));
  const [recognitionConf, setRecognitionConf] = useState(() => (isDesktopHost() ? 0 : 98.4));

  // Automation toggles
  const [autoSummon, setAutoSummon] = useState(true);
  const [autoHero, setAutoHero] = useState(true);
  const [autoSpell, setAutoSpell] = useState(true);
  const [autoUpgrade, setAutoUpgrade] = useState(true);
  const [autoModifier, setAutoModifier] = useState(true);
  const [eventBarrel, setEventBarrel] = useState(true);
  const [emergencyNotice, setEmergencyNotice] = useState<string | null>(null);

  // Over-game surfaces
  const [miniHudVisible, setMiniHudVisible] = useState(false);
  const [espEnabled, setEspEnabled] = useState(true);
  const [espLayers, setEspLayers] = useState<EspLayers>({
    mergeArrows: true,
    goldProtection: true,
    nextRank: true,
    cellDps: true,
    summonCounter: true,
    dodgeHelper: true,
    stacks: true,
    armorShred: true,
    bossThreat: true,
    abilityRings: true,
    dpsMvp: true,
    manaProgress: true,
    boardPressure: true,
    opponentHud: true,
    synergyLinks: true,
  });
  const [espLineWidth, setEspLineWidth] = useState(2.2);
  const [espOpacity, setEspOpacity] = useState(88);
  const [detectedDeck, setDetectedDeck] = useState<{ slug: string; name: string }[]>(() =>
    isDesktopHost()
      ? []
      : [
          { slug: "cultist", name: "Культист" },
          { slug: "dryad", name: "Дриада" },
          { slug: "harlequin", name: "Арлекин" },
          { slug: "scrapper", name: "Утильщик" },
          { slug: "sword", name: "Мечник" },
        ],
  );
  const [detectedArchetype, setDetectedArchetype] = useState<string>(() =>
    isDesktopHost() ? "" : "Культист",
  );
  const [bossArmorShred, setBossArmorShred] = useState<number>(() =>
    isDesktopHost() ? 0 : 38,
  );

  const [previewDebug, setPreviewDebug] = useState<DebugOverlayMode>("off");
  const [selectedCoord, setSelectedCoord] = useState<string>("A3");

  // Auto-farm
  const [farmMode, setFarmMode] = useState<FarmMode>("coop_ch6");
  const [farmBattleLimit, setFarmBattleLimit] = useState(0);
  const [farmRunning, setFarmRunning] = useState(false);
  const [farmStage, setFarmStage] = useState(2);
  const [farmAutoAccept, setFarmAutoAccept] = useState(true);
  const [farmStopLowRate, setFarmStopLowRate] = useState(true);
  const [farmStats, setFarmStats] = useState(() =>
    isDesktopHost()
      ? {
          battles: 0,
          wins: 0,
          gold: 0,
          avgWave: 0,
          wavesCleared: 0,
          endlessMin: 0,
          elapsedMin: 0,
        }
      : {
          battles: 14,
          wins: 13,
          gold: 28450,
          avgWave: 24.6,
          wavesCleared: 344,
          endlessMin: 48,
          elapsedMin: 112,
        },
  );

  // Analytics & Training
  const [feed, setFeed] = useState<ActionFeedEntry[]>(() =>
    isDesktopHost() ? [] : INITIAL_FEED,
  );
  const [replays] = useState(() => createReplayHistory());
  const [trainingProgress, setTrainingProgress] = useState<number | null>(null);
  const [modelVersion, setModelVersion] = useState(() =>
    isDesktopHost() ? "ShadowAI · готова" : "ShadowAI v2.4 · 142 матча",
  );
  const [matchStats, setMatchStats] = useState(() =>
    isDesktopHost()
      ? {
          durationSec: 0,
          statesCount: 0,
          actionsCount: 0,
          mergesCount: 0,
          upgradesCount: 0,
          abilitiesCount: 0,
          replayBuffer: 0,
          dbQueue: 0,
          dbErrors: 0,
        }
      : {
          durationSec: 462,
          statesCount: 1842,
          actionsCount: 47,
          mergesCount: 19,
          upgradesCount: 11,
          abilitiesCount: 8,
          replayBuffer: 64,
          dbQueue: 0,
          dbErrors: 0,
        },
  );

  // Engineering tools
  const [selectedWindowId, setSelectedWindowId] = useState(() =>
    isDesktopHost() ? "" : "win-rr",
  );
  const [calibOffsetX, setCalibOffsetX] = useState(0);
  const [calibOffsetY, setCalibOffsetY] = useState(0);
  const [calibScale, setCalibScale] = useState(100);
  const [calibProfile, setCalibProfile] = useState(() =>
    isDesktopHost() ? "По умолчанию" : "1920×1080 (По умолчанию)",
  );
  const [autoLabelQueue, setAutoLabelQueue] = useState<AutoLabelItem[]>(
    INITIAL_AUTOLABEL_QUEUE,
  );
  const [assetScanStatus, setAssetScanStatus] = useState("Проверено: 184 эталона, расхождений 0");
  const [captureSource, setCaptureSource] = useState<CaptureSource>("hybrid");
  const [disableDxgi, setDisableDxgi] = useState(false);

  // Settings & Appearance compatibility
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [accentHue, setAccentHue] = useState(161);
  const [accentSat, setAccentSat] = useState(66);
  const [accentLight, setAccentLight] = useState(74);
  const [fontScale, setFontScale] = useState(100);
  const [density, setDensity] = useState<DensityMode>("standard");
  const [backdropPoster, setBackdropPoster] = useState(false);

  const [visibility, setVisibility] = useState<VisibilityToggles>({
    telemetryStrip: true,
    threatBar: true,
    dpsSparkline: true,
    opponentPanel: true,
    aiReasons: true,
    aiAlternatives: true,
    lastMoveEval: true,
    automationPanel: true,
    quickActions: true,
    sessionControls: true,
    debugOverlayControl: true,
  });

  const [tgToken, setTgToken] = useState(() =>
    isDesktopHost() ? "" : "7491028311:AAH_demo_token_masked",
  );
  const [tgChatId, setTgChatId] = useState(() =>
    isDesktopHost() ? "" : "418902114",
  );
  const [tgProxy, setTgProxy] = useState("");
  const [tgNotifyMatches, setTgNotifyMatches] = useState(true);
  const [tgSmartAlerts, setTgSmartAlerts] = useState(true);
  const [tgTestResult, setTgTestResult] = useState<string | null>(null);
  const [replayBufferCap, setReplayBufferCap] = useState(2000);
  const [toast, setToast] = useState<string | null>(null);
  const [activeNotice, setActiveNotice] = useState<DesktopNoticePayload | null>(null);
  const [lastNotice, setLastNotice] = useState<DesktopNoticePayload | null>(null);
  const [errorsCount, setErrorsCount] = useState<number>(0);

  const showToast = useCallback((msg: string) => setToast(msg), []);
  const dismissNotice = useCallback(() => setActiveNotice(null), []);
  const openLastNotice = useCallback(() => {
    if (lastNotice) setActiveNotice(lastNotice);
  }, [lastNotice]);
  const clearErrors = useCallback(() => {
    setErrorsCount(0);
    if (isDesktop) {
      dispatchDesktopCommand("clear_errors");
    }
  }, [isDesktop]);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 2800);
    return () => window.clearTimeout(t);
  }, [toast]);

  useEffect(() => {
    if (!emergencyNotice) return;
    const t = window.setTimeout(() => setEmergencyNotice(null), 3500);
    return () => window.clearTimeout(t);
  }, [emergencyNotice]);

  // Apply DeadCode theme CSS variables instantaneously
  useEffect(() => {
    const root = document.documentElement;
    root.style.setProperty("--dc-accent", themeAccent);
    root.style.setProperty("--dc-surface", themeSurface);
    root.style.setProperty("--dc-tint", liveBackground ? String(themeTint) : "0");
    root.style.setProperty(
      "--dc-noise-opacity",
      noiseEnabled ? (noiseStrength * 0.0016).toFixed(4) : "0",
    );
    root.style.setProperty("--font-scale", (fontScale / 100).toFixed(2));
    root.dataset.themeMode = themeMode;
    root.style.setProperty(
      "--density-pad",
      density === "compact" ? "8px" : density === "spacious" ? "16px" : "12px",
    );
    root.style.setProperty(
      "--density-gap",
      density === "compact" ? "6px" : density === "spacious" ? "14px" : "10px",
    );
  }, [
    themeAccent,
    themeSurface,
    themeTint,
    liveBackground,
    noiseEnabled,
    noiseStrength,
    themeMode,
    fontScale,
    density,
  ]);

  const applyDeadCodeTheme = useCallback((theme: DeadCodeTheme) => {
    setActiveThemeId(theme.id);
    setThemeAccent(theme.accent);
    setThemeSurface(theme.surface);
    setThemeTint(theme.tint);
    setThemeMode(theme.mode);
  }, []);

  const setCustomAccentColor = useCallback((hex: string) => {
    setActiveThemeId("custom");
    setThemeAccent(hex);
  }, []);

  const setCustomSurfaceColor = useCallback((hex: string, mode: "dark" | "light") => {
    setActiveThemeId("custom");
    setThemeSurface(hex);
    setThemeMode(mode);
  }, []);

  const boardCount = board.filter((c) => c.unit !== "empty").length;
  const computedBoardDps = board.reduce((acc, c) => acc + c.dps, 0);
  const totalDps = remoteTotalDps !== null ? remoteTotalDps : computedBoardDps;

  const toggleTargetClass = useCallback((id: string) => {
    setSelectedTargetClasses((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  }, []);

  const isModuleEnabled = useCallback(
    (moduleId: string): boolean => {
      switch (moduleId) {
        case "LiveArena":
          return sessionState === "running" && scenario !== "idle";
        case "AiAdvisor":
          return scenario !== "idle";
        case "AutoMerge":
          return mergeMode !== "manual";
        case "AutoSummon":
          return autoSummon;
        case "AutoHero":
          return autoHero;
        case "AutoSpell":
          return autoSpell;
        case "RankGuard":
          return rankGuardEnabled;
        case "FarmCycle":
          return farmRunning;
        case "LobbyAuto":
          return farmLobbyAuto;
        case "WinrateGuard":
          return farmStopLowRate;
        case "FarmStats":
          return true;
        case "EspMaster":
          return espEnabled;
        case "MergeArrows":
          return espLayers.mergeArrows;
        case "MiniHud":
          return miniHudVisible;
        case "DodgeHelper":
          return espLayers.dodgeHelper;
        case "CombatBadges":
          return (
            espLayers.cellDps ||
            espLayers.nextRank ||
            espLayers.bossThreat ||
            espLayers.abilityRings ||
            espLayers.dpsMvp ||
            espLayers.manaProgress ||
            espLayers.boardPressure ||
            espLayers.opponentHud ||
            espLayers.synergyLinks
          );
        case "MatchRecorder":
          return sessionState === "running";
        case "ReplayViewer":
        case "ActionFeed":
        case "GridCalib3x5":
        case "DatasetLabeler":
        case "ThemeSelector":
          return true;
        case "ShadowTraining":
          return trainingProgress !== null;
        case "WindowCapture":
          return scenario !== "idle";
        case "PipelineDebug":
          return previewDebug !== "off";
        case "TelegramBotCfg":
          return tgNotifyMatches || tgSmartAlerts;
        default:
          return true;
      }
    },
    [
      autoHero,
      autoSpell,
      autoSummon,
      espEnabled,
      espLayers.abilityRings,
      espLayers.boardPressure,
      espLayers.bossThreat,
      espLayers.cellDps,
      espLayers.dodgeHelper,
      espLayers.dpsMvp,
      espLayers.manaProgress,
      espLayers.mergeArrows,
      espLayers.nextRank,
      espLayers.opponentHud,
      espLayers.synergyLinks,
      farmLobbyAuto,
      farmRunning,
      farmStopLowRate,
      mergeMode,
      miniHudVisible,
      previewDebug,
      rankGuardEnabled,
      scenario,
      sessionState,
      tgNotifyMatches,
      tgSmartAlerts,
      trainingProgress,
    ],
  );

  const toggleModuleEnabled = useCallback(
    (moduleId: string, next: boolean) => {
      switch (moduleId) {
        case "LiveArena":
          localSessionLockUntilRef.current = performance.now() + 700;
          setSessionState(next ? "running" : "paused");
          if (next && scenario === "idle") setScenario("recording");
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_session_state", { sessionState: next ? "running" : "paused" });
          }
          break;
        case "AiAdvisor":
          if (next && scenario === "idle") setScenario("recording");
          break;
        case "AutoMerge":
          localMergeLockUntilRef.current = performance.now() + 450;
          setMergeMode(next ? "autopilot" : "manual");
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_merge_mode", { mergeMode: next ? "autopilot" : "manual" });
          }
          break;
        case "AutoSummon":
          setAutoSummon(next);
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_auto_summon", { enabled: next });
          }
          break;
        case "AutoHero":
          setAutoHero(next);
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_auto_hero", { enabled: next });
          }
          break;
        case "AutoSpell":
          setAutoSpell(next);
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_auto_spell", { enabled: next });
          }
          break;
        case "RankGuard":
          setRankGuardEnabled(next);
          break;
        case "FarmCycle":
          localFarmLockUntilRef.current = performance.now() + 700;
          setFarmRunning(next);
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_farm_running", { running: next });
          }
          break;
        case "LobbyAuto":
          setFarmLobbyAuto(next);
          break;
        case "WinrateGuard":
          setFarmStopLowRate(next);
          break;
        case "EspMaster":
          localEspLockUntilRef.current = performance.now() + 450;
          setEspEnabled(next);
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_esp_enabled", { enabled: next });
          }
          break;
        case "MergeArrows":
          setEspLayers((p) => {
            const updated = { ...p, mergeArrows: next };
            if (isDesktop && !applyingRemoteRef.current) {
              dispatchDesktopCommand("set_esp_layers", { layers: updated });
            }
            return updated;
          });
          break;
        case "MiniHud":
          setMiniHudVisible(next);
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_mini_hud", { visible: next });
          }
          break;
        case "DodgeHelper":
          setEspLayers((p) => {
            const updated = { ...p, dodgeHelper: next };
            if (isDesktop && !applyingRemoteRef.current) {
              dispatchDesktopCommand("set_esp_layers", { layers: updated });
            }
            return updated;
          });
          break;
        case "CombatBadges":
          setEspLayers((p) => {
            const updated = {
              ...p,
              cellDps: next,
              nextRank: next,
              summonCounter: next,
              stacks: next,
              armorShred: next,
              bossThreat: next,
              abilityRings: next,
              dpsMvp: next,
              manaProgress: next,
              boardPressure: next,
              opponentHud: next,
              synergyLinks: next,
            };
            if (isDesktop && !applyingRemoteRef.current) {
              dispatchDesktopCommand("set_esp_layers", { layers: updated });
            }
            return updated;
          });
          break;
        case "MatchRecorder":
          localSessionLockUntilRef.current = performance.now() + 700;
          setSessionState(next ? "running" : "paused");
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_session_state", { sessionState: next ? "running" : "paused" });
          }
          break;
        case "PipelineDebug":
          setPreviewDebug(next ? "detailed" : "off");
          break;
        case "TelegramBotCfg":
          setTgNotifyMatches(next);
          setTgSmartAlerts(next);
          if (isDesktop && !applyingRemoteRef.current) {
            dispatchDesktopCommand("set_telegram", { notifyMatches: next, smartAlerts: next });
          }
          break;
        default:
          showToast(`${moduleId}: ${next ? "включено" : "выключено"}`);
      }
    },
    [isDesktop, scenario, showToast],
  );

  const getModuleBind = useCallback(
    (moduleId: string): string | undefined => moduleBinds[moduleId],
    [moduleBinds],
  );

  const setModuleBind = useCallback(
    (moduleId: string, key: string | undefined) => {
      const nextBinds = { ...moduleBinds };
      if (key) {
        nextBinds[moduleId] = key;
      } else {
        delete nextBinds[moduleId];
      }
      setModuleBinds(nextBinds);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_hotkeys", { moduleBinds: nextBinds });
      }
      setBindingModuleId(null);
      const modName =
        DEADCODE_MODULES.find((m) => m.id === moduleId)?.name ?? moduleId;
      showToast(key ? `${modName}: бинд ${key}` : `${modName}: бинд снят`);
    },
    [isDesktop, moduleBinds, showToast],
  );

  useEffect(() => {
    if (!bindingModuleId) return;

    const formatBindKey = (e: KeyboardEvent): string | null => {
      if (
        e.key === "Control" ||
        e.key === "Shift" ||
        e.key === "Alt" ||
        e.key === "Meta"
      ) {
        return null;
      }
      if (/^F([1-9]|1[0-2])$/i.test(e.key)) return e.key.toUpperCase();
      if (e.code.startsWith("Key") && e.code.length === 4) {
        return e.code.slice(3).toUpperCase();
      }
      if (e.code.startsWith("Digit") && e.code.length === 6) {
        return e.code.slice(5);
      }
      if (e.code === "Space" || e.key === " ") return "SPACE";
      if (e.key === "Tab") return "TAB";
      if (
        e.key === "Insert" ||
        e.key === "Home" ||
        e.key === "End" ||
        e.key === "PageUp" ||
        e.key === "PageDown"
      ) {
        return e.key.toUpperCase();
      }
      if (e.key.length === 1) return e.key.toUpperCase();
      return null;
    };

    const onCaptureKey = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Escape") {
        setBindingModuleId(null);
        return;
      }
      if (e.key === "Backspace" || e.key === "Delete") {
        setModuleBind(bindingModuleId, undefined);
        return;
      }
      const formatted = formatBindKey(e);
      if (formatted) {
        setModuleBind(bindingModuleId, formatted);
      }
    };

    window.addEventListener("keydown", onCaptureKey, true);
    return () => window.removeEventListener("keydown", onCaptureKey, true);
  }, [bindingModuleId, setModuleBind]);

  const applyScenario = useCallback((next: ScenarioId) => {
    setScenario(next);
    const fresh = createBaseBoard();
    if (next === "idle") {
      setSessionState("stopped");
      setMergeMode("manual");
      setThreatPct(0);
      setEspEnabled(false);
      setArrows([]);
      setBoard(fresh);
    } else if (next === "recording") {
      setSessionState("running");
      setMergeMode("hotkey");
      setWave(7);
      setMana(640);
      setThreatPct(32);
      setEspEnabled(true);
      setBoard(fresh);
      setArrows(computeValidArrows(fresh));
      setRecommendation(INITIAL_RECOMMENDATION);
    } else if (next === "autopilot") {
      setSessionState("running");
      setMergeMode("autopilot");
      setWave(9);
      setMana(820);
      setThreatPct(46);
      setEspEnabled(true);
      setBoard(fresh);
      setArrows(computeValidArrows(fresh));
      setRecommendation(INITIAL_RECOMMENDATION);
    } else if (next === "threat") {
      setSessionState("running");
      setMergeMode("hotkey");
      setWave(12);
      setMana(410);
      setThreatPct(84);
      setEnemyHpRatio(91);
      setEspEnabled(true);
      const threatBoard = fresh.map((c) =>
        c.coord === "A3" ? { ...c, bossTarget: true } : { ...c, bossTarget: false },
      );
      setBoard(threatBoard);
      setArrows([
        { id: "t1", from: "A3", to: "A1", kind: "standard", label: "Срочный уход от удара Бедлама" },
        ...computeValidArrows(threatBoard).slice(0, 1),
      ]);
      setRecommendation({
        id: "rec-threat",
        actionType: "merge",
        title: "Срочно увести A3 → A1",
        fromCoord: "A3",
        toCoord: "A1",
        fromName: "Культист",
        toName: "Культист",
        fromRank: 3,
        toRank: 2,
        resultRank: 4,
        confidence: 98,
        reasons: [
          "Критическая угроза 84%: босс нацелен на клетку A3 (удар через 1.8 с).",
          "Слияние сохраняет ДПС и срывает дебафф Бедлама.",
          "Нажмите способность героя сразу после уклонения.",
        ],
        alternatives: [
          { label: "Повысить Дриадой A2 → B3", score: "74%" },
          { label: "Активировать героя [КД готов]", score: "68%" },
        ],
        lastMoveEval: {
          move: "Призыв в C1 (Культист Р1)",
          verdict: "Норма",
          agreementPct: 86,
        },
      });
    }
  }, []);

  const executeBestMove = useCallback(() => {
    if (scenario === "idle") {
      showToast("Сначала подключите окно WinRR.exe или выберите демо-матч.");
      return;
    }

    let nextBoardSnapshot: BoardCell[] = board;
    setBoard((prev) => {
      const from = prev.find((c) => c.coord === (recommendation.fromCoord ?? "A2"));
      const to = prev.find((c) => c.coord === (recommendation.toCoord ?? "A3"));
      if (!from || !to || from.unit === "empty" || to.unit === "empty") {
        const cultists = prev.filter((c) => c.unit === "cultist" && c.rank <= 2);
        if (cultists.length >= 2) {
          const [a, b] = cultists;
          nextBoardSnapshot = prev.map((c) => {
            if (c.coord === a.coord) {
              return { ...c, unit: "empty", name: "Пусто", rank: 0, dps: 0, protected: false };
            }
            if (c.coord === b.coord) {
              const nr = Math.min(7, b.rank + 1);
              return { ...c, rank: nr, dps: Math.round(b.dps * 1.95), protected: nr >= 3 };
            }
            return c;
          });
          setArrows(computeValidArrows(nextBoardSnapshot));
          return nextBoardSnapshot;
        }
        return prev;
      }

      const nextRank = Math.min(7, to.rank + 1);
      const nextDps = Math.round(to.dps * 1.85);
      nextBoardSnapshot = prev.map((c) => {
        if (c.coord === from.coord) {
          return {
            ...c,
            unit: "empty",
            name: "Пусто",
            rank: 0,
            dps: 0,
            protected: false,
            bossTarget: false,
            stacks: undefined,
          };
        }
        if (c.coord === to.coord) {
          return {
            ...c,
            rank: nextRank,
            dps: nextDps,
            protected: nextRank >= 3,
            bossTarget: false,
          };
        }
        return c;
      });
      const updatedArrows = computeValidArrows(nextBoardSnapshot);
      setArrows(updatedArrows);
      return nextBoardSnapshot;
    });

    setThreatPct((t) => Math.max(18, t - 14));
    setMatchStats((m) => ({
      ...m,
      actionsCount: m.actionsCount + 1,
      mergesCount: m.mergesCount + 1,
      statesCount: m.statesCount + 1,
    }));

    const moveTitle = recommendation.title;
    setFeed((prev) => [
      {
        id: `f-${Date.now()}`,
        time: new Date().toLocaleTimeString("ru-RU", { hour12: false }),
        wave,
        type: "merge",
        actor: mergeMode === "autopilot" ? "ИИ-пилот" : "Игрок",
        text: `Выполнено: ${moveTitle}`,
        detail: `Уверенность ${recommendation.confidence}% · Поле обновлено`,
        deltaDps: 24500,
      },
      ...prev.slice(0, 19),
    ]);

    setRecommendation({
      id: `rec-next-${Date.now()}`,
      actionType: "summon",
      title: "Призвать пешку [F7]",
      confidence: 88,
      reasons: [
        "После слияния освободился слот на столе — пора добрать пешку за ману.",
        "Следующий босс через 14 с, запас маны позволяет два призыва.",
      ],
      alternatives: [
        { label: "Скопировать B1 → C4 (Дриада Р1)", score: "79%" },
        { label: "Удерживать ману до волны 8", score: "54%" },
      ],
      lastMoveEval: {
        move: moveTitle,
        verdict: "Отлично",
        agreementPct: 94,
      },
    });
    showToast(`Ход выполнен: ${moveTitle}`);
  }, [board, mergeMode, recommendation, scenario, showToast, wave]);

  const summonPawn = useCallback(() => {
    if (scenario === "idle") {
      showToast("Нет активного подключения к WinRR.exe");
      return;
    }
    const emptyCells = board.filter((c) => c.unit === "empty");
    if (emptyCells.length === 0) {
      showToast("На столе нет свободных клеток (15/15)");
      return;
    }
    if (mana < summonCost) {
      showToast(`Недостаточно маны: нужно ${summonCost}`);
      return;
    }
    const target = emptyCells[0]!;
    const pool = ["cultist", "dryad", "harlequin", "sword"] as const;
    const picked = pool[Math.floor(Math.random() * pool.length)]!;
    const meta = UNIT_META[picked];

    setBoard((prev) => {
      const nextB = prev.map((c) =>
        c.coord === target.coord
          ? {
              ...c,
              unit: picked,
              name: meta.name,
              rank: 1,
              dps: picked === "cultist" ? 7800 : 2800,
              confidence: 97.8,
            }
          : c,
      );
      setArrows(computeValidArrows(nextB));
      return nextB;
    });
    setMana((m) => Math.max(0, m - summonCost));
    setSummonCost((c) => c + 10);
    setMatchStats((m) => ({
      ...m,
      actionsCount: m.actionsCount + 1,
      statesCount: m.statesCount + 1,
    }));
    setFeed((prev) => [
      {
        id: `f-${Date.now()}`,
        time: new Date().toLocaleTimeString("ru-RU", { hour12: false }),
        wave,
        type: "summon",
        actor: "Игрок",
        text: `Призыв в ${target.coord}: ${meta.name} Р1`,
        detail: `Потрачено ${summonCost} маны`,
      },
      ...prev.slice(0, 19),
    ]);
    showToast(`Призвано в ${target.coord}: ${meta.name} Р1`);
  }, [board, mana, scenario, showToast, summonCost, wave]);

  const emergencyStop = useCallback(() => {
    setMergeMode("manual");
    setAutoSummon(false);
    setAutoHero(false);
    setAutoSpell(false);
    setFarmRunning(false);
    if (scenario === "autopilot") setScenario("recording");
    setEmergencyNotice(
      "АВАРИЙНЫЙ СТОП [F10]: авто-пилот и авто-фарм отключены, режим переведён в «Ручной».",
    );
    setFeed((prev) => [
      {
        id: `f-${Date.now()}`,
        time: new Date().toLocaleTimeString("ru-RU", { hour12: false }),
        wave,
        type: "system",
        actor: "Система",
        text: "АВАРИЙНЫЙ СТОП автоматизации (F10 / Esc)",
        detail: "Все авто-действия остановлены мгновенно",
      },
      ...prev.slice(0, 19),
    ]);
  }, [scenario, wave]);

  useEffect(() => {
    if (isDesktop || sessionState !== "running" || scenario === "idle") return;
    const timer = window.setInterval(() => {
      setWaveTimerSec((s) => {
        if (s <= 1) {
          setWave((w) => w + 1);
          return 35;
        }
        return s - 1;
      });
      setMana((m) => Math.min(2500, m + 18));
      setOpponentMana((m) => Math.min(2500, m + 14));
      setHeroReadyInSec((h) => (h > 0 ? h - 1 : 0));
      setMatchStats((m) => ({ ...m, durationSec: m.durationSec + 1 }));
      setDpsHistory((hist) => {
        const delta = Math.round((Math.random() - 0.42) * 4200);
        return [...hist.slice(1), Math.max(120000, totalDps + delta)];
      });
      setThreatHistory((hist) => [...hist.slice(1), threatPct]);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isDesktop, scenario, sessionState, threatPct, totalDps]);

  useEffect(() => {
    if (isDesktop || !farmRunning) return;
    const timer = window.setInterval(() => {
      setFarmStage((st) => {
        if (st >= 4) {
          setFarmStats((prev) => ({
            ...prev,
            battles: prev.battles + 1,
            wins: prev.wins + 1,
            gold: prev.gold + 1850,
            elapsedMin: prev.elapsedMin + 4,
          }));
          return 0;
        }
        return st + 1;
      });
    }, 2200);
    return () => window.clearInterval(timer);
  }, [farmRunning, isDesktop]);

  useEffect(() => {
    if (trainingProgress === null) return;
    if (trainingProgress >= 100) {
      setModelVersion("ShadowAI v2.5 · 148 матчей");
      showToast("Обучение завершено: ShadowAI v2.5 активирована");
      const done = window.setTimeout(() => setTrainingProgress(null), 1200);
      return () => window.clearTimeout(done);
    }
    const timer = window.setTimeout(() => {
      setTrainingProgress((p) => (p === null ? null : Math.min(100, p + 20)));
    }, 450);
    return () => window.clearTimeout(timer);
  }, [trainingProgress, showToast]);

  const toggleEspLayer = useCallback((key: keyof EspLayers) => {
    setEspLayers((prev) => ({ ...prev, [key]: !prev[key] }));
  }, []);

  const toggleVisibility = useCallback((key: keyof VisibilityToggles) => {
    setVisibility((prev) => ({ ...prev, [key]: !prev[key] }));
  }, []);

  const handleAutoLabelDecision = useCallback(
    (id: string, status: "accepted" | "rejected") => {
      setAutoLabelQueue((prev) =>
        prev.map((item) => (item.id === id ? { ...item, status } : item)),
      );
    },
    [],
  );

  const acceptHighConfidenceLabels = useCallback(() => {
    let count = 0;
    setAutoLabelQueue((prev) =>
      prev.map((item) => {
        if (item.status === "pending" && item.confidence >= 95) {
          count += 1;
          return { ...item, status: "accepted" };
        }
        return item;
      }),
    );
    showToast(`Принято авто-меток ≥95%: ${count}`);
  }, [showToast]);

  useEffect(() => {
    document.documentElement.style.setProperty("--dc-anim-speed", String(animSpeed));
  }, [animSpeed]);

  const applyVisualPreset = useCallback(
    (preset: "standard" | "max" | "quiet") => {
      if (preset === "quiet") {
        setLiveBackground(false);
        setNoiseEnabled(false);
        setScanlinesEnabled(false);
        setCursorWakeEnabled(false);
        setGlitchesEnabled(false);
        setCrtTearEnabled(false);
        setDecodeOnSwitchEnabled(false);
        setEcgPulseEnabled(false);
        setCompileBarEnabled(false);
        setReaperAnimEnabled(false);
        setStartupIntroEnabled(false);
        setUiTransitionsEnabled(false);
        setMenuQuality("Низкий");
        showToast("Пресет GUI: Тихий режим (0 анимаций)");
        return;
      }
      setLiveBackground(true);
      setNoiseEnabled(true);
      setScanlinesEnabled(true);
      setCursorWakeEnabled(true);
      setGlitchesEnabled(true);
      setCrtTearEnabled(true);
      setEcgPulseEnabled(true);
      setCompileBarEnabled(true);
      setReaperAnimEnabled(true);
      setStartupIntroEnabled(true);
      setUiTransitionsEnabled(true);
      setMenuQuality("Высокий");
      if (preset === "max") {
        setDecodeOnSwitchEnabled(true);
        setNoiseStrength(42);
        setAuroraSpeed(1.4);
        setAnimSpeed(1.25);
        setThemeTint(34);
        showToast("Пресет GUI: Максимум эффектов");
      } else {
        setDecodeOnSwitchEnabled(false);
        setNoiseStrength(30);
        setAuroraSpeed(1.0);
        setAnimSpeed(1.0);
        setThemeTint(24);
        showToast("Пресет GUI: Стандарт Rushcode");
      }
    },
    [showToast],
  );

  const resetAllSettings = useCallback(() => {
    applyDeadCodeTheme(DEADCODE_THEMES[0]!);
    setFontScale(100);
    setDensity("standard");
    setBackdropPoster(false);
    setEspLineWidth(2.2);
    setEspOpacity(88);
    setLiveBackground(true);
    setNoiseEnabled(true);
    setNoiseStrength(30);
    setScanlinesEnabled(true);
    setCursorWakeEnabled(true);
    setAuroraSpeed(1.0);
    setGlitchesEnabled(true);
    setCrtTearEnabled(true);
    setDecodeOnSwitchEnabled(false);
    setEcgPulseEnabled(true);
    setCompileBarEnabled(true);
    setReaperAnimEnabled(true);
    setStartupIntroEnabled(true);
    setUiTransitionsEnabled(true);
    setAnimSpeed(1.0);
    setFooterHintsEnabled(true);
    setMenuQuality("Высокий");
    setMenuStyleMode("Обычный");
    setLanguage("ru");
    showToast("Сброшено к эталону Unreachable (#8FE8CC)");
  }, [applyDeadCodeTheme, showToast]);

  // Desktop QWebChannel hydration & live telemetry sync
  const applyDesktopSnapshot = useCallback((snap: DesktopSnapshot) => {
    applyingRemoteRef.current = true;
    try {
      if (typeof snap.windowMaximized === "boolean") {
        setWindowMaximized(snap.windowMaximized);
      }
      if (snap.connectionLabel !== undefined) setConnectionLabel(snap.connectionLabel);
      if (typeof snap.boundHwnd === "number") {
        setBoundHwnd(snap.boundHwnd);
        if (snap.boundHwnd > 0) setSelectedWindowId(String(snap.boundHwnd));
      }
      if (snap.boundWindowTitle !== undefined) setBoundWindowTitle(snap.boundWindowTitle);
      if (Array.isArray(snap.availableWindows)) setAvailableWindows(snap.availableWindows);
      if (Array.isArray(snap.calibrationProfiles) && snap.calibrationProfiles.length > 0) {
        setCalibrationProfiles(snap.calibrationProfiles);
      }
      if (snap.calibProfile !== undefined) setCalibProfile(snap.calibProfile);
      if (typeof snap.mergeDelaySec === "number") setMergeDelaySec(snap.mergeDelaySec);
      if (snap.previewDebug !== undefined) setPreviewDebug(snap.previewDebug);
      if (typeof snap.replayBufferCap === "number") setReplayBufferCap(snap.replayBufferCap);
      if (Array.isArray(snap.savedConfigs)) setSavedConfigs(snap.savedConfigs);
      if (snap.activeConfigId !== undefined) setActiveConfigId(snap.activeConfigId);
      if (snap.modelVersion !== undefined) setModelVersion(snap.modelVersion);
      if (snap.sessionState !== undefined && performance.now() >= localSessionLockUntilRef.current) {
        setSessionState(snap.sessionState);
      }
      if (snap.scenario !== undefined) setScenario(snap.scenario);
      if (snap.mergeMode !== undefined && performance.now() >= localMergeLockUntilRef.current) {
        setMergeMode(snap.mergeMode);
      }
      if (snap.deckArchetype !== undefined) setDeckArchetype(snap.deckArchetype);
      if (Array.isArray(snap.detectedDeck)) setDetectedDeck(snap.detectedDeck);
      if (snap.detectedArchetype !== undefined) setDetectedArchetype(snap.detectedArchetype);
      if (typeof snap.bossArmorShred === "number") setBossArmorShred(snap.bossArmorShred);
      if (typeof snap.autoSummon === "boolean") setAutoSummon(snap.autoSummon);
      if (typeof snap.autoHero === "boolean") setAutoHero(snap.autoHero);
      if (typeof snap.autoSpell === "boolean") setAutoSpell(snap.autoSpell);
      if (typeof snap.autoUpgrade === "boolean") setAutoUpgrade(snap.autoUpgrade);
      if (typeof snap.autoModifier === "boolean") setAutoModifier(snap.autoModifier);
      if (typeof snap.eventBarrel === "boolean") setEventBarrel(snap.eventBarrel);
      if (typeof snap.autoUpgradeMaxLevel === "number") setAutoUpgradeMaxLevel(snap.autoUpgradeMaxLevel);
      if (typeof snap.upgradeManaReserve === "number") setUpgradeManaReserve(snap.upgradeManaReserve);
      if (snap.upgradePriority) setUpgradePriority(snap.upgradePriority);
      if (Array.isArray(snap.upgradeSlots)) {
        setUpgradeSlots(
          snap.upgradeSlots.filter((s): s is number => typeof s === "number" && s >= 0 && s < 5),
        );
      }
      if (typeof snap.heroMinCooldownSec === "number") setHeroMinCooldownSec(snap.heroMinCooldownSec);
      if (snap.heroTriggerMode) setHeroTriggerMode(snap.heroTriggerMode);
      if (typeof snap.spellThreatThreshold === "number") setSpellThreatThreshold(snap.spellThreatThreshold);
      if (typeof snap.eventBarrelCooldownSec === "number") setEventBarrelCooldownSec(snap.eventBarrelCooldownSec);
      if (typeof snap.eventBarrelFullDelaySec === "number") setEventBarrelFullDelaySec(snap.eventBarrelFullDelaySec);
      if (typeof snap.summonCooldownSec === "number") setSummonCooldownSec(snap.summonCooldownSec);
      if (typeof snap.minConfidencePct === "number") setMinConfidencePct(snap.minConfidencePct);
      if (typeof snap.espEnabled === "boolean" && performance.now() >= localEspLockUntilRef.current) {
        setEspEnabled(snap.espEnabled);
      }
      if (snap.espLayers) {
        setEspLayers((prev) => ({ ...prev, ...snap.espLayers }));
      }
      if (typeof snap.espLineWidth === "number") setEspLineWidth(snap.espLineWidth);
      if (typeof snap.espOpacity === "number") setEspOpacity(snap.espOpacity);
      if (typeof snap.miniHudVisible === "boolean") setMiniHudVisible(snap.miniHudVisible);
      if (typeof snap.farmRunning === "boolean" && performance.now() >= localFarmLockUntilRef.current) {
        setFarmRunning(snap.farmRunning);
      }
      if (snap.farmMode !== undefined) setFarmMode(snap.farmMode);
      if (typeof snap.farmBattleLimit === "number") setFarmBattleLimit(snap.farmBattleLimit);
      if (snap.farmStats) {
        setFarmStats((prev) => ({
          ...prev,
          ...snap.farmStats,
          wavesCleared: snap.farmStats?.wavesCleared ?? prev.wavesCleared,
          endlessMin: snap.farmStats?.endlessMin ?? prev.endlessMin,
        }));
      }
      if (snap.captureSource !== undefined) setCaptureSource(snap.captureSource);
      if (typeof snap.disableDxgi === "boolean") setDisableDxgi(snap.disableDxgi);
      if (snap.tgToken !== undefined) setTgToken(snap.tgToken);
      if (snap.tgChatId !== undefined) setTgChatId(snap.tgChatId);
      if (snap.tgProxy !== undefined) setTgProxy(snap.tgProxy);
      if (typeof snap.tgNotifyMatches === "boolean") setTgNotifyMatches(snap.tgNotifyMatches);
      if (typeof snap.tgSmartAlerts === "boolean") setTgSmartAlerts(snap.tgSmartAlerts);
      if (typeof snap.wave === "number") setWave(snap.wave);
      if (typeof snap.waveTimerSec === "number") setWaveTimerSec(snap.waveTimerSec);
      if (snap.upcomingBoss !== undefined) setUpcomingBoss(snap.upcomingBoss);
      if (typeof snap.mana === "number") setMana(snap.mana);
      if (typeof snap.summonCost === "number") setSummonCost(snap.summonCost);
      if (typeof snap.threatPct === "number") setThreatPct(snap.threatPct);
      if (typeof snap.recognitionConf === "number") setRecognitionConf(snap.recognitionConf);
      if (typeof snap.totalDps === "number") setRemoteTotalDps(snap.totalDps);
      if (typeof snap.heroReadyInSec === "number") setHeroReadyInSec(snap.heroReadyInSec);
      if (typeof snap.opponentMana === "number") setOpponentMana(snap.opponentMana);
      if (snap.opponentHero !== undefined) setOpponentHero(snap.opponentHero);
      if (typeof snap.enemyHpRatio === "number") setEnemyHpRatio(snap.enemyHpRatio);
      if (Array.isArray(snap.board)) setBoard(snap.board);
      if (Array.isArray(snap.arrows)) setArrows(snap.arrows);
      if (snap.recommendation) setRecommendation(snap.recommendation);
      if (Array.isArray(snap.feed)) setFeed(snap.feed);
      if (typeof snap.errorsCount === "number") setErrorsCount(snap.errorsCount);
      if (snap.lastNotice !== undefined && snap.lastNotice !== null) {
        setLastNotice(snap.lastNotice);
      }
      if (Array.isArray(snap.dpsHistory)) setDpsHistory(snap.dpsHistory);
      if (Array.isArray(snap.threatHistory)) setThreatHistory(snap.threatHistory);
      if (Array.isArray(snap.agreementHistory)) setAgreementHistory(snap.agreementHistory);
      if (snap.matchStats) setMatchStats(snap.matchStats);

      const gs = snap.guiSettings;
      if (gs) {
        if (gs.language === "ru" || gs.language === "en") setLanguage(gs.language);
        if (gs.activeThemeId !== undefined) setActiveThemeId(gs.activeThemeId);
        if (gs.themeAccent !== undefined) setThemeAccent(gs.themeAccent);
        if (gs.themeSurface !== undefined) setThemeSurface(gs.themeSurface);
        if (typeof gs.themeTint === "number") setThemeTint(gs.themeTint);
        if (gs.themeMode === "dark" || gs.themeMode === "light") setThemeMode(gs.themeMode);
        if (typeof gs.liveBackground === "boolean") setLiveBackground(gs.liveBackground);
        if (typeof gs.noiseEnabled === "boolean") setNoiseEnabled(gs.noiseEnabled);
        if (typeof gs.noiseStrength === "number") setNoiseStrength(gs.noiseStrength);
        if (typeof gs.scanlinesEnabled === "boolean") setScanlinesEnabled(gs.scanlinesEnabled);
        if (typeof gs.cursorWakeEnabled === "boolean") setCursorWakeEnabled(gs.cursorWakeEnabled);
        if (typeof gs.auroraSpeed === "number") setAuroraSpeed(gs.auroraSpeed);
        if (typeof gs.glitchesEnabled === "boolean") setGlitchesEnabled(gs.glitchesEnabled);
        if (typeof gs.crtTearEnabled === "boolean") setCrtTearEnabled(gs.crtTearEnabled);
        if (typeof gs.decodeOnSwitchEnabled === "boolean") {
          setDecodeOnSwitchEnabled(gs.decodeOnSwitchEnabled);
        }
        if (typeof gs.ecgPulseEnabled === "boolean") setEcgPulseEnabled(gs.ecgPulseEnabled);
        if (typeof gs.compileBarEnabled === "boolean") setCompileBarEnabled(gs.compileBarEnabled);
        if (typeof gs.reaperAnimEnabled === "boolean") setReaperAnimEnabled(gs.reaperAnimEnabled);
        if (typeof gs.startupIntroEnabled === "boolean") {
          setStartupIntroEnabled(gs.startupIntroEnabled);
          if (!desktopHydratedRef.current && !gs.startupIntroEnabled) {
            setIntroVisible(false);
          }
        }
        if (typeof gs.uiTransitionsEnabled === "boolean") {
          setUiTransitionsEnabled(gs.uiTransitionsEnabled);
        }
        if (typeof gs.animSpeed === "number") setAnimSpeed(gs.animSpeed);
        if (typeof gs.footerHintsEnabled === "boolean") {
          setFooterHintsEnabled(gs.footerHintsEnabled);
        }
        if (gs.menuQuality !== undefined) setMenuQuality(gs.menuQuality);
        if (gs.menuStyleMode !== undefined) setMenuStyleMode(gs.menuStyleMode);
        if (typeof gs.fontScale === "number") setFontScale(gs.fontScale);
        if (gs.density !== undefined) setDensity(gs.density);
        if (typeof gs.backdropPoster === "boolean") setBackdropPoster(gs.backdropPoster);
        if (gs.visibility) {
          setVisibility((prev) => ({ ...prev, ...gs.visibility }));
        }
        if (gs.moduleBinds) {
          setModuleBinds(gs.moduleBinds);
        }
      }
      desktopHydratedRef.current = true;
    } finally {
      window.setTimeout(() => {
        applyingRemoteRef.current = false;
      }, 0);
    }
  }, []);

  const handleRemoteNotice = useCallback((notice: DesktopNoticePayload) => {
    setLastNotice(notice);
    setActiveNotice(notice);
    if (
      notice.code === "CAPTURE_UNBOUND" ||
      notice.code === "CAPTURE_NO_FRAME" ||
      notice.code === "DB_ERROR" ||
      notice.code === "RECORDING_ERROR"
    ) {
      localSessionLockUntilRef.current = 0;
    }
  }, []);

  useEffect(() => {
    if (!isDesktop) return;
    return initDesktopBridge(applyDesktopSnapshot, showToast, handleRemoteNotice);
  }, [applyDesktopSnapshot, handleRemoteNotice, isDesktop, showToast]);

  // Persist DeadCode GUI/shader/animation settings back to config.json (debounced)
  useEffect(() => {
    if (!isDesktop || !desktopHydratedRef.current || applyingRemoteRef.current) return;
    const t = window.setTimeout(() => {
      if (applyingRemoteRef.current) return;
      dispatchDesktopCommand("save_gui_settings", {
        language,
        activeThemeId,
        themeAccent,
        themeSurface,
        themeTint,
        themeMode,
        liveBackground,
        noiseEnabled,
        noiseStrength,
        scanlinesEnabled,
        cursorWakeEnabled,
        auroraSpeed,
        glitchesEnabled,
        crtTearEnabled,
        decodeOnSwitchEnabled,
        ecgPulseEnabled,
        compileBarEnabled,
        reaperAnimEnabled,
        startupIntroEnabled,
        uiTransitionsEnabled,
        animSpeed,
        footerHintsEnabled,
        menuQuality,
        menuStyleMode,
        fontScale,
        density,
        backdropPoster,
        visibility,
        moduleBinds,
      });
    }, 180);
    return () => window.clearTimeout(t);
  }, [
    isDesktop,
    language,
    activeThemeId,
    themeAccent,
    themeSurface,
    themeTint,
    themeMode,
    liveBackground,
    noiseEnabled,
    noiseStrength,
    scanlinesEnabled,
    cursorWakeEnabled,
    auroraSpeed,
    glitchesEnabled,
    crtTearEnabled,
    decodeOnSwitchEnabled,
    ecgPulseEnabled,
    compileBarEnabled,
    reaperAnimEnabled,
    startupIntroEnabled,
    uiTransitionsEnabled,
    animSpeed,
    footerHintsEnabled,
    menuQuality,
    menuStyleMode,
    fontScale,
    density,
    backdropPoster,
    visibility,
    moduleBinds,
  ]);

  const dismissIntro = useCallback(() => {
    setIntroVisible(false);
  }, []);

  const replayIntro = useCallback(() => {
    setIntroRunId((n) => n + 1);
    setIntroVisible(true);
  }, []);

  const setSessionStateSynced = useCallback(
    (next: SessionState) => {
      localSessionLockUntilRef.current = performance.now() + 700;
      setSessionState(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_session_state", { sessionState: next });
      }
    },
    [isDesktop],
  );

  const executeBestMoveSynced = useCallback(() => {
    if (isDesktop) {
      dispatchDesktopCommand("execute_best_move");
      return;
    }
    executeBestMove();
  }, [executeBestMove, isDesktop]);

  const summonPawnSynced = useCallback(() => {
    if (isDesktop) {
      dispatchDesktopCommand("summon_pawn");
      return;
    }
    summonPawn();
  }, [isDesktop, summonPawn]);

  const emergencyStopSynced = useCallback(() => {
    emergencyStop();
    if (isDesktop && !applyingRemoteRef.current) {
      dispatchDesktopCommand("emergency_stop");
    }
  }, [emergencyStop, isDesktop]);

  const setMergeModeSynced = useCallback(
    (next: MergeMode) => {
      localMergeLockUntilRef.current = performance.now() + 450;
      setMergeMode(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_merge_mode", { mergeMode: next });
      }
    },
    [isDesktop],
  );

  const setAutoSummonSynced = useCallback(
    (next: boolean) => {
      setAutoSummon(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_auto_summon", { enabled: next });
      }
    },
    [isDesktop],
  );

  const setAutoHeroSynced = useCallback(
    (next: boolean) => {
      setAutoHero(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_auto_hero", { enabled: next });
      }
    },
    [isDesktop],
  );

  const setAutoSpellSynced = useCallback(
    (next: boolean) => {
      setAutoSpell(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_auto_spell", { enabled: next });
      }
    },
    [isDesktop],
  );

  const setAutoUpgradeSynced = useCallback(
    (next: boolean) => {
      setAutoUpgrade(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_auto_upgrade", { enabled: next });
      }
    },
    [isDesktop],
  );

  const setAutoModifierSynced = useCallback(
    (next: boolean) => {
      setAutoModifier(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_auto_modifier", { enabled: next });
      }
    },
    [isDesktop],
  );

  const setEventBarrelSynced = useCallback(
    (next: boolean) => {
      setEventBarrel(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_event_barrel", { enabled: next });
      }
    },
    [isDesktop],
  );

  const setDeckArchetypeSynced = useCallback(
    (next: DeckArchetype) => {
      setDeckArchetype(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_deck_archetype", { archetype: next });
      }
    },
    [isDesktop],
  );

  const autoDetectDeckSynced = useCallback(() => {
    setDeckArchetype("Авто");
    if (isDesktop && !applyingRemoteRef.current) {
      dispatchDesktopCommand("auto_detect_deck");
    } else {
      showToast("Авто-определение колоды активировано");
    }
  }, [isDesktop, showToast]);

  const setEspEnabledSynced = useCallback(
    (next: boolean) => {
      localEspLockUntilRef.current = performance.now() + 450;
      setEspEnabled(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_esp_enabled", { enabled: next });
      }
    },
    [isDesktop],
  );

  const toggleEspLayerSynced = useCallback(
    (key: keyof EspLayers) => {
      setEspLayers((prev) => {
        const updated = { ...prev, [key]: !prev[key] };
        if (isDesktop && !applyingRemoteRef.current) {
          dispatchDesktopCommand("set_esp_layers", { layers: updated });
        }
        return updated;
      });
    },
    [isDesktop],
  );

  const setEspLineWidthSynced = useCallback(
    (next: number) => {
      setEspLineWidth(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_esp_style", { lineWidth: next, opacity: espOpacity });
      }
    },
    [espOpacity, isDesktop],
  );

  const setEspOpacitySynced = useCallback(
    (next: number) => {
      setEspOpacity(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_esp_style", { lineWidth: espLineWidth, opacity: next });
      }
    },
    [espLineWidth, isDesktop],
  );

  const setMiniHudVisibleSynced = useCallback(
    (next: boolean) => {
      setMiniHudVisible(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_mini_hud", { visible: next });
      }
    },
    [isDesktop],
  );

  const setFarmRunningSynced = useCallback(
    (next: boolean) => {
      localFarmLockUntilRef.current = performance.now() + 700;
      setFarmRunning(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_farm_running", { running: next });
      }
    },
    [isDesktop],
  );

  const setFarmModeSynced = useCallback(
    (next: FarmMode) => {
      setFarmMode(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_farm_mode", { farmMode: next });
      }
    },
    [isDesktop],
  );

  const setFarmBattleLimitSynced = useCallback(
    (next: number) => {
      setFarmBattleLimit(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_farm_limit", { limit: next });
      }
    },
    [isDesktop],
  );

  const setCaptureSourceSynced = useCallback(
    (next: CaptureSource) => {
      setCaptureSource(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_capture_source", { source: next });
      }
    },
    [isDesktop],
  );

  const setDisableDxgiSynced = useCallback(
    (next: boolean) => {
      setDisableDxgi(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_disable_dxgi", { disabled: next });
      }
    },
    [isDesktop],
  );

  const setTgTokenSynced = useCallback(
    (next: string) => {
      setTgToken(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_telegram", { token: next });
      }
    },
    [isDesktop],
  );

  const setTgChatIdSynced = useCallback(
    (next: string) => {
      setTgChatId(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_telegram", { chatId: next });
      }
    },
    [isDesktop],
  );

  const setTgProxySynced = useCallback(
    (next: string) => {
      setTgProxy(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_telegram", { proxy: next });
      }
    },
    [isDesktop],
  );

  const setTgNotifyMatchesSynced = useCallback(
    (next: boolean) => {
      setTgNotifyMatches(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_telegram", { notifyMatches: next });
      }
    },
    [isDesktop],
  );

  const setTgSmartAlertsSynced = useCallback(
    (next: boolean) => {
      setTgSmartAlerts(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_telegram", { smartAlerts: next });
      }
    },
    [isDesktop],
  );

  const openNativeTool = useCallback(
    (toolId: NativeToolId) => {
      if (!isDesktop) return false;
      dispatchDesktopCommand(toolId);
      return true;
    },
    [isDesktop],
  );

  const refreshWindows = useCallback(() => {
    if (isDesktop) {
      dispatchDesktopCommand("refresh_windows");
    } else {
      showToast("Список окон обновлён");
    }
  }, [isDesktop, showToast]);

  const bindWindow = useCallback(
    (hwnd: number) => {
      setSelectedWindowId(String(hwnd));
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("bind_window", { hwnd });
      } else {
        const found = availableWindows.find((w) => w.hwnd === hwnd);
        if (found) showToast(`Выбрано окно: ${found.exe} (${found.res})`);
      }
    },
    [availableWindows, isDesktop, showToast],
  );

  const autoBindWindow = useCallback(() => {
    if (isDesktop) {
      dispatchDesktopCommand("auto_bind_window");
    } else {
      showToast("Автопоиск WinRR.exe выполнен");
    }
  }, [isDesktop, showToast]);

  const handleNoticeAction = useCallback(
    (actionId: string) => {
      setActiveNotice(null);
      switch (actionId) {
        case "open_window_capture":
          refreshWindows();
          setActiveFile("Tools.py");
          setActiveModuleId("WindowCapture");
          break;
        case "auto_bind_and_start":
          if (isDesktop) {
            localSessionLockUntilRef.current = performance.now() + 700;
            dispatchDesktopCommand("auto_bind_and_start");
          }
          break;
        case "retry_start_recording":
          if (isDesktop) {
            localSessionLockUntilRef.current = performance.now() + 700;
            setSessionState("running");
            dispatchDesktopCommand("retry_start_recording");
          }
          break;
        case "retry_stop_recording":
          if (isDesktop) {
            dispatchDesktopCommand("retry_stop_recording");
          }
          break;
        case "start_recording":
          setSessionStateSynced("running");
          break;
        case "dismiss":
        default:
          break;
      }
    },
    [isDesktop, refreshWindows, setSessionStateSynced],
  );

  const setMergeDelaySecSynced = useCallback(
    (next: number) => {
      setMergeDelaySec(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_merge_delay", { delaySec: next });
      }
    },
    [isDesktop],
  );

  const sendCombatTuning = useCallback(
    (patch: Record<string, unknown>) => {
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_combat_tuning", patch);
      }
    },
    [isDesktop],
  );

  const setSpellThreatThresholdSynced = useCallback(
    (next: number) => {
      setSpellThreatThreshold(next);
      sendCombatTuning({ spellThreatThreshold: next });
    },
    [sendCombatTuning],
  );

  const setAutoUpgradeMaxLevelSynced = useCallback(
    (next: number) => {
      setAutoUpgradeMaxLevel(next);
      sendCombatTuning({ autoUpgradeMaxLevel: next });
    },
    [sendCombatTuning],
  );

  const setUpgradeManaReserveSynced = useCallback(
    (next: number) => {
      setUpgradeManaReserve(next);
      sendCombatTuning({ upgradeManaReserve: next });
    },
    [sendCombatTuning],
  );

  const setUpgradePrioritySynced = useCallback(
    (next: "dps_only" | "selected_slots" | "dps_first" | "cheapest" | "even") => {
      setUpgradePriority(next);
      sendCombatTuning({ upgradePriority: next });
    },
    [sendCombatTuning],
  );

  const toggleUpgradeSlotSynced = useCallback(
    (slotIdx: number) => {
      setUpgradeSlots((prev) => {
        const next = prev.includes(slotIdx)
          ? prev.filter((s) => s !== slotIdx)
          : [...prev, slotIdx].sort((a, b) => a - b);
        sendCombatTuning({ upgradeSlots: next });
        return next;
      });
    },
    [sendCombatTuning],
  );

  const setHeroMinCooldownSecSynced = useCallback(
    (next: number) => {
      setHeroMinCooldownSec(next);
      sendCombatTuning({ heroMinCooldownSec: next });
    },
    [sendCombatTuning],
  );

  const setHeroTriggerModeSynced = useCallback(
    (next: "always" | "danger_55" | "boss_crit") => {
      setHeroTriggerMode(next);
      sendCombatTuning({ heroTriggerMode: next });
    },
    [sendCombatTuning],
  );

  const setEventBarrelCooldownSecSynced = useCallback(
    (next: number) => {
      setEventBarrelCooldownSec(next);
      sendCombatTuning({ eventBarrelCooldownSec: next });
    },
    [sendCombatTuning],
  );

  const setEventBarrelFullDelaySecSynced = useCallback(
    (next: number) => {
      setEventBarrelFullDelaySec(next);
      sendCombatTuning({ eventBarrelFullDelaySec: next });
    },
    [sendCombatTuning],
  );

  const setSummonCooldownSecSynced = useCallback(
    (next: number) => {
      setSummonCooldownSec(next);
      sendCombatTuning({ summonCooldownSec: next });
    },
    [sendCombatTuning],
  );

  const setMinConfidencePctSynced = useCallback(
    (next: number) => {
      setMinConfidencePct(next);
      sendCombatTuning({ minConfidencePct: next });
    },
    [sendCombatTuning],
  );

  const setPreviewDebugSynced = useCallback(
    (next: DebugOverlayMode) => {
      setPreviewDebug(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_preview_debug", { mode: next });
      }
    },
    [isDesktop],
  );

  const setReplayBufferCapSynced = useCallback(
    (next: number) => {
      setReplayBufferCap(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("set_replay_buffer_cap", { cap: next });
      }
    },
    [isDesktop],
  );

  const setCalibProfileSynced = useCallback(
    (next: string) => {
      setCalibProfile(next);
      if (isDesktop && !applyingRemoteRef.current) {
        dispatchDesktopCommand("select_calib_profile", { profile: next });
      }
    },
    [isDesktop],
  );

  const saveCurrentConfigSynced = useCallback(() => {
    const nextName = `Профиль ${deckArchetype} (${wave}в)`;
    if (isDesktop) {
      dispatchDesktopCommand("save_config_profile", { name: nextName });
      return;
    }
    const id = `cfg-${Date.now()}`;
    setSavedConfigs((prev) => [{ id, name: nextName, updated: "только что" }, ...prev]);
    setActiveConfigId(id);
    showToast(`Конфиг сохранён: ${nextName}`);
  }, [deckArchetype, isDesktop, showToast, wave]);

  const loadConfigProfile = useCallback(
    (id: string) => {
      setActiveConfigId(id);
      if (isDesktop) {
        dispatchDesktopCommand("load_config_profile", { id });
        return;
      }
      const found = savedConfigs.find((c) => c.id === id);
      if (found) showToast(`Загружен конфиг: ${found.name}`);
    },
    [isDesktop, savedConfigs, showToast],
  );

  return {
    isDesktop,
    windowMaximized,
    connectionLabel,
    boundHwnd,
    boundWindowTitle,
    availableWindows,
    calibrationProfiles,
    refreshWindows,
    bindWindow,
    autoBindWindow,
    loadConfigProfile,
    openNativeTool,
    activeFile,
    setActiveFile,
    activeModuleId,
    setActiveModuleId,
    grepQuery,
    setGrepQuery,
    grepCaseSensitive,
    setGrepCaseSensitive,
    grepRegex,
    setGrepRegex,
    savedConfigs,
    activeConfigId,
    setActiveConfigId,
    saveCurrentConfig: saveCurrentConfigSynced,
    moduleFilter,
    setModuleFilter,
    language,
    setLanguage,
    activeThemeId,
    themeAccent,
    themeSurface,
    themeTint,
    setThemeTint,
    themeMode,
    applyDeadCodeTheme,
    setCustomAccentColor,
    setCustomSurfaceColor,
    noiseEnabled,
    setNoiseEnabled,
    noiseStrength,
    setNoiseStrength,
    glitchesEnabled,
    setGlitchesEnabled,
    decodeOnSwitchEnabled,
    setDecodeOnSwitchEnabled,
    liveBackground,
    setLiveBackground,
    scanlinesEnabled,
    setScanlinesEnabled,
    cursorWakeEnabled,
    setCursorWakeEnabled,
    auroraSpeed,
    setAuroraSpeed,
    crtTearEnabled,
    setCrtTearEnabled,
    ecgPulseEnabled,
    setEcgPulseEnabled,
    compileBarEnabled,
    setCompileBarEnabled,
    reaperAnimEnabled,
    setReaperAnimEnabled,
    startupIntroEnabled,
    setStartupIntroEnabled,
    introVisible,
    introRunId,
    dismissIntro,
    replayIntro,
    uiTransitionsEnabled,
    setUiTransitionsEnabled,
    animSpeed,
    setAnimSpeed,
    footerHintsEnabled,
    setFooterHintsEnabled,
    applyVisualPreset,
    menuQuality,
    setMenuQuality,
    menuStyleMode,
    setMenuStyleMode,
    tutorialActive,
    setTutorialActive,
    tutorialStep,
    setTutorialStep,
    startTutorial: () => {
      setActiveFile("Config.py");
      setActiveModuleId("MenuConfig");
      setTutorialStep(1);
      setTutorialActive(true);
    },
    nextTutorialStep: () => {
      setTutorialStep((s) => {
        if (s >= 9) {
          setTutorialActive(false);
          return 1;
        }
        return s + 1;
      });
    },
    skipTutorial: () => {
      setTutorialActive(false);
      setTutorialStep(1);
    },
    mergeDelaySec,
    setMergeDelaySec: setMergeDelaySecSynced,
    spellThreatThreshold,
    setSpellThreatThreshold: setSpellThreatThresholdSynced,
    autoUpgradeMaxLevel,
    setAutoUpgradeMaxLevel: setAutoUpgradeMaxLevelSynced,
    upgradeManaReserve,
    setUpgradeManaReserve: setUpgradeManaReserveSynced,
    upgradePriority,
    setUpgradePriority: setUpgradePrioritySynced,
    heroMinCooldownSec,
    setHeroMinCooldownSec: setHeroMinCooldownSecSynced,
    heroTriggerMode,
    setHeroTriggerMode: setHeroTriggerModeSynced,
    eventBarrelCooldownSec,
    setEventBarrelCooldownSec: setEventBarrelCooldownSecSynced,
    eventBarrelFullDelaySec,
    setEventBarrelFullDelaySec: setEventBarrelFullDelaySecSynced,
    summonCooldownSec,
    setSummonCooldownSec: setSummonCooldownSecSynced,
    minConfidencePct,
    setMinConfidencePct: setMinConfidencePctSynced,
    upgradeSlots,
    toggleUpgradeSlot: toggleUpgradeSlotSynced,
    selectedTargetClasses,
    toggleTargetClass,
    rankGuardEnabled,
    setRankGuardEnabled,
    farmLobbyAuto,
    setFarmLobbyAuto,
    isModuleEnabled,
    toggleModuleEnabled,
    room,
    setRoom,
    scenario,
    applyScenario,
    sessionState,
    setSessionState: setSessionStateSynced,
    mergeMode,
    setMergeMode: setMergeModeSynced,
    deckArchetype,
    setDeckArchetype: setDeckArchetypeSynced,
    autoDetectDeck: autoDetectDeckSynced,
    detectedDeck,
    detectedArchetype,
    bossArmorShred,
    wave,
    waveTimerSec,
    upcomingBoss,
    mana,
    summonCost,
    threatPct,
    board,
    boardCount,
    totalDps,
    arrows,
    recommendation,
    dpsHistory,
    threatHistory,
    agreementHistory,
    heroReadyInSec,
    setHeroReadyInSec,
    opponentMana,
    opponentHero,
    enemyHpRatio,
    recognitionConf,
    autoSummon,
    setAutoSummon: setAutoSummonSynced,
    autoHero,
    setAutoHero: setAutoHeroSynced,
    autoSpell,
    setAutoSpell: setAutoSpellSynced,
    autoUpgrade,
    setAutoUpgrade: setAutoUpgradeSynced,
    autoModifier,
    setAutoModifier: setAutoModifierSynced,
    eventBarrel,
    setEventBarrel: setEventBarrelSynced,
    emergencyNotice,
    emergencyStop: emergencyStopSynced,
    executeBestMove: executeBestMoveSynced,
    summonPawn: summonPawnSynced,
    miniHudVisible,
    setMiniHudVisible: setMiniHudVisibleSynced,
    espEnabled,
    setEspEnabled: setEspEnabledSynced,
    espLayers,
    toggleEspLayer: toggleEspLayerSynced,
    espLineWidth,
    setEspLineWidth: setEspLineWidthSynced,
    espOpacity,
    setEspOpacity: setEspOpacitySynced,
    previewDebug,
    setPreviewDebug: setPreviewDebugSynced,
    selectedCoord,
    setSelectedCoord,
    farmMode,
    setFarmMode: setFarmModeSynced,
    farmBattleLimit,
    setFarmBattleLimit: setFarmBattleLimitSynced,
    farmRunning,
    setFarmRunning: setFarmRunningSynced,
    farmStage,
    farmAutoAccept,
    setFarmAutoAccept,
    farmStopLowRate,
    setFarmStopLowRate,
    farmStats,
    feed,
    replays,
    trainingProgress,
    startTraining: () => {
      if (isDesktop) {
        dispatchDesktopCommand("train_ai");
        return;
      }
      setTrainingProgress(10);
    },
    modelVersion,
    matchStats,
    selectedWindowId,
    setSelectedWindowId,
    calibOffsetX,
    setCalibOffsetX,
    calibOffsetY,
    setCalibOffsetY,
    calibScale,
    setCalibScale,
    calibProfile,
    setCalibProfile: setCalibProfileSynced,
    autoLabelQueue,
    handleAutoLabelDecision,
    acceptHighConfidenceLabels,
    assetScanStatus,
    runAssetScan: () => {
      if (isDesktop) {
        dispatchDesktopCommand("open_asset_scanner");
        return;
      }
      setAssetScanStatus("Эталоны обновлены: 184 шаблона, точность 99,1%");
      showToast("Сканирование ассетов завершено");
    },
    captureSource,
    setCaptureSource: setCaptureSourceSynced,
    disableDxgi,
    setDisableDxgi: setDisableDxgiSynced,
    settingsOpen,
    setSettingsOpen,
    accentHue,
    setAccentHue,
    accentSat,
    setAccentSat,
    accentLight,
    setAccentLight,
    fontScale,
    setFontScale,
    density,
    setDensity,
    backdropPoster,
    setBackdropPoster,
    visibility,
    toggleVisibility,
    tgToken,
    setTgToken: setTgTokenSynced,
    tgChatId,
    setTgChatId: setTgChatIdSynced,
    tgProxy,
    setTgProxy: setTgProxySynced,
    tgNotifyMatches,
    setTgNotifyMatches: setTgNotifyMatchesSynced,
    tgSmartAlerts,
    setTgSmartAlerts: setTgSmartAlertsSynced,
    tgTestResult,
    testTelegram: () => {
      if (isDesktop) {
        dispatchDesktopCommand("test_telegram");
        return;
      }
      setTgTestResult("Бот @RushRoyaleAssistantBot ответил за 142 мс. Чат подтверждён.");
      showToast("Тест Telegram пройден успешно");
    },
    replayBufferCap,
    setReplayBufferCap: setReplayBufferCapSynced,
    resetAllSettings,
    hoveredModuleDoc,
    setHoveredModuleDoc,
    getModuleBind,
    setModuleBind,
    bindingModuleId,
    setBindingModuleId,
    toast,
    showToast,
    activeNotice,
    lastNotice,
    errorsCount,
    dismissNotice,
    openLastNotice,
    clearErrors,
    handleNoticeAction,
  };
}

export type AssistantStore = ReturnType<typeof useAssistantState>;
