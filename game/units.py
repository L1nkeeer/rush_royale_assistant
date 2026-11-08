"""Canonical identifiers shared by deck settings, CV and evaluation."""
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

def unit_slug(name):
    key = re.sub(r"[\s_-]+", "", str(name).lower())
    aliases = {re.sub(r"[\s_-]+", "", v.lower()): k for k, v in RUSSIAN_NAMES.items()}
    aliases.update(EXTRA_UNIT_ALIASES)
    return aliases.get(key, key)


# The client names its animation clips after the unit: "PawnMageCold_Idle",
# "PawnPriestess_Idle".  That string is readable straight out of the pawn's
# AnimationStrategy and is content, not an offset, so a patch does not break it.
ANIMATION_ALIASES = {
    "magecold": "coldmage",
    "coldtmage": "coldmage",
    # The client's prefab/asset names do not always match the names the rest of
    # the project (deck, CV dataset, config.json) uses for the same unit:
    #   PawnMasterDial  -> the unit we call "clock"  (Часы власти)
    #   PawnWitchDoctor -> the unit we call "shaman" (Шаман)
    # Verified against the client's own sprites: a cell whose prefab is
    # `Witch` shows the winged creature we call "witch", and the voodoo
    # skeleton with the skull staff — "shaman" in `dataset/units` — is the one
    # the client calls `WitchDoctor`.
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
