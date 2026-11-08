# Memory source (il2cpp, external)

Vision stack guesses a unit from ~32-67 px of JPEG and a rank from seven pips.
The game already knows both: every pawn object carries its type id and merge
level. This layer reads that, read-only, from `WinRR.exe` (Unity il2cpp).

No injection and no writes: `memory/winmem.py` opens the process read-only
(`PROCESS_VM_READ | PROCESS_QUERY_INFORMATION`) and drives `ReadProcessMemory`
through ctypes, `memory/il2cpp.py` does il2cpp reflection from outside,
`memory/board_reader.py` turns it into cells.

## Why names, not offsets

`memory/offsets.json` stores class and field **names**. Field offsets are read
from il2cpp's own field table at runtime (`Il2CppField.offset`), so a game patch
that moves a field does not break the config. Obfuscated fields (`HLMG`, `HZHK`)
can be pinned by raw offset instead — write `"0x28"` where a name is expected.

Verified layout assumptions (x64, Unity 2019+):

```
Il2CppClass   name +0x10   namespaze +0x18   image +0x00
Il2CppField   name +0x00   type +0x08   parent +0x10   offset +0x18   (stride 0x20)
Il2CppObject  klass +0x00  monitor +0x08
Il2CppString  length +0x10  utf16 chars +0x14
Il2CppArray   max_length +0x18  elements +0x20
```

`fields` sits at some offset in `Il2CppClass` that varies by Unity version; the
code finds it by requiring `field[0].parent == klass`, which holds for exactly
one member.

## Verified chain (build 2026-10)

Read live in a match, in this order:

```
BoardSlotController            one object per board cell (15 + 1 effect slot)
  HLMZ                         debug string: "Player: <nick> index: N, isEffectSlot: False"
  HLMX                         board id (constant for all cells of one board)
  _slotController  ->          SlotController  (cell view)
  <HLMC>                       board controller (may be null on ghost boards)

SlotController
  _mergeText       ->          TextMeshProUGUI.m_text == merge rank "1".."7"

PawnController                 one per pawn view
  <HZHM>           ->          SlotController it currently sits on
  +0x10 (native)   ->          native object -> +0x20 GameObject -> +0x50 char* name
                               "PawnMageCold(Clone)"  <-- stable unit type
  HZHB                         per-match instance id (NOT a type: changes between matches)
```

The unit type comes from the prefab name behind the pawn, which is why it is
stable: `PawnMageCold` -> `ColdMage`, `PawnWitchDoctor` -> `WitchDoctor`. Word
order is flipped in a couple of prefabs, so `board_source.display_name` tries the
reversed form before giving up. `HZHB` is only useful as an opaque per-match
handle.

Reading is cheap: `SlotController.<HZSJ>` points straight at the live pawn, so a
full board costs ~6 pointer reads per cell. Warm `read_units()` is ~2–6 ms
(p50 ≈ 4 ms).

The client keeps several boards alive at once (his own, the opponent's, plus
template/ghost boards), so one scan groups `BoardSlotController` objects by
`(player nick, HLMX)`. `HLMX` is a per-tick counter, not a stable id, so the
reader then identifies the chosen board by its set of cell objects (see Limits).
`board --groups` lists the groups and `player_name` in `offsets.json` pins the
right one.

## Workflow

1. Start the game, be **in a match** with units on the board.
2. Read the board:

```
python tools/rr_memdump.py board --groups
```

3. If the wrong board is picked, put your nick into `offsets.json`:

```json
"player_name": "YourNick"
```

4. Output of `board` is one line per row: `A1: ColdMage r3 | A2: --- | ...`.

While sitting in a match, watch it live instead — one connect, then a read every
N seconds:

```
python tools/rr_memdump.py board --watch 1
```

`link` stays as a fallback for builds where the native prefab name is not
readable: it sweeps the heap for `int id -> PawnConfig*` and prints
`7172 -> pawn_dryad_name`; pinned ids go into `"type_ids"`.

## Recovering the chain after a patch

Start with the doctor. It reads the whole contract in one process and says which
link broke, instead of four probes whose empty output all look the same:

```
python tools/rr_doctor.py            # full check, ~60 s, exit 1 if the board chain broke
python tools/rr_doctor.py --json     # machine-readable
python tools/rr_doctor.py --watch 5  # also measure the popup damage rate
```

Statuses are `ok` / `empty` / `missing` / `error` / `skip`. Only `board`, `pawn`,
`slot` and `screen` are fatal when `missing` — the rest degrade a feature.
`empty` means the names are fine and the game simply has nothing to show (menu,
no hand drawn, no hit drawn yet); classes il2cpp creates lazily
(`DamageController`, `LettersText`, the hand views, `PawnStatistics`) report
`empty` when absent, so a young session never looks like a broken build.
`skip` means "not evaluated": `--no-wait`, or a heap walk that had not finished.

