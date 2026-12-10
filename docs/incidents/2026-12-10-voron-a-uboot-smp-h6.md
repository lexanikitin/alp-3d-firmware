# Инцидент 2026-12-10 — Voron A: хост с 1 ядром из 4, таймауты homing

**Принтер:** Voron 2.4 350 (A), `ALP-VORON-A`, 10.10.10.51
**Плата:** Orange Pi 3 LTS (Allwinner H6), Armbian `trixie`, ядро `6.12.68-current-sunxi64`
**Статус:** устранено перепрошивкой загрузчика 2026-12-10

> До этого инцидента в `DEPLOYMENT.md` Voron A был неверно описан как BTT CB1.
> Фактическая плата — Orange Pi 3 LTS (H6). Это отдельно исправлено в `DEPLOYMENT.md`.

## Симптом

Многократные (14 в текущем `klippy.log`) ошибки при Z-хоуминге:

```
Error during homing probe: Communication timeout during homing
```

Сбой перемежающийся: в `QUAD_GANTRY_LEVEL` зонд (Voron Tap, `EBBCan:PB5`) успешно
срабатывал на контакте (z = 0.0–0.14), CAN-шина без ошибок (rx/tx errors = 0),
`print_stall=0`, сбросов TMC (кроме одного) не было.

## Диагностика

1. Ошибка соответствует коду `REASON_COMMS_TIMEOUT` из `klippy/mcu.py` (не «зонд не
   сработал», а хост не успел ответить MCU в окне trsync ~25 мс при двух MCU: пробой идёт
   через EBB36, степперы Z на Spider).
2. `sysload` во время сбоев 2.2–2.7 при **одном работающем ядре**.
3. `dmesg`: `CPU1/2/3: failed to come online`, `SMP: Total of 1 processors activated`.
   То же самое во всех загрузках с 2026-02-05 (установка образа). Ручной вывод ядра через
   `/sys/devices/system/cpu/cpuN/online` — `psci: failed to boot CPU1 (-22)` (EPERM/невалидный параметр).
4. `/proc/pressure/cpu`: `some avg300 ≈ 10 %`, `avg60 ≈ 14 %` вместо ~0 при 4 ядрах.

## Причина

Дефект связки Armbian `U-Boot 2026.01_armbian-2026.01` + `TF-A BL31` на Allwinner H6:
вторичные ядра не проходят PSCI bring-up (EINVAL). Все 4 ядра не поднимались ни на одной
загрузке. Хостнейм-стормус на одном ядре → Klipper не укладывался в окно trsync →
`Communication timeout during homing`. Конфиг Klipper, TAP и CAN тут ни при чём.

Известная проблема: armbian/build#9323, linux-sunxi wiki (H6). Затрагивает образы
Armbian 26.x на H6 до U-Boot ≥ 2026.04 / пакета `linux-u-boot-orangepi3-lts-current >= 26.11`.

## Исправление (выполнено 2026-12-10)

1. Установлен `linux-u-boot-orangepi3-lts-current` **26.11.6** (U-Boot 2026.10, сборка 2026-12-02).
   apt-кандидат (26.11.4) отсутствовал на настроенном зеркале (404), поэтому пакет взят с
   `mirrors.dotsrc.org` / `mirrors.aliyun.com`; sha256 обоих файлов совпал:
   `c3fecf120fc9083b2cfd62e10b215b40e44f2ed1e32825bc396f8c74b1d5326b`
   (sha256 прилагаемого deb до установки можно не хранить — пакет установлен).
2. Резервные копии до записи (на принтере и на рабочей станции):
   - принтер: `/home/aniki/boot-backup/mmcblk0-first-4MiB-20261210.img`
   - рабочая станция: `/home/aniki/backups/voron-a-bootloader-20261210/`
3. Запись: `dd if=/usr/lib/linux-u-boot-current-orangepi3-lts/u-boot-sunxi-with-spl.bin of=/dev/mmcblk0 bs=1024 seek=8 conv=fsync`
   (штатный путь Armbian `platform_install.sh`, корень на `mmcblk0p1` с 4 МиБ, запись до перегородки не доходит).
4. Перезагрузка. Проверка: `SMP: Total of 4 processors activated`, `PSCIv1.1`, `online: 0-3`,
   `cpufreq` 1.8 ГГц на всех ядрах, `/proc/pressure/cpu` avg60 ≈ 0.6 %, Klipper `ready`.

Откат при необходимости (с SD-карты через кардридер):
`dd if=mmcblk0-first-4MiB-20261210.img of=/dev/mmcblk0 bs=1M conv=fsync`

## Осталось проверить

- Повторный `G28 Z` после фикса (не запускался без оператора рядом).
- Долгосрочно: обновить `armbian` зеркало в `/etc/apt/sources.list.d/armbian.sources`,
  т.к. текущее (`fi.mirror.armbian.de`) отдаёт индекс 26.11.4, но не сам пакет (404).
