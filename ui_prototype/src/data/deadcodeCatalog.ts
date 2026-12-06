export type DeadCodeGroup = "МОДУЛИ" | "КЛИЕНТ";

export type DeadCodeFileId =
  | "Combat.py"
  | "AutoFarm.py"
  | "Overlay.py"
  | "Analytics.py"
  | "Tools.py"
  | "Decks.py"
  | "Hotkeys.py"
  | "Telegram.py"
  | "Theme.py"
  | "Config.py";

export interface DeadCodeModuleDef {
  id: string;
  file: DeadCodeFileId;
  name: string;
  tag: string;
  comment: string;
  doc: string;
  bind?: string;
  noSettings?: boolean;
}

export interface DeadCodeFileDef {
  id: DeadCodeFileId;
  group: DeadCodeGroup;
  badge: "C" | "K";
  comment: string;
}

export const DEADCODE_FILES: DeadCodeFileDef[] = [
  { id: "Combat.py", group: "МОДУЛИ", badge: "C", comment: "Боевая автоматика и Совет ИИ" },
  { id: "AutoFarm.py", group: "МОДУЛИ", badge: "C", comment: "Серийный фарм Кооп и PvP" },
  { id: "Overlay.py", group: "МОДУЛИ", badge: "C", comment: "ESP-оверлей и Мини-HUD" },
  { id: "Analytics.py", group: "МОДУЛИ", badge: "C", comment: "Реплеи, лента и обучение ИИ" },
  { id: "Tools.py", group: "МОДУЛИ", badge: "C", comment: "Захват окна, калибровка и датасет" },
  { id: "Decks.py", group: "КЛИЕНТ", badge: "K", comment: "Архетипы колод и приоритеты" },
  { id: "Hotkeys.py", group: "КЛИЕНТ", badge: "K", comment: "Привязки клавиш F6–F10" },
  { id: "Telegram.py", group: "КЛИЕНТ", badge: "K", comment: "Бот уведомлений и тревог" },
  { id: "Theme.py", group: "КЛИЕНТ", badge: "K", comment: "11 тем Rushcode, акцент и глубина" },
  { id: "Config.py", group: "КЛИЕНТ", badge: "K", comment: "Видимость блоков и сброс" },
];