Two things the doctor itself got wrong on its first live run, worth knowing when
reading the contract table in `tools/rr_doctor.py`:

- `_mpText` / `_nicknameText` / `_playerHand` / `_spawnButton` are **PlayerView**
  fields, reached through `GameScreen._playerViews`. They are not `GameScreen`
  fields, and `signals.py` reaches them through `_playerViews[0]`.
- `<HZSJ>k__BackingField` (the pawn) and `_mergeText` (the rank label) are
  **SlotController** fields, not `PawnController` fields. The pawn points back at
  its slot; the slot points at the pawn. Asking the pawn for `<HZSJ>` reports a
  healthy build as broken.

The slot class is deliberately not in `offsets.json`: the reader discovers it
with `class_of()` on a live cell, so the doctor does the same (`slot_class_name`)
and skips that link when the board is empty. A hardcoded name here would let the
doctor pass while the assistant failed.

When a name really moved, use the heap probes:

```
python tools/rr_memdump.py probe --keywords board slot pawn --field pawn
python tools/rr_memdump.py dump Random.Game.Controllers.BoardSlotController --limit 3
python tools/rr_memdump.py dump Random.Game.Controllers.Pawns.PawnController --limit 2
```

One limit worth remembering: `Il2CppType` for a class field carries the class
pointer at `type_ptr+0x0` and the code `18` in the bits at `type_ptr+0x8`, but in
this build that pointer does not resolve through `class_of`/`_read_klass`. So a
declared field type cannot be followed to its class; it is only useful to know a
field *is* a class reference (needs a deref) rather than a value.

## Cost

First class lookup sweeps the target address space (~2.2 GB) and takes ~5 s per
class (`connect()` ~20 s, once per game launch). After that a full board read is
~2–6 ms (p50 ≈ 4 ms) — 15 cells, ~6 pointer reads each, no OCR.

## Wiring into the assistant

`memory/board_source.py` produces the same `Board`/`Cell` shapes the vision path
does; this is the synchronous adapter used by tools, tests and one-shot scripts:

```python
from memory.board_source import BoardMemorySource

src = BoardMemorySource()
src.connect()                    # once per game launch, ~20 s — do it off the UI thread
board = src.update(Board())      # per tick; unit_type / rank / upgrade_level
```

Practical notes for both adapters:

- **One instance per session.** `connect()` scans ~2.2 GB of heap to resolve the
  il2cpp classes; a warm `update()` is ~2–6 ms.
- `update()` only returns occupied cells. A cell absent from the result is
  **empty** — during a merge the cell is legitimately gone for a tick, so treat
  missing as `EMPTY`, not as an error.
- `MemUnit.type_id` is a **project slug** (`coldmage`, `shaman`, `clock`,
  `priestess`, `witch`); `update()` maps it through `DISPLAY_NAMES` on the way
  into `Cell.unit_type`. The client's prefab names differ for two units and are
  aliased in `game/units.py` (`ANIMATION_ALIASES`): `PawnMasterDial -> clock`,
  `PawnWitchDoctor -> shaman`. The same mapping is used by
  `tools/asset_scanner.py` when it names the game's asset bundles.
  Verified against the client's own sprites (`tools/rr_cells.py`, 262 sampled
  cells): `MageCold -> coldmage` (126/128), `MasterDial -> clock` (56/56),
  `WitchDoctor -> shaman` (49/53), `Witch -> witch` (16/22). The stragglers are
  frames where the board changed under the read, not mislabels.
- **Rows are flipped.** The client numbers cells from the *bottom* row up
  (`HLMZ` index 0 = bottom-left), while the CV pipeline and the UI call the top
  row `A`. `read_units()` therefore reports
  `row = (rows - 1) - index // cols`. Without that flip the board is drawn
  upside down — every unit is correct but sits in the wrong row, which looks
  exactly like "it confuses the unit types".
- `rank` is the merge rank `1..7`, read from the cell's TMP text. `upgrade`
  (ascension) is **not** read yet and is always `1` — do not present it as real.
- `BoardMemorySource.last_units` holds the last read; `mem.last_ok` is `False`
  when the picked board has no live pawns behind it — lobby, between matches, or
  only finished matches left in the heap. In that case `update()` leaves the
  passed board untouched instead of clearing it, and `read_units()` returns an
  empty list.
- Reads are constant cost (~2–6 ms warm) on purpose: the heap sweep that names
  cells with an empty pawn link runs **only** for one-shot dumps
  (`read_units(exhaustive=True)`), never inside the live loop — it costs ~3 s and
  in a live match it usually finds nothing, because the cells it would fill are
  simply empty. While a cell has no pawn it may keep the unit it had a moment
  ago, but only for one read and only if the rank is unchanged; a merge changes
  the rank, so a merged-away unit cannot be resurrected. A live pawn whose
  prefab cannot be read is reported as `UNKNOWN` (occupied, unknown type), never
  as `EMPTY`.
