(function () {
  'use strict';

  window.CONCEPTS = window.CONCEPTS || {};

  var UNITS = [
    { id: 'cultist', name: 'Культист', short: 'Культ.', color: '#D96B52', role: 'Основной урон' },
    { id: 'dryad', name: 'Дриада', short: 'Дриада', color: '#5EC6A3', role: 'Повышение ранга' },
    { id: 'harlequin', name: 'Арлекин', short: 'Арлек.', color: '#A97BE8', role: 'Копирование' },
    { id: 'sword', name: 'Зачарованный меч', short: 'Меч', color: '#6BB5E8', role: 'Усиление стаками' },
    { id: 'scrapper', name: 'Утильщик', short: 'Утиль', color: '#E072A4', role: 'Поглощение' },
    { id: 'shaman', name: 'Шаман', short: 'Шаман', color: '#E2A64E', role: 'Усиление ранга' },
    { id: 'summoner', name: 'Призывательница', short: 'Приз.', color: '#79C48A', role: 'Призыв пешек' },
    { id: 'chemist', name: 'Химик', short: 'Химик', color: '#D9B65B', role: 'Срез брони' }
  ];

  var UNIT_MAP = {};
  UNITS.forEach(function (u) { UNIT_MAP[u.id] = u; });

  var CELL_NAMES = [
    'A1', 'A2', 'A3', 'A4', 'A5',
    'B1', 'B2', 'B3', 'B4', 'B5',
    'C1', 'C2', 'C3', 'C4', 'C5'
  ];

  var ESP_LAYER_DEFS = [
    { key: 'arrows', title: 'Стрелки слияний и импульс', desc: '5 цветов по типу слияния, световой импульс и подсветка зон действия' },
    { key: 'keystone', title: 'Золотая аура ключевых DPS-пешек', desc: 'Подсветка основных пешек ранга Р3 и выше на опорных клетках креста' },
    { key: 'rank', title: 'Индикатор будущего ранга (Р2–Р7)', desc: 'Компактный бейдж итогового ранга на целевой клетке слияния' },
    { key: 'dps', title: 'Поклеточный DPS', desc: 'Текущий урон в секунду каждой боевой пешки на поле' },
    { key: 'summon', title: 'Счётчик призывов (+N)', desc: 'Количество доступных призывов исходя из накопленной маны' },
    { key: 'dodge', title: 'Помощник уклонения (УДАР)', desc: 'Отметка клеток под угрозой босса и аварийная стрелка спасения' },
    { key: 'stacks', title: 'Счётчик стаков (Меч / Утильщик)', desc: 'Вертикальные сферы Зачарованного меча и кольцо заряда Утильщика' },
    { key: 'shred', title: 'Срез брони (-%)', desc: 'Индикатор снижения брони на боссе и ослабления на клетках' }
  ];

  var ARCHETYPES = [
    { id: 'auto', label: 'Авто-определение' },
    { id: 'cultist', label: 'Культист (Кресты)' },
    { id: 'bd', label: 'Танцовщица (Сетка)' },
    { id: 'inq', label: 'Инквизитор (1/4/7/9)' },
    { id: 'monk', label: 'Монах (Линии)' },
    { id: 'dh', label: 'ДХ (Сумма 40)' },
    { id: 'flex', label: 'Универсальная' }
  ];

  var MERGE_MODES = [
    { id: 'manual', label: 'Ручной (подсказки)' },
    { id: 'button', label: 'По кнопке [F8]' },
    { id: 'auto', label: 'Авто-пилот [F9]' }
  ];

  var THEME_PRESETS = [
    { id: 'stone', name: 'Тёплый камень', hue: 158, sat: 48, bright: 100, swatch: '#5EC6A3' },
    { id: 'sage', name: 'Дымчатый шалфей', hue: 142, sat: 36, bright: 102, swatch: '#73B98E' },
    { id: 'amber', name: 'Мягкая охра', hue: 36, sat: 58, bright: 100, swatch: '#DDA353' },
    { id: 'coral', name: 'Тёплый коралл', hue: 8, sat: 64, bright: 100, swatch: '#E87364' },
    { id: 'slate', name: 'Спокойный сланец', hue: 205, sat: 42, bright: 98, swatch: '#6BA7D6' }
  ];

  var REPLAY_EVENTS = [
    {
      id: 104,
      time: '04:12',
      type: 'Слияние',
      summary: 'B2 → B3 · Культист Р3',
      outcome: 'Успешно · +18% DPS креста',
      score: '+1.4',
      cells: 'B2 → B3',
      pawn: 'Культист (Р2 → Р3)',
      mana: '960 → 960',
      wave: 'Волна 4 / 15',
      hero: 'Снежинка · Готова',
      beforeNote: 'Два Культиста Р2 занимали центр B2 и B3 без полного креста',
      afterNote: 'Центр B3 получил Р3, открыто место под Дриаду и сохранён буст',
      framesTotal: 30
    },
    {
      id: 103,
      time: '03:54',
      type: 'Усиление',
      summary: 'A3 → B3 · Дриада Р2',
      outcome: 'Успешно · Повышен ранг соседа',
      score: '+1.1',
      cells: 'A3 → B3',
      pawn: 'Дриада Р2 → Культист Р3',
      mana: '810 → 810',
      wave: 'Волна 4 / 15',
      hero: 'Снежинка · 6 с',
      beforeNote: 'Дриада Р2 ожидала ключевую цель на левой линии',
      afterNote: 'Ключевая позиция B3 усилена перед выходом мини-босса',
      framesTotal: 24
    },
    {
      id: 102,
      time: '03:28',
      type: 'Призыв',
      summary: 'Призыв · C4 (Меч Р1)',
      outcome: 'Успешно · Заполнено 13/15',
      score: '+0.6',
      cells: 'Новая клетка C4',
      pawn: 'Зачарованный меч (Р1)',
      mana: '920 → 810',
      wave: 'Волна 3 / 15',
      hero: 'Снежинка · 14 с',
      beforeNote: 'Свободный слот C4 и запас маны выше порога 800',
      afterNote: 'Добавлен источник сфер Меча рядом с основным крестом',
      framesTotal: 18
    },
    {
      id: 101,
      time: '02:55',
      type: 'Герой',
      summary: 'Навык героя · Снежинка',
      outcome: 'Волна замедлена на 4 с',
      score: '+0.9',
      cells: 'Дорожка врагов',
      pawn: 'Заморозка по площади',
      mana: '640 → 640',
      wave: 'Волна 3 / 15',
      hero: 'Снежинка · Активация',
      beforeNote: 'Угроза достигла 58% перед поворотом дорожки',
      afterNote: 'Угроза снижена до 22%, босс задержан под срез брони',
      framesTotal: 22
    }
  ];

  var CALIBRATION_ROIS = [
    { id: 'board', name: 'Игровое поле (3×5)', x: 642, y: 318, w: 636, h: 412, color: '#5EC6A3', ok: true },
    { id: 'mana', name: 'Мана (счётчик)', x: 650, y: 752, w: 124, h: 46, color: '#6BB5E8', ok: true },
    { id: 'summon', name: 'Кнопка призыва', x: 888, y: 744, w: 144, h: 64, color: '#3F9B76', ok: true },
    { id: 'wave', name: 'Волна и босс', x: 864, y: 128, w: 192, h: 52, color: '#E2A64E', ok: true },
    { id: 'hero', name: 'Способность героя', x: 1136, y: 744, w: 112, h: 64, color: '#A97BE8', ok: true },
    { id: 'spell', name: 'Боевое заклинание', x: 786, y: 748, w: 88, h: 58, color: '#E86A5B', ok: true },
    { id: 'deck', name: 'Карты колоды', x: 644, y: 822, w: 632, h: 98, color: '#B5AFA6', ok: true },
    { id: 'danger', name: 'Дорожка врагов (Угроза)', x: 618, y: 212, w: 684, h: 94, color: '#D95B57', ok: true }
  ];

  var AUTOLABEL_SAMPLES = [
    { cell: 'B2', unit: 'Культист', rank: 3, uConf: 97, rConf: 96, size: '68×68 пикс.' },
    { cell: 'C3', unit: 'Дриада', rank: 2, uConf: 96, rConf: 95, size: '68×68 пикс.' },
    { cell: 'A4', unit: 'Зачарованный меч', rank: 2, uConf: 88, rConf: 92, size: '64×64 пикс.' },
    { cell: 'B5', unit: 'Утильщик', rank: 1, uConf: 81, rConf: 89, size: '66×66 пикс.' }
  ];

  var WINDOWS_LIST = [
    { proc: 'WinRR.exe', pid: '14820', hwnd: '0x001A08F2', size: '1920×1080', title: 'Rush Royale', recommended: true },
    { proc: 'obs64.exe', pid: '9340', hwnd: '0x0008041C', size: '1280×720', title: 'OBS Studio 30.1', recommended: false },
    { proc: 'Discord.exe', pid: '6112', hwnd: '0x000402A0', size: '1200×800', title: 'Discord', recommended: false }
  ];

  var LIVE_BOARD = [
    { cell: 'A1', unit: 'summoner', rank: 1, upg: 2, dps: '28K', conf: 96, method: 'Память' },
    { cell: 'A2', unit: 'harlequin', rank: 2, upg: 1, dps: '42K', conf: 97, method: 'Память' },
    { cell: 'A3', unit: 'cultist', rank: 3, upg: 4, dps: '264K', conf: 99, method: 'Память', keystone: true },
    { cell: 'A4', unit: 'sword', rank: 2, upg: 2, dps: '74K', conf: 95, method: 'Память', stacks: 7 },
    { cell: 'A5', unit: null, rank: 0, upg: 0, dps: '', conf: 0, method: '—' },
    { cell: 'B1', unit: 'chemist', rank: 2, upg: 3, dps: '61K', conf: 94, method: 'Память', shred: '-30%' },
    { cell: 'B2', unit: 'cultist', rank: 2, upg: 4, dps: '175K', conf: 98, method: 'Память', keystone: true },
    { cell: 'B3', unit: 'cultist', rank: 2, upg: 4, dps: '188K', conf: 99, method: 'Память', keystone: true },
    { cell: 'B4', unit: 'dryad', rank: 2, upg: 1, dps: '36K', conf: 96, method: 'Память' },
    { cell: 'B5', unit: 'scrapper', rank: 2, upg: 2, dps: '45K', conf: 95, method: 'Память', scrapperCharge: 3 },
    { cell: 'C1', unit: 'cultist', rank: 1, upg: 4, dps: '82K', conf: 93, method: 'Память' },
    { cell: 'C2', unit: 'sword', rank: 3, upg: 2, dps: '140K', conf: 97, method: 'Память', stacks: 10 },
    { cell: 'C3', unit: 'cultist', rank: 3, upg: 4, dps: '275K', conf: 99, method: 'Память', keystone: true },
    { cell: 'C4', unit: null, rank: 0, upg: 0, dps: '', conf: 0, method: '—' },
    { cell: 'C5', unit: 'shaman', rank: 1, upg: 1, dps: '19K', conf: 92, method: 'Память' }
  ];

  function getStateProfile(stateKey) {
    if (stateKey === 'idle') {
      return {
        key: 'idle',
        statusText: 'Ожидание · Окно не привязано',
        recBadge: 'Ожидание',
        wave: '—',
        timer: '—',
        mana: '—',
        boardCount: '—',
        danger: '0%',
        dangerNum: 0,
        dps: '—',
        hero: '—',
        opponent: '—',
        bossName: 'Ожидание волны',
        bossArmor: 'Броня босса: 100%',
        bossShredPct: 0,
        summonCost: '—',
        summonCount: 0,
        confidence: '—',
        confidenceStatus: 'Нет данных',
        moveType: 'Ожидание',
        moveTypeColor: '#B5AFA6',
        bestMove: 'Ожидание стабильного поля',
        bestSub: 'Привяжите окно Rush Royale и запустите захват',
        futureRank: '',
        reasons: [
          'Ассистент не выдумывает ходы без подтверждённого кадра поля',
          'Совет появится автоматически после стабилизации поля и маны'
        ],
        alternatives: [
          'Выберите окно WinRR.exe в верхней панели',
          'Нажмите «Старт» в нижней капсуле для начала наблюдения'
        ],
        playerMove: 'Игрок: ожидание хода…',
        playerMatch: '—',
        playerDiff: '—',
        arrows: [],
        dangerCell: null,
        pipelineActive: 1
      };
    }

    if (stateKey === 'autopilot') {
      return {
        key: 'autopilot',
        statusText: 'Авто-пилот [F9] · WinRR.exe · 60 FPS',
        recBadge: 'АВТО',
        wave: '6 / 15',
        timer: '06:04',
        mana: '1 120',
        boardCount: '14 / 15',
        danger: '31%',
        dangerNum: 31,
        dps: '2.1М',
        hero: '6 с',
        opponent: 'Мана 740 · Готов',
        bossName: 'Трибунал · Волна 6',
        bossArmor: 'Срез брони босса: -45%',
        bossShredPct: 45,
        summonCost: '140',
        summonCount: 8,
        confidence: '95%',
        confidenceStatus: 'Готов',
        moveType: 'Авто-слияние · Арлекин',
        moveTypeColor: '#A855F7',
        bestMove: 'Скопировать A2 → B2',
        bestSub: 'Арлекин Р2 копирует Культиста Р2 для усиления креста',
        futureRank: 'Р2',
        reasons: [
          'Закрывается левое крыло центрального креста Культиста',
          'Запас маны 1 120 позволяет сразу призвать пешку в пустой слот A5'
        ],
        alternatives: [
          'Усилить B4 → B3 (Дриада Р2 → Культист Р3)',
          'Призвать пешку в слот A5 (стоимость 140 маны)'
        ],
        playerMove: 'Авто-пилот: Слито C1 → C2',
        playerMatch: 'Да',
        playerDiff: '+1.2',
        arrows: [
          { from: 'A2', to: 'B2', kind: 'harlequin', primary: true, nextRank: 'Р2' },
          { from: 'B4', to: 'B3', kind: 'dryad', primary: false },
          { from: 'B1', to: 'B5', kind: 'scrapper', primary: false }
        ],
        dangerCell: null,
        pipelineActive: 6
      };
    }

    if (stateKey === 'danger') {
      return {
        key: 'danger',
        statusText: 'Высокая угроза · WinRR.exe · 60 FPS',
        recBadge: 'УГРОЗА',
        wave: '8 / 15',
        timer: '08:42',
        mana: '480',
        boardCount: '15 / 15',
        danger: '84%',
        dangerNum: 84,
        dps: '2.6М',
        hero: 'Готов',
        opponent: 'Мана 910 · 4 с',
        bossName: 'Бедлам · Прорыв линии',
        bossArmor: 'Срез брони босса: -30%',
        bossShredPct: 30,
        summonCost: '160',
        summonCount: 3,
        confidence: '97%',
        confidenceStatus: 'Срочно',
        moveType: 'Уклонение · Эвакуация',
        moveTypeColor: '#EF4444',
        bestMove: 'Слить B3 → A3',
        bestSub: 'Спасти Культиста Р2 из-под удара босса на клетке B3',
        futureRank: 'Р3',
        reasons: [
          'Клетка B3 отмечена прицелом Бедлама (удар через 1.2 с)',
          'Слияние в A3 повышает ключевую пешку до Р3 без потери креста'
        ],
        alternatives: [
          'Активировать героя Снежинка для замедления босса',
          'Поглотить C1 в Утильщика B5 после уклонения'
        ],
        playerMove: 'Игрок: Улучшен Культист (Ур. 4)',
        playerMatch: 'Да',
        playerDiff: '+0.5',
        arrows: [
          { from: 'B3', to: 'A3', kind: 'dodge', primary: true, nextRank: 'Р3' },
          { from: 'C5', to: 'C3', kind: 'shaman', primary: false },
          { from: 'B4', to: 'A3', kind: 'dryad', primary: false }
        ],
        dangerCell: 'B3',
        pipelineActive: 6
      };
    }

    // Default: 'live'
    return {
      key: 'live',
      statusText: 'Бой / Запись · WinRR.exe · 60 FPS',
      recBadge: 'ЗАПИСЬ',
      wave: '4 / 15',
      timer: '04:18',
      mana: '840',
      boardCount: '13 / 15',
      danger: '24%',
      dangerNum: 24,
      dps: '1.4М',
      hero: 'Готов',
      opponent: 'Мана 620 · 12 с',
      bossName: 'Горгулья · Волна 4',
      bossArmor: 'Срез брони босса: -45%',
      bossShredPct: 45,
      summonCost: '110',
      summonCount: 7,
      confidence: '92%',
      confidenceStatus: 'Готов',
      moveType: 'Стандарт · Культист',
      moveTypeColor: null,
      bestMove: 'Слить B2 → B3',
      bestSub: 'Культист Р2 + Р2 → Культист Р3 в центре креста',
      futureRank: 'Р3',
      reasons: [
        'Повышает центральную опорную пешку до ранга Р3 (+22% DPS)',
        'Освобождает слот B2 для следующего призыва за 110 маны'
      ],
      alternatives: [
        'Усилить B4 → B3 (Дриада Р2 → Культист Р3)',
        'Призвать новую пешку (доступно +7 призывов)'
      ],
      playerMove: 'Игрок: Слито C1 → C2',
      playerMatch: 'Да',
      playerDiff: '+0.8',
      arrows: [
        { from: 'B2', to: 'B3', kind: 'standard', primary: true, nextRank: 'Р3' },
        { from: 'B4', to: 'B3', kind: 'dryad', primary: false },
        { from: 'A2', to: 'B2', kind: 'harlequin', primary: false }
      ],
      dangerCell: null,
      pipelineActive: 6
    };
  }

  function escHtml(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function renderIcon(name, size) {
    var s = size || 16;
    var p = 'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"';
    var map = {
      play: '<polygon points="6,4 19,12 6,20" fill="currentColor" stroke="none"/>',
      pause: '<rect x="6" y="4" width="4" height="16" rx="1.2" fill="currentColor" stroke="none"/><rect x="14" y="4" width="4" height="16" rx="1.2" fill="currentColor" stroke="none"/>',
      stop: '<rect x="5" y="5" width="14" height="14" rx="2.5" fill="currentColor" stroke="none"/>',
      sparkles: '<path ' + p + ' d="M12 3l1.7 4.8L18.5 9.5l-4.8 1.7L12 16l-1.7-4.8L5.5 9.5l4.8-1.7L12 3z"/><path ' + p + ' d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z"/>',
      layers: '<path ' + p + ' d="M12 3L3 8l9 5 9-5-9-5z"/><path ' + p + ' d="M3 13l9 5 9-5"/><path ' + p + ' d="M3 17.5l9 5 9-5"/>',
      shield: '<path ' + p + ' d="M12 3l7 3v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3z"/>',
      sliders: '<line ' + p + ' x1="4" y1="7" x2="20" y2="7"/><circle ' + p + ' cx="9" cy="7" r="2.2" fill="#2B2A27"/><line ' + p + ' x1="4" y1="17" x2="20" y2="17"/><circle ' + p + ' cx="15" cy="17" r="2.2" fill="#2B2A27"/>',
      bolt: '<path ' + p + ' d="M13 2L4.5 13.5H12L11 22l8.5-11.5H12L13 2z"/>',
      grid: '<rect ' + p + ' x="3" y="4" width="18" height="16" rx="2.5"/><line ' + p + ' x1="9" y1="4" x2="9" y2="20"/><line ' + p + ' x1="15" y1="4" x2="15" y2="20"/><line ' + p + ' x1="3" y1="12" x2="21" y2="12"/>',
      eye: '<path ' + p + ' d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z"/><circle ' + p + ' cx="12" cy="12" r="2.6"/>',
      window: '<rect ' + p + ' x="3" y="4" width="18" height="16" rx="2.5"/><line ' + p + ' x1="3" y1="9" x2="21" y2="9"/><circle cx="6.5" cy="6.5" r="1" fill="currentColor"/><circle cx="9.5" cy="6.5" r="1" fill="currentColor"/>',
      chevronUp: '<polyline ' + p + ' points="6 15 12 9 18 15"/>',
      chevronDown: '<polyline ' + p + ' points="6 9 12 15 18 9"/>',
      check: '<polyline ' + p + ' points="5 12.5 9.5 17 19 7"/>',
      close: '<line ' + p + ' x1="6" y1="6" x2="18" y2="18"/><line ' + p + ' x1="18" y1="6" x2="6" y2="18"/>',
      refresh: '<path ' + p + ' d="M20 11a8 8 0 1 0-2.3 5.7"/><polyline ' + p + ' points="20 4 20 11 13 11"/>',
      camera: '<rect ' + p + ' x="3" y="6" width="18" height="14" rx="2.5"/><path ' + p + ' d="M8 6l1.5-2.5h5L16 6"/><circle ' + p + ' cx="12" cy="13" r="3.2"/>',
      target: '<circle ' + p + ' cx="12" cy="12" r="8"/><circle ' + p + ' cx="12" cy="12" r="3"/><line ' + p + ' x1="12" y1="2" x2="12" y2="6"/><line ' + p + ' x1="12" y1="18" x2="12" y2="22"/>',
      bot: '<rect ' + p + ' x="4" y="7" width="16" height="12" rx="3"/><line ' + p + ' x1="12" y1="3" x2="12" y2="7"/><circle cx="9" cy="13" r="1.3" fill="currentColor"/><circle cx="15" cy="13" r="1.3" fill="currentColor"/>',
      folder: '<path ' + p + ' d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
      hud: '<rect ' + p + ' x="3" y="7" width="18" height="10" rx="5"/><circle cx="8" cy="12" r="1.5" fill="currentColor"/><line ' + p + ' x1="12" y1="12" x2="17" y2="12"/>'
    };
    return '<svg width="' + s + '" height="' + s + '" viewBox="0 0 24 24" aria-hidden="true">' + (map[name] || '') + '</svg>';
  }

  function getArrowColor(kind) {
    if (kind === 'dryad') return '#10B981';
    if (kind === 'harlequin') return '#A855F7';
    if (kind === 'scrapper') return '#EC4899';
    if (kind === 'shaman') return '#F59E0B';
    if (kind === 'dodge') return '#EF4444';
    return 'var(--cc-accent-text)';
  }

  function renderUnitGlyph(cx, cy, unitId) {
    var u = UNIT_MAP[unitId];
    if (!u) return '';
    var c = u.color;
    var shape = '';
    if (unitId === 'cultist') {
      shape = '<path d="M0 -13 L11 8 L-11 8 Z" fill="' + c + '" fill-opacity="0.26" stroke="' + c + '" stroke-width="1.8"/>' +
              '<circle cx="0" cy="0" r="4" fill="' + c + '"/>';
    } else if (unitId === 'dryad') {
      shape = '<path d="M0 -13 C8 -7 11 2 0 11 C-11 2 -8 -7 0 -13 Z" fill="' + c + '" fill-opacity="0.25" stroke="' + c + '" stroke-width="1.8"/>' +
              '<circle cx="0" cy="-1" r="3" fill="' + c + '"/>';
    } else if (unitId === 'harlequin') {
      shape = '<polygon points="0,-13 12,0 0,13 -12,0" fill="' + c + '" fill-opacity="0.24" stroke="' + c + '" stroke-width="1.8"/>' +
              '<circle cx="-3.5" cy="0" r="2.2" fill="' + c + '"/><circle cx="3.5" cy="0" r="2.2" fill="#F6F4EF"/>';
    } else if (unitId === 'sword') {
      shape = '<path d="M0 -14 L4 -3 L2 11 L-2 11 L-4 -3 Z" fill="' + c + '" fill-opacity="0.28" stroke="' + c + '" stroke-width="1.6"/>' +
              '<line x1="-7" y1="4" x2="7" y2="4" stroke="' + c + '" stroke-width="2" stroke-linecap="round"/>';
    } else if (unitId === 'scrapper') {
      shape = '<rect x="-10" y="-10" width="20" height="20" rx="5" fill="' + c + '" fill-opacity="0.24" stroke="' + c + '" stroke-width="1.8"/>' +
              '<path d="M-5 -2 L5 -2 L3 6 L-3 6 Z" fill="' + c + '"/>';
    } else if (unitId === 'shaman') {
      shape = '<circle cx="0" cy="0" r="11" fill="' + c + '" fill-opacity="0.22" stroke="' + c + '" stroke-width="1.8"/>' +
              '<polygon points="0,-7 6,4 -6,4" fill="' + c + '"/>';
    } else if (unitId === 'summoner') {
      shape = '<circle cx="0" cy="0" r="10.5" fill="' + c + '" fill-opacity="0.22" stroke="' + c + '" stroke-width="1.7" stroke-dasharray="3 2"/>' +
              '<circle cx="0" cy="0" r="4.5" fill="' + c + '"/>';
    } else {
      shape = '<polygon points="-6,-11 6,-11 11,0 6,11 -6,11 -11,0" fill="' + c + '" fill-opacity="0.24" stroke="' + c + '" stroke-width="1.7"/>' +
              '<circle cx="0" cy="0" r="3.5" fill="' + c + '"/>';
    }
    return '<g transform="translate(' + cx + ',' + cy + ')">' + shape + '</g>';
  }

  function renderRankPips(cx, cy, rank, color) {
    if (!rank || rank <= 0) return '';
    var dots = '';
    var count = Math.min(rank, 7);
    var spacing = 6.2;
    var startX = cx - ((count - 1) * spacing) / 2;
    for (var i = 0; i < count; i++) {
      dots += '<circle cx="' + (startX + i * spacing).toFixed(1) + '" cy="' + cy + '" r="2.1" fill="' + (color || '#F6F4EF') + '"/>';
    }
    return dots;
  }

  function renderArenaSVG(store, profile, compactEspPreview) {
    var W = 680;
    var H = 410;
    var isIdle = profile.key === 'idle';
    var espOn = compactEspPreview ? true : store.espEnabled;
    var layers = store.espLayers;
    var lineW = store.espLineWidth || 3;
    var espAlpha = ((store.espOpacity || 85) / 100).toFixed(2);

    if (isIdle && !compactEspPreview) {
      return (
        '<svg class="cc-arena-svg" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet">' +
          '<rect x="1" y="1" width="' + (W - 2) + '" height="' + (H - 2) + '" rx="16" fill="#242320" stroke="rgba(255,250,240,0.08)"/>' +
          '<g opacity="0.32">' +
            '<rect x="92" y="88" width="496" height="236" rx="14" fill="none" stroke="#857F77" stroke-width="1.2" stroke-dasharray="5 5"/>' +
            '<line x1="191" y1="88" x2="191" y2="324" stroke="#857F77" stroke-width="1"/>' +
            '<line x1="290" y1="88" x2="290" y2="324" stroke="#857F77" stroke-width="1"/>' +
            '<line x1="390" y1="88" x2="390" y2="324" stroke="#857F77" stroke-width="1"/>' +
            '<line x1="489" y1="88" x2="489" y2="324" stroke="#857F77" stroke-width="1"/>' +
            '<line x1="92" y1="166" x2="588" y2="166" stroke="#857F77" stroke-width="1"/>' +
            '<line x1="92" y1="245" x2="588" y2="245" stroke="#857F77" stroke-width="1"/>' +
          '</g>' +
          '<circle cx="340" cy="184" r="24" fill="#2E2D29" stroke="var(--cc-accent-border)" stroke-width="1.5"/>' +
          '<polygon points="335,175 350,184 335,193" fill="var(--cc-accent-text)"/>' +
          '<text x="340" y="232" text-anchor="middle" fill="#F6F4EF" font-size="16" font-weight="600">Трансляция Rush Royale · Ожидание окна игры</text>' +
          '<text x="340" y="256" text-anchor="middle" fill="#B5AFA6" font-size="12.5">Привяжите окно WinRR.exe и нажмите «Старт», чтобы начать анализ поля 3×5</text>' +
        '</svg>'
      );
    }

    var boardX = 96;
    var boardY = 92;
    var cellW = 94;
    var cellH = 74;
    var gap = 6;

    function cellCenter(cellCode) {
      var idx = CELL_NAMES.indexOf(cellCode);
      if (idx < 0) return { x: 0, y: 0, col: 0, row: 0 };
      var row = Math.floor(idx / 5);
      var col = idx % 5;
      return {
        x: boardX + col * (cellW + gap) + cellW / 2,
        y: boardY + row * (cellH + gap) + cellH / 2,
        rx: boardX + col * (cellW + gap),
        ry: boardY + row * (cellH + gap),
        row: row,
        col: col
      };
    }

    // Enemy track along top & left perimeter
    var trackMobs = [
      { x: 112, y: 54, r: 9, boss: false },
      { x: 186, y: 54, r: 10, boss: false },
      { x: 268, y: 54, r: 11, boss: false },
      { x: 382, y: 54, r: 14, boss: true }
    ];
    if (profile.key === 'danger') {
      trackMobs.push({ x: 512, y: 54, r: 12, boss: false });
      trackMobs.push({ x: 608, y: 88, r: 13, boss: true });
    }

    var trackSvg = '';
    trackSvg += '<path d="M 52 318 L 52 54 L 626 54 L 626 318" fill="none" stroke="#34322E" stroke-width="20" stroke-linecap="round" stroke-linejoin="round"/>';
    trackSvg += '<path d="M 52 318 L 52 54 L 626 54 L 626 318" fill="none" stroke="rgba(255,250,240,0.08)" stroke-width="1.2" stroke-dasharray="6 6"/>';
    // Gate marker
    trackSvg += '<rect x="608" y="302" width="36" height="24" rx="7" fill="' + (profile.key === 'danger' ? '#3B2322' : '#2E2D29') + '" stroke="' + (profile.key === 'danger' ? '#D95B57' : 'rgba(255,250,240,0.16)') + '"/>';
    trackSvg += '<text x="626" y="318" text-anchor="middle" fill="' + (profile.key === 'danger' ? '#FCA5A5' : '#B5AFA6') + '" font-size="10" font-weight="600">ОЗ</text>';

    trackMobs.forEach(function (m) {
      var fill = m.boss ? '#D95B57' : '#D9A148';
      trackSvg += '<circle cx="' + m.x + '" cy="' + m.y + '" r="' + m.r + '" fill="#242320" stroke="' + fill + '" stroke-width="2"/>';
      trackSvg += '<circle cx="' + m.x + '" cy="' + m.y + '" r="' + (m.r * 0.45).toFixed(1) + '" fill="' + fill + '"/>';
    });

    // Boss armor shred top chip (ESP layer 8)
    var bossChipSvg = '';
    if (espOn && layers.shred) {
      var shredW = Math.round(138 * (profile.bossShredPct / 100));
      bossChipSvg =
        '<g opacity="' + espAlpha + '">' +
          '<rect x="234" y="10" width="212" height="24" rx="12" fill="#1C1B19" stroke="rgba(245,158,11,0.48)"/>' +
          '<text x="340" y="24" text-anchor="middle" fill="#F6F4EF" font-size="10.5" font-weight="600">' + escHtml(profile.bossArmor) + '</text>' +
          '<rect x="271" y="28" width="138" height="2.6" rx="1.3" fill="#34322E"/>' +
          '<rect x="271" y="28" width="' + shredW + '" height="2.6" rx="1.3" fill="#F59E0B"/>' +
        '</g>';
    }

    // 3 service ESP HUD chips
    var chipsSvg = '';
    if (espOn) {
      var oppColor = profile.key === 'danger' ? '#E86A5B' : '#B5AFA6';
      chipsSvg +=
        '<g opacity="' + espAlpha + '">' +
          '<rect x="16" y="10" width="166" height="24" rx="12" fill="#1C1B19" stroke="rgba(255,250,240,0.12)"/>' +
          '<text x="28" y="26" fill="' + oppColor + '" font-size="10.5" font-weight="600">Соп.: ' + escHtml(profile.opponent) + '</text>' +
          '<rect x="492" y="10" width="172" height="24" rx="12" fill="#1C1B19" stroke="rgba(255,250,240,0.12)"/>' +
          '<circle cx="506" cy="22" r="3.5" fill="' + (profile.key === 'autopilot' ? '#D95B57' : '#5EC6A3') + '"/>' +
          '<text x="516" y="26" fill="#F6F4EF" font-size="10.5" font-weight="600">' + (profile.key === 'autopilot' ? 'Авто [F9] · Esc' : 'Фокус [F9] · Крест') + '</text>' +
        '</g>';
    }

    // 3x5 Grid cells
    var cellsSvg = '';
    LIVE_BOARD.forEach(function (item, idx) {
      var row = Math.floor(idx / 5);
      var col = idx % 5;
      var x = boardX + col * (cellW + gap);
      var y = boardY + row * (cellH + gap);
      var cx = x + cellW / 2;
      var cy = y + cellH / 2 - 2;
      var isDangerCell = espOn && layers.dodge && profile.dangerCell === item.cell;
      var isKeystone = espOn && layers.keystone && item.keystone;

      var borderCol = 'rgba(255,250,240,0.09)';
      var fillCol = '#272623';
      var dashAttr = '';
      var strokeW = '1';
      if (isKeystone) {
        borderCol = 'rgba(245, 158, 11, 0.72)';
        fillCol = 'rgba(245, 158, 11, 0.08)';
        strokeW = '1.4';
      }
      if (isDangerCell) {
        borderCol = '#EF4444';
        fillCol = 'rgba(239, 68, 68, 0.14)';
        dashAttr = ' stroke-dasharray="5 3"';
        strokeW = '2';
      }

      cellsSvg += '<rect x="' + x + '" y="' + y + '" width="' + cellW + '" height="' + cellH + '" rx="12" fill="' + fillCol + '" stroke="' + borderCol + '" stroke-width="' + strokeW + '"' + dashAttr + '/>';
      cellsSvg += '<text x="' + (x + 7) + '" y="' + (y + 13) + '" fill="#857F77" font-size="9.5" font-family="Cascadia Mono, Consolas, monospace">' + item.cell + '</text>';

      if (item.unit) {
        var u = UNIT_MAP[item.unit];
        cellsSvg += renderUnitGlyph(cx, cy - 2, item.unit);
        cellsSvg += renderRankPips(cx, y + cellH - 19, item.rank, '#F6F4EF');
        cellsSvg += '<text x="' + (x + cellW - 7) + '" y="' + (y + 13) + '" text-anchor="end" fill="#B5AFA6" font-size="9.5" font-weight="600">Р' + item.rank + '</text>';

        if (espOn && layers.dps && item.dps) {
          cellsSvg += '<rect x="' + (cx - 22) + '" y="' + (y + cellH - 14) + '" width="44" height="13" rx="6" fill="#1C1B19" stroke="rgba(107,181,232,0.4)"/>';
          cellsSvg += '<text x="' + cx + '" y="' + (y + cellH - 4.5) + '" text-anchor="middle" fill="#F6F4EF" font-size="8.8" font-family="Cascadia Mono, Consolas, monospace">' + item.dps + '</text>';
        } else {
          cellsSvg += '<text x="' + cx + '" y="' + (y + cellH - 4.5) + '" text-anchor="middle" fill="#B5AFA6" font-size="9">' + escHtml(u.short) + '</text>';
        }

        // Layer 7: Sword stacks / Scrapper ring
        if (espOn && layers.stacks && item.stacks) {
          var isMax = item.stacks >= 10;
          var dotColor = isMax ? '#F59E0B' : '#38BDF8';
          for (var sIdx = 0; sIdx < Math.min(item.stacks, 8); sIdx++) {
            cellsSvg += '<circle cx="' + (x + cellW - 7) + '" cy="' + (y + 22 + sIdx * 5) + '" r="1.7" fill="' + dotColor + '"/>';
          }
          if (isMax) {
            cellsSvg += '<rect x="' + (x + 5) + '" y="' + (y + 18) + '" width="28" height="12" rx="4" fill="#2A2116" stroke="#F59E0B"/>';
            cellsSvg += '<text x="' + (x + 19) + '" y="' + (y + 27) + '" text-anchor="middle" fill="#FDE68A" font-size="7.5" font-weight="700">МАКС</text>';
          }
        }
        if (espOn && layers.stacks && item.scrapperCharge) {
          cellsSvg += '<rect x="' + (x + 5) + '" y="' + (y + 18) + '" width="24" height="13" rx="5" fill="#1C1B19" stroke="#10B981"/>';
          cellsSvg += '<text x="' + (x + 17) + '" y="' + (y + 27.5) + '" text-anchor="middle" fill="#6EE7B7" font-size="8.5" font-weight="700">' + item.scrapperCharge + '/4</text>';
        }
        // Layer 8: Unit shred chip
        if (espOn && layers.shred && item.shred) {
          cellsSvg += '<rect x="' + (x + 5) + '" y="' + (y + 18) + '" width="30" height="13" rx="5" fill="#261F15" stroke="#F59E0B"/>';
          cellsSvg += '<text x="' + (x + 20) + '" y="' + (y + 27.5) + '" text-anchor="middle" fill="#FCD34D" font-size="8" font-weight="700">' + item.shred + '</text>';
        }
      }

      if (isDangerCell) {
        cellsSvg += '<rect x="' + (x + 4) + '" y="' + (y + 17) + '" width="34" height="14" rx="5" fill="#321818" stroke="#EF4444"/>';
        cellsSvg += '<text x="' + (x + 21) + '" y="' + (y + 27) + '" text-anchor="middle" fill="#FCA5A5" font-size="8.5" font-weight="700">УДАР</text>';
      }
    });

    // Layer 1 & 3: ESP Arrows + Future Rank
    var arrowsSvg = '';
    if (espOn && layers.arrows && profile.arrows.length) {
      arrowsSvg += '<defs>';
      ['standard', 'dryad', 'harlequin', 'scrapper', 'shaman', 'dodge'].forEach(function (k) {
        var col = getArrowColor(k);
        arrowsSvg +=
          '<marker id="cc-arr-' + k + '" markerWidth="8" markerHeight="8" refX="6.5" refY="4" orient="auto">' +
            '<polygon points="0,1 7.5,4 0,7" fill="' + col + '"/>' +
          '</marker>';
      });
      arrowsSvg += '</defs>';

      profile.arrows.slice().reverse().forEach(function (arr) {
        var p1 = cellCenter(arr.from);
        var p2 = cellCenter(arr.to);
        var col = getArrowColor(arr.kind);
        var op = arr.primary ? espAlpha : (Number(espAlpha) * 0.48).toFixed(2);
        var sw = arr.primary ? lineW : Math.max(1.5, (lineW * 0.65));
        var dash = arr.primary ? '' : ' stroke-dasharray="5 4"';

        if (arr.primary) {
          arrowsSvg += '<rect x="' + (p1.rx + 2) + '" y="' + (p1.ry + 2) + '" width="' + (cellW - 4) + '" height="' + (cellH - 4) + '" rx="10" fill="none" stroke="' + col + '" stroke-width="2" opacity="' + op + '"/>';
          arrowsSvg += '<rect x="' + (p2.rx + 2) + '" y="' + (p2.ry + 2) + '" width="' + (cellW - 4) + '" height="' + (cellH - 4) + '" rx="10" fill="none" stroke="' + col + '" stroke-width="2" stroke-dasharray="5 4" opacity="' + op + '"/>';
        }

        // Curved cubic/quadratic path so arrow looks editorial and never hides center rank text
        var mx = (p1.x + p2.x) / 2;
        var my = (p1.y + p2.y) / 2 - (p1.row === p2.row ? 18 : 0);
        if (p1.col === p2.col) mx += 16;
        var pathD = 'M ' + p1.x + ' ' + p1.y + ' Q ' + mx + ' ' + my + ' ' + p2.x + ' ' + p2.y;

        arrowsSvg += '<g opacity="' + op + '">';
        arrowsSvg += '<path d="' + pathD + '" fill="none" stroke="#181715" stroke-width="' + (sw + 3) + '" stroke-linecap="round"/>';
        arrowsSvg += '<path d="' + pathD + '" fill="none" stroke="' + col + '" stroke-width="' + sw + '" stroke-linecap="round"' + dash + ' marker-end="url(#cc-arr-' + arr.kind + ')"/>';
        if (arr.primary) {
          arrowsSvg += '<circle r="3.6" fill="#F6F4EF" stroke="#181715" stroke-width="1.4"><animateMotion dur="1.6s" repeatCount="indefinite" path="' + pathD + '"/></circle>';
        }
        arrowsSvg += '</g>';

        if (arr.primary && arr.nextRank && layers.rank && arr.kind !== 'scrapper') {
          arrowsSvg +=
            '<g opacity="' + espAlpha + '">' +
              '<rect x="' + (p2.rx + cellW - 28) + '" y="' + (p2.ry - 6) + '" width="28" height="17" rx="6" fill="#1C1B19" stroke="' + col + '" stroke-width="1.3"/>' +
              '<text x="' + (p2.rx + cellW - 14) + '" y="' + (p2.ry + 6) + '" text-anchor="middle" fill="#F6F4EF" font-size="9.5" font-weight="700" font-family="Cascadia Mono, Consolas, monospace">' + escHtml(arr.nextRank) + '</text>' +
            '</g>';
        }
      });
    }

    // Bottom arena HUD: Mana sphere, Summon +N counter, Spell, Hero
    var bottomY = 342;
    var bottomSvg =
      '<g>' +
        // Mana sphere
        '<rect x="96" y="' + bottomY + '" width="128" height="46" rx="14" fill="#272623" stroke="rgba(255,250,240,0.1)"/>' +
        '<circle cx="120" cy="' + (bottomY + 23) + '" r="12" fill="rgba(94,198,163,0.18)" stroke="var(--cc-accent-text)" stroke-width="1.5"/>' +
        '<text x="120" y="' + (bottomY + 26.5) + '" text-anchor="middle" fill="var(--cc-accent-text)" font-size="10" font-weight="700">М</text>' +
        '<text x="142" y="' + (bottomY + 19) + '" fill="#857F77" font-size="9.5">Мана</text>' +
        '<text x="142" y="' + (bottomY + 34) + '" fill="#F6F4EF" font-size="13.5" font-weight="700" font-family="Cascadia Mono, Consolas, monospace">' + escHtml(profile.mana) + '</text>' +

        // Spell slot
        '<rect x="234" y="' + bottomY + '" width="92" height="46" rx="14" fill="#272623" stroke="rgba(255,250,240,0.1)"/>' +
        '<text x="280" y="' + (bottomY + 19) + '" text-anchor="middle" fill="#857F77" font-size="9.5">Заклинание</text>' +
        '<text x="280" y="' + (bottomY + 34) + '" text-anchor="middle" fill="#F6F4EF" font-size="11.5" font-weight="600">Снежок</text>' +

        // Summon button + Layer 5 (+N)
        '<rect x="336" y="' + bottomY + '" width="128" height="46" rx="14" fill="#2D3833" stroke="rgba(63,155,118,0.5)"/>' +
        '<text x="400" y="' + (bottomY + 19) + '" text-anchor="middle" fill="#F6F4EF" font-size="12" font-weight="700">Призвать</text>' +
        '<text x="400" y="' + (bottomY + 34) + '" text-anchor="middle" fill="#9FDDC3" font-size="10.5" font-family="Cascadia Mono, Consolas, monospace">' + escHtml(profile.summonCost) + ' маны</text>';

    if (espOn && layers.summon && profile.summonCount > 0) {
      bottomSvg +=
        '<rect x="434" y="' + (bottomY - 10) + '" width="36" height="18" rx="9" fill="#1C1B19" stroke="#10B981" stroke-width="1.3"/>' +
        '<text x="452" y="' + (bottomY + 2.5) + '" text-anchor="middle" fill="#6EE7B7" font-size="10" font-weight="700" font-family="Cascadia Mono, Consolas, monospace">+' + profile.summonCount + '</text>';
    }

    // Hero slot
    var heroReady = profile.hero === 'Готов';
    bottomSvg +=
        '<rect x="474" y="' + bottomY + '" width="114" height="46" rx="14" fill="#272623" stroke="' + (heroReady ? 'rgba(94,198,163,0.48)' : 'rgba(255,250,240,0.1)') + '"/>' +
        '<text x="531" y="' + (bottomY + 19) + '" text-anchor="middle" fill="#857F77" font-size="9.5">Герой · Снежинка</text>' +
        '<text x="531" y="' + (bottomY + 34) + '" text-anchor="middle" fill="' + (heroReady ? '#6EE7B7' : '#B5AFA6') + '" font-size="11.5" font-weight="600">' + escHtml(profile.hero) + '</text>' +
      '</g>';

    return (
      '<svg class="cc-arena-svg" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet">' +
        '<rect x="1" y="1" width="' + (W - 2) + '" height="' + (H - 2) + '" rx="16" fill="#242320" stroke="rgba(255,250,240,0.08)"/>' +
        trackSvg +
        chipsSvg +
        bossChipSvg +
        cellsSvg +
        arrowsSvg +
        bottomSvg +
      '</svg>'
    );
  }

  var CSS_TEXT = [
    '.concept-c { --cc-hue: 158; --cc-sat: 48%; --cc-bright: 100%; --cc-bg: #22211F; --cc-surface: #2B2A27; --cc-elevated: #34322E; --cc-hover: #3E3C37; --cc-border: rgba(255, 250, 240, 0.08); --cc-border-strong: rgba(255, 250, 240, 0.15); --cc-text: #F6F4EF; --cc-muted: #B5AFA6; --cc-dim: #857F77; --cc-accent: hsl(var(--cc-hue), var(--cc-sat), 57%); --cc-accent-text: hsl(var(--cc-hue), calc(var(--cc-sat) + 8%), 67%); --cc-accent-soft: hsla(var(--cc-hue), var(--cc-sat), 57%, 0.14); --cc-accent-border: hsla(var(--cc-hue), var(--cc-sat), 57%, 0.38); --cc-accent-fg: #181715; --cc-start: #3F9B76; --cc-pause: #D9A148; --cc-stop: #D95B57; --cc-coral: #E86A5B; width: 100%; height: 100%; background: var(--cc-bg); color: var(--cc-text); font-family: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif; font-size: 13px; line-height: 1.45; display: flex; flex-direction: column; overflow: hidden; position: relative; }',
    '.concept-c, .concept-c * { box-sizing: border-box; }',
    '.concept-c.cc-bg-poster { background-image: radial-gradient(circle at 20% 20%, rgba(94, 198, 163, 0.09), transparent 45%), radial-gradient(circle at 80% 80%, rgba(232, 106, 91, 0.07), transparent 45%); }',
    '.concept-c.cc-density-compact { font-size: 12.2px; }',
    '.concept-c ::-webkit-scrollbar { width: 6px; height: 6px; }',
    '.concept-c ::-webkit-scrollbar-thumb { background: rgba(255, 250, 240, 0.16); border-radius: 999px; }',
    '.concept-c ::-webkit-scrollbar-track { background: transparent; }',

    /* Top spatial header */
    '.concept-c .cc-topbar { height: 50px; padding: 0 18px; display: flex; align-items: center; justify-content: space-between; gap: 12px; border-bottom: 1px solid var(--cc-border); flex-shrink: 0; position: relative; z-index: 30; }',
    '.concept-c.cc-short .cc-topbar { height: 42px; padding: 0 14px; }',
    '.concept-c .cc-brand-group { display: flex; align-items: center; gap: 10px; min-width: 0; }',
    '.concept-c .cc-brand-mark { width: 26px; height: 26px; border-radius: 9px; background: var(--cc-accent-soft); border: 1px solid var(--cc-accent-border); color: var(--cc-accent-text); display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }',
    '.concept-c .cc-brand-title { font-size: 13.5px; font-weight: 600; letter-spacing: -0.01em; white-space: nowrap; }',
    '.concept-c .cc-status-chip { display: inline-flex; align-items: center; gap: 7px; padding: 5px 11px; border-radius: 999px; background: var(--cc-surface); border: 1px solid var(--cc-border); color: var(--cc-muted); font-size: 12px; cursor: pointer; white-space: nowrap; transition: background 0.15s, border-color 0.15s; }',
    '.concept-c .cc-status-chip:hover { background: var(--cc-elevated); border-color: var(--cc-border-strong); color: var(--cc-text); }',
    '.concept-c .cc-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }',
    '.concept-c .cc-dot-live { background: var(--cc-start); }',
    '.concept-c .cc-dot-idle { background: var(--cc-dim); }',
    '.concept-c .cc-dot-auto { background: var(--cc-stop); }',
    '.concept-c .cc-dot-danger { background: var(--cc-stop); }',

    /* Dual mode pill switcher */
    '.concept-c .cc-mode-switch { display: inline-flex; align-items: center; background: var(--cc-surface); border: 1px solid var(--cc-border); border-radius: 999px; padding: 3px; gap: 3px; flex-shrink: 0; }',
    '.concept-c .cc-mode-btn { border: none; background: transparent; color: var(--cc-muted); font-family: inherit; font-size: 12.5px; font-weight: 600; padding: 5px 14px; border-radius: 999px; cursor: pointer; white-space: nowrap; transition: background 0.15s, color 0.15s; }',
    '.concept-c .cc-mode-btn:hover { color: var(--cc-text); }',
    '.concept-c .cc-mode-btn.is-active { background: var(--cc-elevated); color: var(--cc-text); border: 1px solid var(--cc-border-strong); padding: 4px 13px; }',

    '.concept-c .cc-top-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }',
    '.concept-c .cc-pill-btn { display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 11px; border-radius: 999px; background: var(--cc-surface); border: 1px solid var(--cc-border); color: var(--cc-muted); font-family: inherit; font-size: 12px; font-weight: 500; cursor: pointer; white-space: nowrap; }',
    '.concept-c .cc-pill-btn:hover { background: var(--cc-elevated); color: var(--cc-text); border-color: var(--cc-border-strong); }',
    '.concept-c .cc-pill-btn.is-on { background: var(--cc-accent-soft); border-color: var(--cc-accent-border); color: var(--cc-accent-text); }',

    /* Battle mode */
    '.concept-c .cc-battle-workspace { flex: 1; min-height: 0; padding: 14px 18px 14px; display: flex; flex-direction: column; gap: 12px; overflow: hidden; }',
    '.concept-c.cc-short .cc-battle-workspace { padding: 10px 14px 10px; gap: 8px; }',
    '.concept-c .cc-battle-main { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(305px, 1fr); gap: 16px; align-items: stretch; }',
    '.concept-c.cc-narrow .cc-battle-main { grid-template-columns: minmax(0, 1.55fr) minmax(278px, 1fr); gap: 12px; }',

    '.concept-c .cc-arena-card { background: var(--cc-surface); border: 1px solid var(--cc-border); border-radius: 18px; padding: 12px; display: flex; flex-direction: column; min-height: 0; position: relative; overflow: hidden; }',
    '.concept-c.cc-short .cc-arena-card { padding: 8px; border-radius: 15px; }',
    '.concept-c .cc-arena-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; padding: 0 4px; flex-shrink: 0; }',
    '.concept-c .cc-arena-title { font-size: 12.5px; font-weight: 600; color: var(--cc-muted); display: flex; align-items: center; gap: 8px; }',
    '.concept-c .cc-arena-controls { display: flex; align-items: center; gap: 6px; }',
    '.concept-c .cc-arena-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; position: relative; }',
    '.concept-c .cc-arena-svg { width: 100%; height: 100%; max-height: 100%; display: block; }',
    '.concept-c .cc-alert-strip { position: absolute; top: 10px; left: 50%; transform: translateX(-50%); z-index: 5; display: inline-flex; align-items: center; gap: 8px; padding: 6px 14px; border-radius: 999px; background: #2D201F; border: 1px solid var(--cc-stop); color: #FAD4D0; font-size: 12px; font-weight: 600; white-space: nowrap; }',

    /* Single AI Decision Card */
    '.concept-c .cc-ai-card { background: var(--cc-surface); border: 1px solid var(--cc-border); border-radius: 18px; padding: 18px; display: flex; flex-direction: column; justify-content: space-between; gap: 12px; min-height: 0; overflow-y: auto; }',
    '.concept-c.cc-short .cc-ai-card { padding: 13px 14px; gap: 8px; border-radius: 15px; }',
    '.concept-c .cc-ai-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }',
    '.concept-c .cc-eyebrow { font-size: 11.5px; font-weight: 600; color: var(--cc-muted); letter-spacing: 0.01em; }',
    '.concept-c .cc-conf-badge { font-size: 11.5px; font-weight: 600; padding: 3px 9px; border-radius: 999px; background: var(--cc-accent-soft); border: 1px solid var(--cc-accent-border); color: var(--cc-accent-text); font-family: "Cascadia Mono", Consolas, monospace; white-space: nowrap; }',
    '.concept-c .cc-move-box { background: var(--cc-elevated); border: 1px solid var(--cc-border-strong); border-radius: 14px; padding: 14px; }',
    '.concept-c.cc-short .cc-move-box { padding: 10px 12px; }',
    '.concept-c .cc-move-type { display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; font-weight: 600; margin-bottom: 6px; }',
    '.concept-c .cc-move-main-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }',
    '.concept-c .cc-move-title { font-size: 19px; font-weight: 700; letter-spacing: -0.02em; color: var(--cc-text); }',
    '.concept-c.cc-short .cc-move-title { font-size: 16.5px; }',
    '.concept-c .cc-rank-chip { padding: 3px 9px; border-radius: 8px; background: var(--cc-surface); border: 1px solid var(--cc-accent-border); color: var(--cc-accent-text); font-family: "Cascadia Mono", Consolas, monospace; font-size: 12.5px; font-weight: 700; flex-shrink: 0; }',
    '.concept-c .cc-move-sub { margin-top: 4px; font-size: 12px; color: var(--cc-muted); }',

    '.concept-c .cc-section-label { font-size: 11.5px; font-weight: 600; color: var(--cc-dim); margin-bottom: 5px; }',
    '.concept-c .cc-reason-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 5px; }',
    '.concept-c .cc-reason-list li { font-size: 12px; color: var(--cc-text); padding-left: 14px; position: relative; }',
    '.concept-c .cc-reason-list li::before { content: ""; position: absolute; left: 0; top: 7px; width: 6px; height: 6px; border-radius: 50%; background: var(--cc-accent-text); }',

    '.concept-c .cc-alt-list { display: flex; flex-direction: column; gap: 5px; }',
    '.concept-c .cc-alt-item { display: flex; align-items: center; gap: 8px; padding: 7px 10px; border-radius: 10px; background: rgba(255,250,240,0.03); border: 1px solid var(--cc-border); font-size: 12px; color: var(--cc-muted); cursor: pointer; text-align: left; font-family: inherit; }',
    '.concept-c .cc-alt-item:hover { background: var(--cc-elevated); color: var(--cc-text); }',
    '.concept-c .cc-alt-num { font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px; color: var(--cc-dim); }',

    '.concept-c .cc-player-eval { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 11px; border-radius: 10px; background: #262522; border: 1px solid var(--cc-border); font-size: 11.5px; }',
    '.concept-c .cc-summary-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 10px; padding-top: 10px; border-top: 1px solid var(--cc-border); }',
    '.concept-c.cc-short .cc-summary-grid { padding-top: 8px; gap: 4px 8px; }',
    '.concept-c .cc-sum-item { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; font-size: 11.5px; min-width: 0; }',
    '.concept-c .cc-sum-k { color: var(--cc-dim); white-space: nowrap; }',
    '.concept-c .cc-sum-v { color: var(--cc-text); font-weight: 600; font-family: "Cascadia Mono", Consolas, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }',

    /* Floating Action Capsule */
    '.concept-c .cc-capsule-wrap { display: flex; justify-content: center; flex-shrink: 0; position: relative; z-index: 25; }',
    '.concept-c .cc-capsule { background: var(--cc-surface); border: 1px solid var(--cc-border-strong); border-radius: 999px; padding: 6px 10px; display: inline-flex; align-items: center; gap: 6px; box-shadow: 0 10px 26px rgba(0, 0, 0, 0.28); max-width: 100%; }',
    '.concept-c.cc-narrow .cc-capsule { padding: 5px 8px; gap: 4px; }',
    '.concept-c .cc-cap-sep { width: 1px; height: 22px; background: var(--cc-border-strong); margin: 0 2px; flex-shrink: 0; }',
    '.concept-c .cc-cap-btn { display: inline-flex; align-items: center; gap: 5px; height: 32px; padding: 0 11px; border-radius: 999px; border: 1px solid transparent; background: transparent; color: var(--cc-text); font-family: inherit; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }',
    '.concept-c.cc-narrow .cc-cap-btn { height: 29px; padding: 0 7px; font-size: 11px; gap: 4px; }',
    '.concept-c .cc-cap-btn:hover { background: var(--cc-elevated); }',
    '.concept-c .cc-cap-start { background: var(--cc-start); color: #F6F4EF; }',
    '.concept-c .cc-cap-start:hover { background: #378A68; }',
    '.concept-c .cc-cap-pause { background: rgba(217,161,72,0.18); border-color: rgba(217,161,72,0.45); color: #F3CB82; }',
    '.concept-c .cc-cap-stop { background: rgba(217,91,87,0.18); border-color: rgba(217,91,87,0.45); color: #F7ABA8; }',
    '.concept-c .cc-cap-action { background: var(--cc-elevated); border-color: var(--cc-border); }',
    '.concept-c .cc-cap-action:hover { background: var(--cc-hover); border-color: var(--cc-border-strong); }',
    '.concept-c .cc-cap-toggle { color: var(--cc-muted); border-color: var(--cc-border); }',
    '.concept-c .cc-cap-toggle.is-on { background: var(--cc-accent-soft); border-color: var(--cc-accent-border); color: var(--cc-accent-text); }',
    '.concept-c .cc-cap-toggle.is-danger-on { background: rgba(217,91,87,0.22); border-color: var(--cc-stop); color: #FCA5A5; }',

    /* Popovers */
    '.concept-c .cc-popover { position: absolute; background: var(--cc-surface); border: 1px solid var(--cc-border-strong); border-radius: 16px; padding: 14px; box-shadow: 0 14px 36px rgba(0, 0, 0, 0.42); z-index: 60; width: 320px; max-width: calc(100vw - 32px); }',
    '.concept-c .cc-popover-bottom { bottom: 48px; }',
    '.concept-c .cc-popover-top { top: 46px; }',
    '.concept-c .cc-pop-title { font-size: 13px; font-weight: 700; margin-bottom: 10px; display: flex; align-items: center; justify-content: space-between; }',
    '.concept-c .cc-pop-opt-list { display: flex; flex-direction: column; gap: 5px; }',
    '.concept-c .cc-pop-opt { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 10px; border-radius: 10px; background: var(--cc-elevated); border: 1px solid var(--cc-border); color: var(--cc-text); font-family: inherit; font-size: 12px; cursor: pointer; text-align: left; }',
    '.concept-c .cc-pop-opt:hover { background: var(--cc-hover); }',
    '.concept-c .cc-pop-opt.is-selected { border-color: var(--cc-accent-border); background: var(--cc-accent-soft); color: var(--cc-accent-text); }',

    /* Studio Mode */
    '.concept-c .cc-studio-workspace { flex: 1; min-height: 0; display: flex; flex-direction: column; padding: 14px 20px 16px; gap: 14px; overflow: hidden; }',
    '.concept-c.cc-short .cc-studio-workspace { padding: 10px 14px 12px; gap: 10px; }',
    '.concept-c .cc-studio-nav { display: flex; align-items: center; gap: 8px; flex-shrink: 0; overflow-x: auto; padding-bottom: 2px; }',
    '.concept-c .cc-studio-pill { display: inline-flex; align-items: center; gap: 7px; padding: 8px 15px; border-radius: 999px; background: var(--cc-surface); border: 1px solid var(--cc-border); color: var(--cc-muted); font-family: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer; white-space: nowrap; }',
    '.concept-c.cc-narrow .cc-studio-pill { padding: 7px 12px; font-size: 12px; }',
    '.concept-c .cc-studio-pill:hover { background: var(--cc-elevated); color: var(--cc-text); }',
    '.concept-c .cc-studio-pill.is-active { background: var(--cc-accent-soft); border-color: var(--cc-accent-border); color: var(--cc-accent-text); }',

    '.concept-c .cc-studio-body { flex: 1; min-height: 0; overflow-y: auto; padding-right: 4px; }',
    '.concept-c .cc-grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; align-items: start; }',
    '.concept-c .cc-grid-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }',
    '.concept-c.cc-narrow .cc-grid-2 { gap: 10px; }',
    '.concept-c .cc-card { background: var(--cc-surface); border: 1px solid var(--cc-border); border-radius: 16px; padding: 16px; }',
    '.concept-c.cc-short .cc-card { padding: 13px; border-radius: 14px; }',
    '.concept-c .cc-card-title { font-size: 14px; font-weight: 700; margin: 0 0 4px 0; }',
    '.concept-c .cc-card-sub { font-size: 12px; color: var(--cc-muted); margin: 0 0 12px 0; }',

    '.concept-c .cc-btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 7px 13px; border-radius: 11px; border: 1px solid var(--cc-border-strong); background: var(--cc-elevated); color: var(--cc-text); font-family: inherit; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }',
    '.concept-c .cc-btn:hover { background: var(--cc-hover); }',
    '.concept-c .cc-btn-accent { background: var(--cc-accent); color: var(--cc-accent-fg); border-color: transparent; }',
    '.concept-c .cc-btn-accent:hover { filter: brightness(1.06); }',
    '.concept-c .cc-btn-start { background: var(--cc-start); color: #F6F4EF; border-color: transparent; }',
    '.concept-c .cc-btn-danger { background: rgba(217,91,87,0.18); color: #FCA5A5; border-color: rgba(217,91,87,0.45); }',

    '.concept-c .cc-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--cc-border); }',
    '.concept-c .cc-row:last-child { border-bottom: none; padding-bottom: 0; }',
    '.concept-c .cc-kv { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 5px 0; font-size: 12px; }',
    '.concept-c .cc-kv-k { color: var(--cc-muted); }',
    '.concept-c .cc-kv-v { font-family: "Cascadia Mono", Consolas, monospace; font-weight: 600; }',

    /* Toggle Switch */
    '.concept-c .cc-switch { width: 38px; height: 22px; border-radius: 999px; background: var(--cc-elevated); border: 1px solid var(--cc-border-strong); position: relative; cursor: pointer; flex-shrink: 0; padding: 0; }',
    '.concept-c .cc-switch::after { content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: var(--cc-muted); transition: transform 0.16s, background 0.16s; }',
    '.concept-c .cc-switch.is-on { background: var(--cc-accent-soft); border-color: var(--cc-accent-border); }',
    '.concept-c .cc-switch.is-on::after { transform: translateX(16px); background: var(--cc-accent-text); }',

    /* Inputs & Tables */
    '.concept-c .cc-input, .concept-c .cc-select { width: 100%; height: 34px; padding: 0 11px; border-radius: 10px; background: var(--cc-elevated); border: 1px solid var(--cc-border-strong); color: var(--cc-text); font-family: inherit; font-size: 12px; outline: none; }',
    '.concept-c .cc-input:focus, .concept-c .cc-select:focus { border-color: var(--cc-accent-text); }',
    '.concept-c .cc-table { width: 100%; border-collapse: collapse; font-size: 12px; }',
    '.concept-c .cc-table th { text-align: left; font-weight: 600; color: var(--cc-dim); padding: 7px 8px; border-bottom: 1px solid var(--cc-border-strong); }',
    '.concept-c .cc-table td { padding: 7px 8px; border-bottom: 1px solid var(--cc-border); }',
    '.concept-c .cc-table tr.cc-clickable { cursor: pointer; }',
    '.concept-c .cc-table tr.cc-clickable:hover td { background: var(--cc-elevated); }',

    /* Floating Mini-HUD */
    '.concept-c .cc-floating-minihud { position: absolute; top: 60px; right: 22px; z-index: 50; display: inline-flex; align-items: center; gap: 10px; padding: 7px 12px; border-radius: 999px; background: #1E1D1B; border: 1px solid var(--cc-border-strong); box-shadow: 0 10px 24px rgba(0, 0, 0, 0.4); font-size: 11.5px; white-space: nowrap; }',
    '.concept-c .cc-mono { font-family: "Cascadia Mono", Consolas, monospace; }',

    /* Modal for manual cell labeling */
    '.concept-c .cc-modal-scrim { position: absolute; inset: 0; background: rgba(18, 17, 15, 0.72); z-index: 80; display: flex; align-items: center; justify-content: center; padding: 16px; }',
    '.concept-c .cc-modal { width: 380px; max-width: 100%; background: var(--cc-surface); border: 1px solid var(--cc-border-strong); border-radius: 18px; padding: 18px; box-shadow: 0 18px 48px rgba(0, 0, 0, 0.5); }',
    '.concept-c .cc-badge { display: inline-flex; align-items: center; gap: 5px; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; background: var(--cc-elevated); border: 1px solid var(--cc-border); color: var(--cc-muted); }'
  ].join('\n');

  window.CONCEPTS.C = {
    id: 'C',
    label: 'Концепт C',
    title: 'Воздушный фокус-компаньон',
    defaultHue: 158,
    css: CSS_TEXT,

    mount: function (rootEl, api) {
      var safeApi = api || {};
      var toastFn = typeof safeApi.toast === 'function' ? safeApi.toast : function () {};

      var store = {
        state: safeApi.state || 'live',
        hue: typeof safeApi.hue === 'number' ? safeApi.hue : 158,
        sat: 48,
        bright: 100,
        scale: 100,
        density: 'normal',
        bgPoster: false,
        mode: 'battle', // 'battle' | 'studio'
        studioTab: 'farm', // 'farm' | 'matches' | 'tools' | 'esp' | 'minihud' | 'settings'
        settingsSubTab: 'appearance', // 'appearance' | 'hotkeys' | 'capture' | 'other'
        openPopover: null, // null | 'pipeline' | 'params' | 'tools' | 'espLayers'
        espEnabled: true,
        espLayers: {
          arrows: true,
          keystone: true,
          rank: true,
          dps: true,
          summon: true,
          dodge: true,
          stacks: true,
          shred: true
        },
        espLineWidth: 3,
        espOpacity: 85,
        deck: 'cultist',
        mergeMode: 'button',
        toggles: {
          autoSummon: false,
          autoHero: true,
          autoSpell: false
        },
        visibleButtons: {
          autoSummon: true,
          autoHero: true,
          autoSpell: true,
          summonBtn: true
        },
        miniHudVisible: false,
        miniHudCompact: false,
        farmMode: 'Кооп: Глава 6',
        farmLimitInfinite: true,
        farmLimitCount: 20,
        farmRunning: false,
        farmCompleted: 4,
        selectedReplayId: 104,
        replayFrame: 18,
        selectedCalibProfile: '1920×1080',
        boundWindow: 'WinRR.exe',
        boardSource: 'Память игры (WinRR.exe)',
        captureMethod: 'Авто (рекомендуется)',
        disableDxgiVideo: false,
        classifier: 'UnitCNN (быстрая)',
        hotkeys: {
          autopilot: 'F9',
          merge: 'F8',
          summon: 'F7',
          panic: 'F10',
          esp: 'F6'
        },
        tgToken: '719402:AAH-demo-token-hidden',
        tgTokenVisible: false,
        tgChatId: '48291034',
        tgProxy: '',
        tgNotifyMatch: true,
        tgSmartAlerts: true,
        tgCheckResult: 'Не проверялось',
        replayBuffer: true,
        replayFullRes: false,
        autolabelIdx: 0,
        autolabelAccepted: 12,
        autolabelRejected: 2,
        autolabelLowQual: false,
        scannerDone: false,
        scannerFiles: 2100,
        scannerAssets: 3842,
        scannerUnits: 68,
        scannerHeroes: 14,
        modelTrainedMatches: 42,
        modelTrainedMoves: 1860,
        modelAccuracy: '89.4',
        boardRows: LIVE_BOARD.map(function (r) { return Object.assign({}, r); }),
        labelingCell: null,
        labelingUnitChoice: 'Культист',
        selectedThemePreset: 'stone'
      };

      rootEl.innerHTML = '';
      var host = document.createElement('div');
      host.className = 'concept-c';
      rootEl.appendChild(host);

      var farmTimer = null;

      function applyVisualVars() {
        host.style.setProperty('--cc-hue', String(store.hue));
        host.style.setProperty('--cc-sat', store.sat + '%');
        var bgL = Math.round(12.5 * (store.bright / 100));
        var surfL = Math.round(16 * (store.bright / 100));
        var elevL = Math.round(19.5 * (store.bright / 100));
        host.style.setProperty('--cc-bg', 'hsl(35, 6%, ' + Math.max(8, Math.min(20, bgL)) + '%)');
        host.style.setProperty('--cc-surface', 'hsl(38, 6%, ' + Math.max(11, Math.min(24, surfL)) + '%)');
        host.style.setProperty('--cc-elevated', 'hsl(38, 6%, ' + Math.max(14, Math.min(28, elevL)) + '%)');
        host.style.fontSize = ((13 * store.scale) / 100).toFixed(1) + 'px';
        host.classList.toggle('cc-bg-poster', !!store.bgPoster);
        host.classList.toggle('cc-density-compact', store.density === 'compact');
      }

      function updateResponsiveFlags() {
        var rect = host.getBoundingClientRect();
        host.classList.toggle('cc-narrow', rect.width > 0 && rect.width < 1080);
        host.classList.toggle('cc-short', rect.height > 0 && rect.height < 670);
      }

      var resizeObs = null;
      if (typeof ResizeObserver !== 'undefined') {
        resizeObs = new ResizeObserver(updateResponsiveFlags);
        resizeObs.observe(host);
      }

      function renderSwitch(action, isOn, extraAttr) {
        return '<button type="button" class="cc-switch ' + (isOn ? 'is-on' : '') + '" data-action="' + action + '" ' + (extraAttr || '') + ' aria-pressed="' + isOn + '"></button>';
      }

      function renderTopbar(profile) {
        var dotCls = profile.key === 'idle' ? 'cc-dot-idle' : (profile.key === 'autopilot' || profile.key === 'danger' ? 'cc-dot-danger' : 'cc-dot-live');
        var activeLayersCount = ESP_LAYER_DEFS.filter(function (l) { return !!store.espLayers[l.key]; }).length;
        return (
          '<header class="cc-topbar">' +
            '<div class="cc-brand-group">' +
              '<span class="cc-brand-mark">' + renderIcon('sparkles', 15) + '</span>' +
              '<span class="cc-brand-title">Rush Royale · Фокус</span>' +
              '<button type="button" class="cc-status-chip" data-action="toggle-popover" data-pop="pipeline">' +
                '<span class="cc-dot ' + dotCls + '"></span>' +
                '<span>' + escHtml(profile.statusText) + '</span>' +
                renderIcon('chevronDown', 13) +
              '</button>' +
            '</div>' +

            '<div class="cc-mode-switch" role="tablist" aria-label="Режим интерфейса">' +
              '<button type="button" class="cc-mode-btn ' + (store.mode === 'battle' ? 'is-active' : '') + '" data-action="set-mode" data-mode="battle">Режим боя</button>' +
              '<button type="button" class="cc-mode-btn ' + (store.mode === 'studio' ? 'is-active' : '') + '" data-action="set-mode" data-mode="studio">Режим студии</button>' +
            '</div>' +

            '<div class="cc-top-actions">' +
              '<button type="button" class="cc-pill-btn ' + (store.espEnabled ? 'is-on' : '') + '" data-action="toggle-esp">' +
                renderIcon('shield', 14) +
                '<span>ESP ' + (store.espEnabled ? activeLayersCount + '/8' : 'выкл') + '</span>' +
              '</button>' +
              '<button type="button" class="cc-pill-btn ' + (store.miniHudVisible ? 'is-on' : '') + '" data-action="toggle-minihud">' +
                renderIcon('hud', 14) +
                '<span>Мини-HUD</span>' +
              '</button>' +
              '<button type="button" class="cc-pill-btn" data-action="open-studio-settings" title="Открыть настройки">' +
                renderIcon('sliders', 14) +
              '</button>' +
            '</div>' +
            (store.openPopover === 'pipeline' ? renderPipelinePopover(profile) : '') +
          '</header>'
        );
      }

      function renderPipelinePopover(profile) {
        var stages = [
          { name: 'Окно игры', ok: profile.key !== 'idle', val: profile.key === 'idle' ? 'Не выбрано' : store.boundWindow },
          { name: 'Захват кадра', ok: profile.key !== 'idle', val: profile.key === 'idle' ? 'Ожидание' : '60 FPS · DXGI' },
          { name: 'Калибровка 3×5', ok: true, val: store.selectedCalibProfile },
          { name: 'Распознавание поля', ok: profile.key !== 'idle', val: profile.key === 'idle' ? 'Пауза' : 'Память · 97%' },
          { name: 'Обучение и запись', ok: profile.key !== 'idle', val: profile.key === 'idle' ? 'Ожидание' : 'Запись в БД' },
          { name: 'Советник ИИ', ok: profile.key !== 'idle', val: profile.key === 'idle' ? 'Готов к бою' : 'Активен' }
        ];
        var rows = stages.map(function (st) {
          return (
            '<div class="cc-kv">' +
              '<span class="cc-kv-k"><span class="cc-dot ' + (st.ok ? 'cc-dot-live' : 'cc-dot-idle') + '" style="display:inline-block;margin-right:6px;"></span>' + escHtml(st.name) + '</span>' +
              '<span class="cc-kv-v">' + escHtml(st.val) + '</span>' +
            '</div>'
          );
        }).join('');
        return (
          '<div class="cc-popover cc-popover-top" style="left:18px;">' +
            '<div class="cc-pop-title"><span>Пайплайн захвата (' + profile.pipelineActive + '/6)</span><button type="button" class="cc-btn" style="padding:3px 8px;" data-action="goto-studio-tab" data-tab="tools">Выбрать окно</button></div>' +
            rows +
          '</div>'
        );
      }

      function renderBattleMode(profile) {
        var deckObj = ARCHETYPES.filter(function (d) { return d.id === store.deck; })[0] || ARCHETYPES[0];
        var mergeObj = MERGE_MODES.filter(function (m) { return m.id === store.mergeMode; })[0] || MERGE_MODES[0];
        var moveCol = profile.moveTypeColor || 'var(--cc-accent-text)';
        var alertHtml = '';
        if (profile.key === 'autopilot') {
          alertHtml = '<div class="cc-alert-strip"><span class="cc-dot cc-dot-auto"></span>Авто-пилот активен [F9] · Esc / F10 — экстренный стоп</div>';
        } else if (profile.key === 'danger') {
          alertHtml = '<div class="cc-alert-strip"><span class="cc-dot cc-dot-danger"></span>Высокая угроза ' + escHtml(profile.danger) + ' — прицел босса на ' + escHtml(profile.dangerCell) + '</div>';
        }

        var espPop = '';
        if (store.openPopover === 'espLayers') {
          espPop =
            '<div class="cc-popover cc-popover-top" style="right:12px;width:300px;">' +
              '<div class="cc-pop-title"><span>Слои ESP-оверлея</span><button type="button" class="cc-btn" style="padding:3px 8px;" data-action="goto-studio-tab" data-tab="esp">Настроить</button></div>' +
              ESP_LAYER_DEFS.map(function (l) {
                return '<div class="cc-row" style="padding:5px 0;"><span style="font-size:12px;">' + escHtml(l.title) + '</span>' + renderSwitch('toggle-esp-layer', !!store.espLayers[l.key], 'data-layer="' + l.key + '"') + '</div>';
              }).join('') +
            '</div>';
        }

        return (
          '<main class="cc-battle-workspace">' +
            '<div class="cc-battle-main">' +
              '<section class="cc-arena-card">' +
                '<div class="cc-arena-head">' +
                  '<div class="cc-arena-title">' +
                    '<span>Арена Rush Royale · 3×5</span>' +
                    '<span class="cc-badge">' + escHtml(deckObj.label) + '</span>' +
                    '<span class="cc-badge">' + escHtml(profile.bossName) + '</span>' +
                  '</div>' +
                  '<div class="cc-arena-controls">' +
                    '<button type="button" class="cc-pill-btn ' + (store.espEnabled ? 'is-on' : '') + '" data-action="toggle-popover" data-pop="espLayers">' +
                      renderIcon('layers', 13) +
                      '<span>Слои ESP</span>' +
                    '</button>' +
                    (profile.key === 'idle' ? '<button type="button" class="cc-pill-btn is-on" data-action="goto-studio-tab" data-tab="tools">' + renderIcon('window', 13) + '<span>Выбрать окно</span></button>' : '') +
                  '</div>' +
                '</div>' +
                espPop +
                '<div class="cc-arena-stage">' +
                  alertHtml +
                  renderArenaSVG(store, profile, false) +
                '</div>' +
              '</section>' +

              '<aside class="cc-ai-card" aria-label="Карточка решения ИИ">' +
                '<div>' +
                  '<div class="cc-ai-top">' +
                    '<span class="cc-eyebrow">Карточка решения ИИ</span>' +
                    '<span class="cc-conf-badge">' + escHtml(profile.confidence) + ' · ' + escHtml(profile.confidenceStatus) + '</span>' +
                  '</div>' +
                  '<div class="cc-move-box" style="margin-top:10px;">' +
                    '<div class="cc-move-type" style="color:' + moveCol + ';">' +
                      renderIcon('target', 13) +
                      '<span>' + escHtml(profile.moveType) + '</span>' +
                    '</div>' +
                    '<div class="cc-move-main-row">' +
                      '<div class="cc-move-title">' + escHtml(profile.bestMove) + '</div>' +
                      (profile.futureRank ? '<span class="cc-rank-chip">' + escHtml(profile.futureRank) + '</span>' : '') +
                    '</div>' +
                    '<div class="cc-move-sub">' + escHtml(profile.bestSub) + '</div>' +
                  '</div>' +
                '</div>' +

                '<div>' +
                  '<div class="cc-section-label">Почему этот ход</div>' +
                  '<ul class="cc-reason-list">' +
                    profile.reasons.map(function (r) { return '<li>' + escHtml(r) + '</li>'; }).join('') +
                  '</ul>' +
                '</div>' +

                '<div>' +
                  '<div class="cc-section-label">Альтернативы</div>' +
                  '<div class="cc-alt-list">' +
                    profile.alternatives.map(function (alt, i) {
                      return '<button type="button" class="cc-alt-item" data-action="toast-msg" data-msg="Выбрана альтернатива: ' + escHtml(alt) + '"><span class="cc-alt-num">0' + (i + 2) + '</span><span>' + escHtml(alt) + '</span></button>';
                    }).join('') +
                  '</div>' +
                '</div>' +

                '<div class="cc-player-eval">' +
                  '<span style="color:var(--cc-muted);">' + escHtml(profile.playerMove) + '</span>' +
                  '<span class="cc-mono" style="color:var(--cc-text);font-weight:600;">ИИ: ' + escHtml(profile.playerMatch) + ' · ' + escHtml(profile.playerDiff) + '</span>' +
                '</div>' +

                '<div class="cc-summary-grid">' +
                  '<div class="cc-sum-item"><span class="cc-sum-k">Волна</span><span class="cc-sum-v">' + escHtml(profile.wave) + ' · ' + escHtml(profile.timer) + '</span></div>' +
                  '<div class="cc-sum-item"><span class="cc-sum-k">Мана</span><span class="cc-sum-v">' + escHtml(profile.mana) + '</span></div>' +
                  '<div class="cc-sum-item"><span class="cc-sum-k">Поле</span><span class="cc-sum-v">' + escHtml(profile.boardCount) + '</span></div>' +
                  '<div class="cc-sum-item"><span class="cc-sum-k">Угроза</span><span class="cc-sum-v" style="color:' + (profile.dangerNum >= 70 ? '#FCA5A5' : 'var(--cc-text)') + ';">' + escHtml(profile.danger) + '</span></div>' +
                  '<div class="cc-sum-item"><span class="cc-sum-k">DPS</span><span class="cc-sum-v">' + escHtml(profile.dps) + '</span></div>' +
                  '<div class="cc-sum-item"><span class="cc-sum-k">Герой</span><span class="cc-sum-v">' + escHtml(profile.hero) + '</span></div>' +
                  '<div class="cc-sum-item" style="grid-column:1 / -1;"><span class="cc-sum-k">Соперник</span><span class="cc-sum-v">' + escHtml(profile.opponent) + ' · Слияние: ' + escHtml(mergeObj.label) + '</span></div>' +
                '</div>' +
              '</aside>' +
            '</div>' +

            renderFloatingCapsule(profile, deckObj, mergeObj) +
          '</main>'
        );
      }

      function renderFloatingCapsule(profile, deckObj, mergeObj) {
        var isAutopilot = profile.key === 'autopilot' || store.mergeMode === 'auto';
        var popHtml = '';

        if (store.openPopover === 'params') {
          popHtml =
            '<div class="cc-popover cc-popover-bottom" style="width:360px;">' +
              '<div class="cc-pop-title"><span>Режим слияния, колода и авто-фарм</span><button type="button" class="cc-pill-btn" style="height:24px;padding:0 8px;" data-action="close-popover">Закрыть</button></div>' +
              '<div class="cc-section-label">Режим слияния</div>' +
              '<div class="cc-pop-opt-list" style="margin-bottom:10px;">' +
                MERGE_MODES.map(function (m) {
                  return '<button type="button" class="cc-pop-opt ' + (store.mergeMode === m.id ? 'is-selected' : '') + '" data-action="set-merge-mode" data-val="' + m.id + '"><span>' + escHtml(m.label) + '</span>' + (store.mergeMode === m.id ? renderIcon('check', 13) : '') + '</button>';
                }).join('') +
              '</div>' +
              '<div class="cc-section-label">Архетип колоды</div>' +
              '<select class="cc-select" data-action="change-deck" style="margin-bottom:10px;">' +
                ARCHETYPES.map(function (a) {
                  return '<option value="' + a.id + '" ' + (store.deck === a.id ? 'selected' : '') + '>' + escHtml(a.label) + '</option>';
                }).join('') +
              '</select>' +
              '<div class="cc-row" style="padding:6px 0 0;border-top:1px solid var(--cc-border);border-bottom:none;">' +
                '<div><div style="font-size:12px;font-weight:600;">Авто-фарм (' + escHtml(store.farmMode) + ')</div><div style="font-size:11px;color:var(--cc-dim);">Лимит: ' + (store.farmLimitInfinite ? '∞ (без лимита)' : store.farmLimitCount + ' боёв') + '</div></div>' +
                '<button type="button" class="cc-btn ' + (store.farmRunning ? 'cc-btn-danger' : 'cc-btn-start') + '" data-action="toggle-farm">' + (store.farmRunning ? 'Стоп фарма' : 'Запустить') + '</button>' +
              '</div>' +
            '</div>';
        } else if (store.openPopover === 'tools') {
          popHtml =
            '<div class="cc-popover cc-popover-bottom" style="right:0;width:270px;">' +
              '<div class="cc-pop-title"><span>Быстрые инструменты</span><button type="button" class="cc-pill-btn" style="height:24px;padding:0 8px;" data-action="close-popover">Закрыть</button></div>' +
              '<div class="cc-pop-opt-list">' +
                '<button type="button" class="cc-pop-opt" data-action="goto-studio-tab" data-tab="tools"><span>Выбрать окно игры (' + escHtml(store.boundWindow) + ')</span>' + renderIcon('window', 14) + '</button>' +
                '<button type="button" class="cc-pop-opt" data-action="goto-studio-tab" data-tab="tools"><span>Калибровка поля 3×5</span>' + renderIcon('grid', 14) + '</button>' +
                '<button type="button" class="cc-pop-opt" data-action="toast-msg" data-msg="Снимок поля сохранён в датасет"><span>Снимок в датасет</span>' + renderIcon('camera', 14) + '</button>' +
                '<button type="button" class="cc-pop-opt" data-action="toggle-minihud"><span>' + (store.miniHudVisible ? 'Скрыть Мини-HUD' : 'Показать Мини-HUD') + '</span>' + renderIcon('hud', 14) + '</button>' +
                '<button type="button" class="cc-pop-opt" data-action="goto-studio-tab" data-tab="matches"><span>Повторы и обучение ИИ</span>' + renderIcon('eye', 14) + '</button>' +
              '</div>' +
            '</div>';
        }

        return (
          '<div class="cc-capsule-wrap">' +
            popHtml +
            '<div class="cc-capsule" role="toolbar" aria-label="Капсула действий">' +
              '<button type="button" class="cc-cap-btn cc-cap-start" data-action="session-start">' + renderIcon('play', 13) + '<span>Старт</span></button>' +
              '<button type="button" class="cc-cap-btn cc-cap-pause" data-action="session-pause">' + renderIcon('pause', 13) + '<span>Пауза</span></button>' +
              '<button type="button" class="cc-cap-btn cc-cap-stop" data-action="session-stop">' + renderIcon('stop', 13) + '<span>Стоп</span></button>' +
              '<span class="cc-cap-sep"></span>' +
              '<button type="button" class="cc-cap-btn cc-cap-action" data-action="do-merge"><span>Слить ' + escHtml(store.hotkeys.merge) + '</span></button>' +
              (store.visibleButtons.summonBtn ? '<button type="button" class="cc-cap-btn cc-cap-action" data-action="do-summon"><span>Призвать ' + escHtml(store.hotkeys.summon) + '</span></button>' : '') +
              '<span class="cc-cap-sep"></span>' +
              '<button type="button" class="cc-cap-btn cc-cap-toggle ' + (isAutopilot ? 'is-danger-on' : '') + '" data-action="toggle-autopilot">' + renderIcon('bolt', 13) + '<span>Авто ' + escHtml(store.hotkeys.autopilot) + '</span></button>' +
              (store.visibleButtons.autoSummon ? '<button type="button" class="cc-cap-btn cc-cap-toggle ' + (store.toggles.autoSummon ? 'is-on' : '') + '" data-action="toggle-auto" data-key="autoSummon"><span>Призыв</span></button>' : '') +
              (store.visibleButtons.autoHero ? '<button type="button" class="cc-cap-btn cc-cap-toggle ' + (store.toggles.autoHero ? 'is-on' : '') + '" data-action="toggle-auto" data-key="autoHero"><span>Герой</span></button>' : '') +
              (store.visibleButtons.autoSpell ? '<button type="button" class="cc-cap-btn cc-cap-toggle ' + (store.toggles.autoSpell ? 'is-on' : '') + '" data-action="toggle-auto" data-key="autoSpell"><span>Закл.</span></button>' : '') +
              '<span class="cc-cap-sep"></span>' +
              '<button type="button" class="cc-cap-btn cc-cap-action" data-action="toggle-popover" data-pop="params"><span>Колода · Фарм</span>' + renderIcon('chevronUp', 13) + '</button>' +
              '<button type="button" class="cc-cap-btn cc-cap-action" data-action="toggle-popover" data-pop="tools"><span>Окно · HUD</span>' + renderIcon('chevronUp', 13) + '</button>' +
            '</div>' +
          '</div>'
        );
      }

      function renderStudioMode(profile) {
        var tabs = [
          { id: 'farm', label: 'Авто-фарм', icon: 'bolt' },
          { id: 'matches', label: 'Матчи и обучение ИИ', icon: 'sparkles' },
          { id: 'tools', label: 'Калибровка и инструменты', icon: 'grid' },
          { id: 'esp', label: 'ESP-оверлей', icon: 'shield' },
          { id: 'minihud', label: 'Мини-HUD', icon: 'hud' },
          { id: 'settings', label: 'Настройки', icon: 'sliders' }
        ];

        var navHtml = tabs.map(function (t) {
          return (
            '<button type="button" class="cc-studio-pill ' + (store.studioTab === t.id ? 'is-active' : '') + '" data-action="set-studio-tab" data-tab="' + t.id + '">' +
              renderIcon(t.icon, 14) +
              '<span>' + escHtml(t.label) + '</span>' +
            '</button>'
          );
        }).join('');

        var bodyHtml = '';
        if (store.studioTab === 'farm') bodyHtml = renderStudioFarm();
        else if (store.studioTab === 'matches') bodyHtml = renderStudioMatches(profile);
        else if (store.studioTab === 'tools') bodyHtml = renderStudioTools(profile);
        else if (store.studioTab === 'esp') bodyHtml = renderStudioEsp(profile);
        else if (store.studioTab === 'minihud') bodyHtml = renderStudioMiniHud(profile);
        else bodyHtml = renderStudioSettings();

        return (
          '<main class="cc-studio-workspace">' +
            '<nav class="cc-studio-nav" aria-label="Разделы студии">' + navHtml + '</nav>' +
            '<div class="cc-studio-body">' + bodyHtml + '</div>' +
          '</main>'
        );
      }

      function renderStudioFarm() {
        var modes = ['Кооп: Глава 6', 'Кооп: Бесконечный', 'PvP: Обычный бой'];
        return (
          '<div class="cc-grid-2">' +
            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Режим автоматического фарма</h2>' +
              '<p class="cc-card-sub">Выберите сценарий входа в бой и лимит серии</p>' +
              '<div class="cc-pop-opt-list" style="margin-bottom:14px;">' +
                modes.map(function (m) {
                  return '<button type="button" class="cc-pop-opt ' + (store.farmMode === m ? 'is-selected' : '') + '" data-action="set-farm-mode" data-val="' + escHtml(m) + '"><span>' + escHtml(m) + '</span>' + (store.farmMode === m ? renderIcon('check', 14) : '') + '</button>';
                }).join('') +
              '</div>' +
              '<div class="cc-row">' +
                '<div><div style="font-weight:600;">Бесконечный лимит (∞)</div><div style="font-size:11.5px;color:var(--cc-dim);">Продолжать бои до ручной остановки или падения игры</div></div>' +
                renderSwitch('toggle-farm-infinite', store.farmLimitInfinite) +
              '</div>' +
              (!store.farmLimitInfinite ? (
                '<div class="cc-row"><span>Количество боёв в серии</span><input type="number" min="1" max="200" class="cc-input" style="width:90px;" value="' + store.farmLimitCount + '" data-action="set-farm-limit"/></div>'
              ) : '') +
            '</section>' +

            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Цикл фарма и живой статус</h2>' +
              '<p class="cc-card-sub">Автоматический перезапуск раунда и контроль пауз</p>' +
              '<div class="cc-kv"><span class="cc-kv-k">Состояние</span><span class="cc-kv-v" style="color:' + (store.farmRunning ? '#6EE7B7' : 'var(--cc-muted)') + ';">' + (store.farmRunning ? 'Фарм: активен' : 'Фарм: выключен') + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Активный режим</span><span class="cc-kv-v">' + escHtml(store.farmMode) + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Лимит боёв</span><span class="cc-kv-v">' + (store.farmLimitInfinite ? '∞ (без лимита)' : store.farmLimitCount + ' боёв') + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Завершено в сессии</span><span class="cc-kv-v">' + store.farmCompleted + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Этап цикла</span><span class="cc-kv-v">' + (store.farmRunning ? 'Бой → Итоги → Повторный вход' : 'Ожидание запуска') + '</span></div>' +
              '<div style="display:flex;gap:10px;margin-top:16px;">' +
                '<button type="button" class="cc-btn ' + (store.farmRunning ? 'cc-btn-danger' : 'cc-btn-start') + '" data-action="toggle-farm">' + renderIcon(store.farmRunning ? 'stop' : 'play', 14) + '<span>' + (store.farmRunning ? 'Остановить авто-фарм' : 'Запустить авто-фарм') + '</span></button>' +
                '<button type="button" class="cc-btn" data-action="reset-farm-counter">Сбросить счётчик</button>' +
              '</div>' +
            '</section>' +
          '</div>'
        );
      }

      function renderStudioMatches(profile) {
        var selected = REPLAY_EVENTS.filter(function (e) { return e.id === store.selectedReplayId; })[0] || REPLAY_EVENTS[0];
        var recStatus = profile.key === 'idle' ? 'Ожидание' : 'Идёт запись';
        return (
          '<div class="cc-grid-2">' +
            '<div style="display:flex;flex-direction:column;gap:14px;">' +
              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Запись матча и база данных</h2>' +
                '<p class="cc-card-sub">Статус локального SQLite-журнала и буфера повторов</p>' +
                '<div class="cc-grid-3" style="margin-bottom:10px;">' +
                  '<div style="background:var(--cc-elevated);padding:10px;border-radius:12px;"><div style="font-size:11px;color:var(--cc-dim);">Запись</div><div class="cc-mono" style="font-weight:700;">' + escHtml(recStatus) + '</div></div>' +
                  '<div style="background:var(--cc-elevated);padding:10px;border-radius:12px;"><div style="font-size:11px;color:var(--cc-dim);">Состояний</div><div class="cc-mono" style="font-weight:700;">1 240</div></div>' +
                  '<div style="background:var(--cc-elevated);padding:10px;border-radius:12px;"><div style="font-size:11px;color:var(--cc-dim);">Согласие с ИИ</div><div class="cc-mono" style="font-weight:700;">84.5%</div></div>' +
                '</div>' +
                '<div class="cc-kv"><span class="cc-kv-k">Длительность / Буфер</span><span class="cc-kv-v">' + escHtml(profile.timer) + ' · 30 с</span></div>' +
                '<div class="cc-kv"><span class="cc-kv-k">Действий / Скриншотов</span><span class="cc-kv-v">48 · 96</span></div>' +
                '<div class="cc-kv"><span class="cc-kv-k">Очередь БД / Ошибки</span><span class="cc-kv-v">0 (норма) · 0</span></div>' +
              '</section>' +

              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Обучение ИИ по матчам</h2>' +
                '<p class="cc-card-sub">Модель ИИ: ' + store.modelTrainedMatches + ' матчей · ' + store.modelTrainedMoves + ' ходов (точность ' + store.modelAccuracy + '%)</p>' +
                '<div style="display:flex;gap:8px;flex-wrap:wrap;">' +
                  '<button type="button" class="cc-btn cc-btn-accent" data-action="train-ai">' + renderIcon('sparkles', 14) + '<span>Обучить ИИ по матчам</span></button>' +
                  '<button type="button" class="cc-btn" data-action="toast-msg" data-msg="Список действий обновлён">' + renderIcon('refresh', 14) + '<span>Обновить ленту</span></button>' +
                '</div>' +
              '</section>' +

              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Лента действий матча</h2>' +
                '<div class="cc-pop-opt-list">' +
                  REPLAY_EVENTS.map(function (ev) {
                    return (
                      '<button type="button" class="cc-pop-opt ' + (ev.id === selected.id ? 'is-selected' : '') + '" data-action="select-replay" data-id="' + ev.id + '">' +
                        '<span><span class="cc-mono" style="color:var(--cc-dim);margin-right:6px;">[' + ev.time + ']</span><strong>' + escHtml(ev.type) + '</strong> · ' + escHtml(ev.summary) + '</span>' +
                        '<span class="cc-mono">' + escHtml(ev.score) + '</span>' +
                      '</button>'
                    );
                  }).join('') +
                '</div>' +
              '</section>' +
            '</div>' +

            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Повтор действия №' + selected.id + ' · До / После</h2>' +
              '<p class="cc-card-sub">' + escHtml(selected.outcome) + ' (' + escHtml(selected.wave) + ')</p>' +
              '<div class="cc-grid-2" style="margin-bottom:12px;">' +
                '<div style="background:var(--cc-elevated);border:1px solid var(--cc-border);border-radius:12px;padding:12px;">' +
                  '<div class="cc-badge" style="margin-bottom:8px;">Кадр «До»</div>' +
                  '<div style="font-size:12px;color:var(--cc-muted);">' + escHtml(selected.beforeNote) + '</div>' +
                '</div>' +
                '<div style="background:var(--cc-elevated);border:1px solid var(--cc-accent-border);border-radius:12px;padding:12px;">' +
                  '<div class="cc-badge" style="margin-bottom:8px;color:var(--cc-accent-text);border-color:var(--cc-accent-border);">Кадр «После»</div>' +
                  '<div style="font-size:12px;color:var(--cc-text);">' + escHtml(selected.afterNote) + '</div>' +
                '</div>' +
              '</div>' +
              '<div style="margin-bottom:12px;">' +
                '<div style="display:flex;justify-content:space-between;font-size:11.5px;color:var(--cc-muted);margin-bottom:4px;"><span>Прокрутка клипа действия</span><span class="cc-mono">Кадр ' + Math.min(store.replayFrame, selected.framesTotal) + ' / ' + selected.framesTotal + '</span></div>' +
                '<input type="range" min="1" max="' + selected.framesTotal + '" value="' + Math.min(store.replayFrame, selected.framesTotal) + '" style="width:100%;" data-action="replay-frame"/>' +
              '</div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Позиции на поле</span><span class="cc-kv-v">' + escHtml(selected.cells) + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Пешка и ранг</span><span class="cc-kv-v">' + escHtml(selected.pawn) + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Мана</span><span class="cc-kv-v">' + escHtml(selected.mana) + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Состояние героя</span><span class="cc-kv-v">' + escHtml(selected.hero) + '</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Оценка хода</span><span class="cc-kv-v">' + escHtml(selected.score) + '</span></div>' +
            '</section>' +
          '</div>'
        );
      }

      function renderStudioTools(profile) {
        var sample = AUTOLABEL_SAMPLES[store.autolabelIdx % AUTOLABEL_SAMPLES.length];
        var roiRects = CALIBRATION_ROIS.map(function (r) {
          var sx = Math.round((r.x - 580) * 0.44);
          var sy = Math.round((r.y - 100) * 0.24);
          var sw = Math.max(24, Math.round(r.w * 0.44));
          var sh = Math.max(14, Math.round(r.h * 0.24));
          return '<rect x="' + sx + '" y="' + sy + '" width="' + sw + '" height="' + sh + '" rx="4" fill="none" stroke="' + r.color + '" stroke-width="1.4"/><text x="' + (sx + 4) + '" y="' + (sy + 11) + '" fill="' + r.color + '" font-size="8.5" font-weight="600">' + escHtml(r.name.split(' ')[0]) + '</text>';
        }).join('');

        return (
          '<div style="display:flex;flex-direction:column;gap:14px;">' +
            '<div class="cc-grid-2">' +
              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Калибровка 3×5 и профили разрешений</h2>' +
                '<p class="cc-card-sub">8 зон ROI проверены · двойная проверка границ перед сохранением</p>' +
                '<svg viewBox="0 0 360 205" style="width:100%;height:148px;background:#201F1D;border-radius:12px;border:1px solid var(--cc-border);margin-bottom:10px;">' +
                  roiRects +
                '</svg>' +
                '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">' +
                  '<select class="cc-select" style="width:140px;" data-action="set-calib-profile">' +
                    ['1920×1080', '1280×720', '2560×1440'].map(function (p) {
                      return '<option value="' + p + '" ' + (store.selectedCalibProfile === p ? 'selected' : '') + '>' + p + '</option>';
                    }).join('') +
                  '</select>' +
                  '<button type="button" class="cc-btn" data-action="toast-msg" data-msg="Область игры определена автоматически">Найти область</button>' +
                  '<button type="button" class="cc-btn cc-btn-accent" data-action="toast-msg" data-msg="Калибровка сохранена и применена">Сохранить калибровку</button>' +
                '</div>' +
              '</section>' +

              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Окно игры, датасет и диагностика FPS</h2>' +
                '<p class="cc-card-sub">Выбор процесса захвата, экспорт кадров и производительность пайплайна</p>' +
                '<div class="cc-pop-opt-list" style="margin-bottom:10px;">' +
                  WINDOWS_LIST.map(function (w) {
                    var active = store.boundWindow === w.proc;
                    return (
                      '<button type="button" class="cc-pop-opt ' + (active ? 'is-selected' : '') + '" data-action="bind-window" data-proc="' + escHtml(w.proc) + '">' +
                        '<span><strong>' + escHtml(w.proc) + '</strong> · ' + escHtml(w.title) + ' (' + escHtml(w.size) + ')</span>' +
                        '<span class="cc-mono">' + (active ? 'Привязано' : 'Привязать') + '</span>' +
                      '</button>'
                    );
                  }).join('') +
                '</div>' +
                '<div class="cc-grid-3" style="margin-bottom:10px;">' +
                  '<div style="background:var(--cc-elevated);padding:8px 10px;border-radius:10px;"><div style="font-size:11px;color:var(--cc-dim);">Захват</div><div class="cc-mono" style="font-weight:700;">' + (profile.key === 'idle' ? '0 FPS' : '60 FPS') + '</div></div>' +
                  '<div style="background:var(--cc-elevated);padding:8px 10px;border-radius:10px;"><div style="font-size:11px;color:var(--cc-dim);">Зрение / ИИ</div><div class="cc-mono" style="font-weight:700;">' + (profile.key === 'idle' ? '0 / 0' : '30 / 15 FPS') + '</div></div>' +
                  '<div style="background:var(--cc-elevated);padding:8px 10px;border-radius:10px;"><div style="font-size:11px;color:var(--cc-dim);">Задержка</div><div class="cc-mono" style="font-weight:700;">' + (profile.key === 'idle' ? '—' : '11 мс') + '</div></div>' +
                '</div>' +
                '<div style="display:flex;gap:8px;flex-wrap:wrap;">' +
                  '<button type="button" class="cc-btn" data-action="toast-msg" data-msg="Снимок клеток сохранён в датасет">' + renderIcon('camera', 13) + '<span>Снимок в датасет</span></button>' +
                  '<button type="button" class="cc-btn" data-action="toast-msg" data-msg="Сырой кадр сохранён в debug/raw_capture.png">Сырой кадр</button>' +
                '</div>' +
              '</section>' +
            '</div>' +

            '<div class="cc-grid-2">' +
              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Авторазметка записей (офлайн)</h2>' +
                '<p class="cc-card-sub">Очередь проверки · Принято: ' + store.autolabelAccepted + ' · Отклонено: ' + store.autolabelRejected + '</p>' +
                '<div style="display:flex;align-items:center;gap:14px;background:var(--cc-elevated);border-radius:12px;padding:12px;margin-bottom:10px;">' +
                  '<div style="width:68px;height:68px;border-radius:12px;background:#242320;border:1px solid var(--cc-border-strong);display:flex;align-items:center;justify-content:center;flex-shrink:0;">' +
                    '<svg width="46" height="46" viewBox="-22 -22 44 44">' + renderUnitGlyph(0, 0, 'cultist') + '</svg>' +
                  '</div>' +
                  '<div style="min-width:0;flex:1;">' +
                    '<div style="font-weight:700;">Клетка ' + escHtml(sample.cell) + ' · ' + escHtml(sample.unit) + ' Р' + sample.rank + '</div>' +
                    '<div style="font-size:11.5px;color:var(--cc-muted);">Точность пешки: ' + sample.uConf + '% · Точность ранга: ' + sample.rConf + '% · ' + escHtml(sample.size) + '</div>' +
                  '</div>' +
                '</div>' +
                '<div style="display:flex;gap:8px;flex-wrap:wrap;">' +
                  '<button type="button" class="cc-btn cc-btn-start" data-action="autolabel-accept">Подтвердить (Enter)</button>' +
                  '<button type="button" class="cc-btn cc-btn-danger" data-action="autolabel-reject">Отклонить (Del)</button>' +
                  '<button type="button" class="cc-btn" data-action="autolabel-batch">Принять все (точность ≥ 95%)</button>' +
                '</div>' +
              '</section>' +

              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Сканер локальных ассетов</h2>' +
                '<p class="cc-card-sub">Извлечение и сопоставление иконок пешек и героев из клиента игры</p>' +
                '<div class="cc-grid-3" style="margin-bottom:12px;">' +
                  '<div style="background:var(--cc-elevated);padding:8px 10px;border-radius:10px;"><div style="font-size:11px;color:var(--cc-dim);">Файлов</div><div class="cc-mono" style="font-weight:700;">' + store.scannerFiles + '</div></div>' +
                  '<div style="background:var(--cc-elevated);padding:8px 10px;border-radius:10px;"><div style="font-size:11px;color:var(--cc-dim);">Пешек</div><div class="cc-mono" style="font-weight:700;">' + store.scannerUnits + '</div></div>' +
                  '<div style="background:var(--cc-elevated);padding:8px 10px;border-radius:10px;"><div style="font-size:11px;color:var(--cc-dim);">Героев</div><div class="cc-mono" style="font-weight:700;">' + store.scannerHeroes + '</div></div>' +
                '</div>' +
                '<button type="button" class="cc-btn cc-btn-accent" data-action="run-scanner">' + renderIcon('refresh', 13) + '<span>' + (store.scannerDone ? 'Повторить сканирование' : 'Начать скан ассетов') + '</span></button>' +
              '</section>' +
            '</div>' +

            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Инспекция 15 клеток поля (A1–C5)</h2>' +
              '<p class="cc-card-sub">Двойной клик по любой строке открывает ручную разметку клетки</p>' +
              '<table class="cc-table">' +
                '<thead><tr><th>Клетка</th><th>Пешка</th><th>Ранг</th><th>Ур.</th><th>Точн.</th><th>Метод</th><th>Действие</th></tr></thead>' +
                '<tbody>' +
                  store.boardRows.map(function (row) {
                    var u = row.unit ? UNIT_MAP[row.unit] : null;
                    return (
                      '<tr class="cc-clickable" data-action="dbl-cell" data-cell="' + row.cell + '">' +
                        '<td class="cc-mono" style="font-weight:700;">' + row.cell + '</td>' +
                        '<td>' + (u ? escHtml(u.name) : '<span style="color:var(--cc-dim);">Пусто</span>') + '</td>' +
                        '<td class="cc-mono">' + (row.rank ? 'Р' + row.rank : '—') + '</td>' +
                        '<td class="cc-mono">' + (row.upg ? 'У' + row.upg : '—') + '</td>' +
                        '<td class="cc-mono">' + (row.conf ? row.conf + '%' : '—') + '</td>' +
                        '<td>' + escHtml(row.method) + '</td>' +
                        '<td><button type="button" class="cc-btn" style="padding:3px 9px;" data-action="open-label-modal" data-cell="' + row.cell + '">Разметить</button></td>' +
                      '</tr>'
                    );
                  }).join('') +
                '</tbody>' +
              '</table>' +
            '</section>' +
          '</div>'
        );
      }

      function renderStudioEsp(profile) {
        return (
          '<div class="cc-grid-2">' +
            '<section class="cc-card">' +
              '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">' +
                '<div><h2 class="cc-card-title">Живое превью 8 слоёв поверх поля</h2><p class="cc-card-sub" style="margin-bottom:0;">Прозрачный оверлей (горячая клавиша ' + escHtml(store.hotkeys.esp) + ')</p></div>' +
                renderSwitch('toggle-esp', store.espEnabled) +
              '</div>' +
              '<div style="background:#201F1D;border-radius:14px;padding:8px;border:1px solid var(--cc-border);">' +
                renderArenaSVG(store, profile.key === 'idle' ? getStateProfile('live') : profile, true) +
              '</div>' +
              '<div class="cc-grid-2" style="margin-top:12px;">' +
                '<div><div class="cc-kv" style="padding:2px 0;"><span class="cc-kv-k">Толщина линий</span><span class="cc-kv-v">' + store.espLineWidth + ' пикс.</span></div><input type="range" min="1" max="8" value="' + store.espLineWidth + '" style="width:100%;" data-action="esp-width"/></div>' +
                '<div><div class="cc-kv" style="padding:2px 0;"><span class="cc-kv-k">Прозрачность</span><span class="cc-kv-v">' + store.espOpacity + '%</span></div><input type="range" min="25" max="100" value="' + store.espOpacity + '" style="width:100%;" data-action="esp-opacity"/></div>' +
              '</div>' +
            '</section>' +

            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Тактические слои ESP (8 слоёв)</h2>' +
              '<p class="cc-card-sub">Каждый слой переключается мгновенно и обновляет арену</p>' +
              ESP_LAYER_DEFS.map(function (l) {
                return (
                  '<div class="cc-row">' +
                    '<div style="min-width:0;"><div style="font-weight:600;font-size:12.5px;">' + escHtml(l.title) + '</div><div style="font-size:11px;color:var(--cc-dim);">' + escHtml(l.desc) + '</div></div>' +
                    renderSwitch('toggle-esp-layer', !!store.espLayers[l.key], 'data-layer="' + l.key + '"') +
                  '</div>'
                );
              }).join('') +
              '<div class="cc-row" style="padding-top:10px;"><span>Стратегия колоды</span><select class="cc-select" style="width:200px;" data-action="change-deck">' +
                ARCHETYPES.map(function (a) {
                  return '<option value="' + a.id + '" ' + (store.deck === a.id ? 'selected' : '') + '>' + escHtml(a.label) + '</option>';
                }).join('') +
              '</select></div>' +
            '</section>' +
          '</div>'
        );
      }

      function renderStudioMiniHud(profile) {
        return (
          '<div class="cc-grid-2">' +
            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Интерактивный Мини-HUD</h2>' +
              '<p class="cc-card-sub">Компактная плашка поверх игры с основными показателями без лишнего шума</p>' +
              '<div style="background:#1A1917;border:1px solid var(--cc-border);border-radius:14px;padding:24px 16px;display:flex;justify-content:center;margin-bottom:14px;">' +
                '<div style="display:inline-flex;align-items:center;gap:10px;padding:8px 14px;border-radius:999px;background:#262522;border:1px solid var(--cc-border-strong);font-size:12px;">' +
                  '<span class="cc-dot ' + (profile.key === 'danger' ? 'cc-dot-danger' : 'cc-dot-live') + '"></span>' +
                  '<span class="cc-mono">В: ' + escHtml(profile.wave) + '</span>' +
                  '<span class="cc-mono" style="color:' + (profile.dangerNum >= 70 ? '#FCA5A5' : '#B5AFA6') + ';">Угр: ' + escHtml(profile.danger) + '</span>' +
                  '<span class="cc-mono">DPS: ' + escHtml(profile.dps) + '</span>' +
                  (!store.miniHudCompact ? '<span style="color:var(--cc-accent-text);font-weight:600;">Ход: ' + escHtml(profile.bestMove) + '</span>' : '') +
                  '<span style="color:var(--cc-dim);">' + (store.farmRunning ? 'Фарм: вкл' : 'Фарм: выкл') + '</span>' +
                '</div>' +
              '</div>' +
              '<div class="cc-row"><span>Показать плавающий Мини-HUD поверх окна</span>' + renderSwitch('toggle-minihud', store.miniHudVisible) + '</div>' +
              '<div class="cc-row"><span>Сверхкомпактный вид (без текста хода)</span>' + renderSwitch('toggle-minihud-compact', store.miniHudCompact) + '</div>' +
            '</section>' +

            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Поведение поверх окон</h2>' +
              '<p class="cc-card-sub">Быстрый возврат в главное окно и индикация авто-фарма</p>' +
              '<div class="cc-kv"><span class="cc-kv-k">Режим окна</span><span class="cc-kv-v">Поверх всех окон</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Позиция</span><span class="cc-kv-v">Правый верхний край</span></div>' +
              '<div class="cc-kv"><span class="cc-kv-k">Порог подсветки угрозы</span><span class="cc-kv-v">40% / 70%</span></div>' +
              '<div style="margin-top:14px;">' +
                '<button type="button" class="cc-btn cc-btn-accent" data-action="toggle-minihud">' + (store.miniHudVisible ? 'Скрыть Мини-HUD' : 'Включить Мини-HUD поверх экрана') + '</button>' +
              '</div>' +
            '</section>' +
          '</div>'
        );
      }

      function renderStudioSettings() {
        var subTabs = [
          { id: 'appearance', label: 'Внешний вид' },
          { id: 'hotkeys', label: 'Горячие клавиши' },
          { id: 'capture', label: 'Захват и Telegram' },
          { id: 'other', label: 'Повторы, папки и сброс' }
        ];
        var nav = '<div style="display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap;">' +
          subTabs.map(function (st) {
            return '<button type="button" class="cc-pill-btn ' + (store.settingsSubTab === st.id ? 'is-on' : '') + '" data-action="set-settings-sub" data-sub="' + st.id + '">' + escHtml(st.label) + '</button>';
          }).join('') +
        '</div>';

        var content = '';
        if (store.settingsSubTab === 'appearance') {
          content =
            '<div class="cc-grid-2">' +
              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Палитра и живой тон</h2>' +
                '<p class="cc-card-sub">Семантика Старт / Пауза / Стоп всегда остаётся фиксированной</p>' +
                '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">' +
                  THEME_PRESETS.map(function (tp) {
                    return (
                      '<button type="button" class="cc-btn ' + (store.selectedThemePreset === tp.id ? 'cc-btn-accent' : '') + '" data-action="apply-theme-preset" data-id="' + tp.id + '">' +
                        '<span style="width:9px;height:9px;border-radius:50%;background:' + tp.swatch + ';"></span>' +
                        '<span>' + escHtml(tp.name) + '</span>' +
                      '</button>'
                    );
                  }).join('') +
                '</div>' +
                '<div class="cc-kv"><span class="cc-kv-k">Оттенок акцента</span><span class="cc-kv-v">' + store.hue + '°</span></div>' +
                '<input type="range" min="0" max="359" value="' + store.hue + '" style="width:100%;margin-bottom:8px;" data-action="set-hue"/>' +
                '<div class="cc-kv"><span class="cc-kv-k">Насыщенность</span><span class="cc-kv-v">' + store.sat + '%</span></div>' +
                '<input type="range" min="20" max="90" value="' + store.sat + '" style="width:100%;margin-bottom:8px;" data-action="set-sat"/>' +
                '<div class="cc-kv"><span class="cc-kv-k">Яркость холста</span><span class="cc-kv-v">' + store.bright + '%</span></div>' +
                '<input type="range" min="75" max="125" value="' + store.bright + '" style="width:100%;margin-bottom:8px;" data-action="set-bright"/>' +
                '<div class="cc-kv"><span class="cc-kv-k">Масштаб текста</span><span class="cc-kv-v">' + store.scale + '%</span></div>' +
                '<input type="range" min="90" max="115" value="' + store.scale + '" style="width:100%;" data-action="set-scale"/>' +
              '</section>' +

              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Плотность, фон и скрытие блоков</h2>' +
                '<p class="cc-card-sub">Фоновый слой выключен по умолчанию для чистого редакционного фокуса</p>' +
                '<div class="cc-row"><span>Плотность интерфейса</span>' +
                  '<div style="display:flex;gap:6px;">' +
                    '<button type="button" class="cc-pill-btn ' + (store.density === 'normal' ? 'is-on' : '') + '" data-action="set-density" data-val="normal">Воздушная</button>' +
                    '<button type="button" class="cc-pill-btn ' + (store.density === 'compact' ? 'is-on' : '') + '" data-action="set-density" data-val="compact">Плотная</button>' +
                  '</div>' +
                '</div>' +
                '<div class="cc-row"><span>Опциональный фоновый градиент-слой</span><div style="display:flex;align-items:center;gap:8px;"><button type="button" class="cc-btn" style="padding:4px 9px;" data-action="toast-msg" data-msg="Выбран фон: studio_backdrop.png">Выбрать файл…</button>' + renderSwitch('toggle-bg-poster', store.bgPoster) + '</div></div>' +
                '<div class="cc-row"><span>Показывать «Призвать» в капсуле</span>' + renderSwitch('toggle-vis-btn', store.visibleButtons.summonBtn, 'data-key="summonBtn"') + '</div>' +
                '<div class="cc-row"><span>Показывать тумблер «Авто-призыв»</span>' + renderSwitch('toggle-vis-btn', store.visibleButtons.autoSummon, 'data-key="autoSummon"') + '</div>' +
                '<div class="cc-row"><span>Показывать тумблер «Герой»</span>' + renderSwitch('toggle-vis-btn', store.visibleButtons.autoHero, 'data-key="autoHero"') + '</div>' +
                '<div class="cc-row"><span>Показывать тумблер «Заклинание»</span>' + renderSwitch('toggle-vis-btn', store.visibleButtons.autoSpell, 'data-key="autoSpell"') + '</div>' +
              '</section>' +
            '</div>';
        } else if (store.settingsSubTab === 'hotkeys') {
          content =
            '<section class="cc-card">' +
              '<h2 class="cc-card-title">Глобальные горячие клавиши</h2>' +
              '<p class="cc-card-sub">Работают поверх окна Rush Royale и внутри ассистента</p>' +
              '<div class="cc-grid-2">' +
                '<div class="cc-row"><span>Авто-пилот (вкл/выкл)</span><input type="text" class="cc-input cc-mono" style="width:110px;text-align:center;" value="' + escHtml(store.hotkeys.autopilot) + '" data-action="set-hotkey" data-key="autopilot"/></div>' +
                '<div class="cc-row"><span>Одиночное слияние</span><input type="text" class="cc-input cc-mono" style="width:110px;text-align:center;" value="' + escHtml(store.hotkeys.merge) + '" data-action="set-hotkey" data-key="merge"/></div>' +
                '<div class="cc-row"><span>Одиночный призыв</span><input type="text" class="cc-input cc-mono" style="width:110px;text-align:center;" value="' + escHtml(store.hotkeys.summon) + '" data-action="set-hotkey" data-key="summon"/></div>' +
                '<div class="cc-row"><span>Экстренный стоп (Esc всегда)</span><input type="text" class="cc-input cc-mono" style="width:110px;text-align:center;" value="' + escHtml(store.hotkeys.panic) + '" data-action="set-hotkey" data-key="panic"/></div>' +
                '<div class="cc-row"><span>Скрыть/показать ESP</span><input type="text" class="cc-input cc-mono" style="width:110px;text-align:center;" value="' + escHtml(store.hotkeys.esp) + '" data-action="set-hotkey" data-key="esp"/></div>' +
              '</div>' +
              '<div style="margin-top:12px;"><button type="button" class="cc-btn" data-action="reset-hotkeys">Сбросить по умолчанию</button></div>' +
            '</section>';
        } else if (store.settingsSubTab === 'capture') {
          content =
            '<div class="cc-grid-2">' +
              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Захват экрана (DXGI) и источник доски</h2>' +
                '<p class="cc-card-sub">Настройка прямого чтения памяти WinRR.exe и видеозахвата</p>' +
                '<div class="cc-row"><span>Метод захвата</span><select class="cc-select" style="width:200px;" data-action="set-capture-method">' +
                  ['Авто (рекомендуется)', 'DXGI (макс. FPS)', 'PrintWindow (для трансляций)'].map(function (m) {
                    return '<option value="' + escHtml(m) + '" ' + (store.captureMethod === m ? 'selected' : '') + '>' + escHtml(m) + '</option>';
                  }).join('') +
                '</select></div>' +
                '<div class="cc-row"><span>Отключить видеозахват DXGI (только память)</span>' + renderSwitch('toggle-dxgi-off', store.disableDxgiVideo) + '</div>' +
                '<div class="cc-row"><span>Источник доски</span><select class="cc-select" style="width:200px;" data-action="set-board-source">' +
                  ['Память игры (WinRR.exe)', 'Авто (приоритет памяти)', 'Компьютерное зрение (резервный)'].map(function (b) {
                    return '<option value="' + escHtml(b) + '" ' + (store.boardSource === b ? 'selected' : '') + '>' + escHtml(b) + '</option>';
                  }).join('') +
                '</select></div>' +
                '<div class="cc-row"><span>Классификатор пешек</span><select class="cc-select" style="width:200px;" data-action="set-classifier">' +
                  ['UnitCNN (быстрая)', 'MobileNet (точная)'].map(function (c) {
                    return '<option value="' + escHtml(c) + '" ' + (store.classifier === c ? 'selected' : '') + '>' + escHtml(c) + '</option>';
                  }).join('') +
                '</select></div>' +
              '</section>' +

              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Telegram-бот (удалённый контроль)</h2>' +
                '<p class="cc-card-sub">Команды: /menu, /status, /screen, /report, /farm, /stop</p>' +
                '<div style="display:flex;flex-direction:column;gap:8px;margin-bottom:10px;">' +
                  '<div style="display:flex;gap:6px;"><input type="' + (store.tgTokenVisible ? 'text' : 'password') + '" class="cc-input cc-mono" placeholder="Токен бота" value="' + escHtml(store.tgToken) + '" data-action="set-tg-token"/><button type="button" class="cc-btn" data-action="toggle-tg-eye">' + renderIcon('eye', 14) + '</button></div>' +
                  '<div class="cc-grid-2"><input type="text" class="cc-input cc-mono" placeholder="ID чата" value="' + escHtml(store.tgChatId) + '" data-action="set-tg-chat"/><input type="text" class="cc-input cc-mono" placeholder="Прокси (необязательно)" value="' + escHtml(store.tgProxy) + '" data-action="set-tg-proxy"/></div>' +
                '</div>' +
                '<div class="cc-row"><span>Уведомлять о завершении матчей</span>' + renderSwitch('toggle-tg-match', store.tgNotifyMatch) + '</div>' +
                '<div class="cc-row"><span>Умные оповещения (зависание фарма, вылет, FPS)</span>' + renderSwitch('toggle-tg-smart', store.tgSmartAlerts) + '</div>' +
                '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:10px;">' +
                  '<span class="cc-mono" style="font-size:11.5px;color:var(--cc-accent-text);">' + escHtml(store.tgCheckResult) + '</span>' +
                  '<button type="button" class="cc-btn cc-btn-accent" data-action="test-telegram">Проверить связь</button>' +
                '</div>' +
              '</section>' +
            '</div>';
        } else {
          content =
            '<div class="cc-grid-2">' +
              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Повторы и служебные папки</h2>' +
                '<p class="cc-card-sub">Буфер видеоклипов и быстрый переход к локальным каталогам</p>' +
                '<div class="cc-row"><span>Записывать видеоклипы действий (буфер повтора)</span>' + renderSwitch('toggle-replay-buf', store.replayBuffer) + '</div>' +
                '<div class="cc-row"><span>Повторы в полном разрешении</span>' + renderSwitch('toggle-replay-full', store.replayFullRes) + '</div>' +
                '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px;">' +
                  '<button type="button" class="cc-btn" data-action="toast-msg" data-msg="Открыта папка логов">' + renderIcon('folder', 13) + '<span>Открыть логи</span></button>' +
                  '<button type="button" class="cc-btn" data-action="toast-msg" data-msg="Открыта папка датасета">' + renderIcon('folder', 13) + '<span>Открыть датасет</span></button>' +
                  '<button type="button" class="cc-btn" data-action="toast-msg" data-msg="Открыт config.json">' + renderIcon('folder', 13) + '<span>Открыть конфиг</span></button>' +
                '</div>' +
                '<div class="cc-mono" style="margin-top:10px;padding:8px 10px;border-radius:10px;background:var(--cc-elevated);font-size:11px;color:var(--cc-dim);">config.json · dataset/ · debug/</div>' +
              '</section>' +

              '<section class="cc-card">' +
                '<h2 class="cc-card-title">Сброс настроек интерфейса</h2>' +
                '<p class="cc-card-sub">Возвращает палитру, плотность и видимость элементов капсулы к исходным значениям</p>' +
                '<button type="button" class="cc-btn cc-btn-danger" data-action="reset-all-ui">Сбросить настройки интерфейса</button>' +
              '</section>' +
            '</div>';
        }

        return nav + content;
      }

      function renderFloatingMiniHud(profile) {
        if (!store.miniHudVisible) return '';
        return (
          '<div class="cc-floating-minihud" role="status">' +
            '<span class="cc-dot ' + (profile.key === 'danger' ? 'cc-dot-danger' : 'cc-dot-live') + '"></span>' +
            '<span class="cc-mono">В: ' + escHtml(profile.wave) + '</span>' +
            '<span class="cc-mono">Угр: ' + escHtml(profile.danger) + '</span>' +
            '<span class="cc-mono">DPS: ' + escHtml(profile.dps) + '</span>' +
            (!store.miniHudCompact ? '<span style="color:var(--cc-accent-text);font-weight:600;">Ход: ' + escHtml(profile.bestMove) + '</span>' : '') +
            '<button type="button" class="cc-pill-btn" style="height:22px;padding:0 7px;" data-action="toggle-minihud" title="Скрыть Мини-HUD">' + renderIcon('close', 12) + '</button>' +
          '</div>'
        );
      }

      function renderLabelingModal() {
        if (!store.labelingCell) return '';
        return (
          '<div class="cc-modal-scrim" data-action="close-label-modal-scrim">' +
            '<div class="cc-modal" role="dialog" aria-modal="true">' +
              '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">' +
                '<h3 style="margin:0;font-size:15px;">Разметка пешки — клетка ' + escHtml(store.labelingCell) + '</h3>' +
                '<button type="button" class="cc-pill-btn" style="height:26px;padding:0 8px;" data-action="close-label-modal">' + renderIcon('close', 13) + '</button>' +
              '</div>' +
              '<p style="font-size:12px;color:var(--cc-muted);margin:0 0 12px 0;">Укажите пешку из клетки ' + escHtml(store.labelingCell) + ' для сохранения шаблона:</p>' +
              '<select class="cc-select" data-action="select-label-unit" style="margin-bottom:14px;">' +
                UNITS.map(function (u) {
                  return '<option value="' + escHtml(u.name) + '" ' + (store.labelingUnitChoice === u.name ? 'selected' : '') + '>' + escHtml(u.name) + '</option>';
                }).join('') +
              '</select>' +
              '<div style="display:flex;justify-content:flex-end;gap:8px;">' +
                '<button type="button" class="cc-btn" data-action="close-label-modal">Отмена</button>' +
                '<button type="button" class="cc-btn cc-btn-accent" data-action="save-label-modal">Сохранить шаблон</button>' +
              '</div>' +
            '</div>' +
          '</div>'
        );
      }

      function render() {
        var profile = getStateProfile(store.state);
        applyVisualVars();
        host.innerHTML =
          renderTopbar(profile) +
          (store.mode === 'battle' ? renderBattleMode(profile) : renderStudioMode(profile)) +
          renderFloatingMiniHud(profile) +
          renderLabelingModal();
        updateResponsiveFlags();
      }

      function handleAction(action, target) {
        if (action === 'set-mode') {
          store.mode = target.getAttribute('data-mode');
          store.openPopover = null;
          render();
        } else if (action === 'set-studio-tab') {
          store.studioTab = target.getAttribute('data-tab');
          store.openPopover = null;
          render();
        } else if (action === 'goto-studio-tab') {
          store.mode = 'studio';
          store.studioTab = target.getAttribute('data-tab');
          store.openPopover = null;
          render();
        } else if (action === 'open-studio-settings') {
          store.mode = 'studio';
          store.studioTab = 'settings';
          store.openPopover = null;
          render();
        } else if (action === 'set-settings-sub') {
          store.settingsSubTab = target.getAttribute('data-sub');
          render();
        } else if (action === 'toggle-popover') {
          var pop = target.getAttribute('data-pop');
          store.openPopover = store.openPopover === pop ? null : pop;
          render();
        } else if (action === 'close-popover') {
          store.openPopover = null;
          render();
        } else if (action === 'toggle-esp') {
          store.espEnabled = !store.espEnabled;
          toastFn(store.espEnabled ? 'ESP-оверлей включён' : 'ESP-оверлей выключен');
          render();
        } else if (action === 'toggle-esp-layer') {
          var lk = target.getAttribute('data-layer');
          store.espLayers[lk] = !store.espLayers[lk];
          render();
        } else if (action === 'toggle-minihud') {
          store.miniHudVisible = !store.miniHudVisible;
          store.openPopover = null;
          render();
        } else if (action === 'toggle-minihud-compact') {
          store.miniHudCompact = !store.miniHudCompact;
          render();
        } else if (action === 'session-start') {
          store.state = 'live';
          toastFn('Захват и анализ Rush Royale запущены');
          render();
        } else if (action === 'session-pause') {
          toastFn('Запись поставлена на паузу');
        } else if (action === 'session-stop') {
          store.state = 'idle';
          store.mergeMode = 'button';
          toastFn('Сессия остановлена · переход в Ожидание');
          render();
        } else if (action === 'do-merge') {
          toastFn('Выполнено слияние по рекомендации ИИ (' + store.hotkeys.merge + ')');
        } else if (action === 'do-summon') {
          toastFn('Призвана новая пешка (' + store.hotkeys.summon + ')');
        } else if (action === 'toggle-autopilot') {
          if (store.state === 'autopilot' || store.mergeMode === 'auto') {
            store.mergeMode = 'button';
            store.state = 'live';
            toastFn('Авто-пилот выключен');
          } else {
            store.mergeMode = 'auto';
            store.state = 'autopilot';
            toastFn('Авто-пилот включён (' + store.hotkeys.autopilot + ')');
          }
          render();
        } else if (action === 'toggle-auto') {
          var tk = target.getAttribute('data-key');
          store.toggles[tk] = !store.toggles[tk];
          render();
        } else if (action === 'set-merge-mode') {
          store.mergeMode = target.getAttribute('data-val');
          if (store.mergeMode === 'auto') store.state = 'autopilot';
          else if (store.state === 'autopilot') store.state = 'live';
          render();
        } else if (action === 'toggle-farm') {
          store.farmRunning = !store.farmRunning;
          toastFn(store.farmRunning ? 'Авто-фарм запущен: ' + store.farmMode : 'Авто-фарм остановлен');
          render();
        } else if (action === 'set-farm-mode') {
          store.farmMode = target.getAttribute('data-val');
          render();
        } else if (action === 'toggle-farm-infinite') {
          store.farmLimitInfinite = !store.farmLimitInfinite;
          render();
        } else if (action === 'reset-farm-counter') {
          store.farmCompleted = 0;
          render();
        } else if (action === 'select-replay') {
          store.selectedReplayId = Number(target.getAttribute('data-id'));
          store.replayFrame = 12;
          render();
        } else if (action === 'train-ai') {
          store.modelTrainedMatches += 3;
          store.modelTrainedMoves += 110;
          store.modelAccuracy = '91.2';
          toastFn('Обучение модели ИИ завершено (точность 91.2%)');
          render();
        } else if (action === 'bind-window') {
          store.boundWindow = target.getAttribute('data-proc');
          toastFn('Окно привязано: ' + store.boundWindow);
          render();
        } else if (action === 'autolabel-accept') {
          store.autolabelAccepted += 1;
          store.autolabelIdx += 1;
          toastFn('Фрагмент подтверждён и добавлен в датасет');
          render();
        } else if (action === 'autolabel-reject') {
          store.autolabelRejected += 1;
          store.autolabelIdx += 1;
          toastFn('Фрагмент отклонён');
          render();
        } else if (action === 'autolabel-batch') {
          store.autolabelAccepted += 4;
          store.autolabelIdx += 2;
          toastFn('Приняты все кандидаты с точностью ≥ 95%');
          render();
        } else if (action === 'run-scanner') {
          store.scannerDone = true;
          store.scannerFiles = 2100;
          store.scannerAssets = 3842;
          toastFn('Сканирование завершено: сопоставлено 68 пешек и 14 героев');
          render();
        } else if (action === 'open-label-modal') {
          store.labelingCell = target.getAttribute('data-cell');
          render();
        } else if (action === 'close-label-modal' || action === 'close-label-modal-scrim') {
          if (action === 'close-label-modal-scrim' && target !== eventTargetRef) return;
          store.labelingCell = null;
          render();
        } else if (action === 'save-label-modal') {
          var chosen = UNIT_MAP[Object.keys(UNIT_MAP).filter(function (k) { return UNIT_MAP[k].name === store.labelingUnitChoice; })[0]];
          store.boardRows = store.boardRows.map(function (r) {
            if (r.cell === store.labelingCell) {
              return Object.assign({}, r, {
                unit: chosen ? chosen.id : 'cultist',
                rank: r.rank || 1,
                upg: r.upg || 1,
                conf: 100,
                method: 'Ручная'
              });
            }
            return r;
          });
          toastFn('Шаблон сохранён: ' + store.labelingCell + ' → ' + store.labelingUnitChoice);
          store.labelingCell = null;
          render();
        } else if (action === 'apply-theme-preset') {
          var pid = target.getAttribute('data-id');
          var pr = THEME_PRESETS.filter(function (p) { return p.id === pid; })[0];
          if (pr) {
            store.selectedThemePreset = pr.id;
            store.hue = pr.hue;
            store.sat = pr.sat;
            store.bright = pr.bright;
            render();
          }
        } else if (action === 'set-density') {
          store.density = target.getAttribute('data-val');
          render();
        } else if (action === 'toggle-bg-poster') {
          store.bgPoster = !store.bgPoster;
          render();
        } else if (action === 'toggle-vis-btn') {
          var vk = target.getAttribute('data-key');
          store.visibleButtons[vk] = !store.visibleButtons[vk];
          render();
        } else if (action === 'reset-hotkeys') {
          store.hotkeys = { autopilot: 'F9', merge: 'F8', summon: 'F7', panic: 'F10', esp: 'F6' };
          toastFn('Горячие клавиши сброшены по умолчанию');
          render();
        } else if (action === 'toggle-dxgi-off') {
          store.disableDxgiVideo = !store.disableDxgiVideo;
          render();
        } else if (action === 'toggle-tg-eye') {
          store.tgTokenVisible = !store.tgTokenVisible;
          render();
        } else if (action === 'toggle-tg-match') {
          store.tgNotifyMatch = !store.tgNotifyMatch;
          render();
        } else if (action === 'toggle-tg-smart') {
          store.tgSmartAlerts = !store.tgSmartAlerts;
          render();
        } else if (action === 'test-telegram') {
          store.tgCheckResult = 'Telegram: подключён (@rush_ai_bot) · ID чата: ' + (store.tgChatId || 'авто');
          toastFn('Связь с Telegram-ботом подтверждена');
          render();
        } else if (action === 'toggle-replay-buf') {
          store.replayBuffer = !store.replayBuffer;
          render();
        } else if (action === 'toggle-replay-full') {
          store.replayFullRes = !store.replayFullRes;
          render();
        } else if (action === 'reset-all-ui') {
          store.hue = 158;
          store.sat = 48;
          store.bright = 100;
          store.scale = 100;
          store.density = 'normal';
          store.bgPoster = false;
          store.selectedThemePreset = 'stone';
          store.visibleButtons = { autoSummon: true, autoHero: true, autoSpell: true, summonBtn: true };
          toastFn('Настройки интерфейса сброшены к исходным');
          render();
        } else if (action === 'toast-msg') {
          toastFn(target.getAttribute('data-msg'));
        }
      }

      var eventTargetRef = null;

      function onClick(e) {
        eventTargetRef = e.target;
        var el = e.target.closest('[data-action]');
        if (!el) return;
        var act = el.getAttribute('data-action');
        if (act === 'dbl-cell') return;
        handleAction(act, el);
      }

      function onDblClick(e) {
        var row = e.target.closest('tr[data-action="dbl-cell"]');
        if (!row) return;
        store.labelingCell = row.getAttribute('data-cell');
        render();
      }

      function onInputOrChange(e) {
        var el = e.target;
        var act = el.getAttribute('data-action');
        if (!act) return;
        if (act === 'change-deck') {
          store.deck = el.value;
          render();
        } else if (act === 'set-farm-limit') {
          store.farmLimitCount = Math.max(1, Number(el.value) || 1);
        } else if (act === 'replay-frame') {
          store.replayFrame = Number(el.value) || 1;
          render();
        } else if (act === 'set-calib-profile') {
          store.selectedCalibProfile = el.value;
          toastFn('Применён профиль калибровки: ' + el.value);
          render();
        } else if (act === 'esp-width') {
          store.espLineWidth = Number(el.value) || 3;
          render();
        } else if (act === 'esp-opacity') {
          store.espOpacity = Number(el.value) || 85;
          render();
        } else if (act === 'set-hue') {
          store.hue = Number(el.value) || 0;
          applyVisualVars();
          render();
        } else if (act === 'set-sat') {
          store.sat = Number(el.value) || 48;
          applyVisualVars();
          render();
        } else if (act === 'set-bright') {
          store.bright = Number(el.value) || 100;
          applyVisualVars();
          render();
        } else if (act === 'set-scale') {
          store.scale = Number(el.value) || 100;
          applyVisualVars();
          render();
        } else if (act === 'set-hotkey') {
          var hk = el.getAttribute('data-key');
          store.hotkeys[hk] = el.value.trim() || store.hotkeys[hk];
        } else if (act === 'set-capture-method') {
          store.captureMethod = el.value;
        } else if (act === 'set-board-source') {
          store.boardSource = el.value;
        } else if (act === 'set-classifier') {
          store.classifier = el.value;
        } else if (act === 'set-tg-token') {
          store.tgToken = el.value;
        } else if (act === 'set-tg-chat') {
          store.tgChatId = el.value;
        } else if (act === 'set-tg-proxy') {
          store.tgProxy = el.value;
        } else if (act === 'select-label-unit') {
          store.labelingUnitChoice = el.value;
        }
      }

      function onDocClick(e) {
        if (!store.openPopover) return;
        if (e.target.closest('.cc-popover') || e.target.closest('[data-action="toggle-popover"]')) return;
        store.openPopover = null;
        render();
      }

      function onKeyDown(e) {
        if (e.key === 'Escape') {
          if (store.labelingCell) {
            store.labelingCell = null;
            render();
            return;
          }
          if (store.openPopover) {
            store.openPopover = null;
            render();
            return;
          }
          if (store.state === 'autopilot' || store.mergeMode === 'auto') {
            store.mergeMode = 'button';
            store.state = 'live';
            toastFn('Экстренный стоп (Esc) · авто-пилот выключен');
            render();
          }
        } else if (store.mode === 'studio' && store.studioTab === 'tools') {
          if (e.key === 'Enter' && !store.labelingCell && document.activeElement.tagName !== 'INPUT') {
            handleAction('autolabel-accept', host);
          } else if (e.key === 'Delete' && !store.labelingCell && document.activeElement.tagName !== 'INPUT') {
            handleAction('autolabel-reject', host);
          }
        }
      }

      host.addEventListener('click', onClick);
      host.addEventListener('dblclick', onDblClick);
      host.addEventListener('input', onInputOrChange);
      host.addEventListener('change', onInputOrChange);
      document.addEventListener('click', onDocClick);
      document.addEventListener('keydown', onKeyDown);

      farmTimer = setInterval(function () {
        if (store.farmRunning) {
          store.farmCompleted += 1;
          if (!store.farmLimitInfinite && store.farmCompleted >= store.farmLimitCount) {
            store.farmRunning = false;
            toastFn('Серия авто-фарма завершена');
          }
          if (store.mode === 'studio' && store.studioTab === 'farm') render();
        }
      }, 6000);

      render();

      return {
        setState: function (stateKey) {
          store.state = stateKey || 'live';
          if (store.state === 'autopilot') store.mergeMode = 'auto';
          else if (store.mergeMode === 'auto') store.mergeMode = 'button';
          render();
        },
        setAccentHue: function (deg) {
          var num = Number(deg);
          if (!isNaN(num)) {
            store.hue = ((num % 360) + 360) % 360;
            applyVisualVars();
            if (store.mode === 'studio' && store.studioTab === 'settings' && store.settingsSubTab === 'appearance') {
              render();
            }
          }
        },
        destroy: function () {
          if (farmTimer) clearInterval(farmTimer);
          if (resizeObs) resizeObs.disconnect();
          host.removeEventListener('click', onClick);
          host.removeEventListener('dblclick', onDblClick);
          host.removeEventListener('input', onInputOrChange);
          host.removeEventListener('change', onInputOrChange);
          document.removeEventListener('click', onDocClick);
          document.removeEventListener('keydown', onKeyDown);
          rootEl.innerHTML = '';
        }
      };
    }
  };
})();
