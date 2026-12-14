# Beltelecom Video для Home Assistant

**Кто подъехал к дому?** Посмотрите на панель, где уже есть свет, погода и домофон. Интеграция выводит прямой эфир из «Видеоконтроля» Белтелекома в обычную карточку камеры.

[![Пример карточки камеры во дворе на панели Home Assistant. Нажмите, чтобы открыть видео.](docs/media/live.gif)](https://github.com/aquahitt/ha-beltelecom-video/releases/download/v1.0.0/demo.mp4)

[![Добавить в HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=aquahitt&repository=ha-beltelecom-video&category=integration)
[![Проверки](https://github.com/aquahitt/ha-beltelecom-video/actions/workflows/checks.yml/badge.svg)](https://github.com/aquahitt/ha-beltelecom-video/actions/workflows/checks.yml)
[![Релиз](https://img.shields.io/github/v/release/aquahitt/ha-beltelecom-video?color=137961)](https://github.com/aquahitt/ha-beltelecom-video/releases/latest)
[![MIT](https://img.shields.io/badge/license-MIT-137961)](LICENSE)

[Видео · 18 секунд, MP4](https://github.com/aquahitt/ha-beltelecom-video/releases/download/v1.0.0/demo.mp4) · [Обложка без движения](docs/media/cover.png) · [Руководство](docs/guide.md) · [English](docs/en.md)

> Иллюстрации и ролик показывают сценарий на вымышленных данных. Это независимая интеграция сообщества. Белтелеком не участвует в разработке.

## Что появится в доме

| Возможность | Как это работает |
| --- | --- |
| Эфир и превью | Одна сущность `camera` на каждую добавленную камеру. Кадр для превью и видео берутся из одного потока. |
| Настройка в интерфейсе | Укажите название, логин, пароль и ID камеры. Формы доступны на русском, белорусском и английском языках. |
| Обновление ссылки | Каждые 10 минут интеграция запрашивает HLS-источник. При смене адреса обновляется уже созданный поток. |
| Сохранение сеанса | При перезапуске Home Assistant используется сохранённый токен. Логин, пароль и ссылка провайдера не добавляются в атрибуты камеры. |

Работает через облако [«Видеоконтроль»](https://myvideo.beltelecom.by/). Нужны действующий доступ к камере, её числовой ID, интернет и Home Assistant Core **2026.3.0+** с поддержкой `stream`. Интеграция принимает HLS по HTTPS. Отдельный сервер go2rtc, shell-скрипты и ручное обновление ссылки не требуются.

## Первый запуск

![Три шага от установки через HACS до эфира. Схематичная анимация.](docs/media/connect.gif)

1. **Установите интеграцию.** [Откройте репозиторий в HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=aquahitt&repository=ha-beltelecom-video&category=integration), подтвердите добавление, загрузите **Beltelecom Video** и перезапустите Home Assistant. [Ручная установка и ZIP](docs/guide.md#install).
2. **Подключите камеру.** Откройте [добавление интеграции](https://my.home-assistant.io/redirect/config_flow_start/?domain=beltelecom_video) или выберите **Настройки → Устройства и службы → Добавить интеграцию → Beltelecom Video**. Введите данные «Видеоконтроля» и [ID камеры](docs/guide.md#camera-id). Название можно выбрать своё, например «Двор».
3. **Добавьте карточку.** Откройте сущность камеры и выберите «Добавить на панель». Для постоянного эфира на открытой панели используйте карточку ниже.

```yaml
type: picture-entity
entity: camera.dvor
camera_view: live
show_name: true
show_state: false
```

Замените `camera.dvor` реальным идентификатором сущности из Home Assistant. Чтобы открывать видео по нажатию, смените `live` на `auto`. [Параметры карточки](https://www.home-assistant.io/dashboards/picture-entity/).

## Перед подключением

- **Переходите со скрипта?** Сначала [приостановите старый опрос](docs/guide.md#migration). Параллельные сеансы могут исчерпать лимит сервиса.
- **Ссылка выдана, но видео нет?** Проверка при настройке подтверждает получение ссылки. Декодирование начинается при открытии камеры. Проверьте [диагностику](docs/guide.md#troubleshooting).
- **Что с задержкой?** HLS передаёт видео сегментами. Запуск, переключение источника и показ кадров могут занимать несколько секунд. Архив оператора, PTZ, разговор и события движения в эту версию не входят.
- **Кто увидит видео?** Учитывайте права пользователей Home Assistant. Учетные данные и токен хранятся в записи интеграции. Защитите каталог конфигурации и резервные копии. [Подробнее о данных](SECURITY.md).

## Обратная связь

[Сообщить об ошибке](https://github.com/aquahitt/ha-beltelecom-video/issues/new/choose) · [Участие в разработке](CONTRIBUTING.md) · [Как устроен поток](docs/architecture.md) · [Версии](CHANGELOG.md)

Не прикладывайте реальные кадры, пароли, токены, ID камер или ссылки на трансляцию. Для отчёта достаточно версий, шага и обезличенного сообщения об ошибке.

Код и оригинальные демонстрационные материалы распространяются по [лицензии MIT](LICENSE). Названия сервисов принадлежат их владельцам.