- A live tick refreshes **only the picked board** (`_fill_group`, 15 board
  objects, ~1 ms). Rebuilding every board the client holds in the heap is ~15 ms
  and only happens when the picked board dies — i.e. at the end of a match.
- **Match lifecycle.** The board objects of a finished match stay in the heap and
  keep looking valid, so the reader drops its board list (`refresh_boards()`,
  ~2 s scan) as soon as no candidate board has a live pawn — throttled to once
  every 10 s. Without that, a new match keeps being read through the previous
  one's board.
- The DEBUG panel's inspector table and the preview overlay are fed from the
  effective board: when memory wins, `MemoryBoardSource.apply_to()` rebuilds
  `state.unit_detections` from it (`match_method="memory"`), so CV guesses are
  no longer shown next to memory values.

The app itself uses the threaded adapter:

- `app/config.py` → `board_source: "CV" | "MEMORY" | "AUTO"` (code default `CV`;
  the checked-in `config.json` currently says `MEMORY` after live testing).
  Settings → «Захват и доска» calls `MainWindow.set_board_source()`, so the switch
  applies without a restart.
- `memory/live_source.py` → `MemoryBoardSource` is the background reader the
  recorder owns. `app/config.py` has a real `memory_poll_hz` field (default 10,
  clamped to 1–60 on load) and `data/recorder.py` passes it through, so the
  polling rate is configurable from `config.json`. It never blocks the vision
  worker and exposes `latest()` / `apply_to(state)` plus `status_text()` for the
  DEBUG row.
- `memory/board_source.py` → `BoardMemorySource` is the synchronous shape adapter
  used by tools and tests (`update(board)` returns the same `Board`/`Cell` objects
  the CV path produces).
- `latest()` returns `None` — and the CV board is kept as-is — when the mode is
  `CV`, the state is not `ready`, there are no units, or the snapshot is older
  than `STALE_AFTER_SEC` (1.5 s). `MEMORY` and `AUTO` currently behave the same:
  both fall back to CV and the status appends `(пока CV)`; they differ only in
  name for now.
- After a usable read, `apply_to()` replaces `state.board`, rebuilds
  `state.unit_detections` with `match_method="memory"` and recomputes
  `state_quality`. When the snapshots are fresh it also writes `state.mana` and
  `state.wave` (from `GameScreen`, `< 1.5 s`), `state.hand_units` /
  `state.can_spawn` / `state.summon_cost` (from hand), and `state.pawn_damage`
  (always, empty map included). Match timer, boss, screen state and the dataset
  pipeline stay on CV.
- `apply_to()` also writes `state.damage_rate` / `state.damage_rate_hits` from
  the popup feed (see «The one live damage number»): a **board-wide** damage per
  second over a ~5 s window, `None` when the feed has nothing fresh. It is
  deliberately not merged into `state.pawn_damage`, because a popup carries no
  slot and `ai/merge_policy.py` treats every `pawn_damage` entry as one pawn's
  share.

`player_name` in `memory/offsets.json` pins the local board (currently
`"Мясник из Кении"`); without it, several finished matches' boards sit in the heap
and can win the pick.

## Match signals: mana, wave, timer, boss

`memory/signals.py` reads the numbers the CV pipeline still guesses. The anchor
is one `GameScreen` object; everything hangs off it:

```
GameScreen._playerViews[i]._mpText                        -> "1303"        (mana)
GameScreen._playerViews[i]._nicknameText._text            -> nickname      (which side is ours)
GameScreen._pveDungeonWavesView._wavesCountText           -> "Волна 13/25" (wave + total)
GameScreen._pveDungeonWavesView._wavesProgressText        -> "2 волны до босса"
GameScreen._pveDungeonEndlessWaveView._timeText           -> ".02:30"      (endless timer)
GameScreen._pveDungeonEndlessWaveView._bossTimeText       -> ".00:05"      (boss countdown)
```

**The overlay wave label is a trap.** `GameScreen._gameOverlayView._waveView`
exists on this build, but it points at the `WavePrologue` prefab:
`GameObject.name = "WavePrologue"`, `m_IsActive = 0`, `_waveText = ".Wave 1"`.
It never changes during a match. Reading it was the reason "волна не
определяется" (it always answered 1). The same applies to
`_gameOverlayView._timeLeftText` / `_bossName` / `_waveGroup` /
`_timeLeftGroup`: all null or inactive in PVE/endless runs.

The live counters are the two sub-views, verified in a running PVE-dungeon match:

