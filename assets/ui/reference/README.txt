Исходные листы ассетов, сгенерированные для проекта (референсы, не рантайм).

background_cosmic.jpg  — космический фон; из него сделан ../background_poster.jpg
pill_states.jpg        — дизайн pill-статусов OFF/OK/WARN (JPEG с шахматкой,
                         поэтому в рантайме не используется: свечение пилюль
                         реализовано в QSS + QGraphicsDropShadowEffect)
starfield.jpg          — звёздная текстура (запасной вариант фона)
toast_icons.jpg        — макет мини-тостов (в рантайме не используются:
                         приложение показывает QMessageBox)
ui_asset_sheet.jpg     — общий лист стиля: логотип, кнопки, палитра, типографика
icons_sheet.jpg        — сетка 5x5 линейных иконок; из неё извлечены 20 PNG
                         в ../icons/ скриптом tools/extract_ui_icons.py

Что используется в приложении:
  ../video/background.mp4        — видео-фон (главный)
  ../video/background_alt.mp4    — альтернативный
  ../background_poster.jpg       — постер до первого кадра / при ошибке кодека
  ../logo_mark.svg               — знак, из него собран ../app_icon.ico
  ../icons/icon_*.png            — иконки кнопок (128 px и 24 px, белые, alpha)
