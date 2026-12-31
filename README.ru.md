# AJ159 Studio

Нативная панель управления AJAZZ AJ159 Apex и её 8K док-станцией для Linux. Rust, GTK 3, без Wine.

![Скриншот](docs/screenshot.png)

## Установка

Установка на Arch Linux x86_64 одной командой. Проверяются SHA-256 установщика и пакета перед запросом pacman:

```sh
sh -c 'set -eu; f=$(mktemp); cleanup() { rm -f -- "$f"; }; trap cleanup EXIT; curl --proto "=https" --proto-redir "=https" -fsSL https://github.com/MrQuster/AJ159-Studio/releases/download/v0.1.0/install.sh -o "$f"; printf "%s  %s\n" 82409c21b075f8eca45dc2c9adc35e37892604776dc2b63a508d66d0592068f6 "$f" | sha256sum --check --strict; sh "$f"'
```

Или скачайте [пакет Arch](https://github.com/MrQuster/AJ159-Studio/releases/tag/v0.1.0):

```sh
sudo pacman -U ./aj159-studio-0.1.0-2-x86_64.pkg.tar.zst
```

Запуск: `aj159-studio` или пункт меню AJ159 Studio. Переподключите приёмник после установки, чтобы заработало правило udev. Не запускайте GUI от root.

## Поддержка

- **2,4 ГГц:** обнаружение приёмника, чтение DPI, частоты и батареи, изменение DPI/частоты с проверкой результата. Настройка 8000 Гц не означает измеренные 8000 Гц.
- **Док:** синхронизация часов только на доке 1759, с ручной проверкой показаний; локальный предпросмотр, экспорт и симуляция отправки GIF/картинок 128×128.
- **Профили, кнопки и макросы:** локальный редактор, без записи в память мыши.
- **Недоступны:** отправка GIF на физический дисплей, запись RGB, перепрошивка мыши и дока, настройка по кабелю или Bluetooth.

Поддерживаемый приёмник: USB `3151:5007`, релиз `0300`, интерфейс 02. Дополнительно проверяются дескриптор и внутренние идентификаторы модели. Офлайн-тесты не подтверждают запись настроек на конкретной физической мыши. Команд стирания и прошивки нет.

## Сборка

```sh
makepkg -si
cargo test --manifest-path backend/Cargo.toml --locked --offline
for component in dock updater ui; do
    python -B -m unittest discover -s "$component" -p 'test_*.py'
done
aj159-studio --simulate
```

[Совместимость](research/protocol/COMPATIBILITY.md) · [QA](docs/QA.md) · [Прошивки](updater/README.md)

MIT. Независимый проект, не официальный продукт AJAZZ.