```
_pveDungeonWavesView         GameObject "PVEDungeonWaves"    active=True
  _wavesCountText            "Волна 13/25"    <- changes every wave
  _wavesProgressText         "2 волны до босса"
_pveDungeonEndlessWaveView   GameObject "PVEDungeonEndlessWaveBlock"  active=False
  _timeText                  ".02:30"  (stale while the view is inactive)
  _bossTimeText              ".00:05"
```

Verified on a live client (PVE dungeon, 2026-10):

- mana read changed `6339 -> 6089 -> 6131 -> 5596` between ticks while the
  board was static, i.e. it is the real resource, not a stale copy;
- `_wavesCountText` went `Волна 12/25 -> 13/25 -> ... -> 20/25` across reads,
  while the overlay label stayed at `Wave 1`;
- an **endless** run is the mirror image: `_pveDungeonEndlessWaveView` is active
  with `_timeText = "05:42"` and `_bossTimeText = ".00:05"`, while
  `_pveDungeonWavesView` is inactive and still holds a stale
  `".Волна 1/40" / ".5 волн до босса"`. The liveness gate is the only reason
  those frozen numbers never reach the UI;
- labels are TMP objects, so the value is parsed out of `m_text`. Only the
  digits matter, which is why a translation of "Волна"/"Wave" cannot break it;
- `_nicknameText` is a `NicknameComponent`, not a TMP object: its own `_text`
  is the text. The reader follows that one level of indirection.

**When mana freezes, the controller stops summoning.** On 2026-10-28
`debug/assistant.log` reported `mana=11791` for the whole match while the OCR
path read 37–49k in the same seconds. The memory snapshot was fresh and the
board was live, but `_mpText` kept returning one value (the same failure mode as
the finished-match `GameScreen` described in `memory/signals.py:293`). The
controller trusted it, so every click was sent and the log reached
`summon click (repeated 64x)` before the panic stop.
`game/auto_controller.py::_register_summon_mana()` now counts summons whose mana
did not move, `can_summon()` refuses the fourth
(`max_summons_without_mana_change = 3`), and `mana_probe_reset_seconds = 30`
lets one probe click through after a quiet period. This does not repair the
reader; it bounds the damage when the field sticks.

The legacy overlay fallback is liveness-gated too: `_waveView` is read only
while its GameObject is active, otherwise an endless/PVE run would report
`Wave 1` instead of "no wave counter in this mode".

### Liveness gate for the sub-views

`_pveDungeonEndlessWaveView` keeps its last text (`.02:30`) after the mode is
switched off, so `SignalReader._view_text()` returns `""` unless the view's
GameObject is active. Consequence, by design:

- endless / PVE-dungeon run -> `time_left` is a real clock and feeds
  `GameState.boss_timer_sec` (`"02:30"` -> 150 s);
- a waves-only run -> `time_left` is empty (no source), never a frozen `02:30`;
- `read_screen()` accepts **wave or timer** as proof of a live match: an endless
  run has a timer and no wave counter.

### Retry after a failed scan

A scan that starts while the match is still loading finds nothing. The old code
then waited the full 30 s cooldown and the first seconds of every match had no
signals. `SignalReader`/`HandReader` now set `_next_attempt = now + 3 s` after a
failed scan, so discovery re-runs as soon as the match exists. A successful
discovery is cached for the whole match (one heap sweep, ~18 s on this build).

### Exact signals must count as exact in the quality model

`Shadow AI` scales a recommendation's confidence by `state.overall_confidence`,
and the controller refuses anything under 65 %. Memory replaces the board with
100 % known units/ranks, but `state_quality` still described the *CV* pipeline:
`mana_quality` / `wave_quality` stayed at 0.0 even after an exact read, dragging
a perfect board from 0.90 to 0.55. At 0.55 the best merge scored
`round(96 * 0.55) = 53 %` and **the bot silently never merged**.

`MemoryBoardSource.apply_to` now sets:

```
unit_quality = known units / occupied cells
rank_quality = cells with a read rank / occupied cells
board_quality = 1.0
mana_quality = 1.0   (only when the fresh snapshot has a mana number)
wave_quality = 1.0   (only when the fresh snapshot has a wave or a timer)
hero_quality = 1.0   (only when the fresh snapshot has hero readiness)
upgrade_quality -> left untouched (memory cannot read it)
```

Overall then lands at 0.90 (`HIGH`) and a clean merge scores ~86 %, which clears
the gate. `tools/rr_plan.py` prints the same chain without clicking, which is
how the 53 % / 0.55 bug was found.

Cost: finding `GameScreen` is a heap scan (7-14 s), so it runs **once per match
on a background thread** and is cached; a warm tick is ~10 pointer reads and is
part of the 20 Hz board read the recorder runs (hardcoded by the `getattr`
default; the key is not part of `AssistantConfig`). `read()` never scans on the
calling thread. A snapshot is applied only while it is fresh (< 1.5 s) and the
board is live, so a stale screen cannot overwrite CV numbers between matches.

