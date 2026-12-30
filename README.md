![Шакализатор — слева оригинал, справа результат JPEG-сжатия с добавленным шумом](preview.png)

**Русский** · [English](README.en.md)

# Шакализатор 🐺

Скрипт на случай, если у мема ещё осталось качество 🤝

[📦 Скачать ZIP](https://github.com/toortik-sys/shakalizator-github/archive/refs/heads/main.zip)

## Как пользоваться

Вставь фотку и крути ползунки. Сохрани JPG или скопируй результат в буфер.

## Установка

Понадобятся **Windows x64** и **Python 3.10 или новее**.

1. Распакуй архив целиком.
2. Открой PowerShell в папке с `main.py` и один раз выполни эти команды.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Дважды кликни по `Запустить.bat`. Готово 🫡

---

[MozJPEG](third_party/mozjpeg/THIRD_PARTY_NOTICES.md) · [Лицензия кодека](third_party/mozjpeg/LICENSE.md) · [Документация IJG](third_party/mozjpeg/README.ijg)

This software is based in part on the work of the Independent JPEG Group.
