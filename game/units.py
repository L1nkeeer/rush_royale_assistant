"""Canonical identifiers shared by deck settings, CV and evaluation."""
import re

DISPLAY_NAMES = {
    "shaman": "Shaman", "witch": "Witch", "clock": "Clock", "coldmage": "ColdMage",
    "priestess": "Priestess", "inquisitor": "Inquisitor", "dryad": "Dryad",
    "harlequin": "Harlequin", "boreas": "Boreas", "trapper": "Trapper",
    "chemist": "Chemist", "sword": "Sword", "demonhunter": "DemonHunter",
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
    "monk": "Монах", "scrapper": "Утильщик", "mime": "Мим",
    "bladedancer": "Танцовщица с клинками", "knightstatue": "Статуя рыцаря",
    "grindstone": "Точильный камень", "summoner": "Призыватель",
    "portalkeeper": "Хранитель портала", "tesla": "Тесла",
    "bruiser": "Борец", "corsair": "Корсар",
    "zealot": "Фанатик", "engineer": "Инженер",
}

def unit_slug(name):
    key = re.sub(r"[\s_-]+", "", str(name).lower())
    aliases = {re.sub(r"[\s_-]+", "", v.lower()): k for k, v in RUSSIAN_NAMES.items()}
    return aliases.get(key, key)