### Ability readiness: hero button and battle spell

Both HUD abilities are read from the local player, and both are pressed only on
an explicit `True` — `None` means "not measured", never "click anyway":

```
GameScreen._playerViews[i]._heroAbilityButton          HeroAbilityButtonView
  _chargeProgress                                      Image "ChargeProgress"
    m_FillAmount                                       float 0..1  (charge)

GameScreen._playerViews[i]._battleSkillsView           BattleSkillsView
  _battleSpellView                                     BattleSpellView
    _filler                                            Image "Fill" -> m_FillAmount
    _button                                            Button "SpellView" -> m_Interactable
```

Measured live on build 2026-10:

- `Image.m_FillAmount` is at `0xFC`, `Selectable.m_Interactable` at `0xD8`
  (the names stay in `memory/offsets.json`; the numbers are only here for the
  record);
- the hero's `_button` is **null** on this build, so its readiness is the radial
  fill alone. The click uses the calibrated `hero_roi` centre;
- the spell is ready only when the fill is full **and** the Button is
  interactable. If a future build drops the Button, the fill alone is used;
- sprite names distinguish the widgets from other HUD images:
  `AbilityFillRad_1` (hero charge), `Spell_Player_Help` (spell icon),
  `spell_fill` (spell filler);
- `BattleSkillsView._artefactView` (`ArtefactView`) is a separate, inactive
  indicator and is **not** the battle spell.

`SignalReader._player_abilities()` reads the four values in one tick;
`MemoryBoardSource.apply_to` copies them to `GameState.hero_ability_ready /
hero_ability_charge / battle_spell_ready / battle_spell_charge` and sets
`hero_quality = 1.0` when the hero charge was actually read. The controller
presses through `HumanMouseController.click_at`, gated by AUTO mode, the
per-ability toggle, a 1 s floor between clicks, and the same panic/window
checks as merges and summons.

### A destroyed screen still answers - check the native side

The wave label alone is **not** a liveness test. Unity destroys the native object
but keeps the managed wrapper, and the wrapper still holds the last strings and
numbers: a finished match kept answering `mana=11791, wave=1` for minutes while
the board was being played.

Measured in one live match, out of **1444 `GameScreen` wrappers** in the heap:

| wrappers | what they are |
|---|---|
| 578 | native pointer is null - the Unity object was destroyed |
| 851 | GameObject inactive - prefabs and screens of old matches |
| 1 | active, instantiated clone - the match being played |

The reliable test is the native side (`offsets.json` → `unity` block):

```
managed    + 0x10   -> native object   (0 after Unity destroyed it)
native     + 0x20   -> GameObject
GameObject + 0x50   -> char* name      ("GameScreen_PVE_Portrait(Clone)")
GameObject + 0x47   -> m_IsActive      (1 = active, 0 = prefab / hidden)
```

`memory/unity.py` is the single implementation (`inspect`, `is_live`,
`is_destroyed`); `SignalReader.read_screen()` and `HandReader._scan_screen()`
both gate on it *before* parsing any label, so four pointer reads replace a text
walk that used to accept a corpse. An unreadable `m_IsActive` byte reports
`None` (unknown) instead of `False`, so a Unity upgrade degrades to the old
behaviour instead of blinding the reader.

Why not the player model: `<HLMC>` on `BoardSlotController` points at the
player object (`HSJ`), which carries `GameController`, `HeroController` and the
board list - but mana is not a scalar field there (nothing changed between
samples), and `EnemyController` is pooled: ~700 instances, `m_CachedPtr` is
never nulled and no field separates the live ones. Hence `GameScreen` for the
numbers, and enemies are still CV's job for now.

## Hand and spawn cost

The hand hangs off the same `PlayerView` that gives mana, so no extra scan is
needed beyond finding the screen:

```
PlayerView._playerHand._playerHandUIController._strategies[0].HZHT   Sprite[5]
PlayerView._spawnButton._costText                                    "1090"
PlayerView._spawnButton._button  (Selectable.m_Interactable @0xD8)   readiness
```

Each hand icon's *native* sprite name identifies the unit, and the result matches
the deck order in `config.json` exactly:

| slot | sprite | slug |
|---|---|---|
| 0 | `PawnWitchDoctor_icon` | shaman |
| 1 | `PawnWitch_icon` | witch |
| 2 | `PawnMasterDial_icon` | clock |
| 3 | `PawnMageCold_icon` | coldmage |
| 4 | `PawnPriestess_icon` | priestess |

Live check (2026-10, PVE match): `hand=5`, `cost=370`, `can_spawn=True`,
`mana=6528`.  `state.summon_cost` now comes from the game instead of OCR, and
`can_summon()` refuses to click when the button itself is disabled.

