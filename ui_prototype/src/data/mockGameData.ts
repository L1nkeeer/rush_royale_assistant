export type RoomId = "combat" | "farm" | "analytics" | "tools";
export type ScenarioId = "idle" | "recording" | "autopilot" | "threat";
export type SessionState = "stopped" | "running" | "paused";
export type MergeMode = "manual" | "hotkey" | "autopilot";
export type DeckArchetype =
  | "Авто"
  | "Культист"
  | "Танцовщица"
  | "Инквизитор"
  | "Монах"
  | "ДХ"
  | "Универсал";

export type UnitKind =
  | "cultist"
  | "dryad"
  | "harlequin"
  | "scrapper"
  | "sword"
  | "shaman"
  | "empty";

export type EspArrowKind = "dryad" | "harlequin" | "scrapper" | "shaman" | "standard";

export interface BoardCell {
  coord: string; // A1..C5
  row: number; // 0..2
  col: number; // 0..4
  unit: UnitKind;
  slug?: string;
  name: string;
  rank: number; // 0..7
  dps: number;
  confidence: number; // 0..100
  stacks?: number;
  protected?: boolean;
  centerCross?: boolean;
  bossTarget?: boolean;
}

export interface EspArrow {
  id: string;
  from: string;
  to: string;
  kind: EspArrowKind;
  label: string;
}

export interface AiRecommendation {
  id: string;
  actionType: "merge" | "summon" | "hold";
  title: string;
  fromCoord?: string;
  toCoord?: string;
  fromName?: string;
  toName?: string;
  fromRank?: number;
  toRank?: number;
  resultRank?: number;
  confidence: number;
  reasons: string[];
  alternatives: { label: string; score: string }[];
  lastMoveEval: {
    move: string;
    verdict: "Отлично" | "Норма" | "Ошибка";
    agreementPct: number;
  };
}

export interface ActionFeedEntry {
  id: string;
  time: string;
  wave: number;
  type: "merge" | "summon" | "hero" | "upgrade" | "system";
  actor: "ИИ-пилот" | "Игрок" | "Система";
  text: string;
  detail: string;
  deltaDps?: number;
}

export interface ReplaySnapshot {
  id: string;
  time: string;
  wave: number;
  title: string;
  actor: string;
  confidence: number;
  changedCoords: string[];
  manaBefore: number;
  manaAfter: number;
  dpsBefore: number;
  dpsAfter: number;
  note: string;
  beforeBoard: BoardCell[];
  afterBoard: BoardCell[];
}

export interface AutoLabelItem {
  id: string;
  coord: string;
  timestamp: string;
  predictedUnit: string;
  predictedKind: UnitKind;
  rank: number;
  confidence: number;
  status: "pending" | "accepted" | "rejected";
}

export interface EspLayers {
  mergeArrows: boolean;
  goldProtection: boolean;
  nextRank: boolean;
  cellDps: boolean;
  summonCounter: boolean;
  dodgeHelper: boolean;
  stacks: boolean;
  armorShred: boolean;
  bossThreat: boolean;
  abilityRings: boolean;
  dpsMvp: boolean;
  manaProgress: boolean;
  boardPressure: boolean;
  opponentHud: boolean;
  synergyLinks: boolean;
}

export interface VisibilityToggles {
  telemetryStrip: boolean;
  threatBar: boolean;
  dpsSparkline: boolean;
  opponentPanel: boolean;
  aiReasons: boolean;
  aiAlternatives: boolean;
  lastMoveEval: boolean;
  automationPanel: boolean;
  quickActions: boolean;
  sessionControls: boolean;
  debugOverlayControl: boolean;
}

export const COORDS = [
  "A1", "A2", "A3", "A4", "A5",
  "B1", "B2", "B3", "B4", "B5",
  "C1", "C2", "C3", "C4", "C5",
] as const;

