(function () {
  'use strict';

  window.CONCEPTS = window.CONCEPTS || {};

  const SVG_ICONS = {
    reticle: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="10" cy="10" r="7"/><path d="M10 1v3M10 16v3M1 10h3M16 10h3"/><circle cx="10" cy="10" r="2" fill="currentColor" stroke="none"/></svg>',
    search: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="8.5" cy="8.5" r="5.5"/><path d="M13 13l4.5 4.5" stroke-linecap="round"/></svg>',
    layers: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M10 2.5L2.5 6.5 10 10.5l7.5-4-7.5-4z"/><path d="M2.5 10l7.5 4 7.5-4"/><path d="M2.5 13.5l7.5 4 7.5-4"/></svg>',
    sliders: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 5h14M3 10h14M3 15h14" stroke-linecap="round"/><circle cx="7" cy="5" r="1.8" fill="var(--cb-surface)"/><circle cx="13" cy="10" r="1.8" fill="var(--cb-surface)"/><circle cx="8" cy="15" r="1.8" fill="var(--cb-surface)"/></svg>',
    play: '<svg viewBox="0 0 20 20" fill="currentColor"><path d="M5.5 3.8v12.4a.8.8 0 001.22.68l10-6.2a.8.8 0 000-1.36l-10-6.2a.8.8 0 00-1.22.68z"/></svg>',
    pause: '<svg viewBox="0 0 20 20" fill="currentColor"><rect x="4.5" y="3.5" width="4" height="13" rx="1"/><rect x="11.5" y="3.5" width="4" height="13" rx="1"/></svg>',
    stop: '<svg viewBox="0 0 20 20" fill="currentColor"><rect x="4.5" y="4.5" width="11" height="11" rx="1.5"/></svg>',
    bolt: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M11 2L4 11h5l-1 7 8-10h-5l0-6z" stroke-linejoin="round"/></svg>',
    hud: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="2.5" y="5" width="15" height="10" rx="2"/><path d="M6 10h4M13 10h1" stroke-linecap="round"/></svg>',
    close: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M5 5l10 10M15 5L5 15" stroke-linecap="round"/></svg>',
    min: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4.5 14h11" stroke-linecap="round"/></svg>',
    max: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="4.5" y="4.5" width="11" height="11" rx="1.2"/></svg>',
    drawer: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="2.5" y="3.5" width="15" height="13" rx="1.8"/><path d="M12.5 3.5v13"/></svg>',
    target: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="10" cy="10" r="6.5"/><circle cx="10" cy="10" r="2.5"/><path d="M10 1.5v2.5M10 16v2.5M1.5 10H4M16 10h2.5"/></svg>',
    replay: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4.5 8.5A6 6 0 1110 16a5.8 5.8 0 01-4.3-1.8" stroke-linecap="round"/><path d="M2.5 5.5v3.5H6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    farm: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 10a6 6 0 0110.2-4.2L16 7.5M16 10a6 6 0 01-10.2 4.2L4 12.5" stroke-linecap="round"/><path d="M16 4v3.5h-3.5M4 16v-3.5h3.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    wrench: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M14.2 3.2a4 4 0 00-4.9 5.2L4 13.7a1.5 1.5 0 002.1 2.1l5.3-5.3a4 4 0 005.2-4.9l-2.3 2.3-1.9-1.9 1.8-2.8z" stroke-linejoin="round"/></svg>',
    chart: '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 15.5h14M4.5 12l3.5-4 3 2.5 4.5-6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
  };

  const UNIT_META = {
    'Культист':   { short: 'КЛ', bg: '#4E3A2C', border: '#A3774B', keystone: true,  emblem: '<path d="M10 2.5L13 8l4 1.5-3.5 3 .8 4.5L10 14.8 5.7 17l.8-4.5L3 9.5 7 8z" fill="currentColor" opacity="0.9"/>' },
    'Дриада':     { short: 'ДР', bg: '#1D4737', border: '#2EA374', keystone: false, emblem: '<path d="M10 3c3.5 2.2 5 5.5 3.5 9.2A5.2 5.2 0 0110 15.5a5.2 5.2 0 01-3.5-3.3C5 8.5 6.5 5.2 10 3z" fill="currentColor" opacity="0.9"/><path d="M10 7v8.5" stroke="#141411" stroke-width="1.4"/>' },
    'Арлекин':    { short: 'АР', bg: '#4A3442', border: '#B9789F', keystone: false, emblem: '<path d="M3.5 14l2.5-8 4 4 4-4 2.5 8z" fill="currentColor" opacity="0.9"/><circle cx="6" cy="4.5" r="1.2" fill="currentColor"/><circle cx="14" cy="4.5" r="1.2" fill="currentColor"/>' },
    'Меч':        { short: 'МЧ', bg: '#3B3F42', border: '#909BA3', keystone: false, emblem: '<path d="M14.5 3.5L7.5 10.5M14.5 3.5l-1.2 4.3-3.1-3.1 4.3-1.2zM6 9l5 5M5.2 14.8l2.5-2.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>' },
    'Утильщик':   { short: 'УТ', bg: '#4C2E2B', border: '#CF6B5E', keystone: false, emblem: '<circle cx="10" cy="10" r="3.6" stroke="currentColor" stroke-width="2"/><path d="M10 3v2M10 15v2M3 10h2M15 10h2M5.2 5.2l1.4 1.4M13.4 13.4l1.4 1.4M14.8 5.2l-1.4 1.4M6.6 13.4l-1.4 1.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>' },
    'Шаман':      { short: 'ШМ', bg: '#4A3A1E', border: '#D99A2B', keystone: false, emblem: '<path d="M10 2.8v14.4M5.5 6.5h9M6.5 11.5h7" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><circle cx="10" cy="5.5" r="1.8" fill="currentColor"/>' },
    'Инквизитор': { short: 'ИН', bg: '#514122', border: '#D8A23C', keystone: true,  emblem: '<path d="M10 2.8l4.5 3.5v4.5c0 3.2-2 5.3-4.5 6.4-2.5-1.1-4.5-3.2-4.5-6.4V6.3L10 2.8z" stroke="currentColor" stroke-width="1.6" fill="currentColor" fill-opacity="0.22"/><path d="M10 6.5v6M7.5 9h5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>' },
    'Монах':      { short: 'МН', bg: '#26433F', border: '#54B4A4', keystone: true,  emblem: '<circle cx="10" cy="10" r="5.5" stroke="currentColor" stroke-width="1.6"/><circle cx="10" cy="10" r="2" fill="currentColor"/>' },
    'Пусто':      { short: '—',  bg: '#161512', border: '#282620', keystone: false, emblem: '' }
  };

  const UNIT_NAMES = ['Культист', 'Дриада', 'Арлекин', 'Меч', 'Утильщик', 'Шаман', 'Инквизитор', 'Монах', 'Пусто'];

  const DEFAULT_CELLS = [
    { id: 'A1', unit: 'Меч',      rank: 1, upgr: 2, conf: 96, dpsNum: 3.1,  stacks: 'sword:3' },
    { id: 'A2', unit: 'Дриада',   rank: 3, upgr: 3, conf: 98, dpsNum: 1.8,  stacks: '' },
    { id: 'A3', unit: 'Меч',      rank: 1, upgr: 2, conf: 95, dpsNum: 3.0,  stacks: 'sword:4' },
    { id: 'A4', unit: 'Утильщик', rank: 2, upgr: 2, conf: 94, dpsNum: 2.4,  stacks: 'scrap:3' },
    { id: 'A5', unit: 'Пусто',    rank: 0, upgr: 0, conf: 99, dpsNum: 0.0,  stacks: '' },
    { id: 'B1', unit: 'Культист', rank: 3, upgr: 4, conf: 97, dpsNum: 12.6, stacks: 'sword:8' },
    { id: 'B2', unit: 'Культист', rank: 3, upgr: 4, conf: 99, dpsNum: 18.4, stacks: 'sword:10' },
    { id: 'B3', unit: 'Культист', rank: 4, upgr: 4, conf: 98, dpsNum: 22.1, stacks: 'sword:10' },
    { id: 'B4', unit: 'Культист', rank: 3, upgr: 4, conf: 93, dpsNum: 11.2, stacks: 'sword:6', bossTarget: true },
    { id: 'B5', unit: 'Меч',      rank: 2, upgr: 2, conf: 91, dpsNum: 4.6,  stacks: 'armor:-20' },
    { id: 'C1', unit: 'Арлекин',  rank: 3, upgr: 2, conf: 96, dpsNum: 1.2,  stacks: '' },
    { id: 'C2', unit: 'Культист', rank: 2, upgr: 4, conf: 95, dpsNum: 6.4,  stacks: 'sword:5' },
    { id: 'C3', unit: 'Пусто',    rank: 0, upgr: 0, conf: 99, dpsNum: 0.0,  stacks: '' },
    { id: 'C4', unit: 'Дриада',   rank: 1, upgr: 3, conf: 94, dpsNum: 0.9,  stacks: '' },
    { id: 'C5', unit: 'Шаман',    rank: 2, upgr: 1, conf: 92, dpsNum: 1.5,  stacks: '' }
  ];

  const ESP_LAYERS = [
    { key: 'pulse',    title: 'Анимированный импульс',             desc: 'Бегущий луч вдоль стрелок слияния' },
    { key: 'keystone', title: 'Золотая аура DPS-пешек (≥3)',       desc: 'Подсветка ключевых пешек и формации' },
    { key: 'rank',     title: 'Бейдж будущего ранга (Р2–Р7)',      desc: 'Итоговый ранг цели на стрелке' },
    { key: 'dps',      title: 'Реальный урон на клетках (DPS)',    desc: 'Компактная плашка внизу клетки' },
    { key: 'summon',   title: 'Счётчик призывов (+N)',             desc: 'Доступные призывы над сферой маны' },
    { key: 'dodge',    title: 'Помощник уклонения (УДАР)',         desc: 'Контур угрозы босса и стрелка спасения' },
    { key: 'stacks',   title: 'Стаки Меча и Утильщика',            desc: 'Сферы Меча и заряды Утильщика' },
    { key: 'armor',    title: 'Срез брони босса и пешек',          desc: 'Процент сломанной брони сверху и на клетках' }
  ];

  const VIS_ITEMS = [
    { key: 'telemetryChart', title: 'Живой график телеметрии',      desc: 'Двухлинейный график DPS и угрозы' },
    { key: 'matrix3x5',      title: 'Тактическая схема 3×5',        desc: 'Интерактивная матрица A1–C5' },
    { key: 'btnDataset',     title: 'Кнопка «Датасет»',             desc: 'Снимок кадра в палитре и инструментах' },
    { key: 'btnFrame',       title: 'Кнопка «Сырой кадр»',          desc: 'Экспорт кадра без разметки' },
    { key: 'btnAutoLabel',   title: 'Авторазметка',                 desc: 'Офлайн-разметка записей' },
    { key: 'btnScanner',     title: 'Сканер ассетов',               desc: 'Сканер локальных файлов игры' }
  ];

  const ROI_LIST = [
    { id: 'board',  name: 'Игровое поле (3×5)',       x: 340, y: 412, w: 500, h: 300, ok: true },
    { id: 'mana',   name: 'Мана (ROI)',               x: 545, y: 748, w: 94,  h: 48,  ok: true },
    { id: 'summon', name: 'Кнопка призыва (ROI)',     x: 528, y: 794, w: 128, h: 68,  ok: true },
    { id: 'wave',   name: 'Волна и босс (ROI)',       x: 422, y: 186, w: 336, h: 42,  ok: true },
    { id: 'hero',   name: 'Герой (ROI)',              x: 702, y: 778, w: 72,  h: 72,  ok: true },
    { id: 'spell',  name: 'Боевое заклинание (ROI)',  x: 404, y: 778, w: 72,  h: 72,  ok: true },
    { id: 'deck',   name: 'Карты колоды (ROI)',       x: 368, y: 882, w: 444, h: 78,  ok: true },
    { id: 'danger', name: 'Дорожка врагов (ROI)',     x: 312, y: 248, w: 556, h: 146, ok: true }
  ];

  const STATE_PRESETS = {
    idle: {
      label: 'Ожидание',
      channel: 'Ожидание окна игры',
      wave: '—',
      timer: '00:00',
      mana: '—',
      boardCount: '0 / 15',
      conf: '—',
      hero: 'Нет данных',
      oppMana: '—',
      oppHero: '—',
      enemyHp: '—',
      dpsText: '0.0 тыс/с',
      dpsBase: 0,
      threatBase: 0,
      bossName: 'Ожидание волны',
      bossPct: 0,
      enemyCount: 0,
      summonAvail: 0,
      summonCost: 10,
      aiTitle: 'Ожидание стабильного поля',
      aiConf: '—',
      aiConfState: 'Мало данных',
      aiWhy: ['Подключите окно WinRR.exe и запустите запись'],
      aiAlt: ['Проверка калибровки 3×5', 'Запуск в режиме обучения'],
      playerMove: 'Ожидание хода…',
      playerMatch: '—',
      playerDelta: '—'
    },
    live: {
      label: 'Запись',
      channel: 'WinRR.exe · DXGI · Запись',
      wave: '4 / 5',
      timer: '01:42',
      mana: '840',
      boardCount: '13 / 15',
      conf: '96%',
      hero: 'КД 6 с',
      oppMana: '420',
      oppHero: 'КД 12 с',
      enemyHp: '1.42M · 11 шт.',
      dpsText: '88.8 тыс/с',
      dpsBase: 88,
      threatBase: 46,
      bossName: 'Бедлам (Волна 4)',
      bossPct: 54,
      enemyCount: 11,
      summonAvail: 4,
      summonCost: 170,
      aiTitle: 'Слить A2 → B2 · Дриада → Культист Р4',
      aiConf: '92%',
      aiConfState: 'Готов',
      aiWhy: ['Повышение центрального Культиста в кресте до Р4 (+26% DPS)', 'Сохранение 10 сфер Меча и свободной клетки A2'],
      aiAlt: ['Скопировать B2 через Арлекина C1 → B2 (Р3)', 'Призвать пешку [F7] в свободную клетку A5'],
      playerMove: 'A1 → A3 (Меч Р2)',
      playerMatch: 'Да (88%)',
      playerDelta: '+0.4'
    },
    autopilot: {
      label: 'Авто-пилот',
      channel: 'WinRR.exe · Авто-пилот [F9]',
      wave: '5 / 5',
      timer: '02:18',
      mana: '1 120',
      boardCount: '14 / 15',
      conf: '98%',
      hero: 'Готов',
      oppMana: '310',
      oppHero: 'Готов',
      enemyHp: '960K · 7 шт.',
      dpsText: '112.4 тыс/с',
      dpsBase: 112,
      threatBase: 28,
      bossName: 'Трибунал (Волна 5)',
      bossPct: 32,
      enemyCount: 7,
      summonAvail: 6,
      summonCost: 180,
      aiTitle: 'Исполняется: Слить A2 → B2 (Авто F9)',
      aiConf: '97%',
      aiConfState: 'Готов',
      aiWhy: ['Авто-серия: усиление центра креста перед боссом', 'Контроль маны с запасом на 6 призывов'],
      aiAlt: ['Синхронизация слияния Утильщика A4 → C4', 'Прожатие навыка Русалки по готовности'],
      playerMove: 'Авто-пилот · B1 → B2',
      playerMatch: 'Да (96%)',
      playerDelta: '+1.8'
    },
    danger: {
      label: 'Угроза',
      channel: 'WinRR.exe · Высокая угроза',
      wave: '6 / 5',
      timer: '03:04',
      mana: '210',
      boardCount: '15 / 15',
      conf: '94%',
      hero: 'Готов',
      oppMana: '640',
      oppHero: 'КД 4 с',
      enemyHp: '3.85M · 19 шт.',
      dpsText: '76.4 тыс/с',
      dpsBase: 76,
      threatBase: 86,
      bossName: 'Ассасин (УДАР в B4)',
      bossPct: 78,
      enemyCount: 19,
      summonAvail: 1,
      summonCost: 200,
      aiTitle: 'Срочно: Увести B4 → C4 (Уклонение)',
      aiConf: '95%',
      aiConfState: 'Готов',
      aiWhy: ['Цель босса на ключевом Культисте B4 (Р3)', 'Экстренный сдвиг спасает формацию креста'],
      aiAlt: ['Активировать героя для снятия дебаффа', 'Усилить срез брони Мечом B5'],
      playerMove: 'Задержка хода · Поле 15/15',
      playerMatch: 'Нет (61%)',
      playerDelta: '-2.3'
    }
  };

  const CSS = `
.concept-b {
  --cb-hue: 39;
  --cb-canvas: #0D0D0B;
  --cb-base: #141411;
  --cb-surface: #1C1B17;
  --cb-elev: #23221D;
  --cb-border: #282620;
  --cb-border-strong: #3B372E;
  --cb-text: #F2EFE9;
  --cb-text-2: #B2ACA0;
  --cb-text-3: #787368;
  --cb-acc: hsl(var(--cb-hue), 68%, 54%);
  --cb-acc-soft: hsla(var(--cb-hue), 68%, 54%, 0.14);
  --cb-acc-border: hsla(var(--cb-hue), 68%, 54%, 0.45);
  --cb-acc-text: hsl(var(--cb-hue), 78%, 68%);
  --cb-ok: #2EA374;
  --cb-ok-soft: rgba(46, 163, 116, 0.14);
  --cb-ok-border: rgba(46, 163, 116, 0.42);
  --cb-warn: #D99A2B;
  --cb-warn-soft: rgba(217, 154, 43, 0.15);
  --cb-warn-border: rgba(217, 154, 43, 0.45);
  --cb-danger: #CF4444;
  --cb-danger-soft: rgba(207, 68, 68, 0.15);
  --cb-danger-border: rgba(207, 68, 68, 0.48);
  --cb-font-sans: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif;
  --cb-font-mono: "Cascadia Mono", "Consolas", monospace;
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 0;
  background: var(--cb-canvas);
  color: var(--cb-text);
  font-family: var(--cb-font-sans);
  font-size: 12px;
  line-height: 1.35;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  box-sizing: border-box;
  user-select: none;
}
.concept-b *, .concept-b *::before, .concept-b *::after {
  box-sizing: border-box;
}
.concept-b .cb-tabular {
  font-family: var(--cb-font-mono);
  font-variant-numeric: tabular-nums;
}
.concept-b button, .concept-b input, .concept-b select {
  font-family: inherit;
  color: inherit;
}
.concept-b svg {
  display: block;
}

/* Header 42px */
.concept-b .cb-header {
  height: 42px;
  min-height: 42px;
  background: var(--cb-base);
  border-bottom: 1px solid var(--cb-border);
  padding: 0 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-shrink: 0;
}
.concept-b .cb-brand-grp {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex-shrink: 1;
}
.concept-b .cb-logo {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 700;
  font-size: 12px;
  letter-spacing: 0.02em;
  color: var(--cb-text);
  white-space: nowrap;
}
.concept-b .cb-logo-mark {
  width: 22px;
  height: 22px;
  border-radius: 5px;
  background: var(--cb-acc-soft);
  border: 1px solid var(--cb-acc-border);
  color: var(--cb-acc-text);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 3px;
  flex-shrink: 0;
}
.concept-b .cb-channel-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  padding: 0 8px;
  border-radius: 4px;
  background: var(--cb-surface);
  border: 1px solid var(--cb-border);
  font-size: 11px;
  color: var(--cb-text-2);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 245px;
}
.concept-b .cb-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--cb-text-3);
}
.concept-b .cb-dot.ok { background: var(--cb-ok); }
.concept-b .cb-dot.warn { background: var(--cb-warn); }
.concept-b .cb-dot.danger { background: var(--cb-danger); }

.concept-b .cb-cmd-trigger {
  height: 28px;
  min-width: 230px;
  max-width: 340px;
  flex: 1 1 260px;
  background: var(--cb-canvas);
  border: 1px solid var(--cb-border-strong);
  border-radius: 5px;
  padding: 0 8px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  cursor: pointer;
  color: var(--cb-text-2);
  font-size: 11px;
  transition: border-color 0.14s, background 0.14s;
}
.concept-b .cb-cmd-trigger:hover {
  border-color: var(--cb-acc-border);
  background: var(--cb-surface);
  color: var(--cb-text);
}
.concept-b .cb-cmd-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
}
.concept-b .cb-cmd-left svg {
  width: 13px;
  height: 13px;
  color: var(--cb-acc-text);
  flex-shrink: 0;
}
.concept-b .cb-kbd {
  font-family: var(--cb-font-mono);
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 3px;
  background: var(--cb-surface);
  border: 1px solid var(--cb-border-strong);
  color: var(--cb-text-2);
  white-space: nowrap;
  flex-shrink: 0;
}

.concept-b .cb-hdr-right {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}
.concept-b .cb-btn {
  height: 26px;
  padding: 0 9px;
  border-radius: 4px;
  background: var(--cb-surface);
  border: 1px solid var(--cb-border);
  color: var(--cb-text);
  font-size: 11px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 0.12s, background 0.12s;
}
.concept-b .cb-btn:hover {
  background: var(--cb-elev);
  border-color: var(--cb-border-strong);
}
.concept-b .cb-btn.active {
  background: var(--cb-acc-soft);
  border-color: var(--cb-acc-border);
  color: var(--cb-acc-text);
}
.concept-b .cb-btn svg {
  width: 13px;
  height: 13px;
  flex-shrink: 0;
}
.concept-b .cb-btn-start {
  background: var(--cb-ok-soft);
  border-color: var(--cb-ok-border);
  color: #6CE0AE;
}
.concept-b .cb-btn-start:hover { background: rgba(46, 163, 116, 0.24); }
.concept-b .cb-btn-pause {
  background: var(--cb-warn-soft);
  border-color: var(--cb-warn-border);
  color: #F2C464;
}
.concept-b .cb-btn-pause:hover { background: rgba(217, 154, 43, 0.24); }
.concept-b .cb-btn-stop {
  background: var(--cb-danger-soft);
  border-color: var(--cb-danger-border);
  color: #F28B8B;
}
.concept-b .cb-btn-stop:hover { background: rgba(207, 68, 68, 0.26); }

.concept-b .cb-win-btns {
  display: flex;
  align-items: center;
  gap: 3px;
  margin-left: 4px;
  padding-left: 6px;
  border-left: 1px solid var(--cb-border);
}
.concept-b .cb-win-btn {
  width: 24px;
  height: 24px;
  border-radius: 4px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--cb-text-2);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  padding: 4px;
}
.concept-b .cb-win-btn:hover {
  background: var(--cb-elev);
  border-color: var(--cb-border);
  color: var(--cb-text);
}
.concept-b .cb-win-btn.close:hover {
  background: var(--cb-danger-soft);
  border-color: var(--cb-danger-border);
  color: #F28B8B;
}

/* Main Asymmetric Bento Workspace */
.concept-b .cb-workspace {
  flex: 1 1 auto;
  min-height: 0;
  padding: 8px;
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(0, 0.92fr);
  gap: 8px;
  overflow: hidden;
}
.concept-b .cb-col {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.concept-b .cb-bento {
  background: var(--cb-surface);
  border: 1px solid var(--cb-border);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.concept-b .cb-bento-arena { flex: 1.48 1 0; }
.concept-b .cb-bento-matrix { flex: 0.92 1 0; }
.concept-b .cb-bento-telemetry { flex: 0.96 1 0; }
.concept-b .cb-bento-ai { flex: 1.04 1 0; }

.concept-b .cb-bento-hdr {
  height: 30px;
  min-height: 30px;
  background: var(--cb-base);
  border-bottom: 1px solid var(--cb-border);
  padding: 0 9px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-shrink: 0;
}
.concept-b .cb-bento-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--cb-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.concept-b .cb-bento-tag {
  font-family: var(--cb-font-mono);
  font-size: 9.5px;
  padding: 1px 5px;
  border-radius: 3px;
  background: var(--cb-elev);
  border: 1px solid var(--cb-border);
  color: var(--cb-text-2);
  white-space: nowrap;
}
.concept-b .cb-bento-tools {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.concept-b .cb-seg {
  display: inline-flex;
  background: var(--cb-canvas);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 1px;
  gap: 1px;
}
.concept-b .cb-seg-btn {
  height: 20px;
  padding: 0 6px;
  border: none;
  border-radius: 3px;
  background: transparent;
  color: var(--cb-text-3);
  font-size: 10px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.concept-b .cb-seg-btn:hover { color: var(--cb-text-2); }
.concept-b .cb-seg-btn.active {
  background: var(--cb-elev);
  color: var(--cb-acc-text);
  box-shadow: inset 0 0 0 1px var(--cb-acc-border);
}

.concept-b .cb-mini-pill {
  height: 21px;
  padding: 0 6px;
  border-radius: 3px;
  background: var(--cb-canvas);
  border: 1px solid var(--cb-border);
  color: var(--cb-text-2);
  font-size: 10px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
.concept-b .cb-mini-pill:hover {
  border-color: var(--cb-border-strong);
  color: var(--cb-text);
}
.concept-b .cb-mini-pill.on {
  background: var(--cb-acc-soft);
  border-color: var(--cb-acc-border);
  color: var(--cb-acc-text);
}

/* Bento 1: Arena Rush Royale */
.concept-b .cb-arena-body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 6px 8px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  background: var(--cb-canvas);
  position: relative;
}
.concept-b .cb-arena-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-shrink: 0;
}
.concept-b .cb-boss-bar {
  flex: 1 1 auto;
  min-width: 0;
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 4px 7px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.concept-b .cb-boss-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 10.5px;
  font-weight: 700;
}
.concept-b .cb-hp-track {
  height: 5px;
  border-radius: 2px;
  background: var(--cb-surface);
  overflow: hidden;
}
.concept-b .cb-hp-fill {
  height: 100%;
  background: var(--cb-danger);
  transition: width 0.25s;
}
.concept-b .cb-armor-chip {
  font-family: var(--cb-font-mono);
  font-size: 9.5px;
  font-weight: 700;
  padding: 0 5px;
  border-radius: 3px;
  background: var(--cb-acc-soft);
  border: 1px solid var(--cb-acc-border);
  color: var(--cb-acc-text);
  white-space: nowrap;
}
.concept-b .cb-track-chip {
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 4px 7px;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  justify-content: center;
  gap: 1px;
  font-size: 10px;
  white-space: nowrap;
  flex-shrink: 0;
}
.concept-b .cb-board-stage {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 5px;
  padding: 4px;
  overflow: hidden;
}
.concept-b .cb-board-wrap {
  position: relative;
  width: 100%;
  max-width: 470px;
  height: 100%;
  max-height: 100%;
  aspect-ratio: 5 / 3;
}
.concept-b .cb-board-grid {
  width: 100%;
  height: 100%;
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  grid-template-rows: repeat(3, minmax(0, 1fr));
  gap: 4px;
}
.concept-b .cb-cell {
  position: relative;
  background: var(--cb-surface);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.12s, background 0.12s;
}
.concept-b .cb-cell.empty {
  background: #12120F;
  border-style: dashed;
}
.concept-b .cb-cell.keystone {
  border-color: var(--cb-acc-border);
  background: var(--cb-acc-soft);
}
.concept-b .cb-cell.dodge-hit {
  border: 1.5px dashed var(--cb-danger);
  background: var(--cb-danger-soft);
}
.concept-b .cb-cell.linked {
  border-color: var(--cb-ok);
  box-shadow: inset 0 0 0 1px var(--cb-ok);
}
.concept-b .cb-cell-rank {
  position: absolute;
  top: 2px;
  left: 3px;
  font-family: var(--cb-font-mono);
  font-size: 8.5px;
  font-weight: 700;
  color: var(--cb-text);
  background: rgba(13, 13, 11, 0.85);
  border: 1px solid var(--cb-border);
  border-radius: 2px;
  padding: 0 3px;
  line-height: 1.25;
  z-index: 2;
}
.concept-b .cb-cell-stack {
  position: absolute;
  top: 2px;
  right: 2px;
  font-family: var(--cb-font-mono);
  font-size: 8px;
  font-weight: 700;
  padding: 0 3px;
  border-radius: 2px;
  background: rgba(13, 13, 11, 0.9);
  border: 1px solid var(--cb-border-strong);
  color: var(--cb-acc-text);
  line-height: 1.25;
  z-index: 2;
}
.concept-b .cb-pawn-emblem {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  border: 1.4px solid;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 3px;
  flex-shrink: 0;
}
.concept-b .cb-stars {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 1px;
  margin-top: 1px;
  color: var(--cb-acc-text);
  font-family: var(--cb-font-mono);
  font-size: 8px;
  font-weight: 700;
}
.concept-b .cb-stars svg {
  width: 7px;
  height: 7px;
}
.concept-b .cb-cell-dps {
  position: absolute;
  bottom: 1px;
  left: 50%;
  transform: translateX(-50%);
  background: rgba(13, 13, 11, 0.92);
  border: 1px solid var(--cb-border);
  border-radius: 2px;
  padding: 0 3px;
  font-family: var(--cb-font-mono);
  font-size: 8px;
  color: var(--cb-text);
  white-space: nowrap;
  z-index: 2;
}
.concept-b .cb-dodge-tag {
  position: absolute;
  bottom: 13px;
  left: 50%;
  transform: translateX(-50%);
  background: #271111;
  border: 1px solid var(--cb-danger);
  color: #FCA5A5;
  font-family: var(--cb-font-mono);
  font-size: 7.5px;
  font-weight: 800;
  padding: 0 3px;
  border-radius: 2px;
  z-index: 4;
  white-space: nowrap;
}
.concept-b .cb-dbg-tag {
  position: absolute;
  bottom: 2px;
  left: 3px;
  font-family: var(--cb-font-mono);
  font-size: 7.5px;
  color: var(--cb-text-3);
  z-index: 2;
}
.concept-b .cb-esp-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 5;
}
@keyframes cb-dash {
  to { stroke-dashoffset: -34; }
}
.concept-b .cb-pulse-line {
  animation: cb-dash 1.35s linear infinite;
}

.concept-b .cb-arena-bottom {
  display: grid;
  grid-template-columns: 1fr 1.25fr 1fr;
  gap: 5px;
  flex-shrink: 0;
}
.concept-b .cb-pad {
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 3px 7px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  font-size: 10px;
  position: relative;
}
.concept-b .cb-pad.mana {
  border-color: var(--cb-acc-border);
  background: var(--cb-acc-soft);
}
.concept-b .cb-summon-badge {
  position: absolute;
  top: -7px;
  right: 6px;
  background: var(--cb-ok);
  color: #0D0D0B;
  border: 1px solid var(--cb-canvas);
  border-radius: 999px;
  font-family: var(--cb-font-mono);
  font-size: 9px;
  font-weight: 800;
  padding: 0 5px;
  line-height: 1.35;
}

.concept-b .cb-debug-strip {
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 3px 7px;
  font-family: var(--cb-font-mono);
  font-size: 9.5px;
  color: var(--cb-text-2);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  white-space: nowrap;
  overflow: hidden;
  flex-shrink: 0;
}
.concept-b .cb-idle-curtain {
  position: absolute;
  inset: 0;
  background: rgba(13, 13, 11, 0.9);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 12px;
  text-align: center;
  z-index: 6;
}

/* Bento 3: Interactive Tactical Matrix 3x5 */
.concept-b .cb-matrix-body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 6px 8px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.concept-b .cb-matrix-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  grid-template-rows: repeat(3, minmax(0, 1fr));
  gap: 4px;
}
.concept-b .cb-mcell {
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 3px 5px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  cursor: pointer;
  min-width: 0;
  transition: border-color 0.12s, background 0.12s;
}
.concept-b .cb-mcell:hover {
  border-color: var(--cb-border-strong);
  background: var(--cb-elev);
}
.concept-b .cb-mcell.selected {
  border-color: var(--cb-acc);
  background: var(--cb-acc-soft);
}
.concept-b .cb-mcell.partner {
  border-color: var(--cb-ok);
  background: var(--cb-ok-soft);
}
.concept-b .cb-mcell-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-family: var(--cb-font-mono);
  font-size: 9px;
  color: var(--cb-text-3);
}
.concept-b .cb-mcell-mid {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 3px;
  font-size: 10px;
  font-weight: 700;
  color: var(--cb-text);
  white-space: nowrap;
  overflow: hidden;
}
.concept-b .cb-matrix-info {
  height: 24px;
  min-height: 24px;
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 0 7px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 10.5px;
  color: var(--cb-text-2);
  white-space: nowrap;
  overflow: hidden;
  flex-shrink: 0;
}

/* Bento 2: Live Telemetry + Real-time SVG Chart */
.concept-b .cb-tele-body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 6px 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.concept-b .cb-chart-box {
  flex: 1 1 auto;
  min-height: 76px;
  background: var(--cb-canvas);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 4px 6px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.concept-b .cb-chart-legend {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 10px;
  color: var(--cb-text-2);
}
.concept-b .cb-legend-items {
  display: flex;
  align-items: center;
  gap: 10px;
}
.concept-b .cb-leg-dot {
  display: inline-block;
  width: 8px;
  height: 2px;
  vertical-align: middle;
  margin-right: 4px;
}
.concept-b .cb-chart-svg {
  width: 100%;
  flex: 1 1 auto;
  min-height: 54px;
}
.concept-b .cb-kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 4px;
  flex-shrink: 0;
}
.concept-b .cb-kpi {
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 4px 6px;
  min-width: 0;
}
.concept-b .cb-kpi-lbl {
  font-size: 9.5px;
  color: var(--cb-text-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.concept-b .cb-kpi-val {
  font-family: var(--cb-font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11.5px;
  font-weight: 700;
  color: var(--cb-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* Bento 4: AI Decision & Controls */
.concept-b .cb-ai-body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 6px 8px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 6px;
}
.concept-b .cb-ai-card {
  background: var(--cb-base);
  border: 1px solid var(--cb-acc-border);
  border-radius: 5px;
  padding: 6px 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.concept-b .cb-ai-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.concept-b .cb-ai-move {
  font-size: 11.5px;
  font-weight: 700;
  color: var(--cb-acc-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.concept-b .cb-ai-reasons {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 10px;
  color: var(--cb-text-2);
}
.concept-b .cb-ai-eval {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-top: 4px;
  border-top: 1px solid var(--cb-border);
  font-size: 10px;
  color: var(--cb-text-2);
}
.concept-b .cb-ctrl-stack {
  display: flex;
  flex-direction: column;
  gap: 5px;
  flex-shrink: 0;
}
.concept-b .cb-ctrl-row {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: nowrap;
}
.concept-b .cb-ctrl-row .cb-btn { flex: 1 1 0; }
.concept-b .cb-select {
  height: 25px;
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  border-radius: 4px;
  padding: 0 6px;
  font-size: 10.5px;
  color: var(--cb-text);
  min-width: 0;
  flex: 1 1 auto;
}
.concept-b .cb-toggles-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 4px;
}
.concept-b .cb-tchip {
  height: 24px;
  padding: 0 5px;
  border-radius: 4px;
  background: var(--cb-base);
  border: 1px solid var(--cb-border);
  color: var(--cb-text-3);
  font-size: 10px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  cursor: pointer;
  white-space: nowrap;
  overflow: hidden;
}
.concept-b .cb-tchip.on {
  background: var(--cb-ok-soft);
  border-color: var(--cb-ok-border);
  color: #6CE0AE;
}
.concept-b .cb-tchip.farm-on {
  background: var(--cb-acc-soft);
  border-color: var(--cb-acc-border);
  color: var(--cb-acc-text);
}

/* Right Sliding Context Drawer */
.concept-b .cb-drawer-backdrop {
  position: absolute;
  inset: 42px 0 0 0;
  background: rgba(8, 8, 6, 0.65);
  z-index: 30;
  display: none;
  justify-content: flex-end;
}
.concept-b .cb-drawer-backdrop.open { display: flex; }
.concept-b .cb-drawer {
  width: min(490px, 86%);
  height: 100%;
  background: var(--cb-base);
  border-left: 1px solid var(--cb-border-strong);
  display: flex;
  flex-direction: column;
  box-shadow: -12px 0 32px rgba(0, 0, 0, 0.55);
}
.concept-b .cb-drawer-hdr {
  padding: 8px 10px;
  border-bottom: 1px solid var(--cb-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.concept-b .cb-drawer-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 6px 10px;
  background: var(--cb-canvas);
  border-bottom: 1px solid var(--cb-border);
}
.concept-b .cb-dtab {
  height: 24px;
  padding: 0 8px;
  border-radius: 4px;
  border: 1px solid var(--cb-border);
  background: var(--cb-surface);
  color: var(--cb-text-2);
  font-size: 10.5px;
  font-weight: 600;
  cursor: pointer;
}
.concept-b .cb-dtab.active {
  background: var(--cb-acc-soft);
  border-color: var(--cb-acc-border);
  color: var(--cb-acc-text);
}
.concept-b .cb-drawer-body {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.concept-b .cb-dcard {
  background: var(--cb-surface);
  border: 1px solid var(--cb-border);
  border-radius: 5px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.concept-b .cb-dcard-title {
  font-size: 11px;
  font-weight: 700;
  color: var(--cb-text);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.concept-b .cb-row-kv {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
  padding: 2px 0;
}
.concept-b .cb-row-kv span:first-child { color: var(--cb-text-2); }
.concept-b .cb-toggle-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 5px 0;
  border-bottom: 1px solid var(--cb-border);
  cursor: pointer;
}
.concept-b .cb-toggle-item:last-child { border-bottom: none; }
.concept-b .cb-sw {
  position: relative;
  width: 32px;
  height: 18px;
  flex-shrink: 0;
}
.concept-b .cb-sw input { opacity: 0; width: 0; height: 0; position: absolute; }
.concept-b .cb-sw-track {
  position: absolute;
  inset: 0;
  border-radius: 999px;
  background: var(--cb-canvas);
  border: 1px solid var(--cb-border-strong);
  transition: background 0.14s, border-color 0.14s;
}
.concept-b .cb-sw-track::after {
  content: '';
  position: absolute;
  top: 2px;
  left: 2px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--cb-text-2);
  transition: transform 0.14s, background 0.14s;
}
.concept-b .cb-sw input:checked + .cb-sw-track {
  background: var(--cb-acc-soft);
  border-color: var(--cb-acc-border);
}
.concept-b .cb-sw input:checked + .cb-sw-track::after {
  transform: translateX(14px);
  background: var(--cb-acc-text);
}

.concept-b .cb-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 10.5px;
}
.concept-b .cb-table th, .concept-b .cb-table td {
  padding: 4px 6px;
  text-align: left;
  border-bottom: 1px solid var(--cb-border);
}
.concept-b .cb-table th { color: var(--cb-text-3); font-weight: 600; }
.concept-b .cb-table tr.active-row { background: var(--cb-acc-soft); }

.concept-b .cb-input {
  height: 26px;
  background: var(--cb-canvas);
  border: 1px solid var(--cb-border-strong);
  border-radius: 4px;
  padding: 0 7px;
  font-size: 11px;
  color: var(--cb-text);
  width: 100%;
}

/* Command Palette Modal (Ctrl+K) */
.concept-b .cb-modal-backdrop {
  position: absolute;
  inset: 0;
  background: rgba(8, 8, 6, 0.72);
  z-index: 50;
  display: none;
  align-items: flex-start;
  justify-content: center;
  padding-top: 56px;
}
.concept-b .cb-modal-backdrop.open { display: flex; }
.concept-b .cb-palette {
  width: min(500px, 92%);
  background: var(--cb-base);
  border: 1px solid var(--cb-border-strong);
  border-radius: 7px;
  overflow: hidden;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.65);
}
.concept-b .cb-palette-input-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 11px;
  border-bottom: 1px solid var(--cb-border);
  background: var(--cb-canvas);
}
.concept-b .cb-palette-input {
  flex: 1 1 auto;
  border: none;
  background: transparent;
  outline: none;
  font-size: 12px;
  color: var(--cb-text);
}
.concept-b .cb-palette-list {
  max-height: 290px;
  overflow-y: auto;
  padding: 5px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.concept-b .cb-palette-item {
  width: 100%;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 4px;
  padding: 6px 8px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  cursor: pointer;
  text-align: left;
  font-size: 11px;
}
.concept-b .cb-palette-item:hover {
  background: var(--cb-elev);
  border-color: var(--cb-acc-border);
}

/* Cell Labeling Dialog */
.concept-b .cb-label-dialog {
  width: min(360px, 90%);
  background: var(--cb-base);
  border: 1px solid var(--cb-border-strong);
  border-radius: 7px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.65);
}

/* Floating Draggable Mini-HUD */
.concept-b .cb-minihud {
  position: absolute;
  bottom: 12px;
  left: 14px;
  height: 34px;
  background: var(--cb-base);
  border: 1px solid var(--cb-acc-border);
  border-radius: 5px;
  padding: 0 8px;
  display: none;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  z-index: 40;
  cursor: grab;
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.6);
  white-space: nowrap;
}
.concept-b .cb-minihud.open { display: flex; }
.concept-b .cb-minihud:active { cursor: grabbing; }

/* Narrow 1000x650 refinements */
@media (max-width: 1080px) {
  .concept-b .cb-channel-pill { max-width: 165px; }
  .concept-b .cb-cmd-trigger { min-width: 180px; }
  .concept-b .cb-kpi-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .concept-b .cb-arena-body { padding: 4px 6px; gap: 4px; }
  .concept-b .cb-matrix-body, .concept-b .cb-tele-body, .concept-b .cb-ai-body { padding: 5px 7px; gap: 4px; }
}
`;

  function escHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function cell500(id) {
    const r = { A: 0, B: 1, C: 2 }[id[0]] ?? 0;
    const c = (parseInt(id.slice(1), 10) || 1) - 1;
    return { x: c * 100 + 50, y: r * 100 + 50 };
  }

  function arrowSvg(x1, y1, x2, y2, mx, my, color, sw, pulse, dashed) {
    const dx = x2 - mx;
    const dy = y2 - my;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const tipX = x2 - ux * 10;
    const tipY = y2 - uy * 10;
    const hLen = 12 + sw * 0.8;
    const hHalf = 6.5 + sw * 0.45;
    const bX = tipX - ux * hLen;
    const bY = tipY - uy * hLen;
    const lx = bX - uy * hHalf;
    const ly = bY + ux * hHalf;
    const rx = bX + uy * hHalf;
    const ry = bY - ux * hHalf;
    const sEndX = tipX - ux * (hLen * 0.65);
    const sEndY = tipY - uy * (hLen * 0.65);
    const d = `M ${x1.toFixed(1)} ${y1.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${sEndX.toFixed(1)} ${sEndY.toFixed(1)}`;
    const pts = `${tipX.toFixed(1)},${tipY.toFixed(1)} ${lx.toFixed(1)},${ly.toFixed(1)} ${rx.toFixed(1)},${ry.toFixed(1)}`;
    const dash = dashed ? 'stroke-dasharray="9 6" class="cb-pulse-line"' : '';
    const pulseEl = pulse
      ? `<path d="${d}" fill="none" stroke="#F2EFE9" stroke-width="${Math.max(1.4, sw * 0.48)}" stroke-dasharray="10 24" stroke-linecap="round" class="cb-pulse-line" opacity="0.88"/>`
      : '';
    return `
      <path d="${d}" fill="none" stroke="#0D0D0B" stroke-width="${sw + 4}" stroke-linecap="round" opacity="0.9"/>
      <polygon points="${pts}" fill="#0D0D0B" stroke="#0D0D0B" stroke-width="3" stroke-linejoin="round" opacity="0.9"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="${sw}" stroke-linecap="round" ${dash}/>
      ${pulseEl}
      <circle cx="${x1.toFixed(1)}" cy="${y1.toFixed(1)}" r="${Math.max(3.8, sw + 0.8)}" fill="${color}" stroke="#0D0D0B" stroke-width="1.6"/>
      <polygon points="${pts}" fill="${color}"/>`;
  }

  function renderRankStars(rank) {
    if (!rank || rank <= 0) return '';
    const starSvg = '<svg viewBox="0 0 10 10" fill="currentColor"><path d="M5 .6L6.3 3.4l3 .4-2.2 2.1.5 3L5 7.4 2.4 8.9l.5-3L.7 3.8l3-.4z"/></svg>';
    if (rank <= 4) {
      return `<div class="cb-stars">${starSvg.repeat(rank)}</div>`;
    }
    return `<div class="cb-stars">${starSvg}<span>${rank}</span></div>`;
  }

  window.CONCEPTS.B = {
    id: 'B',
    label: 'Концепт B',
    title: 'Телеметрия и Bento-студия',
    defaultHue: 39,
    css: CSS,

    mount(rootEl, api) {
      const safeApi = {
        state: (api && api.state) || 'live',
        hue: typeof (api && api.hue) === 'number' ? api.hue : 39,
        toast: (api && api.toast) || function () {}
      };

      const st = {
        appState: STATE_PRESETS[safeApi.state] ? safeApi.state : 'live',
        hue: safeApi.hue,
        debugMode: 'off', // off | compact | full
        espOn: true,
        espMode: 'all5', // top3 | all5
        espOpacity: 92,
        espWidth: 3,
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
        vis: {
          telemetryChart: true,
          matrix3x5: true,
          btnDataset: true,
          btnFrame: true,
          btnAutoLabel: true,
          btnScanner: true
        },
        mergeMode: 'F8', // MANUAL | F8 | AUTO
        deck: 'Культист (Кресты)',
        autoSummon: true,
        autoHero: true,
        autoSpell: false,
        farmOn: false,
        farmMode: 'Кооп: Глава 6',
        farmLimit: '∞',
        farmBattles: 0,
        selectedCellId: 'B2',
        cells: DEFAULT_CELLS.map(c => Object.assign({}, c)),
        drawerOpen: false,
        drawerTab: 'replay', // replay | farm | tools | esp | settings
        toolsSubTab: 'calib', // calib | window | autolabel | scanner | diag
        settingsSubTab: 'appearance', // appearance | buttons | hotkeys | esp | capture | other
        paletteOpen: false,
        paletteQuery: '',
        miniHudOpen: false,
        labelModalCellId: null,
        selectedWindow: 'WinRR.exe',
        captureMethod: 'DXGI',
        boardSource: 'Авто (приоритет памяти)',
        classifier: 'UnitCNN (быстрая)',
        tgToken: '7492••••:AAH9k_pitwall',
        tgChatId: '418902114',
        tgProxy: '',
        tgSmartAlerts: true,
        replayBufferOn: true,
        replaySec: 30,
        trainedInfo: '14 матчей · 1 840 ходов (точность 89.4%)',
        selectedReplayIdx: 0,
        autolabelIdx: 0,
        scanRunning: false,
        scanProgress: 100,
        dpsSeries: [64, 69, 73, 71, 78, 82, 85, 81, 86, 90, 88, 92, 89, 88.8],
        threatSeries: [32, 35, 41, 38, 44, 49, 46, 52, 50, 47, 45, 48, 44, 46]
      };

      const replayItems = [
        { time: '01:38', action: 'Слияние A1 → A3 (Меч Р2)', match: 'Совпал с ИИ', delta: '+0.4', mana: '840', wave: '4/5', clip: 'Полный клип · 30 с' },
        { time: '01:14', action: 'Призыв в B5 (Меч Р1)',    match: 'Совпал с ИИ', delta: '+0.9', mana: '610', wave: '4/5', clip: 'Полный клип · 30 с' },
        { time: '00:52', action: 'Копия Арлекином C1 → B2', match: 'Топ-2 ИИ',    delta: '+1.6', mana: '490', wave: '3/5', clip: 'Полный клип · 30 с' },
        { time: '00:29', action: 'Сдвиг уклонения B4 → C4', match: 'Спасение',    delta: '+3.2', mana: '340', wave: '3/5', clip: 'Частичный клип · 18 с' }
      ];

      const autolabelQueue = [
        { cell: 'B4', unit: 'Культист', rank: 3, uConf: 97, rConf: 96, size: '64×64 пикс.' },
        { cell: 'A4', unit: 'Утильщик', rank: 2, uConf: 96, rConf: 95, size: '62×62 пикс.' },
        { cell: 'C5', unit: 'Шаман',    rank: 2, uConf: 91, rConf: 89, size: '58×58 пикс.' }
      ];

      const root = document.createElement('div');
      root.className = 'concept-b';
      root.style.setProperty('--cb-hue', String(st.hue));
      rootEl.innerHTML = '';
      rootEl.appendChild(root);

      root.innerHTML = `
        <header class="cb-header">
          <div class="cb-brand-grp">
            <div class="cb-logo">
              <span class="cb-logo-mark">${SVG_ICONS.reticle}</span>
              <span>Rush Royale · Пит-студия</span>
            </div>
            <div class="cb-channel-pill" id="cbChannelPill">
              <span class="cb-dot ok" id="cbChannelDot"></span>
              <span id="cbChannelText"></span>
            </div>
          </div>

          <button type="button" class="cb-cmd-trigger" id="cbCmdTrigger" title="Открыть командную палитру (Ctrl+K)">
            <span class="cb-cmd-left">${SVG_ICONS.search}<span>Команды, инструменты и режимы…</span></span>
            <span class="cb-kbd">Ctrl+K</span>
          </button>

          <div class="cb-hdr-right">
            <button type="button" class="cb-btn" id="cbBtnMiniHud" title="Переключить плавающий Мини-HUD">${SVG_ICONS.hud}<span>Мини-HUD</span></button>
            <button type="button" class="cb-btn" id="cbBtnDrawer" title="Открыть контекстную шторку инструментов">${SVG_ICONS.drawer}<span>Шторка</span></button>
            <div class="cb-win-btns">
              <button type="button" class="cb-win-btn" data-win="min" title="Свернуть">${SVG_ICONS.min}</button>
              <button type="button" class="cb-win-btn" data-win="max" title="Развернуть">${SVG_ICONS.max}</button>
              <button type="button" class="cb-win-btn close" data-win="close" title="Закрыть">${SVG_ICONS.close}</button>
            </div>
          </div>
        </header>

        <main class="cb-workspace">
          <div class="cb-col">
            <section class="cb-bento cb-bento-arena">
              <div class="cb-bento-hdr">
                <div class="cb-bento-title">
                  <span>Арена Rush Royale</span>
                  <span class="cb-bento-tag" id="cbArenaTag">3×5 · ESP</span>
                </div>
                <div class="cb-bento-tools">
                  <button type="button" class="cb-mini-pill on" id="cbEspToggle">ESP: вкл</button>
                  <button type="button" class="cb-mini-pill" id="cbEspLayersBtn">Слои 8/8</button>
                  <div class="cb-seg" id="cbDebugSeg" title="Режим отладки поверх арены">
                    <button type="button" class="cb-seg-btn active" data-dbg="off">Выкл</button>
                    <button type="button" class="cb-seg-btn" data-dbg="compact">Кратко</button>
                    <button type="button" class="cb-seg-btn" data-dbg="full">Подробно</button>
                  </div>
                </div>
              </div>
              <div class="cb-arena-body" id="cbArenaBody"></div>
            </section>

            <section class="cb-bento cb-bento-matrix" id="cbBentoMatrix">
              <div class="cb-bento-hdr">
                <div class="cb-bento-title">
                  <span>Интерактивная тактическая схема 3×5</span>
                  <span class="cb-bento-tag">A1–C5 · 2× клик = разметка</span>
                </div>
                <div class="cb-bento-tools">
                  <button type="button" class="cb-mini-pill" id="cbOpenCalibBtn">Калибровка</button>
                </div>
              </div>
              <div class="cb-matrix-body" id="cbMatrixBody"></div>
            </section>
          </div>

          <div class="cb-col">
            <section class="cb-bento cb-bento-telemetry" id="cbBentoTelemetry">
              <div class="cb-bento-hdr">
                <div class="cb-bento-title">
                  <span>Живая телеметрия</span>
                  <span class="cb-bento-tag" id="cbTeleStateTag">Бой · 60 FPS</span>
                </div>
                <div class="cb-bento-tools">
                  <button type="button" class="cb-mini-pill" id="cbOpenDiagBtn">Диагностика</button>
                  <button type="button" class="cb-mini-pill" id="cbOpenReplayBtn">Повторы</button>
                </div>
              </div>
              <div class="cb-tele-body" id="cbTeleBody"></div>
            </section>

            <section class="cb-bento cb-bento-ai">
              <div class="cb-bento-hdr">
                <div class="cb-bento-title">
                  <span>Решение ИИ и автоматика</span>
                  <span class="cb-bento-tag" id="cbAiStatusTag">Тень ИИ</span>
                </div>
                <div class="cb-bento-tools">
                  <button type="button" class="cb-mini-pill" id="cbOpenSettingsBtn">Настройки</button>
                </div>
              </div>
              <div class="cb-ai-body" id="cbAiBody"></div>
            </section>
          </div>
        </main>

        <div class="cb-drawer-backdrop" id="cbDrawerBackdrop">
          <aside class="cb-drawer" id="cbDrawerPanel">
            <div class="cb-drawer-hdr">
              <strong style="font-size:12px">Контекстная студия инструментов</strong>
              <button type="button" class="cb-win-btn close" id="cbDrawerClose" title="Закрыть шторку">${SVG_ICONS.close}</button>
            </div>
            <div class="cb-drawer-tabs" id="cbDrawerTabs">
              <button type="button" class="cb-dtab" data-tab="replay">Повторы и обучение ИИ</button>
              <button type="button" class="cb-dtab" data-tab="farm">Авто-фарм</button>
              <button type="button" class="cb-dtab" data-tab="tools">Инструменты и калибровка</button>
              <button type="button" class="cb-dtab" data-tab="esp">ESP-слои</button>
              <button type="button" class="cb-dtab" data-tab="settings">Настройки</button>
            </div>
            <div class="cb-drawer-body" id="cbDrawerBody"></div>
          </aside>
        </div>

        <div class="cb-modal-backdrop" id="cbPaletteBackdrop">
          <div class="cb-palette" id="cbPaletteBox">
            <div class="cb-palette-input-wrap">
              <span style="width:14px;height:14px;color:var(--cb-acc-text)">${SVG_ICONS.search}</span>
              <input type="text" class="cb-palette-input" id="cbPaletteInput" placeholder="Введите команду: Калибровка, ESP, Повторы, Авто-фарм…">
              <span class="cb-kbd">Esc</span>
            </div>
            <div class="cb-palette-list" id="cbPaletteList"></div>
          </div>
        </div>

        <div class="cb-modal-backdrop" id="cbLabelBackdrop" style="align-items:center;padding-top:0">
          <div class="cb-label-dialog" id="cbLabelDialog"></div>
        </div>

        <div class="cb-minihud" id="cbMiniHud">
          <span class="cb-dot ok" id="cbMhDot"></span>
          <span class="cb-tabular" id="cbMhWave">В: 4/5</span>
          <span class="cb-tabular" id="cbMhThreat">Угр: 46%</span>
          <span class="cb-tabular" id="cbMhDps">DPS: 88.8 тыс</span>
          <span id="cbMhMove" style="color:var(--cb-acc-text);font-weight:600">Ход: A2 → B2 · Р4</span>
          <span id="cbMhFarm" class="cb-bento-tag">Фарм: выкл</span>
          <button type="button" class="cb-mini-pill" id="cbMhFocus">Окно</button>
          <button type="button" class="cb-win-btn close" id="cbMhClose" title="Скрыть Мини-HUD">${SVG_ICONS.close}</button>
        </div>
      `;

      const $ = (sel, ctx) => (ctx || root).querySelector(sel);
      const $$ = (sel, ctx) => Array.from((ctx || root).querySelectorAll(sel));

      function getLinkedIds(cellId) {
        const target = st.cells.find(c => c.id === cellId);
        if (!target || target.unit === 'Пусто') return new Set();
        const set = new Set();
        st.cells.forEach(c => {
          if (c.id === cellId || c.unit === 'Пусто') return;
          const samePair = c.unit === target.unit && c.rank === target.rank;
          const dryadCopy = (target.unit === 'Дриада' || target.unit === 'Арлекин' || c.unit === 'Дриада' || c.unit === 'Арлекин') && c.rank === target.rank;
          if (samePair || dryadCopy) set.add(c.id);
        });
        return set;
      }

      function renderHeader() {
        const p = STATE_PRESETS[st.appState];
        const dot = $('#cbChannelDot');
        dot.className = 'cb-dot ' + (st.appState === 'idle' ? '' : st.appState === 'danger' ? 'danger' : st.appState === 'autopilot' ? 'warn' : 'ok');
        $('#cbChannelText').textContent = p.channel;
        $('#cbBtnMiniHud').classList.toggle('active', st.miniHudOpen);
        $('#cbBtnDrawer').classList.toggle('active', st.drawerOpen);
      }

      function renderArena() {
        const p = STATE_PRESETS[st.appState];
        const L = st.espLayers;
        const activeLayers = Object.values(L).filter(Boolean).length;
        const espBtn = $('#cbEspToggle');
        espBtn.textContent = st.espOn ? 'ESP: вкл' : 'ESP: выкл';
        espBtn.classList.toggle('on', st.espOn);
        $('#cbEspLayersBtn').textContent = `Слои ${activeLayers}/8`;

        const linked = getLinkedIds(st.selectedCellId);
        const op = st.espOn ? st.espOpacity / 100 : 0;
        const sw = Math.max(2, st.espWidth * 1.1);

        const cellsHtml = st.cells.map(c => {
          const meta = UNIT_META[c.unit] || UNIT_META['Пусто'];
          const empty = c.unit === 'Пусто';
          const isKs = st.espOn && L.keystone && meta.keystone && c.rank >= 3;
          const isDodge = st.espOn && L.dodge && (c.bossTarget && (st.appState === 'danger' || st.appState === 'live'));
          const isLinked = linked.has(c.id);
          let stk = '';
          if (st.espOn && L.stacks && c.stacks) {
            if (c.stacks.startsWith('sword:')) {
              const n = parseInt(c.stacks.split(':')[1], 10);
              stk = `<span class="cb-cell-stack">${n >= 10 ? 'МАКС' : n + '/10'}</span>`;
            } else if (c.stacks.startsWith('scrap:')) {
              stk = `<span class="cb-cell-stack" style="color:#F28B8B">${c.stacks.split(':')[1]}/4</span>`;
            }
          }
          if (st.espOn && L.armor && c.stacks === 'armor:-20') {
            stk = '<span class="cb-cell-stack">-20%</span>';
          }
          const dpsBadge = (st.espOn && L.dps && c.dpsNum > 0)
            ? `<span class="cb-cell-dps">${c.dpsNum.toFixed(1)} тыс</span>`
            : '';
          const dodgeBadge = isDodge ? '<span class="cb-dodge-tag">УДАР</span>' : '';
          const dbgTag = st.debugMode !== 'off'
            ? `<span class="cb-dbg-tag">${c.id}${st.debugMode === 'full' ? ` · ${c.conf}%` : ''}</span>`
            : '';

          return `
            <div class="cb-cell ${empty ? 'empty' : ''} ${isKs ? 'keystone' : ''} ${isDodge ? 'dodge-hit' : ''} ${isLinked ? 'linked' : ''}" data-cell="${c.id}" title="${c.id}: ${c.unit}${!empty ? ` Р${c.rank}` : ''} (2× клик — разметка)">
              ${!empty ? `<span class="cb-cell-rank">Р${c.rank}</span>` : `<span style="font-family:var(--cb-font-mono);font-size:9px;color:var(--cb-text-3)">${c.id}</span>`}
              ${stk}
              ${!empty ? `<div class="cb-pawn-emblem" style="background:${meta.bg};border-color:${meta.border};color:${meta.border}">${meta.emblem ? `<svg viewBox="0 0 20 20">${meta.emblem}</svg>` : meta.short}</div>` : ''}
              ${!empty ? renderRankStars(c.rank) : ''}
              ${dpsBadge}${dodgeBadge}${dbgTag}
            </div>`;
        }).join('');

        const arrows = [
          { from: 'A2', to: 'B2', color: '#2EA374', rank: 'Р4', cx: -16, cy: 0,   bdx: 24,  bdy: -20 },
          { from: 'C1', to: 'B2', color: '#D8A23C', rank: 'Р3', cx: -12, cy: -18, bdx: -26, bdy: 18  },
          { from: 'A4', to: 'C4', color: '#E07A38', rank: 'УТ', cx: -28, cy: 0,   bdx: -26, bdy: 14  },
          { from: 'C5', to: 'B5', color: '#D99A2B', rank: '+1', cx: 16,  cy: 0,   bdx: 22,  bdy: -18 },
          { from: 'A1', to: 'A3', color: '#E6E1D6', rank: 'Р2', cx: 0,   cy: -26, bdx: 22,  bdy: -20 }
        ];
        const visArrows = st.espMode === 'all5' ? arrows : arrows.slice(0, 3);
        const svgArrows = visArrows.map(a => {
          const p1 = cell500(a.from);
          const p2 = cell500(a.to);
          const geom = arrowSvg(p1.x, p1.y, p2.x, p2.y, (p1.x + p2.x) / 2 + a.cx, (p1.y + p2.y) / 2 + a.cy, a.color, sw, L.pulse, false);
          const bx = Math.max(20, Math.min(480, p2.x + a.bdx));
          const by = Math.max(14, Math.min(286, p2.y + a.bdy));
          const rb = L.rank ? `
            <g transform="translate(${bx},${by})">
              <rect x="-14" y="-9" width="28" height="18" rx="3" fill="#0D0D0B" stroke="${a.color}" stroke-width="1.4"/>
              <text x="0" y="3.5" text-anchor="middle" fill="${a.color}" font-size="10.5" font-weight="700" font-family="Consolas, monospace">${a.rank}</text>
            </g>` : '';
          return geom + rb;
        }).join('');

        const dodgeArrow = L.dodge ? (() => {
          const p1 = cell500('B4');
          const p2 = cell500('C4');
          return arrowSvg(p1.x, p1.y, p2.x, p2.y, p1.x + 22, (p1.y + p2.y) / 2, '#CF4444', Math.max(2.4, sw), false, true);
        })() : '';

        const armorChip = (st.espOn && L.armor) ? '<span class="cb-armor-chip">Срез брони -35%</span>' : '';
        const summonChip = (st.espOn && L.summon && p.summonAvail > 0)
          ? `<span class="cb-summon-badge">+${p.summonAvail}</span>`
          : '';
        const dbgStrip = st.debugMode !== 'off' ? `
          <div class="cb-debug-strip">
            <span>${st.debugMode === 'full' ? 'Источник: Память (WinRR.exe) · UnitCNN · 1920×1080' : '60 FPS · DXGI · Сетка 3×5'}</span>
            <span>${st.debugMode === 'full' ? 'Задержка: 11 мс · Кадры: 0 проп.' : p.label}</span>
          </div>` : '';

        const idleCurtain = st.appState === 'idle' ? `
          <div class="cb-idle-curtain">
            <div style="font-size:12px;font-weight:700;color:var(--cb-text)">Трансляция Rush Royale · Ожидание окна</div>
            <div style="font-size:11px;color:var(--cb-text-2);max-width:340px">Привяжите окно WinRR.exe или переключите состояние в «Запись», чтобы увидеть живую телеметрию поля и ESP-слои.</div>
            <div style="display:flex;gap:6px">
              <button type="button" class="cb-btn cb-btn-start" id="cbIdleStart">Запустить захват</button>
              <button type="button" class="cb-btn" id="cbIdleWin">Выбрать окно</button>
            </div>
          </div>` : '';

        const body = $('#cbArenaBody');
        body.innerHTML = `
          <div class="cb-arena-top">
            <div class="cb-boss-bar">
              <div class="cb-boss-row">
                <span>Босс: ${escHtml(p.bossName)}</span>
                ${armorChip}
              </div>
              <div class="cb-hp-track"><div class="cb-hp-fill" style="width:${p.bossPct}%"></div></div>
            </div>
            <div class="cb-track-chip">
              <span style="color:var(--cb-text-2)">Дорожка · ${p.enemyCount} врагов</span>
              <span class="cb-tabular" style="font-weight:700;color:${st.appState === 'danger' ? '#F28B8B' : 'var(--cb-acc-text)'}">Угроза ${p.threatBase}%</span>
            </div>
          </div>

          <div class="cb-board-stage">
            <div class="cb-board-wrap">
              <div class="cb-board-grid">${cellsHtml}</div>
              <svg class="cb-esp-svg" viewBox="0 0 500 300" preserveAspectRatio="xMidYMid meet" style="opacity:${op}">
                ${svgArrows}${dodgeArrow}
              </svg>
            </div>
            ${idleCurtain}
          </div>

          <div class="cb-arena-bottom">
            <div class="cb-pad">
              <span style="color:var(--cb-text-2)">Заклинание</span>
              <span style="color:var(--cb-ok);font-weight:700">Готово</span>
            </div>
            <div class="cb-pad mana">
              ${summonChip}
              <span style="color:var(--cb-acc-text);font-weight:600">Призыв · ${p.summonCost}</span>
              <span class="cb-tabular" style="font-weight:700">Мана: ${p.mana}</span>
            </div>
            <div class="cb-pad">
              <span style="color:var(--cb-text-2)">Русалка</span>
              <span class="cb-tabular" style="color:var(--cb-acc-text);font-weight:700">${p.hero}</span>
            </div>
          </div>
          ${dbgStrip}
        `;

        $$('.cb-cell', body).forEach(el => {
          el.addEventListener('click', () => {
            st.selectedCellId = el.dataset.cell;
            renderArena();
            renderMatrix();
          });
          el.addEventListener('dblclick', () => openLabelDialog(el.dataset.cell));
        });
        const idleStart = $('#cbIdleStart', body);
        if (idleStart) idleStart.addEventListener('click', () => setAppState('live'));
        const idleWin = $('#cbIdleWin', body);
        if (idleWin) idleWin.addEventListener('click', () => openDrawer('tools', 'window'));
      }

      function renderMatrix() {
        const box = $('#cbBentoMatrix');
        if (!st.vis.matrix3x5) {
          box.style.display = 'none';
          return;
        }
        box.style.display = 'flex';
        const linked = getLinkedIds(st.selectedCellId);
        const sel = st.cells.find(c => c.id === st.selectedCellId) || st.cells[0];
        const body = $('#cbMatrixBody');

        const gridHtml = st.cells.map(c => {
          const meta = UNIT_META[c.unit] || UNIT_META['Пусто'];
          const isSel = c.id === st.selectedCellId;
          const isPartner = linked.has(c.id);
          return `
            <div class="cb-mcell ${isSel ? 'selected' : ''} ${isPartner ? 'partner' : ''}" data-mcell="${c.id}" title="Клик — связки слияния, 2× клик — ручная разметка">
              <div class="cb-mcell-top">
                <span>${c.id}</span>
                <span>${c.rank ? `Р${c.rank}` : '—'}</span>
              </div>
              <div class="cb-mcell-mid">
                <span style="color:${c.unit === 'Пусто' ? 'var(--cb-text-3)' : 'var(--cb-text)'}">${escHtml(meta.short)}</span>
                <span class="cb-tabular" style="font-size:9px;color:var(--cb-text-2)">${c.dpsNum > 0 ? c.dpsNum.toFixed(1) : ''}</span>
              </div>
            </div>`;
        }).join('');

        const partners = Array.from(linked);
        const infoText = sel.unit === 'Пусто'
          ? `${sel.id} · Свободная клетка (2× клик — указать пешку)`
          : `${sel.id} · ${sel.unit} Р${sel.rank} · ${sel.dpsNum.toFixed(1)} тыс DPS · Связки: ${partners.length ? partners.join(', ') : 'нет'}`;

        body.innerHTML = `
          <div class="cb-matrix-grid">${gridHtml}</div>
          <div class="cb-matrix-info">
            <span style="overflow:hidden;text-overflow:ellipsis">${escHtml(infoText)}</span>
            <button type="button" class="cb-mini-pill" id="cbMatrixLabelBtn">Разметить ${sel.id}</button>
          </div>
        `;

        $$('.cb-mcell', body).forEach(el => {
          el.addEventListener('click', () => {
            st.selectedCellId = el.dataset.mcell;
            renderArena();
            renderMatrix();
          });
          el.addEventListener('dblclick', () => openLabelDialog(el.dataset.mcell));
        });
        $('#cbMatrixLabelBtn', body).addEventListener('click', () => openLabelDialog(sel.id));
      }

      function buildPolyline(arr, maxVal, w, h, pad) {
        const n = arr.length;
        return arr.map((v, i) => {
          const x = pad + (i / Math.max(1, n - 1)) * (w - pad * 2);
          const y = h - pad - (Math.min(maxVal, Math.max(0, v)) / maxVal) * (h - pad * 2);
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        }).join(' ');
      }

      function renderTelemetry() {
        const box = $('#cbBentoTelemetry');
        const p = STATE_PRESETS[st.appState];
        $('#cbTeleStateTag').textContent = `${p.label} · ${st.appState === 'idle' ? '0 FPS' : '60 FPS'}`;

        const dpsCur = st.dpsSeries[st.dpsSeries.length - 1] || 0;
        const thrCur = st.threatSeries[st.threatSeries.length - 1] || 0;
        const w = 360;
        const h = 88;
        const pad = 6;
        const dpsPts = buildPolyline(st.dpsSeries, 140, w, h, pad);
        const thrPts = buildPolyline(st.threatSeries, 100, w, h, pad);
        const dpsArea = `${pad},${h - pad} ${dpsPts} ${w - pad},${h - pad}`;

        const chartHtml = st.vis.telemetryChart ? `
          <div class="cb-chart-box">
            <div class="cb-chart-legend">
              <div class="cb-legend-items">
                <span><span class="cb-leg-dot" style="background:var(--cb-acc)"></span>DPS поля <strong class="cb-tabular">${dpsCur.toFixed(1)} тыс</strong></span>
                <span><span class="cb-leg-dot" style="background:var(--cb-danger)"></span>Угроза <strong class="cb-tabular">${Math.round(thrCur)}%</strong></span>
              </div>
              <span class="cb-tabular" style="color:var(--cb-text-3)">−30 с · сейчас</span>
            </div>
            <svg class="cb-chart-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
              <defs>
                <linearGradient id="cbDpsGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stop-color="var(--cb-acc)" stop-opacity="0.28"/>
                  <stop offset="100%" stop-color="var(--cb-acc)" stop-opacity="0.02"/>
                </linearGradient>
              </defs>
              <line x1="0" y1="${h * 0.25}" x2="${w}" y2="${h * 0.25}" stroke="#282620" stroke-width="1"/>
              <line x1="0" y1="${h * 0.55}" x2="${w}" y2="${h * 0.55}" stroke="#282620" stroke-width="1"/>
              <line x1="0" y1="${h * 0.85}" x2="${w}" y2="${h * 0.85}" stroke="#282620" stroke-width="1"/>
              <polygon points="${dpsArea}" fill="url(#cbDpsGrad)"/>
              <polyline points="${dpsPts}" fill="none" stroke="var(--cb-acc)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
              <polyline points="${thrPts}" fill="none" stroke="#CF4444" stroke-width="1.6" stroke-dasharray="4 3" stroke-linejoin="round"/>
            </svg>
          </div>` : '';

        $('#cbTeleBody').innerHTML = `
          ${chartHtml}
          <div class="cb-kpi-grid">
            <div class="cb-kpi"><div class="cb-kpi-lbl">Волна / Таймер</div><div class="cb-kpi-val">${p.wave} · ${p.timer}</div></div>
            <div class="cb-kpi"><div class="cb-kpi-lbl">Мана</div><div class="cb-kpi-val">${p.mana}</div></div>
            <div class="cb-kpi"><div class="cb-kpi-lbl">Поле</div><div class="cb-kpi-val">${p.boardCount}</div></div>
            <div class="cb-kpi"><div class="cb-kpi-lbl">Точность</div><div class="cb-kpi-val">${p.conf}</div></div>
            <div class="cb-kpi"><div class="cb-kpi-lbl">Герой</div><div class="cb-kpi-val">${p.hero}</div></div>
            <div class="cb-kpi"><div class="cb-kpi-lbl">Соперник</div><div class="cb-kpi-val">${p.oppMana} · ${p.oppHero}</div></div>
            <div class="cb-kpi"><div class="cb-kpi-lbl">ОЗ врагов</div><div class="cb-kpi-val">${p.enemyHp}</div></div>
            <div class="cb-kpi"><div class="cb-kpi-lbl">DPS поля</div><div class="cb-kpi-val">${p.dpsText}</div></div>
          </div>
        `;
      }

      function renderAiAndControls() {
        const p = STATE_PRESETS[st.appState];
        $('#cbAiStatusTag').textContent = st.mergeMode === 'AUTO' ? 'Авто-пилот [F9]' : st.mergeMode === 'F8' ? 'Кнопка [F8]' : 'Ручной';
        const body = $('#cbAiBody');

        const modes = [
          { key: 'MANUAL', label: 'Ручной' },
          { key: 'F8',     label: 'F8' },
          { key: 'AUTO',   label: 'Авто F9' }
        ];
        const decks = ['Авто', 'Культист (Кресты)', 'Танцовщица (Сетка)', 'Инквизитор (1/4/7/9)', 'Монах (Линии)', 'ДХ (Сумма 40)', 'Универсальная'];

        body.innerHTML = `
          <div class="cb-ai-card">
            <div class="cb-ai-main">
              <div class="cb-ai-move" title="${escHtml(p.aiTitle)}">${escHtml(p.aiTitle)}</div>
              <span class="cb-bento-tag" style="color:var(--cb-acc-text);border-color:var(--cb-acc-border)">${p.aiConf} · ${p.aiConfState}</span>
            </div>
            <div class="cb-ai-reasons">
              <div>+ ${escHtml(p.aiWhy[0] || '')}</div>
              <div style="color:var(--cb-text-3)">Альтернатива: ${escHtml(p.aiAlt[0] || '')}</div>
            </div>
            <div class="cb-ai-eval">
              <span>Игрок: <strong>${escHtml(p.playerMove)}</strong></span>
              <span class="cb-tabular">Совпадение: <strong>${escHtml(p.playerMatch)}</strong> · ${p.playerDelta}</span>
            </div>
          </div>

          <div class="cb-ctrl-stack">
            <div class="cb-ctrl-row">
              <button type="button" class="cb-btn cb-btn-start" id="cbActStart">${SVG_ICONS.play}<span>Старт</span></button>
              <button type="button" class="cb-btn cb-btn-pause" id="cbActPause">${SVG_ICONS.pause}<span>Пауза</span></button>
              <button type="button" class="cb-btn cb-btn-stop" id="cbActStop">${SVG_ICONS.stop}<span>Стоп</span></button>
            </div>

            <div class="cb-ctrl-row">
              <div class="cb-seg" style="flex-shrink:0">
                ${modes.map(m => `<button type="button" class="cb-seg-btn ${st.mergeMode === m.key ? 'active' : ''}" data-mm="${m.key}">${m.label}</button>`).join('')}
              </div>
              <select class="cb-select" id="cbDeckSelect" title="Архетип колоды">
                ${decks.map(d => `<option value="${escHtml(d)}" ${st.deck === d ? 'selected' : ''}>${escHtml(d)}</option>`).join('')}
              </select>
            </div>

            <div class="cb-ctrl-row">
              <button type="button" class="cb-btn" id="cbActMerge">${SVG_ICONS.bolt}<span>Слить [F8]</span></button>
              <button type="button" class="cb-btn" id="cbActSummon"><span>Призвать [F7]</span></button>
            </div>

            <div class="cb-toggles-row">
              <button type="button" class="cb-tchip ${st.autoSummon ? 'on' : ''}" data-t="autoSummon">Авто-призыв</button>
              <button type="button" class="cb-tchip ${st.autoHero ? 'on' : ''}" data-t="autoHero">Авто-герой</button>
              <button type="button" class="cb-tchip ${st.autoSpell ? 'on' : ''}" data-t="autoSpell">Заклинание</button>
              <button type="button" class="cb-tchip ${st.farmOn ? 'farm-on' : ''}" id="cbFarmStatusBtn">Фарм: ${st.farmOn ? 'вкл' : 'выкл'}</button>
            </div>
          </div>
        `;

        $('#cbActStart', body).addEventListener('click', () => {
          setAppState('live');
          safeApi.toast('Захват и запись матча запущены');
        });
        $('#cbActPause', body).addEventListener('click', () => {
          setAppState(st.appState === 'idle' ? 'live' : 'idle');
          safeApi.toast(st.appState === 'idle' ? 'Ассистент поставлен на паузу' : 'Работа возобновлена');
        });
        $('#cbActStop', body).addEventListener('click', () => {
          st.mergeMode = 'MANUAL';
          setAppState('idle');
          safeApi.toast('Экстренный стоп выполнен');
        });
        $$('[data-mm]', body).forEach(b => b.addEventListener('click', () => {
          st.mergeMode = b.dataset.mm;
          if (st.mergeMode === 'AUTO' && st.appState !== 'autopilot') setAppState('autopilot');
          renderAiAndControls();
          safeApi.toast('Режим слияния: ' + b.textContent);
        }));
        $('#cbDeckSelect', body).addEventListener('change', e => {
          st.deck = e.target.value;
          safeApi.toast('Архетип колоды: ' + st.deck);
        });
        $('#cbActMerge', body).addEventListener('click', () => safeApi.toast('Выполнено одиночное слияние [F8]: A2 → B2'));
        $('#cbActSummon', body).addEventListener('click', () => safeApi.toast('Призвана пешка [F7]'));
        $$('[data-t]', body).forEach(b => b.addEventListener('click', () => {
          st[b.dataset.t] = !st[b.dataset.t];
          renderAiAndControls();
        }));
        $('#cbFarmStatusBtn', body).addEventListener('click', () => openDrawer('farm'));
      }

      function renderMiniHud() {
        const mh = $('#cbMiniHud');
        mh.classList.toggle('open', st.miniHudOpen);
        const p = STATE_PRESETS[st.appState];
        $('#cbMhDot').className = 'cb-dot ' + (st.appState === 'idle' ? '' : st.appState === 'danger' ? 'danger' : st.appState === 'autopilot' ? 'warn' : 'ok');
        $('#cbMhWave').textContent = `В: ${p.wave}`;
        $('#cbMhThreat').textContent = `Угр: ${p.threatBase}%`;
        $('#cbMhDps').textContent = `DPS: ${p.dpsBase} тыс`;
        $('#cbMhMove').textContent = `Ход: ${p.aiTitle.slice(0, 22)}`;
        $('#cbMhFarm').textContent = `Фарм: ${st.farmOn ? 'вкл' : 'выкл'}`;
      }

      function renderDrawer() {
        const bd = $('#cbDrawerBackdrop');
        bd.classList.toggle('open', st.drawerOpen);
        if (!st.drawerOpen) return;

        $$('.cb-dtab', $('#cbDrawerTabs')).forEach(t => {
          t.classList.toggle('active', t.dataset.tab === st.drawerTab);
        });

        const body = $('#cbDrawerBody');
        if (st.drawerTab === 'replay') {
          const item = replayItems[st.selectedReplayIdx] || replayItems[0];
          body.innerHTML = `
            <div class="cb-dcard">
              <div class="cb-dcard-title"><span>Запись и обучение ИИ</span><span class="cb-bento-tag">${st.appState === 'idle' ? 'Ожидание' : 'Идёт запись'}</span></div>
              <div class="cb-row-kv"><span>Буфер повтора</span><span class="cb-tabular">${st.replaySec} с</span></div>
              <div class="cb-row-kv"><span>Очередь БД</span><span class="cb-tabular">0 (норма)</span></div>
              <div class="cb-row-kv"><span>Модель ИИ</span><span class="cb-tabular">${escHtml(st.trainedInfo)}</span></div>
              <div style="display:flex;gap:6px;margin-top:4px">
                <button type="button" class="cb-btn cb-btn-start" id="cbTrainBtn">Обучить ИИ по матчам</button>
                <button type="button" class="cb-btn" id="cbSnapBtn">Снимок в датасет</button>
              </div>
            </div>
            <div class="cb-dcard">
              <div class="cb-dcard-title"><span>Лента действий</span><span class="cb-bento-tag">${replayItems.length} событий</span></div>
              ${replayItems.map((r, idx) => `
                <div class="cb-toggle-item" data-ridx="${idx}" style="padding:5px 6px;border-radius:4px;background:${idx === st.selectedReplayIdx ? 'var(--cb-acc-soft)' : 'transparent'}">
                  <div>
                    <div style="font-weight:600">${escHtml(r.action)}</div>
                    <div style="font-size:10px;color:var(--cb-text-3)">${r.time} · ${escHtml(r.match)} (${r.delta})</div>
                  </div>
                  <span class="cb-bento-tag">${r.wave}</span>
                </div>`).join('')}
            </div>
            <div class="cb-dcard">
              <div class="cb-dcard-title"><span>Детали повтора</span><span class="cb-bento-tag">${escHtml(item.clip)}</span></div>
              <div class="cb-row-kv"><span>Действие</span><span>${escHtml(item.action)}</span></div>
              <div class="cb-row-kv"><span>Оценка хода / Мана</span><span class="cb-tabular">${item.delta} · ${item.mana}</span></div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:4px">
                <div style="background:var(--cb-canvas);border:1px solid var(--cb-border);border-radius:4px;padding:8px;text-align:center;font-size:10px;color:var(--cb-text-2)">Кадр «До» · ${item.time}</div>
                <div style="background:var(--cb-canvas);border:1px solid var(--cb-border);border-radius:4px;padding:8px;text-align:center;font-size:10px;color:var(--cb-ok)">Кадр «После» · +ранг</div>
              </div>
            </div>`;
          $('#cbTrainBtn', body).addEventListener('click', () => {
            st.trainedInfo = '15 матчей · 1 920 ходов (точность 90.8%)';
            renderDrawer();
            safeApi.toast('Обучение модели ИИ завершено: точность 90.8%');
          });
          $('#cbSnapBtn', body).addEventListener('click', () => safeApi.toast('Снимок кадра и клеток сохранён в датасет'));
          $$('[data-ridx]', body).forEach(el => el.addEventListener('click', () => {
            st.selectedReplayIdx = parseInt(el.dataset.ridx, 10);
            renderDrawer();
          }));
        } else if (st.drawerTab === 'farm') {
          body.innerHTML = `
            <div class="cb-dcard">
              <div class="cb-dcard-title"><span>Авто-фарм (цикл боёв)</span><span class="cb-bento-tag">${st.farmOn ? 'Активен' : 'Выключен'}</span></div>
              <label class="cb-toggle-item">
                <span>Включить автоматический цикл боёв</span>
                <span class="cb-sw"><input type="checkbox" id="cbDrFarmOn" ${st.farmOn ? 'checked' : ''}><span class="cb-sw-track"></span></span>
              </label>
              <div class="cb-row-kv">
                <span>Режим фарма</span>
                <select class="cb-select" id="cbDrFarmMode" style="max-width:210px">
                  ${['Кооп: Глава 6', 'Кооп: Бесконечный', 'PvP: Обычный бой'].map(m => `<option ${st.farmMode === m ? 'selected' : ''}>${m}</option>`).join('')}
                </select>
              </div>
              <div class="cb-row-kv">
                <span>Лимит боёв</span>
                <select class="cb-select" id="cbDrFarmLimit" style="max-width:210px">
                  ${['∞', '5', '10', '25'].map(l => `<option ${st.farmLimit === l ? 'selected' : ''}>${l === '∞' ? '∞ (без лимита)' : l}</option>`).join('')}
                </select>
              </div>
              <div class="cb-row-kv"><span>Сыграно боёв</span><span class="cb-tabular">${st.farmBattles} / ${st.farmLimit}</span></div>
              <div style="display:flex;gap:6px;margin-top:4px">
                <button type="button" class="cb-btn cb-btn-start" id="cbSimFarmBattle">+1 тестовый бой</button>
              </div>
            </div>`;
          $('#cbDrFarmOn', body).addEventListener('change', e => {
            st.farmOn = e.target.checked;
            renderAiAndControls();
            renderMiniHud();
            renderDrawer();
            safeApi.toast(st.farmOn ? 'Авто-фарм включён' : 'Авто-фарм выключен');
          });
          $('#cbDrFarmMode', body).addEventListener('change', e => { st.farmMode = e.target.value; });
          $('#cbDrFarmLimit', body).addEventListener('change', e => { st.farmLimit = e.target.value.startsWith('∞') ? '∞' : e.target.value; renderDrawer(); });
          $('#cbSimFarmBattle', body).addEventListener('click', () => {
            st.farmBattles += 1;
            renderDrawer();
            safeApi.toast(`Бой фарма #${st.farmBattles} зафиксирован (${st.farmMode})`);
          });
        } else if (st.drawerTab === 'tools') {
          const subTabs = [
            { id: 'calib', label: 'Калибровка 3×5' },
            { id: 'window', label: 'Выбор окна' },
            { id: 'autolabel', label: 'Авторазметка' },
            { id: 'scanner', label: 'Сканер ассетов' },
            { id: 'diag', label: 'Диагностика FPS' }
          ];
          let subHtml = '';
          if (st.toolsSubTab === 'calib') {
            subHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Калибровка игрового поля (ROI)</span><span class="cb-bento-tag">1920×1080</span></div>
                <table class="cb-table">
                  <thead><tr><th>Зона</th><th>Координаты</th><th>Размер</th><th>Статус</th></tr></thead>
                  <tbody>
                    ${ROI_LIST.map(r => `<tr><td>${r.name}</td><td class="cb-tabular">${r.x}, ${r.y}</td><td class="cb-tabular">${r.w}×${r.h}</td><td style="color:var(--cb-ok)">ОК</td></tr>`).join('')}
                  </tbody>
                </table>
                <div style="display:flex;gap:6px;margin-top:4px">
                  <button type="button" class="cb-btn cb-btn-start" id="cbCalibSave">Сохранить калибровку</button>
                  <button type="button" class="cb-btn" id="cbCalibAuto">Найти область игры</button>
                </div>
              </div>`;
          } else if (st.toolsSubTab === 'window') {
            const wins = [
              { proc: 'WinRR.exe', pid: '14820', size: '1920×1080', title: 'Rush Royale' },
              { proc: 'obs64.exe', pid: '9212',  size: '1280×720',  title: 'OBS Studio' },
              { proc: 'Telegram.exe', pid: '6410', size: '1040×760', title: 'Telegram' }
            ];
            subHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Выбор целевого окна игры</span><span class="cb-bento-tag">${escHtml(st.selectedWindow)}</span></div>
                <table class="cb-table">
                  <thead><tr><th>Процесс</th><th>ID</th><th>Размер</th><th>Окно</th></tr></thead>
                  <tbody>
                    ${wins.map(w => `<tr class="${w.proc === st.selectedWindow ? 'active-row' : ''}" data-winrow="${w.proc}" style="cursor:pointer"><td>${w.proc}</td><td class="cb-tabular">${w.pid}</td><td class="cb-tabular">${w.size}</td><td>${w.title}</td></tr>`).join('')}
                  </tbody>
                </table>
                <button type="button" class="cb-btn cb-btn-start" id="cbBindWinBtn">Привязать окно</button>
              </div>`;
          } else if (st.toolsSubTab === 'autolabel') {
            const q = autolabelQueue[st.autolabelIdx % autolabelQueue.length];
            subHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Офлайн-авторазметка записей</span><span class="cb-bento-tag">Очередь: ${autolabelQueue.length}</span></div>
                <div class="cb-row-kv"><span>Клетка / Фрагмент</span><span class="cb-tabular">${q.cell} · ${q.size}</span></div>
                <div class="cb-row-kv"><span>Пешка / Ранг</span><strong>${q.unit} · Р${q.rank}</strong></div>
                <div class="cb-row-kv"><span>Точность пешки / ранга</span><span class="cb-tabular">${q.uConf}% · ${q.rConf}%</span></div>
                <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px">
                  <button type="button" class="cb-btn cb-btn-start" id="cbAlConfirm">Подтвердить (Enter)</button>
                  <button type="button" class="cb-btn cb-btn-stop" id="cbAlReject">Отклонить (Del)</button>
                  <button type="button" class="cb-btn" id="cbAlAccept95">Принять все (точность ≥ 95%)</button>
                </div>
              </div>`;
          } else if (st.toolsSubTab === 'scanner') {
            subHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Сканер локальных ассетов</span><span class="cb-bento-tag">${st.scanProgress}%</span></div>
                <div class="cb-row-kv"><span>Файлов проверено</span><span class="cb-tabular">428</span></div>
                <div class="cb-row-kv"><span>Ассетов извлечено</span><span class="cb-tabular">164</span></div>
                <div class="cb-row-kv"><span>Пешек / Героев сопоставлено</span><span class="cb-tabular">52 / 9</span></div>
                <button type="button" class="cb-btn cb-btn-start" id="cbRunScanBtn">Начать скан</button>
              </div>`;
          } else {
            subHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Диагностика FPS и пайплайна</span><span class="cb-bento-tag">${escHtml(st.captureMethod)}</span></div>
                <div class="cb-row-kv"><span>Захват / Превью (FPS)</span><span class="cb-tabular">60.0 / 60.0</span></div>
                <div class="cb-row-kv"><span>Зрение / ИИ (FPS)</span><span class="cb-tabular">29.8 / 14.5</span></div>
                <div class="cb-row-kv"><span>Задержка кадра</span><span class="cb-tabular">11 мс (захв. 4 мс)</span></div>
                <div class="cb-row-kv"><span>Пропуск кадров / Очередь БД</span><span class="cb-tabular">0 / 0 (норма)</span></div>
                <div class="cb-row-kv"><span>Источник доски</span><span>Память (WinRR.exe)</span></div>
              </div>`;
          }
          body.innerHTML = `
            <div style="display:flex;flex-wrap:wrap;gap:4px">
              ${subTabs.map(s => `<button type="button" class="cb-mini-pill ${st.toolsSubTab === s.id ? 'on' : ''}" data-sub="${s.id}">${s.label}</button>`).join('')}
            </div>
            ${subHtml}`;

          $$('[data-sub]', body).forEach(b => b.addEventListener('click', () => { st.toolsSubTab = b.dataset.sub; renderDrawer(); }));
          const calibSave = $('#cbCalibSave', body);
          if (calibSave) calibSave.addEventListener('click', () => safeApi.toast('Калибровка 3×5 сохранена и применена'));
          const calibAuto = $('#cbCalibAuto', body);
          if (calibAuto) calibAuto.addEventListener('click', () => safeApi.toast('Область игры определена: 1920×1080'));
          $$('[data-winrow]', body).forEach(r => r.addEventListener('click', () => { st.selectedWindow = r.dataset.winrow; renderDrawer(); }));
          const bindBtn = $('#cbBindWinBtn', body);
          if (bindBtn) bindBtn.addEventListener('click', () => { renderHeader(); safeApi.toast('Привязано окно: ' + st.selectedWindow); });
          const alC = $('#cbAlConfirm', body);
          if (alC) alC.addEventListener('click', () => { st.autolabelIdx += 1; renderDrawer(); safeApi.toast('Фрагмент подтверждён в датасет'); });
          const alR = $('#cbAlReject', body);
          if (alR) alR.addEventListener('click', () => { st.autolabelIdx += 1; renderDrawer(); safeApi.toast('Фрагмент отклонён'); });
          const alA = $('#cbAlAccept95', body);
          if (alA) alA.addEventListener('click', () => safeApi.toast('Приняты все фрагменты с точностью ≥ 95% (2 шт.)'));
          const scanB = $('#cbRunScanBtn', body);
          if (scanB) scanB.addEventListener('click', () => safeApi.toast('Сканирование завершено: сопоставлено 52 пешки'));
        } else if (st.drawerTab === 'esp') {
          body.innerHTML = `
            <div class="cb-dcard">
              <div class="cb-dcard-title"><span>Параметры оверлея (ESP)</span><span class="cb-bento-tag">${Object.values(st.espLayers).filter(Boolean).length} / 8 слоёв</span></div>
              <label class="cb-toggle-item">
                <span>Включить ESP-оверлей поверх арены</span>
                <span class="cb-sw"><input type="checkbox" id="cbDrEspOn" ${st.espOn ? 'checked' : ''}><span class="cb-sw-track"></span></span>
              </label>
              <div class="cb-row-kv">
                <span>Режим стрелок</span>
                <div class="cb-seg">
                  <button type="button" class="cb-seg-btn ${st.espMode === 'top3' ? 'active' : ''}" data-espm="top3">Топ-3</button>
                  <button type="button" class="cb-seg-btn ${st.espMode === 'all5' ? 'active' : ''}" data-espm="all5">Все 5</button>
                </div>
              </div>
              <div class="cb-row-kv">
                <span>Прозрачность (${st.espOpacity}%)</span>
                <input type="range" id="cbEspOp" min="25" max="100" value="${st.espOpacity}">
              </div>
              <div class="cb-row-kv">
                <span>Толщина линий (${st.espWidth} пикс.)</span>
                <input type="range" id="cbEspW" min="1" max="5" value="${st.espWidth}">
              </div>
            </div>
            <div class="cb-dcard">
              <div class="cb-dcard-title"><span>8 слоёв ESP-подсказок</span></div>
              ${ESP_LAYERS.map(l => `
                <label class="cb-toggle-item">
                  <div>
                    <div style="font-weight:600">${l.title}</div>
                    <div style="font-size:10px;color:var(--cb-text-3)">${l.desc}</div>
                  </div>
                  <span class="cb-sw"><input type="checkbox" data-espl="${l.key}" ${st.espLayers[l.key] ? 'checked' : ''}><span class="cb-sw-track"></span></span>
                </label>`).join('')}
            </div>`;
          $('#cbDrEspOn', body).addEventListener('change', e => { st.espOn = e.target.checked; renderArena(); renderDrawer(); });
          $$('[data-espm]', body).forEach(b => b.addEventListener('click', () => { st.espMode = b.dataset.espm; renderArena(); renderDrawer(); }));
          $('#cbEspOp', body).addEventListener('input', e => { st.espOpacity = parseInt(e.target.value, 10); renderArena(); });
          $('#cbEspW', body).addEventListener('input', e => { st.espWidth = parseInt(e.target.value, 10); renderArena(); });
          $$('[data-espl]', body).forEach(chk => chk.addEventListener('change', () => {
            st.espLayers[chk.dataset.espl] = chk.checked;
            renderArena();
          }));
        } else {
          const sTabs = [
            { id: 'appearance', label: 'Внешний вид' },
            { id: 'buttons', label: 'Кнопки' },
            { id: 'hotkeys', label: 'Горячие клавиши' },
            { id: 'capture', label: 'Захват и Telegram' },
            { id: 'other', label: 'Повторы и сброс' }
          ];
          let sHtml = '';
          if (st.settingsSubTab === 'appearance') {
            sHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Тема: Тёплый минеральный обсидиан</span><span class="cb-bento-tag">${st.hue}°</span></div>
                <div class="cb-row-kv">
                  <span>Оттенок акцента</span>
                  <input type="range" id="cbSetHue" min="0" max="360" value="${st.hue}">
                </div>
                <div class="cb-row-kv"><span>Семантика кнопок</span><span>Старт / Пауза / Стоп фиксированы</span></div>
                <button type="button" class="cb-btn" id="cbResetHue">Сбросить акцент на золото (39°)</button>
              </div>`;
          } else if (st.settingsSubTab === 'buttons') {
            sHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Видимость модулей и кнопок</span></div>
                ${VIS_ITEMS.map(v => `
                  <label class="cb-toggle-item">
                    <div>
                      <div style="font-weight:600">${v.title}</div>
                      <div style="font-size:10px;color:var(--cb-text-3)">${v.desc}</div>
                    </div>
                    <span class="cb-sw"><input type="checkbox" data-vis="${v.key}" ${st.vis[v.key] ? 'checked' : ''}><span class="cb-sw-track"></span></span>
                  </label>`).join('')}
              </div>`;
          } else if (st.settingsSubTab === 'hotkeys') {
            sHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Горячие клавиши управления</span></div>
                <div class="cb-row-kv"><span>Авто-пилот</span><span class="cb-kbd">F9</span></div>
                <div class="cb-row-kv"><span>Одиночное слияние</span><span class="cb-kbd">F8 / Пробел</span></div>
                <div class="cb-row-kv"><span>Одиночный призыв</span><span class="cb-kbd">F7</span></div>
                <div class="cb-row-kv"><span>Экстренный стоп</span><span class="cb-kbd">Esc / F10</span></div>
                <div class="cb-row-kv"><span>Командная палитра</span><span class="cb-kbd">Ctrl+K</span></div>
              </div>`;
          } else if (st.settingsSubTab === 'capture') {
            sHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Захват экрана и источник доски</span></div>
                <div class="cb-row-kv">
                  <span>Метод захвата</span>
                  <select class="cb-select" id="cbCapMethod" style="max-width:190px">
                    ${['Авто (рекомендуется)', 'DXGI', 'PrintWindow'].map(m => `<option ${st.captureMethod === m ? 'selected' : ''}>${m}</option>`).join('')}
                  </select>
                </div>
                <div class="cb-row-kv">
                  <span>Источник доски</span>
                  <select class="cb-select" id="cbBoardSrc" style="max-width:190px">
                    ${['Авто (приоритет памяти)', 'Память игры (WinRR.exe)', 'Компьютерное зрение'].map(m => `<option ${st.boardSource === m ? 'selected' : ''}>${m}</option>`).join('')}
                  </select>
                </div>
                <div class="cb-row-kv">
                  <span>Классификатор пешек</span>
                  <select class="cb-select" id="cbClsSel" style="max-width:190px">
                    ${['UnitCNN (быстрая)', 'MobileNet (точная)'].map(m => `<option ${st.classifier === m ? 'selected' : ''}>${m}</option>`).join('')}
                  </select>
                </div>
              </div>
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Telegram-бот (удалённый контроль)</span></div>
                <div class="cb-row-kv"><span>Токен бота</span><input class="cb-input" style="max-width:210px" value="${escHtml(st.tgToken)}"></div>
                <div class="cb-row-kv"><span>ID чата</span><input class="cb-input" style="max-width:210px" value="${escHtml(st.tgChatId)}"></div>
                <div class="cb-row-kv"><span>Прокси</span><input class="cb-input" style="max-width:210px" placeholder="Не задан" value="${escHtml(st.tgProxy)}"></div>
                <label class="cb-toggle-item">
                  <span>Умные оповещения (вылет игры, падение FPS)</span>
                  <span class="cb-sw"><input type="checkbox" ${st.tgSmartAlerts ? 'checked' : ''}><span class="cb-sw-track"></span></span>
                </label>
                <button type="button" class="cb-btn" id="cbTgTestBtn">Проверить связь с Telegram</button>
              </div>`;
          } else {
            sHtml = `
              <div class="cb-dcard">
                <div class="cb-dcard-title"><span>Повторы и служебные пути</span></div>
                <label class="cb-toggle-item">
                  <span>Записывать клипы действий (буфер ${st.replaySec} с)</span>
                  <span class="cb-sw"><input type="checkbox" id="cbRepBufChk" ${st.replayBufferOn ? 'checked' : ''}><span class="cb-sw-track"></span></span>
                </label>
                <div class="cb-row-kv"><span>База данных</span><span class="cb-tabular" style="font-size:10px">data/matches.sqlite</span></div>
                <div class="cb-row-kv"><span>Папка датасета</span><span class="cb-tabular" style="font-size:10px">data/dataset_staging</span></div>
                <button type="button" class="cb-btn cb-btn-stop" id="cbResetAllBtn">Сбросить настройки по умолчанию</button>
              </div>`;
          }
          body.innerHTML = `
            <div style="display:flex;flex-wrap:wrap;gap:4px">
              ${sTabs.map(s => `<button type="button" class="cb-mini-pill ${st.settingsSubTab === s.id ? 'on' : ''}" data-ssub="${s.id}">${s.label}</button>`).join('')}
            </div>
            ${sHtml}`;

          $$('[data-ssub]', body).forEach(b => b.addEventListener('click', () => { st.settingsSubTab = b.dataset.ssub; renderDrawer(); }));
          const setHue = $('#cbSetHue', body);
          if (setHue) setHue.addEventListener('input', e => setAccentHue(parseInt(e.target.value, 10)));
          const resetHue = $('#cbResetHue', body);
          if (resetHue) resetHue.addEventListener('click', () => { setAccentHue(39); renderDrawer(); });
          $$('[data-vis]', body).forEach(chk => chk.addEventListener('change', () => {
            st.vis[chk.dataset.vis] = chk.checked;
            renderTelemetry();
            renderMatrix();
          }));
          const tgBtn = $('#cbTgTestBtn', body);
          if (tgBtn) tgBtn.addEventListener('click', () => safeApi.toast(`Telegram: подключён · ID чата: ${st.tgChatId}`));
          const rstAll = $('#cbResetAllBtn', body);
          if (rstAll) rstAll.addEventListener('click', () => {
            setAccentHue(39);
            st.vis.telemetryChart = true;
            st.vis.matrix3x5 = true;
            renderTelemetry();
            renderMatrix();
            safeApi.toast('Настройки сброшены на значения по умолчанию');
          });
        }
      }

      function openDrawer(tab, subTab) {
        st.drawerOpen = true;
        if (tab) st.drawerTab = tab;
        if (subTab && tab === 'tools') st.toolsSubTab = subTab;
        if (subTab && tab === 'settings') st.settingsSubTab = subTab;
        renderHeader();
        renderDrawer();
      }

      function closeDrawer() {
        st.drawerOpen = false;
        renderHeader();
        renderDrawer();
      }

      function getPaletteCommands() {
        return [
          { title: 'Калибровка', desc: 'Настройка 8 зон захвата (ROI) 3×5', key: 'F2', run: () => openDrawer('tools', 'calib') },
          { title: 'Выбор окна', desc: 'Привязка процесса WinRR.exe', key: 'Окно', run: () => openDrawer('tools', 'window') },
          { title: 'Снимок в датасет', desc: 'Сохранить кадр и 15 клеток для обучения', key: 'Снимок', run: () => safeApi.toast('Снимок поля сохранён в датасет') },
          { title: 'Сырой кадр', desc: 'Экспорт debug/raw_capture.png', key: 'Кадр', run: () => safeApi.toast('Сырой кадр сохранён') },
          { title: 'Авторазметка', desc: 'Офлайн-проверка (Enter / Del / ≥95%)', key: 'Enter', run: () => openDrawer('tools', 'autolabel') },
          { title: 'Сканер ассетов', desc: 'Извлечение и сопоставление иконок игры', key: 'Скан', run: () => openDrawer('tools', 'scanner') },
          { title: 'Повторы и обучение ИИ', desc: 'Лента действий и обучение модели', key: 'ИИ', run: () => openDrawer('replay') },
          { title: 'Авто-фарм', desc: 'Цикл боёв Кооп / PvP и лимиты', key: 'Фарм', run: () => openDrawer('farm') },
          { title: 'ESP-оверлей', desc: 'Переключить слои ESP и стрелки', key: '8 слоёв', run: () => openDrawer('esp') },
          { title: 'Мини-HUD', desc: 'Показать / скрыть компактную плашку', key: 'HUD', run: () => { st.miniHudOpen = !st.miniHudOpen; renderHeader(); renderMiniHud(); } },
          { title: 'Настройки', desc: 'Тема, кнопки, хоткеи, захват, Telegram', key: 'Ctrl+,', run: () => openDrawer('settings', 'appearance') },
          { title: 'Слить сейчас [F8]', desc: 'Выполнить лучший ход ИИ', key: 'F8', run: () => safeApi.toast('Выполнено одиночное слияние [F8]') },
          { title: 'Призвать пешку [F7]', desc: 'Призвать новую пешку на поле', key: 'F7', run: () => safeApi.toast('Выполнен призыв пешки [F7]') }
        ];
      }

      function renderPalette() {
        const bd = $('#cbPaletteBackdrop');
        bd.classList.toggle('open', st.paletteOpen);
        if (!st.paletteOpen) return;
        const q = st.paletteQuery.trim().toLowerCase();
        const cmds = getPaletteCommands().filter(c => !q || c.title.toLowerCase().includes(q) || c.desc.toLowerCase().includes(q));
        const list = $('#cbPaletteList');
        list.innerHTML = cmds.length
          ? cmds.map((c, i) => `
            <button type="button" class="cb-palette-item" data-cidx="${i}">
              <div>
                <div style="font-weight:700;color:var(--cb-text)">${escHtml(c.title)}</div>
                <div style="font-size:10px;color:var(--cb-text-3)">${escHtml(c.desc)}</div>
              </div>
              <span class="cb-kbd">${escHtml(c.key)}</span>
            </button>`).join('')
          : '<div style="padding:14px;text-align:center;color:var(--cb-text-3)">Совпадений не найдено</div>';
        $$('.cb-palette-item', list).forEach(btn => {
          btn.addEventListener('click', () => {
            const cmd = cmds[parseInt(btn.dataset.cidx, 10)];
            st.paletteOpen = false;
            renderPalette();
            if (cmd) cmd.run();
          });
        });
      }

      function openPalette() {
        st.paletteOpen = true;
        st.paletteQuery = '';
        renderPalette();
        const inp = $('#cbPaletteInput');
        inp.value = '';
        setTimeout(() => inp.focus(), 10);
      }

      function openLabelDialog(cellId) {
        st.labelModalCellId = cellId;
        const cell = st.cells.find(c => c.id === cellId) || st.cells[0];
        const bd = $('#cbLabelBackdrop');
        const dlg = $('#cbLabelDialog');
        bd.classList.add('open');
        dlg.innerHTML = `
          <div style="display:flex;align-items:center;justify-content:space-between">
            <strong style="font-size:12px">Разметка пешки — клетка ${cell.id}</strong>
            <button type="button" class="cb-win-btn close" id="cbLblClose">${SVG_ICONS.close}</button>
          </div>
          <div style="font-size:11px;color:var(--cb-text-2)">Укажите пешку и ранг для обучения шаблона клетки ${cell.id}:</div>
          <div class="cb-row-kv">
            <span>Пешка</span>
            <select class="cb-select" id="cbLblUnit" style="max-width:200px">
              ${UNIT_NAMES.map(u => `<option ${cell.unit === u ? 'selected' : ''}>${u}</option>`).join('')}
            </select>
          </div>
          <div class="cb-row-kv">
            <span>Ранг</span>
            <select class="cb-select" id="cbLblRank" style="max-width:200px">
              ${[1, 2, 3, 4, 5, 6, 7].map(r => `<option value="${r}" ${cell.rank === r ? 'selected' : ''}>Р${r}</option>`).join('')}
            </select>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:6px;margin-top:4px">
            <button type="button" class="cb-btn" id="cbLblCancel">Отмена</button>
            <button type="button" class="cb-btn cb-btn-start" id="cbLblSave">Сохранить шаблон</button>
          </div>`;

        const closeLbl = () => {
          st.labelModalCellId = null;
          bd.classList.remove('open');
        };
        $('#cbLblClose', dlg).addEventListener('click', closeLbl);
        $('#cbLblCancel', dlg).addEventListener('click', closeLbl);
        $('#cbLblSave', dlg).addEventListener('click', () => {
          const u = $('#cbLblUnit', dlg).value;
          const r = parseInt($('#cbLblRank', dlg).value, 10) || 1;
          cell.unit = u;
          cell.rank = u === 'Пусто' ? 0 : r;
          cell.dpsNum = u === 'Пусто' ? 0 : Number((r * 3.4).toFixed(1));
          closeLbl();
          renderArena();
          renderMatrix();
          safeApi.toast(`Клетка ${cell.id} размечена: ${u}${cell.rank ? ' Р' + cell.rank : ''}`);
        });
      }

      function setAppState(stateKey) {
        st.appState = STATE_PRESETS[stateKey] ? stateKey : 'live';
        if (st.appState === 'autopilot') st.mergeMode = 'AUTO';
        const p = STATE_PRESETS[st.appState];
        if (st.appState === 'idle') {
          st.dpsSeries = st.dpsSeries.map(() => 0);
          st.threatSeries = st.threatSeries.map(() => 0);
        } else {
          st.dpsSeries = st.dpsSeries.map((_, i) => Math.max(12, p.dpsBase - 14 + Math.sin(i * 0.7) * 8 + i * 0.9));
          st.threatSeries = st.threatSeries.map((_, i) => Math.min(98, Math.max(8, p.threatBase - 10 + Math.cos(i * 0.6) * 7 + i * 0.6)));
        }
        renderHeader();
        renderArena();
        renderMatrix();
        renderTelemetry();
        renderAiAndControls();
        renderMiniHud();
        if (st.drawerOpen) renderDrawer();
      }

      function setAccentHue(deg) {
        const val = Number.isFinite(deg) ? Math.max(0, Math.min(360, Math.round(deg))) : 39;
        st.hue = val;
        root.style.setProperty('--cb-hue', String(val));
        if (st.drawerOpen && st.drawerTab === 'settings' && st.settingsSubTab === 'appearance') {
          renderDrawer();
        }
      }

      // Wire top & Bento static controls
      $('#cbCmdTrigger').addEventListener('click', openPalette);
      $('#cbBtnMiniHud').addEventListener('click', () => {
        st.miniHudOpen = !st.miniHudOpen;
        renderHeader();
        renderMiniHud();
      });
      $('#cbBtnDrawer').addEventListener('click', () => (st.drawerOpen ? closeDrawer() : openDrawer(st.drawerTab)));
      $('#cbDrawerClose').addEventListener('click', closeDrawer);
      $('#cbDrawerBackdrop').addEventListener('click', e => {
        if (e.target === $('#cbDrawerBackdrop')) closeDrawer();
      });
      $$('.cb-dtab', $('#cbDrawerTabs')).forEach(t => {
        t.addEventListener('click', () => {
          st.drawerTab = t.dataset.tab;
          renderDrawer();
        });
      });

      $('#cbEspToggle').addEventListener('click', () => {
        st.espOn = !st.espOn;
        renderArena();
      });
      $('#cbEspLayersBtn').addEventListener('click', () => openDrawer('esp'));
      $$('[data-dbg]', $('#cbDebugSeg')).forEach(b => {
        b.addEventListener('click', () => {
          st.debugMode = b.dataset.dbg;
          $$('[data-dbg]', $('#cbDebugSeg')).forEach(x => x.classList.toggle('active', x.dataset.dbg === st.debugMode));
          renderArena();
        });
      });
      $('#cbOpenCalibBtn').addEventListener('click', () => openDrawer('tools', 'calib'));
      $('#cbOpenDiagBtn').addEventListener('click', () => openDrawer('tools', 'diag'));
      $('#cbOpenReplayBtn').addEventListener('click', () => openDrawer('replay'));
      $('#cbOpenSettingsBtn').addEventListener('click', () => openDrawer('settings', 'appearance'));

      $$('.cb-win-btn', root).forEach(b => {
        if (b.dataset.win === 'min') b.addEventListener('click', () => safeApi.toast('Окно свёрнуто в системный трей'));
        if (b.dataset.win === 'max') b.addEventListener('click', () => safeApi.toast('Переключён полноэкранный масштаб'));
        if (b.dataset.win === 'close') b.addEventListener('click', () => safeApi.toast('Сохранение матча перед выходом…'));
      });

      $('#cbPaletteBackdrop').addEventListener('click', e => {
        if (e.target === $('#cbPaletteBackdrop')) {
          st.paletteOpen = false;
          renderPalette();
        }
      });
      $('#cbPaletteInput').addEventListener('input', e => {
        st.paletteQuery = e.target.value;
        renderPalette();
      });

      $('#cbMhFocus').addEventListener('click', () => {
        st.miniHudOpen = false;
        renderHeader();
        renderMiniHud();
        safeApi.toast('Фокус возвращён на главное окно');
      });
      $('#cbMhClose').addEventListener('click', () => {
        st.miniHudOpen = false;
        renderHeader();
        renderMiniHud();
      });

      // Draggable Mini-HUD
      let dragging = false;
      let dragOffX = 0;
      let dragOffY = 0;
      const miniHud = $('#cbMiniHud');
      const onPointerDown = e => {
        if (e.target.closest('button')) return;
        dragging = true;
        const r = miniHud.getBoundingClientRect();
        dragOffX = e.clientX - r.left;
        dragOffY = e.clientY - r.top;
      };
      const onPointerMove = e => {
        if (!dragging) return;
        const hostR = root.getBoundingClientRect();
        const x = Math.max(8, Math.min(hostR.width - miniHud.offsetWidth - 8, e.clientX - hostR.left - dragOffX));
        const y = Math.max(48, Math.min(hostR.height - miniHud.offsetHeight - 8, e.clientY - hostR.top - dragOffY));
        miniHud.style.left = x + 'px';
        miniHud.style.top = y + 'px';
        miniHud.style.bottom = 'auto';
      };
      const onPointerUp = () => { dragging = false; };
      miniHud.addEventListener('pointerdown', onPointerDown);
      document.addEventListener('pointermove', onPointerMove);
      document.addEventListener('pointerup', onPointerUp);

      // Keyboard shortcuts (Ctrl+K, Esc)
      const onKeyDown = e => {
        if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K' || e.key === 'л' || e.key === 'Л')) {
          e.preventDefault();
          if (st.paletteOpen) {
            st.paletteOpen = false;
            renderPalette();
          } else {
            openPalette();
          }
        } else if (e.key === 'Escape') {
          if (st.paletteOpen) {
            st.paletteOpen = false;
            renderPalette();
          } else if (st.labelModalCellId) {
            st.labelModalCellId = null;
            $('#cbLabelBackdrop').classList.remove('open');
          } else if (st.drawerOpen) {
            closeDrawer();
          }
        }
      };
      document.addEventListener('keydown', onKeyDown);

      // Live telemetry chart ticker
      const tickTimer = setInterval(() => {
        if (st.appState === 'idle') return;
        const p = STATE_PRESETS[st.appState];
        const nextDps = Math.max(20, p.dpsBase + (Math.random() - 0.48) * 10);
        const nextThr = Math.min(98, Math.max(6, p.threatBase + (Math.random() - 0.5) * 9));
        st.dpsSeries = st.dpsSeries.slice(1).concat(Number(nextDps.toFixed(1)));
        st.threatSeries = st.threatSeries.slice(1).concat(Math.round(nextThr));
        renderTelemetry();
      }, 1300);

      // Initial render
      setAppState(st.appState);

      return {
        setState: setAppState,
        setAccentHue: setAccentHue,
        destroy() {
          clearInterval(tickTimer);
          document.removeEventListener('keydown', onKeyDown);
          document.removeEventListener('pointermove', onPointerMove);
          document.removeEventListener('pointerup', onPointerUp);
          rootEl.innerHTML = '';
        }
      };
    }
  };
})();