`PlayerHandPawn` (levels, ascension) exists only while a match runs; between
matches `instances()` returns false positives, so levels stay `None` and the
panel says "slot levels unavailable" rather than inventing `0`.

## Per-pawn damage: what exists, what is empty

The client does have statistics classes, and they are all **end-of-match**
objects, not a live feed.  Inventory (verified on build 2026-10, field offsets
from the runtime field table):

```
PlayerStatisticsData        Random.Game.Model.Statistics.Data
    _id            int
    _damageTotal   int64           <- the number on the results screen
    _abilityUses   int
    _pawnStatistics szarray<PawnStatisticsData>

PawnStatisticsData          Random.Game.Model.Statistics.Data  (one per pawn)
    _id            int
    _pawnStatistics PawnStatistics          (class reference)

PawnStatistics              Random.Game.Model.Statistics
    _damageModel   DamageModel
    _criticalModel DamageModel
    _healModel     DamageModel
    _mergeLevel    int
    _mergeAmount   int
    _summonAmount  int
    _tagsById      Dictionary<,>

DamageModel                 Random.Game.Model.Statistics
    _damage, _count, _maxDamage   int64
    _averageDamage                double        <- the only f64 here

DamageLog                   Random.Game.Model
    Tick int32, OwnerId int32, OwnerType class, Damage int64

GivenDamageData             Random.Game.Model
    Damage int32, Killer, Enemy, Tick          <- damage event, owner is a pointer
```

The `int64`/`double` split above comes from each field's declared `Il2CppType`
code, not from the gap to the next field: the earlier revision guessed a size
from the offset span and read `DamageModel._damage` as a double, which turns
small integers into denormals.  `tools/rr_statprobe.py` decodes by type code now.

Measured in a live match with 14 pawns on the board (strict instance filter:
header points at the class **and** the monitor word is 0):

- every `PawnStatistics` had `_damage = 0`, `_count = 0`, `_mergeLevel = 0` —
  the objects exist but are not filled while the match runs;
- `PlayerStatisticsData._damageTotal = 0.0` and `_pawnStatistics` is empty;
- the floating damage numbers are `DamageController` popups; their strings are
  the only live damage figures in the process, but the pool carries no slot
  reference (see the section below);
- `PawnController` has no damage counter and no statistics pointer; its graph is
  visual only (`SlotStrategy`, `AnimationStrategy`, `TagCountVisualStrategy`).

Consequence today: `memory/dps.py` stays a probe with its own tests,
`resolve_key_field` refuses to guess a key, and `MoveEvaluator` simply does not
apply the damage factor while `state.pawn_damage` is empty.  No invented numbers.

### Closed: there is no damage event stream

`GivenDamageData` (Damage, Killer, Enemy, Tick) and `DamageLog`
(Tick, OwnerId, OwnerType, Damage) are the two event shapes that would give real
per-pawn DPS if a live container for them can be resolved.  Neither is reachable
through a field whose declared type is `DamageLog` / `GivenDamageData` — the only
typed field is a compiler enumerator (`Enumerator._current`), so the container is
a generic collection.

Measured during a live match (15-cell board, 8 cells agreeing with screen,
207 popups with a live native pointer), with regions anchored on those verified
live objects rather than on the hits themselves:

```
DamageLog:        2 strict hit(s), 0 in a live region    (one at klass+0x48)
GivenDamageData:  3 strict hit(s), 0 in a live region    (one at klass+0x48)
```

`--owners` for both reports **0 owner fields**, and their field values are junk
(`Tick = 807813440`, `OwnerId = 474`, `Tick = -2`), which is what a heap address
reads like when it is decoded as an int.  So these classes exist in metadata but
have no live instances during play: there is no in-memory damage event log to
mine.  That closes the question - the answer is "not available live", and the
popup feed above is the only real damage source.

Do not repeat the earlier mistake of calling `heap_regions(insts)` on the hits
themselves: that derives the regions *from* the hits, so every hit trivially
"lands inside a heap region".  Anchor on objects already known live.

## The one live damage number: the popup pool

Statistics are empty during play, but the client has to *draw* every hit, and
the drawn number is a managed string.  Verified chain on build 2026-10:

```
Random.Game.Controllers.DamageController        one object per drawn popup
    0x010 native pointer -> GameObject          (standard Unity object link)
    0x040 HJTG        -> Random.Game.Controllers.DamagesPool
    0x058 _text       -> Random.Common.Letters.LettersText

Random.Common.Letters.LettersText
    0x030 Text              System.String   "976.3K", "13.1M", "5.59M"
    0x060 _maxTextLength    int32
    0x0A4 HCCD              int32           re-set counter, moves on every reuse

DamagesPool
    0x020 HJTD   Dictionary<DamageController prefab, Stack<DamageController>>
                 a free list per prefab -- *not* a per-pawn ledger
```

