# Alpaca 3D Farm — Klipper Fleet Firmware & Configurations

Централизованный репозиторий прошивок, конфигураций железа, макросов и сетевых настроек **Klipper + Moonraker** для парка 3D-принтеров **Alpaca 3D Farm**.

Связанный репозиторий слайсера и профилей: [lexanikitin/alp-3d-profiles](https://github.com/lexanikitin/alp-3d-profiles)

---

## 🖨️ Состав парка и текущий статус

| Принтер | Модель | Сопло | Статус | Архитектурный паттерн |
| :--- | :--- | :---: | :---: | :--- |
| **Ender 3 S1 Pro (A)** | Creality Ender-3 S1 Pro | 0.4 мм Brass | 🟢 **ACTIVE** | Общее ядро `ender/common` + оверрайды A |
| **Ender 3 S1 Pro (B)** | Creality Ender-3 S1 Pro | 0.4 мм Brass | 🟢 **ACTIVE** | Общее ядро `ender/common` + оверрайды B |
| **Ender 3 S1 Pro (C)** | Creality Ender-3 S1 Pro | 0.6 мм Steel | 🟢 **ACTIVE** | Общее ядро `ender/common` + сопло 0.6 мм сталь |
| **Voron 2.4 350 (D)** | Voron 2.4 350 CoreXY | 0.6 мм CHT | 🟢 **ACTIVE** | Изолированная конфигурация `voron_d` |
| **Voron 2.4 350 (A)** | Voron 2.4 350 CoreXY | 0.4 мм | 🟡 **ASSEMBLY** | Изолированная конфигурация `voron_a` |
| **Voron 2.4 350 (B)** | Voron 2.4 350 CoreXY | 0.4 мм | 🟡 **ASSEMBLY** | Изолированная конфигурация `voron_b` |
| **Voron 2.4 350 (C)** | Voron 2.4 350 CoreXY | 0.4 мм | 🟡 **ASSEMBLY** | Изолированная конфигурация `voron_c` |

---

## 🏛️ Принципы организации кода

> [!IMPORTANT]
> **Железное правило версионирования**: Конфигурации Klipper и Moonraker изменяются **ИСКЛЮЧИТЕЛЬНО через репозиторий lp-3d-firmware**. Прямое редактирование конфигов на машинах через Mainsail/SSH категорически запрещено. Все изменения фиксируются коммитами в main и подтягиваются принтерами через Update Manager.

### 1. Семейство Ender-3 S1 Pro: «Единое общее ядро для всех 3 станков»
* Все 3 принтера (**Ender A**, **Ender B**, **Ender C**) имеют **ОБЩИЙ и ЕДИНЫЙ** конфигурационный базис.
* Весь базовый код вынесен в ALP/ender/common/ (hardware/, macros/, KAMP, Demon Essentials, [gcode_arcs]).
* Индивидуальные файлы принтеров содержат только инклуд общего ядра и уникальные калибровки:
  - Серийный номер порта MCU (/dev/serial/by-id/...)
  - Индивидуальный [bltouch] z_offset
  - Индивидуальные PID стола и экструдера
  - 
otation_distance экструдера
* Запрещено создавать расхождения в макросах или поведении между станками линейки Ender.

### 2. Семейство Voron 2.4: «Полная изоляция станка»
* Принтеры собираются с **различными комплектующими** (разные CAN-платы EBB/Nitehawk, хотэнды Rapido/Dragon, датчики Tap/Cartographer, сопла 0.4 vs 0.6 CHT).
* Каждый Ворон изолирован в своей папке (oron_a, oron_b, oron_c, oron_d).
* Изменение в конфигурации одного Ворона гарантированно не затронет рабочий oron_d.

---

## 🔄 Автообновление через Moonraker Update Manager

Каждый принтер отслеживает этот репозиторий через Moonraker. В `moonraker.conf` хоста прописан блок:

```ini
[update_manager alp-3d-firmware]
managed_services: klipper
origin: https://github.com/lexanikitin/alp-3d-firmware.git
path: /home/aniki/alp-3d-firmware
primary_branch: main
type: git_repo
```

При обновлении ветки `main` в веб-интерфейсе Mainsail загорается кнопка **Update**, по нажатию которой Klipper обновляет макросы и перезапускает службу.

### Массовая раскатка из портала или по SSH (`fleet_rollout.py`)
- Общее меню KlipperScreen для интеграции с порталом (`[menu __main alpaca_hub]`) вынесено в `ALP/common/klipperscreen_alpaca.conf` и подключено в `ALP/ender/ender_c/KlipperScreen.conf`.
- Повседневное обновление свободных станков выполняется в 1 клик из портала `Alpaca Hub → 3D-Ферма` (через Moonraker Update API; станки в печати пропускаются автоматически).
- Для полной раскатки по SSH (`:52122`), включая `systemd`-юниты, симлинки или изолированный перезапуск только `KlipperScreen`:
  ```bash
  python3 scripts/fleet_rollout.py --dry-run          # проверить статусы и коммиты
  python3 scripts/fleet_rollout.py --ui-only          # обновить и перезапустить только KlipperScreen
  python3 scripts/fleet_rollout.py --system           # полная синхронизация на свободных станках
  ```

---

## 📜 Контракт макросов G-Code

Все принтеры реализуют стандартизированный интерфейс `PRINT_START` для вызова из OrcaSlicer:
```gcode
PRINT_START EXTRUDER=[nozzle_temperature_initial_layer] BED=[bed_temperature_initial_layer_single] CHAMBER=[chamber_temperature] NOZZLE_SIZE=[nozzle_diameter] FILAMENT_TYPE=[filament_type]
```

