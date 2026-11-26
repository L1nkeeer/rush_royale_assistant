"""Canonical identifiers shared by deck settings, CV and evaluation."""
import functools
import re

DISPLAY_NAMES = {
    "shaman": "Shaman", "witch": "Witch", "clock": "Clock", "coldmage": "ColdMage",
    "priestess": "Priestess", "inquisitor": "Inquisitor", "dryad": "Dryad",
    "harlequin": "Harlequin", "boreas": "Boreas", "trapper": "Trapper",
    "chemist": "Chemist", "sword": "Sword", "demonhunter": "DemonHunter",
    # The client's own name is `MysticalSword`, displayed as "Enchanted Sword"
    # ("Волшебный Меч").  It is a separate prefab from `sword`.
    "mysticalsword": "MysticalSword",
    "cultist": "Cultist", "monk": "Monk", "scrapper": "Scrapper", "mime": "Mime",
    "bladedancer": "BladeDancer", "knightstatue": "KnightStatue",
    "grindstone": "Grindstone", "summoner": "Summoner",
    "portalkeeper": "PortalKeeper", "tesla": "Tesla",
    "bruiser": "Bruiser", "corsair": "Corsair",
    "zealot": "Zealot", "engineer": "Engineer",
    "twins": "Twins", "kobold": "Kobold", "bard": "Bard", "genie": "Genie",
    "banshee": "Banshee", "robot": "Robot", "meteor": "Meteor", "minotaur": "Minotaur",
    "riding_hood": "RidingHood", "ridinghood": "RidingHood",
    "spirit_master": "SpiritMaster", "spiritmaster": "SpiritMaster",
    "gargoyle": "Gargoyle", "crystalmancer": "Crystalmancer",
    "stasis": "Stasis", "vampire": "Vampire", "pyrotechnist": "Pyrotechnist",
    "hunter": "Hunter", "reaper": "Reaper", "sharpshooter": "Sharpshooter",
    "bombardier": "Bombardier", "alchemist": "Alchemist", "executioner": "Executioner",
    "rogue": "Rogue", "catapult": "Catapult", "ivy": "Ivy", "thunderer": "Thunderer",
    "wind_archer": "WindArcher", "portal_mage": "PortalMage", "plague_doctor": "PlagueDoctor",
    "earthquake": "Earthquake",
}
RUSSIAN_NAMES = {
    "shaman": "Шаман", "witch": "Ведьма", "clock": "Часы власти",
    "coldmage": "Маг холода", "priestess": "Жрица",
    "inquisitor": "Инквизитор", "dryad": "Дриада", "harlequin": "Арлекин",
    "boreas": "Борей", "trapper": "Ловчий", "chemist": "Химик",
    "sword": "Меч", "demonhunter": "Охотник на демонов", "cultist": "Культист",
    "mysticalsword": "Волшебный Меч",
    "monk": "Монах", "scrapper": "Утильщик", "mime": "Мим",
    "bladedancer": "Танцовщица с клинками", "knightstatue": "Статуя рыцаря",
    "grindstone": "Точильный камень", "summoner": "Призыватель",
    "portalkeeper": "Хранитель портала", "tesla": "Тесла",
    "bruiser": "Борец", "corsair": "Корсар",
    "zealot": "Фанатик", "engineer": "Инженер",
    "twins": "Близнецы", "kobold": "Кобольд", "bard": "Бард", "genie": "Джинн",
    "banshee": "Банши", "robot": "Робот", "meteor": "Метеор", "minotaur": "Минотавр",
    "riding_hood": "Красная Шапочка", "ridinghood": "Красная Шапочка",
    "spirit_master": "Мастер Стихий", "spiritmaster": "Мастер Стихий",
    "gargoyle": "Гаргулья", "crystalmancer": "Хрустальный маг",
    "stasis": "Стазис", "vampire": "Вампир", "pyrotechnist": "Пиротехник",
    "hunter": "Охотник", "reaper": "Жнец", "sharpshooter": "Снайпер",
    "bombardier": "Бомбардир", "alchemist": "Алхимик", "executioner": "Палач",
    "rogue": "Разбойник", "catapult": "Катапульта", "ivy": "Плющ",
    "thunderer": "Громовержец", "wind_archer": "Лучник ветра",
    "portal_mage": "Портальный маг", "plague_doctor": "Чумной доктор",
    "earthquake": "Землетрясение",
}

# Colloquial, slang and localized unit aliases
EXTRA_UNIT_ALIASES = {
    "дракончик": "scrapper",
    "дракон": "scrapper",
    "утильщик": "scrapper",
    "скраппер": "scrapper",
    "dragon": "scrapper",
    "herodragon": "scrapper",
    "pawnherodragon": "scrapper",
}

_SLUG_CLEAN_RE = re.compile(r"[\s_-]+")
_SLUG_ALIASES = {_SLUG_CLEAN_RE.sub("", v.lower()): k for k, v in RUSSIAN_NAMES.items()}
_SLUG_ALIASES.update(EXTRA_UNIT_ALIASES)


@functools.lru_cache(maxsize=1024)
def unit_slug(name):
    key = _SLUG_CLEAN_RE.sub("", str(name).lower())
    return _SLUG_ALIASES.get(key, key)


# The client names its animation clips after the unit: "PawnMageCold_Idle",
# "PawnPriestess_Idle".  That string is readable straight out of the pawn's
# AnimationStrategy and is content, not an offset, so a patch does not break it.
ANIMATION_ALIASES = {
    "magecold": "coldmage",
    "coldtmage": "coldmage",
    "masterdial": "clock",
    "witchdoctor": "shaman",
    "demonhunter": "demonhunter",
    "bladedancer": "bladedancer",
    "knightstatue": "knightstatue",
    "scrapper": "scrapper",
    "dragon": "scrapper",
    "herodragon": "scrapper",
    "pawnherodragon": "scrapper",
    "дракончик": "scrapper",
    "дракон": "scrapper",
    "утильщик": "scrapper",
    "скраппер": "scrapper",
    "twins": "twins",
    "kobold": "kobold",
    "bard": "bard",
    "genie": "genie",
    "banshee": "banshee",
    "ridinghood": "riding_hood",
    "spiritmaster": "spirit_master",
}


def slug_from_animation(clip_name):
    """'PawnMageCold_Idle' -> 'coldmage'; unknown clips degrade to their stem."""
    text = str(clip_name or "").strip()
    if not text:
        return ""
    text = re.sub(r"\s*\(clone\)\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^pawn", "", text, flags=re.IGNORECASE)
    stem = re.split(r"[_.(]", text, maxsplit=1)[0]
    key = re.sub(r"[^a-z0-9]", "", stem.lower())
    if not key:
        return ""
    return ANIMATION_ALIASES.get(key, key)