`tools/rr_damagefeed.py --watch 0.05` diffs those strings and prints each new
number with a running total, i.e. a measured damage *rate*.
`memory/damage_feed.py` is the same logic for the assistant: `PopupFeed` keeps
the popup list, diffs it and exposes a trailing rate, and
`MemoryBoardSource._rate_loop` publishes it as `status()["damage_rate"]` /
`GameState.damage_rate` (damage per second, `None` when nothing was measured).
From Step 4 (2026-11-07), `damage_rate` and `damage_rate_hits` are persisted
to the SQLite `game_states` table, and `Database.get_observation_statistics()`
evaluates trailing averages, maximums, and Pearson correlations with wave
and danger level (ignoring `NULL` unmeasured frames).

### Two traps, both measured

**A destroyed popup still answers.**  `memory/unity.py` documents this for
`GameScreen`; the damage pool shows it too.  With an empty board, 236 pool
objects carried a `LettersText` and **all 236 were invisible**:

```
pool objects with LettersText: 236
  alive (native != 0):           50
  visible (alive and active=1):   0
```

and the invisible ones still held their last string:

```
0x218210625B0  native=0x0  text='114K'    <- destroyed, frozen
0x21821825C40  native=...  text='6K'      <- live, active=1
```

Those strings are **static**: diffing all 236 for 30 s on the idle board produced
0 events, exactly like the gated reader, so they do not manufacture hits on their
own (only a snapshot or a total taken from them would be wrong).  The gate is
still required, because it is what makes "is anything happening?" answerable and
because reading a popup after Unity destroys it is reading history:

```
popup + 0x10        -> native Transform (0 = destroyed)
transform + 0x20    -> GameObject
gameObject + 0x47   -> m_IsActive (1 = visible)
```

Both halves matter.  `--pool` without the gate lists 236 popups on an empty
board; with it, 0.  The same filter is what lets the tool refuse a measurement
instead of summing a graveyard.

**The pool is not preallocated.**  It grew 25 -> 125 -> 236 objects in one
session, so a list taken once goes stale.  Re-enumeration is a heap sweep (5.8 s
warm, 48 s cold) versus 7.7 ms to sample 124 popups, so `--refresh` re-scans on a
timer and baselines the popups it discovers instead of counting their existing
strings as hits.

**Baselining the discovered subset is the whole point.**  The first version
baselined *before* appending the new popups to the feed's list, and `baseline()`
only walked that list - so a rescan left every new popup at `last_text=""` and
its first string read as a change: one fabricated hit per discovered popup (15
in the measured run, i.e. exactly the "+15 popups" line).  `baseline()` therefore
takes the subset explicitly (`baseline(samples, added)`) in both
`memory/damage_feed.py` and `tools/rr_damagefeed.py`, and
`tests/test_memory_damage_feed.py` pins it.

### Reading the number

`LettersText.Text` is a class-typed field, so it stores the `System.String`
pointer, not characters: `label + 0x30 -> System.String`, then length at `+0x10`
and UTF-16 at `+0x14`.

The pointer from popup to label is **re-bound** when the pool reuses an object,
so the tool re-reads `popup + 0x58` on every poll instead of trusting the address
captured at discovery.  Keeping a stale label address is a real failure mode: the
label can be freed and its old string memory reused, which reads as a plausible
number attached to the wrong popup.

### What the number is worth

Measured with `--watch` during one live match (90 s, 38 visible popups):

```
hits=1548  total=24.677M  mean=274.090K/s
```

Individual events looked right for a mid-match board (`"222.3K"`, `"39.2K"`,
`"19299"`, `"817"`, ...), and the popup set grew from 20 to 38 as the rescan
picked up objects, which is the growth the timer exists for.

`HCCD` is used as a re-set counter, so a hit whose rounded text repeats still
counts.  Measured over 20 s: 234 text changes, 246 tick changes, and only 12
changed the tick without changing the text - i.e. the extra signal is about 5%
and corresponds to a popup re-used with an identical displayed number, not to
invented hits.

Still caveats, and they bound the number:

- the text is display-rounded to four significant digits, so one popup is
  approximate;
- the client may merge popups when many hits land at once, so a sum is a
  **lower bound** of the damage actually dealt;
- there is no slot attribution: `DamageController` has no slot field and the
  popup position lives on the native transform side.  This is a board-wide rate,
  not per-pawn DPS.  For per-lane work use `EnemyController._health` (0x70) or
  the slot data in `board_reader.py`.

Lazy class registration matters for tooling: il2cpp creates a class struct the
first time it is used, so before the first damage number of a session
`DamageController` and `LettersText` do not exist in memory at all.  The tool
reports that as "class not registered yet" rather than "wrong build".

