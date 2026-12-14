import type {
  ActionFeedEntry,
  AiRecommendation,
  BoardCell,
  DeckArchetype,
  EspArrow,
  EspLayers,
  MergeMode,
  ScenarioId,
  SessionState,
  VisibilityToggles,
} from "@/data/mockGameData";

export type NativeToolId =
  | "open_calibration"
  | "open_window_picker"
  | "open_autolabel"
  | "open_replay"
  | "open_asset_scanner"
  | "train_ai"
  | "capture_snapshot"
  | "save_raw_frame";

export interface DesktopWindowInfo {
  id: string;
  hwnd: number;
  title: string;
  exe: string;
  pid: number;
  res: string;
  isGame?: boolean;
}

export interface SavedConfigProfile {
  id: string;
  name: string;
  updated: string;
}

export interface DesktopNoticeAction {
  id: string;
  labelRu: string;
  labelEn: string;
  variant?: "primary" | "secondary" | "ghost";
}

export interface DesktopNoticePayload {
  id: string;
  code: string;
  level: "error" | "warning" | "info" | "success";
  titleRu: string;
  titleEn: string;
  messageRu: string;
  messageEn: string;
  detail?: string;
  actions?: DesktopNoticeAction[];
  timestamp?: string;
}

export interface GuiSettingsPayload {
  language?: "ru" | "en";
  activeThemeId?: string;
  themeAccent?: string;
  themeSurface?: string;
  themeTint?: number;
  themeMode?: "dark" | "light";
  liveBackground?: boolean;
  noiseEnabled?: boolean;
  noiseStrength?: number;
  scanlinesEnabled?: boolean;
  cursorWakeEnabled?: boolean;
  auroraSpeed?: number;
  glitchesEnabled?: boolean;
  crtTearEnabled?: boolean;
  decodeOnSwitchEnabled?: boolean;
  ecgPulseEnabled?: boolean;
  compileBarEnabled?: boolean;
  reaperAnimEnabled?: boolean;
  startupIntroEnabled?: boolean;
  uiTransitionsEnabled?: boolean;
  animSpeed?: number;
  footerHintsEnabled?: boolean;
  menuQuality?: string;
  menuStyleMode?: string;
  fontScale?: number;
  density?: "compact" | "standard" | "spacious";
  backdropPoster?: boolean;
  visibility?: Partial<VisibilityToggles>;
  moduleBinds?: Record<string, string>;
}

export interface DesktopSnapshot {
  isDesktop?: boolean;
  windowMaximized?: boolean;
  connectionLabel?: string;
  boundHwnd?: number;
  boundWindowTitle?: string;
  availableWindows?: DesktopWindowInfo[];
  calibrationProfiles?: string[];
  calibProfile?: string;
  mergeDelaySec?: number;
  previewDebug?: "off" | "brief" | "detailed";
  replayBufferCap?: number;
  savedConfigs?: SavedConfigProfile[];
  activeConfigId?: string;
  modelVersion?: string;
  sessionState?: SessionState;
  scenario?: ScenarioId;
  mergeMode?: MergeMode;
  deckArchetype?: DeckArchetype;
  detectedDeck?: { slug: string; name: string }[];
  detectedArchetype?: string;
  bossArmorShred?: number;
  autoSummon?: boolean;
  autoHero?: boolean;
  autoSpell?: boolean;
  autoUpgrade?: boolean;
  autoModifier?: boolean;
  eventBarrel?: boolean;
  autoUpgradeMaxLevel?: number;
  upgradeManaReserve?: number;
  upgradePriority?: "dps_only" | "selected_slots" | "dps_first" | "cheapest" | "even";
  upgradeSlots?: number[];
  heroMinCooldownSec?: number;
  heroTriggerMode?: "always" | "danger_55" | "boss_crit";
  spellThreatThreshold?: number;
  eventBarrelCooldownSec?: number;
  eventBarrelFullDelaySec?: number;
  summonCooldownSec?: number;
  minConfidencePct?: number;
  espEnabled?: boolean;
  espLayers?: Partial<EspLayers>;
  espLineWidth?: number;
  espOpacity?: number;
  miniHudVisible?: boolean;
  farmRunning?: boolean;
  farmMode?: "coop_ch6" | "coop_endless" | "pvp";
  farmBattleLimit?: number;
  farmStats?: {
    battles: number;
    wins: number;
    gold: number;
    avgWave: number;
    wavesCleared?: number;
    endlessMin?: number;
    elapsedMin: number;
  };
  captureSource?: "memory" | "cv" | "hybrid";
  disableDxgi?: boolean;
  tgToken?: string;
  tgChatId?: string;
  tgProxy?: string;
  tgNotifyMatches?: boolean;
  tgSmartAlerts?: boolean;
  wave?: number;
  waveTimerSec?: number;
  upcomingBoss?: string;
  mana?: number;
  summonCost?: number;
  threatPct?: number;
  recognitionConf?: number;
  totalDps?: number;
  heroReadyInSec?: number;
  opponentMana?: number;
  opponentHero?: string;
  enemyHpRatio?: number;
  board?: BoardCell[];
  arrows?: EspArrow[];
  recommendation?: AiRecommendation;
  feed?: ActionFeedEntry[];
  errorsCount?: number;
  lastNotice?: DesktopNoticePayload | null;
  dpsHistory?: number[];
  threatHistory?: number[];
  agreementHistory?: number[];
  matchStats?: {
    durationSec: number;
    statesCount: number;
    actionsCount: number;
    mergesCount: number;
    upgradesCount: number;
    abilitiesCount: number;
    replayBuffer: number;
    dbQueue: number;
    dbErrors: number;
  };
  guiSettings?: GuiSettingsPayload;
}