export const UNIT_META: Record<
  UnitKind,
  { name: string; short: string; color: string; bg: string; role: string }
> = {
  cultist: {
    name: "Культист",
    short: "КЛ",
    color: "#E05252",
    bg: "#2B181A",
    role: "Основной урон",
  },
  dryad: {
    name: "Дриада",
    short: "ДР",
    color: "#34D399",
    bg: "#142620",
    role: "Повышение ранга",
  },
  harlequin: {
    name: "Арлекин",
    short: "АР",
    color: "#A78BFA",
    bg: "#1F1A2B",
    role: "Копирование",
  },
  scrapper: {
    name: "Утильщик",
    short: "УТ",
    color: "#EC4899",
    bg: "#2A1723",
    role: "Переработка",
  },
  sword: {
    name: "Мастер Мечей",
    short: "МЧ",
    color: "#60A5FA",
    bg: "#16212E",
    role: "Усиление стаками",
  },
  shaman: {
    name: "Шаман",
    short: "ШМ",
    color: "#F59E0B",
    bg: "#292014",
    role: "Атака / сдвиг",
  },
  empty: {
    name: "Пусто",
    short: "—",
    color: "#5A5650",
    bg: "#161518",
    role: "Свободная клетка",
  },
};

export function createBaseBoard(): BoardCell[] {
  const layout: Array<{
    unit: UnitKind;
    rank: number;
    dps: number;
    conf: number;
    stacks?: number;
    prot?: boolean;
    cross?: boolean;
  }> = [
    // Row A
    { unit: "cultist", rank: 2, dps: 14200, conf: 98.4 },
    { unit: "dryad", rank: 2, dps: 3100, conf: 97.9 },
    { unit: "cultist", rank: 3, dps: 38900, conf: 99.1, prot: true },
    { unit: "sword", rank: 2, dps: 9800, conf: 96.8, stacks: 4 },
    { unit: "empty", rank: 0, dps: 0, conf: 99.6 },
    // Row B
    { unit: "harlequin", rank: 1, dps: 2400, conf: 97.5 },
    { unit: "cultist", rank: 4, dps: 84600, conf: 99.5, prot: true, cross: true },
    { unit: "cultist", rank: 3, dps: 41200, conf: 99.2, prot: true, cross: true },
    { unit: "cultist", rank: 4, dps: 89100, conf: 99.4, prot: true, cross: true },
    { unit: "scrapper", rank: 1, dps: 4600, conf: 96.2, stacks: 3 },
    // Row C
    { unit: "empty", rank: 0, dps: 0, conf: 99.7 },
    { unit: "harlequin", rank: 2, dps: 5100, conf: 98.1 },
    { unit: "cultist", rank: 3, dps: 36700, conf: 98.9, prot: true },
    { unit: "dryad", rank: 1, dps: 1900, conf: 97.4 },
    { unit: "cultist", rank: 1, dps: 7400, conf: 96.7 },
  ];

  return COORDS.map((coord, idx) => {
    const item = layout[idx]!;
    return {
      coord,
      row: Math.floor(idx / 5),
      col: idx % 5,
      unit: item.unit,
      name: UNIT_META[item.unit].name,
      rank: item.rank,
      dps: item.dps,
      confidence: item.conf,
      stacks: item.stacks,
      protected: item.prot,
      centerCross: item.cross,
      bossTarget: false,
    };
  });
}

export const INITIAL_ARROWS: EspArrow[] = [
  { id: "a1", from: "A2", to: "A3", kind: "dryad", label: "Повысить Культиста в кресте" },
  { id: "a2", from: "B1", to: "C4", kind: "harlequin", label: "Скопировать Дриаду Р1" },
  { id: "a3", from: "B5", to: "C5", kind: "scrapper", label: "Поглотить лишний Р1" },
];