There is a cache trap behind that message.  `Il2Cpp.find_class` stores a **miss**
as `None` in `_klass_cache`, so the first lookup in the menu hides the class for
the rest of the session even after it gets registered.  A long-running reader must
drop negative entries before retrying (`rr_damagefeed.forget_missing`); a one-shot
probe is unaffected.  Only misses are dropped, never resolved classes.

## Reading types, not just names

Finding a field whose type is a given class needs three hops on this build; the
class object the reader finds by name is a **runtime copy** in writable memory,
while field tables point at the canonical metadata class:

```
class + 0x20        byval_arg (inline Il2CppType)
Il2CppType + 0x00   data.klass, the canonical class pointer
Il2CppType + 0x0A   type code: 0x11 struct, 0x12 class, 0x14/0x1C array
field entry + 0x08  type pointer (metadata, read-only)
field entry + 0x10  parent class, +0x18 field offset
```

Two consequences for probes: sweeps that resolve *types* must include read-only
regions (`writable=False`), and matching the runtime copy's address finds nothing.
`tools/rr_statprobe.py --type <Class>` implements this.


## Enemy HP: there is no scalar field, only the label

Step 3 (2026-11-07). `EnemyController` has no numeric HP field. Its `_health`
field (offset `0x070`, `_slot` is `0x068`) points at a `LettersText` whose
`Text` is the formatted HP label the client itself draws: `'895K'`,
`'1.8M'`, `'627K'`, `'0'`. `memory/enemy_health.py` parses that label
(suffixes `K`/`M`, plain integers) and samples it read-only.

Three traps, all verified live / in tests:

- `'0'` is a **real** value here (a dead enemy), not pool garbage — unlike
  damage popups, where `'0'` is a leftover. Rejecting it would hide kills.
- Enemies are pooled: `m_CachedPtr` is never nulled and no managed field
  separates live from dead wrappers, whose labels stay readable forever.
  Liveness is native-side only (native pointer != 0 and GameObject active,
  via `memory/unity.py`). The label class cannot be found by name
  (`HFG`1` does not resolve, exactly or by substring) — resolve it through
  `class_of` on a live `_health` pointer instead.
- A drop counts only on a **continuous active->active** sighting: same
  enemy address, same label pointer, no missed poll and no unparseable
  label in between. A rise in HP means the pooled address was reused for
  a fresh enemy, so it re-baselines and never counts as negative damage.

Wiring: `memory/live_source.py` runs `_enemy_loop` in its own thread
(`match-enemy-hp`, `ENEMY_POLL_SEC = 0.2`, stale after `ENEMY_STALE_SEC =
3.0`, reset on `match_token` change, pool sweep gated by `_discovering()`
like the popup feed). Results are published as separate `GameState`
fields — `enemy_hp_total` / `enemy_hp_visible` / `enemy_hp_damage` — and
in `status()` / `status_text()` as `HP врагов N (M)`. The CV field
`state.enemy_health`, `damage_rate` and `pawn_damage` are **not** touched.
`total_hp()` is `None` when nothing was measured, never a fake zero.
Class/field names (no numeric offsets) live in the `enemies` block of
`memory/offsets.json`; live probe: `tools/rr_healthprobe.py` (`--watch`
for dynamics). Tests: `tests/test_memory_enemy_health.py` (14) plus the
`_enemy_loop` cases in `tests/test_memory_board_source.py`.
Live dynamic check is still pending: the recon match had ended
(`game_over`, frozen labels), so falling HP has only been verified
offline so far.

## Limits

- External read only: the client can see a handle in its process list if it
  looks. Nothing here hides the handle - that is a different piece of work.
- il2cpp reflection needs the class objects to be initialised; classes that were
  never touched at runtime are not found. Enter a match first.
- A game update that renames classes changes `offsets.json`, not the code.
- The prefab name path reads Unity's *native* layout (`+0x20`, `+0x50`), which is
  version dependent, unlike the il2cpp part. If names stop resolving, re-check
  those two offsets first.
- `HLMX` looks like a board id but is a per-tick match counter: it changes while
  you play, and boards from finished matches keep a frozen value. Never use it as
  an identity - the reader picks boards by live pawns and sticks to the chosen
  set of cell objects.
- The `GameScreen` / hand sweep is pure Python+numpy over gigabytes, so the board
  loop is throttled to 4 Hz while a sweep runs (`DISCOVERY_POLL_SEC`). Without
  that, one `GameScreen` scan took 55 s instead of 10 s, and mana appeared almost
  a minute after entering a match. With it: board ready -> mana in about 18 s,
  hand in about 21 s, then a warm tick is 5-20 ms. Damage sweeps also wait for
  the anchor sweeps to finish, one heap scan at a time.