export const DEADCODE_MODULES: DeadCodeModuleDef[] = [
  // Combat.py
  {
    id: "LiveArena",
    file: "Combat.py",
    name: "LiveArena",
    tag: "3×5 + DXGI",
    comment: "Живая арена 3×5 и Совет ИИ",
    doc: "Видеопоток WinRR.exe, векторное поле 3×5 и главная рекомендация ShadowAI в реальном времени.",
    bind: "F6",
  },
  {
    id: "AiAdvisor",
    file: "Combat.py",
    name: "AiAdvisor",
    tag: "ShadowAI v2.4",
    comment: "Рекомендации и причины",
    doc: "Анализирует угрозу волны, ДПС-потенциал креста и выдает лучший ход с альтернативами.",
    bind: "F8",
  },
  {
    id: "AutoMerge",
    file: "Combat.py",
    name: "AutoMerge",
    tag: "По цели",
    comment: "Авто-слияние по архетипу",
    doc: "Выполняет слияния в выбранном режиме: Ручной, По кнопке F8/Пробел или Авто-пилот F9.",
    bind: "F9",
  },
  {
    id: "AutoSummon",
    file: "Combat.py",
    name: "AutoSummon",
    tag: "По мане",
    comment: "Призыв при избытке маны",
    doc: "Добирает пешки на свободные клетки при запасе маны выше порога.",
    bind: "F7",
  },
  {
    id: "AutoHero",
    file: "Combat.py",
    name: "AutoHero",
    tag: "По КД",
    comment: "Активация героя на волнах",
    doc: "Нажимает способность героя сразу по готовности КД · без лишних настроек.",
    noSettings: true,
  },
  {
    id: "AutoSpell",
    file: "Combat.py",
    name: "AutoSpell",
    tag: "Тайминг",
    comment: "Заклинание в пик угрозы",
    doc: "Применяет заклинание, если индекс угрозы превышает заданный порог.",
  },
  {
    id: "RankGuard",
    file: "Combat.py",
    name: "RankGuard",
    tag: "Р3+ стоп",
    comment: "Защита высоких рангов от слива",
    doc: "Запрещает случайные слияния основных ДПС-юнитов ранга Р3 и выше — работает сразу.",
    noSettings: true,
  },

  // AutoFarm.py
  {
    id: "FarmCycle",
    file: "AutoFarm.py",
    name: "FarmCycle",
    tag: "Серия",
    comment: "Цикл Кооп / Бесконечный / PvP",
    doc: "Управляет непрерывной серией матчей с заданным лимитом боёв и сбором золота.",
  },
  {
    id: "LobbyAuto",
    file: "AutoFarm.py",
    name: "LobbyAuto",
    tag: "Лобби",
    comment: "Авто-старт и пропуск наград",
    doc: "Автоматически жмёт «В бой» и закрывает сундуки — работает сразу после включения.",
    noSettings: true,
  },
  {
    id: "WinrateGuard",
    file: "AutoFarm.py",
    name: "WinrateGuard",
    tag: "Стоп-лосс",
    comment: "Пауза при 3 поражениях",
    doc: "Останавливает авто-фарм и отправляет алерт в Telegram при падении винрейта.",
    noSettings: true,
  },
  {
    id: "FarmStats",
    file: "AutoFarm.py",
    name: "FarmStats",
    tag: "Отчёт",
    comment: "Живые счётчики боёв и золота",
    doc: "Статистика текущей фарм-сессии: победы, золото и средняя волна.",
  },

  // Overlay.py
  {
    id: "EspMaster",
    file: "Overlay.py",
    name: "EspMaster",
    tag: "Click-through",
    comment: "Прозрачный оверлей поверх игры",
    doc: "Главный рубильник и настройки толщины/прозрачности прозрачного ESP-оверлея.",
  },
  {
    id: "MergeArrows",
    file: "Overlay.py",
    name: "MergeArrows",
    tag: "5 классов",
    comment: "Векторные стрелки слияний",
    doc: "Отрисовывает стрелки Дриады, Арлекина, Утильщика, Шамана и стандартных пар.",
  },
  {
    id: "MiniHud",
    file: "Overlay.py",
    name: "MiniHud",
    tag: "Поверх окна",
    comment: "Плавающая плашка Rushcode",
    doc: "Компактный перетаскиваемый Мини-HUD с волной, угрозой, DPS и быстрым фармом.",
  },
  {
    id: "DodgeHelper",
    file: "Overlay.py",
    name: "DodgeHelper",
    tag: "УДАР",
    comment: "Предупреждение от атак босса",
    doc: "Подсвечивает атакованную клетку меткой УДАР — работает сразу после включения.",
    noSettings: true,
  },
  {
    id: "CombatBadges",
    file: "Overlay.py",
    name: "CombatBadges",
    tag: "13 слоёв",
    comment: "Ранги, DPS MVP, КД, угроза, синергия",
    doc: "Полный набор тактических HUD-слоёв ESP: бейджи клеток, таймер босса, кольца КД, шкала маны, разведка и линии синергии.",
  },

  // Analytics.py
  {
    id: "MatchRecorder",
    file: "Analytics.py",
    name: "MatchRecorder",
    tag: "SQLite / KPI",
    comment: "Запись матча и KPI-спарклайны",
    doc: "Метрики длительности, состояний, слияний, буфера реплеев и 21st.dev KPI-тайлы.",
  },
  {
    id: "ReplayViewer",
    file: "Analytics.py",
    name: "ReplayViewer",
    tag: "До / После",
    comment: "Разбор ходов на поле 3×5",
    doc: "Сравнение доски до и после каждого хода с оценкой точности модели.",
  },
  {
    id: "ActionFeed",
    file: "Analytics.py",
    name: "ActionFeed",
    tag: "Лог боя",
    comment: "Хронология событий с фильтрами",
    doc: "Живая лента всех слияний, призывов, способностей и системных остановок.",
  },
  {
    id: "ShadowTraining",
    file: "Analytics.py",
    name: "ShadowTraining",
    tag: "ML-цикл",
    comment: "Дообучение ИИ по матчам",
    doc: "Локальное дообучение модели ShadowAI на собранной базе реплеев.",
  },

  // Tools.py
  {
    id: "WindowCapture",
    file: "Tools.py",
    name: "WindowCapture",
    tag: "WinRR.exe",
    comment: "Выбор окна, память и DXGI",
    doc: "Переключение активного окна игры и выбор источника данных доски 3×5.",
  },
  {
    id: "GridCalib3x5",
    file: "Tools.py",
    name: "GridCalib3x5",
    tag: "3×5 сетка",
    comment: "Визуальная калибровка и профили",
    doc: "Настройка смещения ΔX/ΔY, масштаба и профилей разрешений 1080p / 2K.",
  },
  {
    id: "DatasetLabeler",
    file: "Tools.py",
    name: "DatasetLabeler",
    tag: "Enter / Del",
    comment: "Снимки и офлайн-авторазметка",
    doc: "Сбор обучающих кадров, ручная разметка клеток и подтверждение авто-меток ≥95%.",
  },
  {
    id: "PipelineDebug",
    file: "Tools.py",
    name: "PipelineDebug",
    tag: "A1–C5",
    comment: "FPS пайплайна и таблица 15 клеток",
    doc: "Диагностика задержек DXGI/CV/ИИ/БД и живая инспекция всех 15 координат поля.",
  },

  // КЛИЕНТ
  {
    id: "DeckArchetypeCfg",
    file: "Decks.py",
    name: "DeckProfiles",
    tag: "7 архетипов",
    comment: "Выбор архетипа колоды и правил",
    doc: "Определяет стратегию ИИ под Культиста, Танцовщицу, Инквизитора, Монаха или ДХ.",
  },
  {
    id: "HotkeysMap",
    file: "Hotkeys.py",
    name: "KeyBindings",
    tag: "F6–F10",
    comment: "Глобальные бинды и стоп",
    doc: "Таблица активных горячих клавиш ассистента с быстрой проверкой.",
    bind: "F10",
  },
  {
    id: "TelegramBotCfg",
    file: "Telegram.py",
    name: "TelegramBridge",
    tag: "Уведомления",
    comment: "Токен, ID чата, прокси и тест",
    doc: "Настройка отправки отчётов по матчам и критических тревог в Telegram.",
  },
  {
    id: "ThemeSelector",
    file: "Theme.py",
    name: "Unreachable",
    tag: "11 тем",
    comment: "Темы Rushcode, акцент и глубина",
    doc: "Визуальный редактор тем Rushcode с живым # ПРЕВЬЮ, глубиной тумана tint и 12 цветами акцента.",
  },
  {
    id: "MenuConfig",
    file: "Config.py",
    name: "Menu",
    tag: "Интерфейс",
    comment: "Язык, шум, глитчи и живой фон",
    doc: "Интерфейс взаимодействия с пользователем: масштаб, сила шума, глитчи и живой фон.",
    bind: "SHIFT",
  },
  {
    id: "ConfigProfiles",
    file: "Config.py",
    name: "ConfigProfiles",
    tag: "Профили",
    comment: "Сохранить, создать или загрузить конфиг",
    doc: "Управление профилями настроек и пресетами колод под разные разрешения.",
  },
  {
    id: "ThemeAndVisibility",
    file: "Config.py",
    name: "VisibilityConfig",
    tag: "PyQt6 QSS",
    comment: "11 блоков боя, источник и сброс",
    doc: "Настройка видимости блоков на экране боя, источника доски и буфера реплеев.",
  },
];