export const INITIAL_RECOMMENDATION: AiRecommendation = {
  id: "rec-1",
  actionType: "merge",
  title: "Слить A2 → A3",
  fromCoord: "A2",
  toCoord: "A3",
  fromName: "Дриада",
  toName: "Культист",
  fromRank: 2,
  toRank: 3,
  resultRank: 4,
  confidence: 94,
  reasons: [
    "Завершает крест Культиста в столбце 3: B3 и A3 выходят на Р4.",
    "Дриада Р2 даёт гарантированный апгрейд без риска потери ДПС.",
    "Освобождает клетку A2 под новый призыв за 190 маны.",
  ],
  alternatives: [
    { label: "Скопировать B1 → C4 (Дриада Р1)", score: "81%" },
    { label: "Призвать пешку [F7]", score: "73%" },
    { label: "Поглотить B5 → C5", score: "64%" },
  ],
  lastMoveEval: {
    move: "Копия C2 → B3 (Культист Р3)",
    verdict: "Отлично",
    agreementPct: 91,
  },
};

export const INITIAL_FEED: ActionFeedEntry[] = [
  {
    id: "f-1",
    time: "15:41:08",
    wave: 7,
    type: "merge",
    actor: "Игрок",
    text: "Слияние Дриада Р1 (B2) → Культист Р3 (B3)",
    detail: "Крест центра усилен, +12 400 DPS",
    deltaDps: 12400,
  },
  {
    id: "f-2",
    time: "15:40:54",
    wave: 7,
    type: "hero",
    actor: "Система",
    text: "Способность героя «Капитан» готова",
    detail: "Рекомендуется перед выходом Трибунала",
  },
  {
    id: "f-3",
    time: "15:40:39",
    wave: 6,
    type: "summon",
    actor: "Игрок",
    text: "Призыв в клетку C5: Культист Р1",
    detail: "Расход: 180 маны · Остаток: 640",
  },
  {
    id: "f-4",
    time: "15:40:21",
    wave: 6,
    type: "upgrade",
    actor: "ИИ-пилот",
    text: "Мана-улучшение Культиста (ур. 4 → 5)",
    detail: "Согласие с моделью ShadowAI v2.4: 96%",
    deltaDps: 18200,
  },
];

export function createReplayHistory(): ReplaySnapshot[] {
  const b1 = createBaseBoard();
  const a1 = createBaseBoard().map((c) =>
    c.coord === "A3"
      ? { ...c, rank: 4, dps: 79400, protected: true }
      : c.coord === "A2"
        ? { ...c, unit: "empty" as UnitKind, name: "Пусто", rank: 0, dps: 0 }
        : c,
  );

  const b2 = a1.map((c) => ({ ...c }));
  const a2 = a1.map((c) =>
    c.coord === "A2"
      ? { ...c, unit: "cultist" as UnitKind, name: "Культист", rank: 1, dps: 7600 }
      : c,
  );

  const b3 = a2.map((c) => ({ ...c }));
  const a3 = a2.map((c) =>
    c.coord === "C5"
      ? { ...c, unit: "empty" as UnitKind, name: "Пусто", rank: 0, dps: 0 }
      : c.coord === "B5"
        ? { ...c, stacks: 4 }
        : c,
  );

  return [
    {
      id: "rep-1",
      time: "15:41:12",
      wave: 7,
      title: "Повышение A2 (Дриада Р2) → A3 (Культист Р3 → Р4)",
      actor: "Игрок / Совет ИИ",
      confidence: 94,
      changedCoords: ["A2", "A3"],
      manaBefore: 640,
      manaAfter: 640,
      dpsBefore: 334000,
      dpsAfter: 371400,
      note: "Модель предсказала выход A3 на Р4 и рост урона по центральной линии перед боссом.",
      beforeBoard: b1,
      afterBoard: a1,
    },
    {
      id: "rep-2",
      time: "15:41:24",
      wave: 7,
      title: "Призыв пешки в освободившуюся клетку A2",
      actor: "Авто-призыв",
      confidence: 89,
      changedCoords: ["A2"],
      manaBefore: 640,
      manaAfter: 450,
      dpsBefore: 371400,
      dpsAfter: 379000,
      note: "Быстрое заполнение стола до 13/15 перед волной бронированных мобов.",
      beforeBoard: b2,
      afterBoard: a2,
    },
    {
      id: "rep-3",
      time: "15:41:38",
      wave: 8,
      title: "Переработка Утильщиком B5 → C5 (+1 стек)",
      actor: "ИИ-пилот",
      confidence: 92,
      changedCoords: ["B5", "C5"],
      manaBefore: 510,
      manaAfter: 590,
      dpsBefore: 379000,
      dpsAfter: 386200,
      note: "Снят лишний Р1 с края поля, получена дополнительная мана и заряд Утильщика.",
      beforeBoard: b3,
      afterBoard: a3,
    },
  ];
}