interface RawRushcodeBridge {
  getInitialState(cb?: (raw: string) => void): string | void;
  dispatchCommand(action: string, payloadJson: string): void;
  windowMinimize(): void;
  windowToggleMaximize(): void;
  windowClose(): void;
  startWindowDrag(): void;
  snapshotUpdated?: { connect(fn: (raw: string) => void): void };
  toastMessage?: { connect(fn: (msg: string) => void): void };
  noticeRequested?: { connect(fn: (raw: string) => void): void };
}

interface QtWindow extends Window {
  __RUSHCODE_DESKTOP__?: boolean;
  qt?: { webChannelTransport?: unknown };
  QWebChannel?: new (
    transport: unknown,
    callback: (channel: { objects: { rushcodeBridge?: RawRushcodeBridge } }) => void,
  ) => void;
}

let activeBridge: RawRushcodeBridge | null = null;
let bridgeInitializing = false;
const pendingCallbacks: Array<(b: RawRushcodeBridge) => void> = [];

export function isDesktopHost(): boolean {
  if (typeof window === "undefined") return false;
  const w = window as QtWindow;
  return Boolean(w.__RUSHCODE_DESKTOP__ && w.qt?.webChannelTransport);
}

function ensureBridge(onReady: (bridge: RawRushcodeBridge) => void): void {
  if (!isDesktopHost()) return;
  if (activeBridge) {
    onReady(activeBridge);
    return;
  }
  pendingCallbacks.push(onReady);
  if (bridgeInitializing) return;
  bridgeInitializing = true;

  const tryConnect = () => {
    const w = window as QtWindow;
    if (!w.QWebChannel || !w.qt?.webChannelTransport) {
      window.setTimeout(tryConnect, 25);
      return;
    }
    new w.QWebChannel(w.qt.webChannelTransport, (channel) => {
      const bridge = channel.objects.rushcodeBridge;
      if (!bridge) return;
      activeBridge = bridge;
      bridgeInitializing = false;
      while (pendingCallbacks.length > 0) {
        const fn = pendingCallbacks.shift();
        if (fn) fn(bridge);
      }
    });
  };
  tryConnect();
}

export function initDesktopBridge(
  onSnapshot: (snapshot: DesktopSnapshot) => void,
  onToast: (msg: string) => void,
  onNotice?: (notice: DesktopNoticePayload) => void,
): () => void {
  if (!isDesktopHost()) return () => {};
  let disposed = false;

  ensureBridge((bridge) => {
    if (disposed) return;

    const parseAndApply = (raw: string) => {
      if (disposed || !raw) return;
      try {
        const parsed = JSON.parse(raw) as DesktopSnapshot;
        onSnapshot(parsed);
      } catch {
        // Ignore malformed bridge frames
      }
    };

    bridge.snapshotUpdated?.connect(parseAndApply);
    bridge.toastMessage?.connect((msg: string) => {
      if (!disposed && msg) onToast(msg);
    });
    bridge.noticeRequested?.connect((raw: string) => {
      if (disposed || !raw || !onNotice) return;
      try {
        const parsed = JSON.parse(raw) as DesktopNoticePayload;
        if (parsed && parsed.code) onNotice(parsed);
      } catch {
        // Ignore malformed notice payloads
      }
    });

    try {
      const maybeDirect = bridge.getInitialState((raw: string) => {
        parseAndApply(raw);
      });
      if (typeof maybeDirect === "string" && maybeDirect) {
        parseAndApply(maybeDirect);
      }
    } catch {
      // Ignore initial pull errors
    }
  });

  return () => {
    disposed = true;
  };
}

export function dispatchDesktopCommand(action: string, payload?: unknown): void {
  if (!isDesktopHost()) return;
  const payloadJson = payload === undefined ? "{}" : JSON.stringify(payload);
  ensureBridge((bridge) => {
    bridge.dispatchCommand(action, payloadJson);
  });
}

export function desktopWindowMinimize(): void {
  ensureBridge((bridge) => bridge.windowMinimize());
}

export function desktopWindowToggleMaximize(): void {
  ensureBridge((bridge) => bridge.windowToggleMaximize());
}

export function desktopWindowClose(): void {
  ensureBridge((bridge) => bridge.windowClose());
}

export function desktopStartWindowDrag(): void {
  ensureBridge((bridge) => bridge.startWindowDrag());
}