export const INITIAL_AUTOLABEL_QUEUE: AutoLabelItem[] = [
  { id: "al-1", coord: "B2", timestamp: "15:40:11", predictedUnit: "Культист", predictedKind: "cultist", rank: 4, confidence: 99.2, status: "pending" },
  { id: "al-2", coord: "A2", timestamp: "15:40:19", predictedUnit: "Дриада", predictedKind: "dryad", rank: 2, confidence: 97.6, status: "pending" },
  { id: "al-3", coord: "B5", timestamp: "15:40:25", predictedUnit: "Утильщик", predictedKind: "scrapper", rank: 1, confidence: 95.8, status: "pending" },
  { id: "al-4", coord: "C2", timestamp: "15:40:33", predictedUnit: "Арлекин", predictedKind: "harlequin", rank: 2, confidence: 91.4, status: "pending" },
  { id: "al-5", coord: "A4", timestamp: "15:40:44", predictedUnit: "Мастер Мечей", predictedKind: "sword", rank: 2, confidence: 88.7, status: "pending" },
  { id: "al-6", coord: "B1", timestamp: "15:40:52", predictedUnit: "Арлекин", predictedKind: "harlequin", rank: 1, confidence: 96.1, status: "pending" },
];

export const WINDOWS_LIST = [
  { id: "win-rr", title: "Rush Royale", exe: "WinRR.exe", pid: 14820, res: "1920×1080", active: true },
  { id: "win-obs", title: "OBS Studio 30.2 — Сцена Игры", exe: "obs64.exe", pid: 8144, res: "2560×1440", active: false },
  { id: "win-browser", title: "Google Chrome — Rush Royale Wiki", exe: "chrome.exe", pid: 5210, res: "1920×1080", active: false },
];

export const THEME_PRESETS = [
  { name: "Медь Darkmatter", h: 22, s: 76, l: 62 },
  { name: "Латунь", h: 42, s: 78, l: 55 },
  { name: "Патина", h: 180, s: 24, l: 48 },
  { name: "Терракота", h: 8, s: 72, l: 60 },
  { name: "Мята", h: 152, s: 65, l: 56 },
] as const;

export const HOTKEYS_TABLE = [
  { key: "F6", action: "Старт / Пауза записи и анализа", scope: "Глобально" },
  { key: "F7", action: "Быстрый призыв пешки за ману", scope: "Бой" },
  { key: "F8", action: "Выполнить лучший ход по совету ИИ", scope: "Бой" },
  { key: "Пробел", action: "Подтвердить ход в режиме «По кнопке»", scope: "Бой" },
  { key: "F9", action: "Включить / выключить Авто-пилот", scope: "Глобально" },
  { key: "F10 / Esc", action: "АВАРИЙНЫЙ СТОП автоматизации", scope: "Приоритетно" },
  { key: "Ctrl+K", action: "Открыть палитру команд", scope: "Глобально" },
  { key: "Ctrl+,", action: "Открыть настройки", scope: "Глобально" },
];
