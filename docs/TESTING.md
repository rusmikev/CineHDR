# CineHDR — матрица проверок

Уровни доказательств, определения PASS/FAIL/UNCLEAR и формат запроса —
`AGENTS.md` §8. Ячейка: `NOT_RUN | PASS | FAIL | UNCLEAR | N/A` + дата +
тег/короткий sha (`cand-YYYYMMDD-<n>` / `<sha>`) + `flatpak-commit`, например
`PASS 2026-11-02 cand-20261102-1 (flatpak 0418a3d9)`. Полные отчёты и пакеты
доказательств — локально в `validation-reports/<дата>-<DE>-<GPU>-<сценарий>/`
(в `.gitignore`). Статусы ячеек обновляет агент по отчёту владельца; строки,
столбцы и критерии меняет только владелец.

## Окружения

| Столбец | DE / композитор | GPU | HDR-дисплей | Примечание |
|---|---|---|---|---|
| GNOME-AMD | GNOME ≥ 48 / Mutter | AMD (Mesa) | да | основной стенд |
| GNOME-Intel | GNOME ≥ 48 / Mutter | Intel (Mesa) | по возможности | ноутбук |
| GNOME-NVIDIA | GNOME ≥ 48 / Mutter | NVIDIA proprietary, PRIME | по возможности | ноутбук |
| KDE-AMD | Plasma ≥ 6.7 / KWin | AMD (Mesa) | да | в 1.0 — проверка SDR + корректного fallback по D8 (`missing TF srgb` в GTK); нативный HDR — post-1.0, ждёт изменений в GTK (вывод P2.0) |
| KDE-NVIDIA | Plasma ≥ 6.7 / KWin | NVIDIA proprietary, PRIME | по возможности | в 1.0 — SDR + корректный fallback (D8) |

## Сценарии

| Сценарий | Уровень | GNOME-AMD | GNOME-Intel | GNOME-NVIDIA | KDE-AMD | KDE-NVIDIA |
|---|---|---|---|---|---|---|
| SDR play (управление, seek, выход) | L2/L3 | PASS 2026-10-24 a24fe81; дополнительный ограниченный native-контроль PASS 2026-11-09 9002a6c; ограниченный B3 L2 PASS 2026-11-18 `ff9c8ac`; L2 PASS 2026-12-16 `1f6199a` — [J-01](#j-01) | PASS 2026-11-18 `63f62ba` — [J-02](#j-02) | PASS 2026-11-19 `63f62ba` — [J-03](#j-03) | PASS 2026-11-12 e97638b; дополнительный ограниченный L2 PASS 2026-11-12 25691bc; дополнительный L2 PASS 2026-11-12 a6b0a6d; дополнительный P2.5 PASS 2026-11-13 eea0c39 — [J-04](#j-04) | PASS 2026-11-19 `63f62ba` — [J-05](#j-05) |
| Корректный SDR-fallback при блокировке гейта `auto` (`missing TF srgb` на KWin ≥ 6.7, UI не выцветший с `GDK_DEBUG=color-mgmt` — P2.3′) | L3/L3p | N/A (Mutter объявляет `TF_SRGB`) | N/A | N/A | PASS 2026-11-13 eea0c39 — [J-06](#j-06) | UNCLEAR 2026-11-19 `63f62ba` — [J-07](#j-07) |
| Эталон mpv подтверждён по выходному пути (API/контекст + L3p его поверхности) | L3/L3p | PASS 2026-10-25 4fe5462; PASS 2026-12-16 — [J-08](#j-08) | PASS 2026-11-18 `63f62ba` — [J-09](#j-09) | NOT_RUN | N/A (D8) | N/A (D8) |
| HDR10 `auto` — протокольная трасса (composite toplevel, offload disabled) | L3p | PASS 2026-10-25 c9741d3; PASS 2026-11-09 9002a6c; B3 L3p PASS 2026-11-18 `ff9c8ac`; PASS 2026-12-16 `1f6199a` — [J-10](#j-10) | PASS 2026-11-18 `63f62ba` — [J-11](#j-11) | NOT_RUN | N/A (D8: трасса Gate 2 на GTK 4.22.4 / KWin 6.7.4 и аудит `gdkwaylandcolor.c:693-709` в GTK 4.22.5 / 4.24.1 подтвердили уничтожение `wp_color_manager_v1` из-за отсутствия `TF_SRGB`; см. P2.0) | N/A (D8) |
| HDR10 `auto` — протокольная трасса при `Graphics Offload = enabled` (P1.10) | L3p | PASS 2026-11-02; PASS 2026-12-16 `4d1de0c` — [J-12](#j-12) | NOT_RUN | NOT_RUN | N/A (D8) | N/A (D8) |
| HDR10 `auto` — визуальная приёмка на паттерне | L4 | PASS 2026-10-30 db3d2ad; PASS 2026-12-16 `1f6199a` — [J-13](#j-13) | PASS 2026-11-18 `63f62ba` — [J-14](#j-14) | NOT_RUN | N/A (D8) | N/A (D8) |
| HLG `auto` — протокольная трасса | L3p | PASS 2026-10-25 774e61d — [J-15](#j-15) | NOT_RUN | NOT_RUN | N/A (D8) | N/A (D8) |
| HLG `auto` — визуальная приёмка на паттерне | L4 | PASS 2026-10-31 25dc776 — [J-16](#j-16) | NOT_RUN | NOT_RUN | N/A (D8) | N/A (D8) |
| WCG-SDR остаётся SDR | L3 | PASS 2026-10-31 08fdc46 — [J-17](#j-17) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |
| DoVi Profile 8 | L3p/L4 | L3p PASS 2026-10-31 d3df0abc — [J-18](#j-18) | NOT_RUN | NOT_RUN | N/A (D8) | N/A (D8) |
| DoVi Profile 5 → SDR с причиной | L3 | PASS 2026-11-02 — [J-19](#j-19) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |
| `force-sdr` / `force-hdr` на лету | L3 | PASS 2026-10-31 e7c4d221 — [J-20](#j-20) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |
| `force-hdr` при выключенном HDR в DE — наблюдение задокументировано | L3 | PASS (наблюдение) 2026-11-02 — [J-21](#j-21) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |
| Ресайз + fullscreen во время проигрывания | L3 | PASS 2026-10-31 0418a3d9; B3 PASS 2026-11-18 `ff9c8ac` — [J-22](#j-22) | NOT_RUN | NOT_RUN | NOT_RUN | PASS 2026-11-19 `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T054207Z-plasma-lo3d4uqb` (SDR 1080p, владелец выполнил ресайз, вход и выход из fullscreen. Лог подтверждает изменение размеров рендера) |
| Перенос окна HDR ↔ SDR панель | L3 | N/A (2026-10-31: на одномониторном стенде GNOME-AMD отложено до Phase 3 — тестов NVIDIA/Intel с дисплеем ноутбука + внешним HDR-монитором) | PASS 2026-11-18 `63f62ba` — [J-23](#j-23) | NOT_RUN | NOT_RUN | NOT_RUN |
| Переключение HDR в DE во время проигрывания | L3 | PASS 2026-11-01 — [J-24](#j-24) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |
| Плейлист HDR → SDR → HDR (`tools/validation/run_playlist_smoke.py`) | L3 | PASS 2026-11-01 — [J-25](#j-25) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |
| Выход во время проигрывания (нет краша) | L2 | PASS 2026-10-31 0418a3d9; стресс-тест закрытия PASS 2026-12-16 `1f6199a` — [J-26](#j-26) | NOT_RUN | NOT_RUN | NOT_RUN | PASS 2026-11-19 `63f62ba` — [J-27](#j-27) |
| Отключение монитора во время проигрывания | L3 | PASS 2026-11-02 — [J-28](#j-28) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |
| 4K60 без пропусков кадров | L3 | PASS 2026-12-16 `1f6199a` — [J-29](#j-29) | FAIL 2026-11-18 `63f62ba` — [J-30](#j-30) | FAIL 2026-11-18 `63f62ba` — [J-31](#j-31) | NOT_RUN | UNCLEAR 2026-11-19 `63f62ba` — [J-32](#j-32) |
| hwdec активен (vaapi / nvdec) | L3 | PASS 2026-11-19 `04516d1` — [J-33](#j-33) | PASS 2026-11-18 `63f62ba` — [J-34](#j-34) | PASS 2026-11-18 `63f62ba` — [J-35](#j-35) | NOT_RUN | PASS 2026-11-19 `63f62ba` — [J-36](#j-36) |
| Автосценарий `publication` (`tools/validation`, P1.9) | L3 | PASS 2026-11-02 — [J-37](#j-37) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN |

HDR в столбце подтверждён, когда для HDR10 одновременно PASS в строках L3p и L4.

Строка «`force-hdr` при выключенном HDR» фиксирует наблюдение без заранее
заданного ожидания. После первого наблюдения на конфигурации владелец может
записать его как негативный контроль для этой конфигурации — и только для неё.

## Автоматизация уровней доказательств

| Уровень | Текущий способ | Целевой автоматизированный контур (ред. 4 плана) |
|---|---|---|
| **L1** | `meson test` + `ruff` в локальной и Flatpak-сборке | + инварианты структуры `AGENTS.md` §2 в `lint`-job CI (B2), + тест границы продукта C22, + таблица входов единого гейта `evaluate_hdr_gate` (C21) |
| **L2** | владелец вручную | скрипт-раннер по образцу `tools/validation/run_playlist_smoke.py`: изолированные `XDG_*`, `GSETTINGS_BACKEND=keyfile`, автоснятие снимка диагностики, код выхода, `stderr.log` → пакет в `validation-reports/<дата>-<ячейка>/` |
| **L3 (`publication`)** | `tools/validation/run_wayland_publication_validation.sh` | P1.9 на GNOME-AMD сейчас; в CI — через спайк S1 на `llvmpipe` (пиксельный оракул FBO не требует физического HDR-монитора) |
| **L3p** | `WAYLAND_DEBUG=1` + `wayland_conn_tagger.so` + `parse_wayland_color_trace.py` | на железе — раннер с флагом `--trace` и автосборкой `wayland_conn_tagger.so`; в CI — спайк S1 (`tools/validation/ci_headless_l3p.sh` под headless `mutter`/`weston` с `force-hdr`) |
| **L4** | визуально владельцем | остаётся ручным (фотоны); критерии ступеней и клиппинга фиксируются до запуска |

## Эталон

Эталон — нативный mpv на том же мониторе и при тех же настройках DE, в
конфигурации, уже проверенной владельцем на этой конфигурации (GNOME:
Vulkan/Wayland). Точная команда фиксируется здесь владельцем и не меняется
между ячейками без записи в отчёте:

```bash
# <команда, подтверждённая владельцем; обязательные элементы:>
mpv --vo=gpu-next --gpu-api=vulkan --gpu-context=waylandvk \
    --target-colorspace-hint=yes --msg-level=vo=v /path/pattern-hdr10.mkv
```

Эталон считается подтверждённым по данным его фактического выходного пути,
а не по параметрам запуска:
1. лог mpv (`--msg-level=vo=v`) показывает выбранные API и контекст
   (Vulkan / Wayland) — то, что запрошено, могло не примениться;
2. L3p-трасса собственной поверхности mpv (`WAYLAND_DEBUG=1`, парсер с
   `--app-id mpv`) показывает распознанное HDR-описание и commit.

HDR-индикатор монитора/DE фиксирует условия эксперимента (выход в HDR-режиме),
но не подтверждает HDR-передачу конкретного окна mpv. При недостаточных
данных эталон — UNCLEAR, и все сравнения L4 этой сессии — UNCLEAR.

## Условия L3p

Ожидаемый путь записывается до запуска (композитный toplevel или
offload-подповерхность); фактический путь определяется по трассе.
`GtkGraphicsOffload = enabled` — разрешение, не доказательство перехода на
подповерхность. В автономном режиме (`--trace-only`) трасса собирается с
подключённым `libwayland_conn_tagger.so` (`tools/validation/wayland_conn_tagger.c`),
который атомарно помечает каждую строку `[conn#<id> fd#<fd>]`:

```bash
# Сборка шима на хосте (или внутри org.gnome.Sdk//50):
gcc -Wall -Wextra -shared -fPIC tools/validation/wayland_conn_tagger.c \
  -o /tmp/libwayland_conn_tagger.so -ldl -lwayland-client -lpthread
flatpak run --filesystem=/tmp/libwayland_conn_tagger.so:ro \
  --env=CINEHDR_NON_UNIQUE=1 \
  --env=LD_PRELOAD=/tmp/libwayland_conn_tagger.so \
  --env=WAYLAND_DEBUG=1 \
  io.github.rusmikev.CineHDR /path/pattern-hdr10.mkv \
  2> validation-reports/<дата>-<ячейка>/wayland.log
python3 tools/validation/parse_wayland_color_trace.py \
  --trace-only \
  --trace validation-reports/<дата>-<ячейка>/wayland.log \
  --output validation-reports/<дата>-<ячейка>/parser.json \
  --oracle composite_window \
  --app-id io.github.rusmikev.CineHDR
```

PASS = на поверхности, несущей видео (резолвится парсером по
`get_xdg_surface → get_toplevel → set_app_id` либо `get_subsurface`), после
`ready`/`ready2` есть `set_image_description` с представлением, которое парсер
распознаёт как HDR по семантике используемой версии протокола (PQ, HLG,
`ext_linear` с `max_lum > reference_lum`, предопределённые описания вроде
`create_windows_scrgb`), и последующий `commit`. FAIL = представление
распознано как SDR или описание отсутствует при HDR-контенте в `auto` с
открытым гейтом. UNCLEAR = поверхность не резолвится, трасса не размечена
тегами соединений, трасса неполна, представление не распознано, наблюдённый
путь не совпал с ожидаемым. `wp_image_description_v1.failed` оценивается
относительно проверяемой цепочки описания цвета. `wl_display.error` на
соединении, несущем проверяемую поверхность, исключает PASS прогона независимо
от указанного объекта. Ошибка заведомо другого соединения фиксируется отдельно.
Если принадлежность соединению установить нельзя — UNCLEAR.

## Условия L4

- Fullscreen без UI; синтетический паттерн с подписанными патчами
  (100/203/400/600/800/1000 нит, PQ, bt.2020); тот же монитор, размер и
  настройки DE, что у эталона; эталон и CineHDR — последовательно, без смены
  настроек между ними.
- Критерии записываются в запросе до запуска. Базовые для HDR10-паттерна:
  (1) ступени 600/800/1000 нит различимы в CineHDR так же, как в эталоне;
  (2) ступень 1000 не слита с 800 (нет клиппинга), если в эталоне не слита.
- PASS — критерии выполнены. FAIL — воспроизводимо нарушены при корректных
  условиях (эталон подтверждён, условия соблюдены, повтор даёт то же).
  UNCLEAR — иначе; в отчёте указывается, что именно не позволило сделать вывод.
- Результат — визуальная приёмка, без заявления о колориметрической точности.

## Тестовые файлы

Набор фиксируется владельцем локально (пути и названия в репозиторий не попадают):
синтетический HDR10-паттерн с подписанными патчами 100/203/400/600/800/1000 нит
(PQ, bt.2020), HDR10 (кино, 1000 нит), HLG, SDR bt.709, WCG-SDR (bt.2020 +
bt.1886/sRGB), Dolby Vision Profile 8, Dolby Vision Profile 5, 4K60 HEVC.
В Copy Report файл идентифицируется типом, не именем.

## Автоматические сценарии (tools/validation, D7/D10)

Включаются только `CINEHDR_GPU_VALIDATION=<режим>` (после C4 — сборка с
meson-опцией `-Dvalidation=true`); без переменной измерения не выполняются.
Артефакты — `validation-reports/<дата>-<ячейка>/`.

| Сценарий | Что доказывает | Артефакты |
|---|---|---|
| `publication`: SDR → HDR → SDR на паузе | 8-бит/16-бит FBO и color state текстуры меняются вслед за контентом; пиксели FBO в HDR-фазе отличаются от SDR; возврат в SDR воспроизводит исходные значения (регрессия «старые HDR-пиксели после HDR → SDR на паузе») | `pixel-measurements.json`, `copy-report-*.txt`, `SHA256SUMS` |
| первый опубликованный кадр | состояние конвейера в момент первого медиа-кадра, а не после него | автоэкспорт снимка `collect_video_output_facts` |
| корректное завершение | `mpv_render_context_free` → `quit` без краша и без утечки слота FBO | код выхода в `env.json`, `stderr.log` |

Перечень «известный дефект → проверка» и точки подключения в продукте —
`tools/validation/README.md` (и `tools/validation/KNOWN_DEFECTS.md` после C20);
они остаются воспроизводимыми после каждого переноса (`PLAN.md` §6).

## Формат пакета доказательств и шаблон записи отчёта

Пакет в `validation-reports/<дата>-<DE>-<GPU>-<сценарий>/`:
- `env.json` — git tag (`cand-YYYYMMDD-<n>`) / sha, flatpak commit, runtime, версии GTK и libmpv из runtime, DE/compositor, GPU, код выхода;
- `copy-report-*.txt` — снимки диагностики;
- `stderr.log` — stderr процесса;
- `wayland.log` и `parser.json` — если выполнялся L3p;
- `pixel-measurements.json` — если выполнялся `publication`;
- `SHA256SUMS` — контрольные суммы всех файлов пакета.

Для одиночных ручных проверок допускается текстовый отчёт:

```
validation-reports/2026-11-02-gnome-amd-hdr10-l4.txt
--- условия ---
сборка: <cand-YYYYMMDD-n / git sha> ; <flatpak-commit>
эталон: <команда; подтверждён: да/нет, чем>
путь (L3p): <toplevel | subsurface>
критерии (L4): <ступени / клиппинг>
--- наблюдение ---
<1–3 строки; для L4 — по каждому критерию>
--- результат ---
PASS | FAIL | UNCLEAR: <причина, следующий шаг>
--- Copy Report ---
<вставка из HDR Diagnostics>
```

## Журнал прогонов

Полные тексты ячеек таблицы «Сценарии»: в ячейке остаётся короткий статус и ссылка на запись. Записи идут в порядке таблицы (по строкам, слева направо); текст каждой записи перенесён из ячейки без изменений.

### J-01

- Сценарий: SDR play (управление, seek, выход)
- Уровень: L2/L3
- Столбец: GNOME-AMD

PASS 2026-10-24 a24fe81 (L2); дополнительный ограниченный native-контроль PASS 2026-11-09 9002a6c (GNOME 51.1 / Mutter 51.1, RX 9060 XT / Mesa 26.2.6, Auto/legacy; подтверждён медиакадр, GL_RGBA8/sRGB, source_hdr=false и target_trc=auto; штатное закрытие окна, exit 0, timeout false; пакет `gnome-validation-20261109-151145-162512`. Управление, seek и визуальное качество в новом прогоне не проверялись; полный сценарий на обновлённой среде не закрыт); ограниченный B3 L2 PASS 2026-11-18 `ff9c8ac`, Flatpak `2663c8e9`, runtime 51 / GTK 4.24.1, пакет `20261118-081748-gnome-amd-b3-runtime51.y13cTm`: SDR H.264 3840×2160 / 60 fps на дисплее 3840×2160 / 120 Гц, по наблюдению владельца без видимых проблем, выход 0. Точное число показанных или пропущенных кадров не измерялось; L2 PASS 2026-12-16 `1f6199a`, Flatpak `d90a4320`, runtime 51, `1.9.3.0`, `gpu-next` по умолчанию, пакет `2026-12-16-gnome-amd-v1.9.3.0-fix`: владелец подтвердил воспроизведение SDR, паузу, перемотку, переключение дорожек и субтитров, скриншоты и `auto-window-resize`

### J-02

- Сценарий: SDR play (управление, seek, выход)
- Уровень: L2/L3
- Столбец: GNOME-Intel

PASS 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `2026-11-18-132651-gnome-both` (ограниченный L2: GNOME Wayland, Intel Iris Xe, SDR H.264 1080p30, legacy/opengl, опубликован медиакадр в GL_RGBA8/sRGB, выход 0 без таймаута. Пауза, seek и визуальные наблюдения владельцем отдельно не подтверждены)

### J-03

- Сценарий: SDR play (управление, seek, выход)
- Уровень: L2/L3
- Столбец: GNOME-NVIDIA

PASS 2026-11-19 `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T025122Z-nvidia-cuda-smoke.3wYYqU` (GNOME Wayland, RTX 3050/legacy-opengl, nvdec, явный NVIDIA EGL vendor JSON и изолированный `gpu-hwdec-interop=cuda`. В логах подтверждены пауза, seek, resize, вход/выход из fullscreen и штатный выход 0 без таймаута. Нет ошибок GL; визуальные плавность и тиринг не оценены. Парный контроль `20261119T024356Z-nvidia-auto-control.4yQEEg` с auto воспроизвёл 0x0502)

### J-04

- Сценарий: SDR play (управление, seek, выход)
- Уровень: L2/L3
- Столбец: KDE-AMD

PASS 2026-11-12 e97638b (KDE Wayland / AMD; изолированный продуктовый Flatpak ac4f82ab, legacy; владелец подтвердил воспроизведение синтетического SDR-клипа до конца без видимых проблем; два скриншота во время воспроизведения, выход 0; локальный пакет `2026-11-12-kde-l2-e97638b`. Это ограниченный L2 smoke: seek, hwdec, HDR и полный сценарий управления не проверялись; предупреждения журнала разобраны: обработчик клавиш и автоплейлист не изменялись в C4/C22); дополнительный ограниченный L2 PASS 2026-11-12 25691bc (изолированная продуктовая Flatpak-сборка, локальный экспорт 618308da; KDE Wayland / AMD, legacy; владелец подтвердил открытие файла через диалог, паузу и перемотку без видимых ошибок, закрытие с exit 0; журнал без ошибок открытия и traceback; пакет `c24-window-l2-20261112-192648`. Доступ к document portal явно добавлен в тестовый запуск после неудачного первого прогона; HDR и полный набор элементов управления не проверялись); дополнительный L2 PASS 2026-11-12 a6b0a6d (KDE Wayland / AMD, установленный продуктовый Flatpak 7ac5d953, legacy, SDR H.264; владелец подтвердил паузу, перемотку, изменение размера и fullscreen; Copy Report: Active API opengl, GL_RGBA8/sRGB, h264/vaapi, 447 опубликованных текстур, VO/decoder/FBO drops 0; журнал без ERROR/CRITICAL/Traceback, exit 0, SHA256SUMS проверен; пакет `c24-video-widget-l2-20261112-214308`. Это L2 на SDR-файле; HDR и L3p не проверены); дополнительный P2.5 PASS 2026-11-13 eea0c39 (KWin 6.8.2, AMD RX 9060 XT, Flatpak 7ac5d953, SDR H.264/vaapi; владелец подтвердил плавное воспроизведение, resize, вход/выход fullscreen и закрытие во время воспроизведения без видимых проблем; exit 0 за 23 с; пакет `kde-hevc-fallback-20261113-174517`). В журнале есть предупреждения libmpv `No render context set` и `Error opening/initializing ... video_out`; момент их появления не установлен, видимого сбоя владелец не наблюдал.

### J-05

- Сценарий: SDR play (управление, seek, выход)
- Уровень: L2/L3
- Столбец: KDE-NVIDIA

PASS 2026-11-19 `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T054207Z-plasma-lo3d4uqb` (L2, Plasma Wayland, RTX 3050 PRIME, legacy/OpenGL, 1080p H.264 SDR, nvdec с CUDA interop, GSK_RENDERER=gl, фактический прогресс подтверждён. Владелец подтвердил паузу и возобновление, seek, изменение размера, вход и выход из fullscreen, закрытие во время воспроизведения и отсутствие видимых артефактов. Нет ошибок GL, exit 0)

### J-06

- Сценарий: Корректный SDR-fallback при блокировке гейта `auto` (`missing TF srgb` на KWin ≥ 6.7, UI не выцветший с `GDK_DEBUG=color-mgmt` — P2.3′)
- Уровень: L3/L3p
- Столбец: KDE-AMD

PASS 2026-11-13 eea0c39 (KWin 6.8.2 / AMD RX 9060 XT, установленный Flatpak 7ac5d953, GTK 4.22.5, legacy, `GDK_DEBUG=color-mgmt`, shim disabled; HEVC Main10 BT.2020/PQ/vaapi, Copy Report: `HDR Status: Active (SDR Tone Mapping enabled)`, `Auto gate: blocked: GTK cannot create sRGB image description: missing TF srgb`, GL_RGBA8/sRGB, 0 decoder/FBO drops; трасса L3p `sdr_fallback` PASS: manager advertised/bound, `TF_SRGB` отсутствует, manager уничтожен, цветовые описания поверхности не созданы, ненулевой буфер отправлен без ошибки протокола; владелец подтвердил плавное воспроизведение и нормальный, не выцветший тёмный UI; exit 0; пакет `kde-hevc-fallback-20261113-174517`. Это доказательство корректного SDR-fallback, не нативного HDR и не фотометрии)

### J-07

- Сценарий: Корректный SDR-fallback при блокировке гейта `auto` (`missing TF srgb` на KWin ≥ 6.7, UI не выцветший с `GDK_DEBUG=color-mgmt` — P2.3′)
- Уровень: L3/L3p
- Столбец: KDE-NVIDIA

UNCLEAR 2026-11-19 `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T054207Z-plasma-lo3d4uqb` (ограниченный L3: HEVC Main10 BT.2020/PQ, основание `missing TF srgb`, SDR tone mapping, publish sRGB/GL_RGBA8 подтверждены в снимке и логе. Выход eDP SDR. Трасса L3p и визуальная оценка этого HDR-сценария отсутствуют, exit 0)

### J-08

- Сценарий: Эталон mpv подтверждён по выходному пути (API/контекст + L3p его поверхности)
- Уровень: L3/L3p
- Столбец: GNOME-AMD

PASS 2026-10-25 4fe5462 (RADV/waylandvk HDR10; parser 04c1252; L3p trace ac297a0, conn#4 fd#11, surface#5, effective_buffer#65); PASS 2026-12-16 (mpv 0.41.0 `--no-config --hwdec=no`, `gpu-next`/Vulkan/`waylandvk` на 60s L4 HDR10-паттерне, RADV GFX1200 / RX 9060 XT, `VK_COLOR_SPACE_HDR10_ST2084_EXT`, 0 ошибок `[e]` в `mpv-l4-runtime.log`; L3p PASS `mpv-l4-l3p.json`: conn#2, surface#5, effective_buffer#65, `rec2100_pq`; пакет `2026-12-16-gnome-amd-v1.9.3.0-fix`)

### J-09

- Сценарий: Эталон mpv подтверждён по выходному пути (API/контекст + L3p его поверхности)
- Уровень: L3/L3p
- Столбец: GNOME-Intel

PASS 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `session-20261118T143425Z-58Rf` (отдельный контроль mpv 0.41.0 на HDMI, gpu-next/Vulkan/waylandvk, Intel, полная трасса с тегами conn#2: Rec.2100 PQ на surface#5, эффективный буфер#64. Протокольный контроль отделён от визуального прогона)

### J-10

- Сценарий: HDR10 `auto` — протокольная трасса (composite toplevel, offload disabled)
- Уровень: L3p
- Столбец: GNOME-AMD

PASS 2026-10-25 c9741d3 (installed Flatpak db3d2ad, composite toplevel; trace d20eb02, verified conn#1, surface#58, Rec.2100 PQ, effective buffer#79; 0 untracked lines); PASS 2026-11-09 9002a6c (native run_dev.py, GNOME 51.1 / Mutter 51.1, RX 9060 XT / Mesa 26.2.6, Auto/legacy, offload disabled; mpv 0.41.0 / libplacebo 7.360.1; подтверждён медиакадр, GL_RGBA16F/Rec.2100 PQ; L3p composite surface#60, effective buffer#78, conn#1; exit 0, timeout false; пакет `gnome-validation-20261109-151145-162512`, SHA256SUMS и хеши исходников проверены. Обновлённый Flatpak и L4 этим прогоном не проверены); B3 L3p PASS 2026-11-18 `ff9c8ac`, Flatpak `2663c8e9`, runtime 51 / GTK 4.24.1, пакет `20261118-081748-gnome-amd-b3-runtime51.y13cTm`: Auto/legacy, Rec.2100 PQ `ready → set_image_description → commit` на composite toplevel conn#1, surface#60, buffer#78. Parser и приложение exit 0. Повтор L4 в B3 не выполнялся; PASS 2026-12-16 `1f6199a`, Flatpak `d90a4320`, runtime 51, `1.9.3.0`, пакет `2026-12-16-gnome-amd-v1.9.3.0-fix`: L3p PASS для обоих рендереров — `gpu-next` по умолчанию (`parser.json`: conn#1, wl_surface#60, buffer#79, `rec2100_pq`, `composite_toplevel_window`, exit 0) и `legacy` (`parser-legacy.json`: conn#1, wl_surface#60, buffer#79, `rec2100_pq`, `composite_toplevel_window`, exit 0)

### J-11

- Сценарий: HDR10 `auto` — протокольная трасса (composite toplevel, offload disabled)
- Уровень: L3p
- Столбец: GNOME-Intel

PASS 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `session-20261118T143425Z-58Rf` (GNOME Wayland, Intel Iris Xe, HDMI, legacy, offload disabled; штатный парсер полной трассы подтверждает Rec.2100 PQ ready→set_image_description→commit, conn#1, surface#62, эффективный буфер#79; выход 0)

### J-12

- Сценарий: HDR10 `auto` — протокольная трасса при `Graphics Offload = enabled` (P1.10)
- Уровень: L3p
- Столбец: GNOME-AMD

PASS 2026-11-02 (GNOME-AMD, Flatpak 1fdc5b19, рабочее дерево поверх b7f0d37; раннер выставил graphics-offload=true и прочитал его обратно до запуска. Сохранённая трасса с тегами conn# отдельно разобрана `--trace-only --oracle composite_window`: L3p PASS, app_id подтверждён, Rec.2100 PQ ready→set_image_description→commit на composite_toplevel_window wl_surface#57 с эффективным буфером#81, без активной неоднозначности subsurface в момент HDR-коммита; `parser-offline-review.json` в пакете `phase1-automated-20261102-200018-129033/p110-offload`. Исходный batch-вердикт FAIL относится к зависанию ожидания завершения и ручному закрытию окна после обоих этапов; автоматическое закрытие не подтверждено. L4 не следует из трассы); PASS 2026-12-16 `4d1de0c`, Flatpak `e38e504a`, runtime 51, `1.9.3.1`, пакет `2026-12-16-gnome-amd-v1.9.3.0-offload-fix`: dGPU (`RX 9060 XT`, `/dev/dri/renderD128`, `cross_gpu=True`) — subsurface `wl_surface#68` получает явный линейный DMA-BUF (`44/44` SDR, `85/85` HDR, `INVALID(MOD_INVALID)=0`) с sRGB / `Rec.2100 PQ` (`wp_image_description_v1#54`) и 0 ошибок протокола; iGPU (`Raphael 610M`, `/dev/dri/renderD129`, `cross_gpu=False`) — subsurface `wl_surface#68` получает явный tiled DMA-BUF (`41/41` SDR, `16/16` HDR, `INVALID(MOD_INVALID)=0`) с sRGB / `Rec.2100 PQ` и 0 ошибок протокола; композитный контроль (`dgpu_hdr_composite`): `parser-composite.json` PASS (`rec2100_pq`, `composite_toplevel_window`); стресс-тест закрытия при активном offload (`offload-stress.log`): `failures=0/5`, `new_coredumps=0`; владелец визуально подтвердил отсутствие полос в SDR (`Dexter.S04.E08.mkv`, прикрепление к краям / разворачивание) и HDR10 (`ok`)

### J-13

- Сценарий: HDR10 `auto` — визуальная приёмка на паттерне
- Уровень: L4
- Столбец: GNOME-AMD

PASS 2026-10-30 db3d2ad (владелец сравнил один HDR10-паттерн fullscreen на HDMI-1 при неизменных настройках GNOME: ступени 600/800/1000 нит различимы в CineHDR и mpv, 1000 не сливается с 800; эталонный mpv ранее подтверждён L3p и runtime-логом в этой конфигурации; лог текущего запуска сохранил только stderr, фотометрия не проводилась); PASS 2026-12-16 `1f6199a`, Flatpak `d90a4320`, runtime 51, `1.9.3.0`, `gpu-next` по умолчанию без ручных env, пакет `2026-12-16-gnome-amd-v1.9.3.0-fix`: владелец сравнил 60s L4 HDR10-паттерн (`100..1000 NIT`) и 1080p60 AV1 HDR10-демо в окне и fullscreen с эталоном `mpv` (`--no-config --hwdec=no`, RADV `waylandvk`): ступени `800` и `1000 NIT` различимы без клиппинга, воспроизведение плавное; `copy-report-gpu-next.txt`: RX 9060 XT, `gpu-next` active, `Auto gate: allowed`, `Rec.2100 PQ`, `GL_RGBA16F`, `vaapi`, VO drops 2, decoder/FBO drops 0 (`owner-l4-confirmation.txt`)

### J-14

- Сценарий: HDR10 `auto` — визуальная приёмка на паттерне
- Уровень: L4
- Столбец: GNOME-Intel

PASS 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `session-20261118T143425Z-58Rf` (GNOME Wayland, Intel, Dell HDMI-1; владелец отдельно подтвердил просмотр одного участка паттерна на полном экране в CineHDR и mpv. Розовый и красный терялись на C682 в обоих плеерах, остальные ступени различимы, более раннего клиппинга у CineHDR не наблюдалось; L3p эталона подтверждён отдельной полной трассой. Оценка визуальная, без измерения яркости панели)

### J-15

- Сценарий: HLG `auto` — протокольная трасса
- Уровень: L3p
- Столбец: GNOME-AMD

PASS 2026-10-25 774e61d (GNOME Platform 50; исходники worktree поверх установленного Flatpak; trace 5ee3b22, verified conn#1 fd#8, composite surface#57, Rec.2100 PQ, effective buffer#74; 0 untracked; composite path при выключенном offload)

### J-16

- Сценарий: HLG `auto` — визуальная приёмка на паттерне
- Уровень: L4
- Столбец: GNOME-AMD

PASS 2026-10-31 25dc776 (GNOME-AMD, HDR включён; тот же HLG-паттерн fullscreen на HDMI-1 без смены настроек: владелец различил все шесть вертикальных столбцов в CineHDR Auto и mpv target-peak=1000, переходы сопоставимы; нижняя полоса CineHDR между 18% и 50%; mpv Vulkan/Wayland HDR10 ST2084 в новом runtime-логе a8b3a34, L3p эталона с 1000 ранее PASS 431b844. Это визуальный PASS для диагностического эталона с явным 1000, не фотометрия; CineHDR Graphics Offload был enabled и текущая L3p-поверхность проверяется отдельно в P1.10)

### J-17

- Сценарий: WCG-SDR остаётся SDR
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-10-31 08fdc46 (GNOME-AMD, HDR включён, Auto/legacy; установленный Flatpak d3df0abc; FFV1 gbrp10, bt.2020 + sRGB; Copy Report: HDR Disabled (SDR Content), GL_RGBA8, Gdk.ColorState sRGB, target-trc/prim auto; владелец видел нормальное воспроизведение без искажений; физическая цветопередача не измерялась)

### J-18

- Сценарий: DoVi Profile 8
- Уровень: L3p/L4
- Столбец: GNOME-AMD

L3p PASS 2026-10-31 d3df0abc (GNOME-AMD, Auto/legacy, HDR10-совместимый базовый слой; владелец видел нормальное воспроизведение; Copy Report: Profile 8 base-layer fallback, Rec.2100 PQ, GL_RGBA16F; traces 22fa985/352178f и новый прогон bfe9695 [SHA-256 bfe969555ef61d8693922acf3eb7f4e79ea05e24ccb8179ed6895d2eb51731b9], verified conn#1 fd#8, composite surface#57, effective buffer#74, L3p parser PASS; в первом прогоне было 64 предупреждения о нескольких RPU в AU, в новом прогоне RPU-предупреждений нет, причина их появления не установлена; в новом прогоне exit code приложения 0 и парсера 0, но при закрытии остаётся video output initialization failed; сборка 95ecaa9 здесь не проверялась, обработка RPU не доказана). L4 UNCLEAR 2026-11-02 (Flatpak 1fdc5b19, рабочее дерево поверх b7f0d37, файл P8.1 с HDR10-совместимым базовым слоем: Auto/legacy, PQ/GL_RGBA16F, 8 предупреждений о нескольких RPU в AU, decoder/FBO drops 0; владелец не смог оценить визуальную разницу с mpv и изменение при Force SDR. В исходном 96-секундном образце максимум 10-битного Y при 1-секундной выборке — 572, приблизительно 200 нит PQ; для нового L4 подготовлен локальный 62-секундный P8.1-фрагмент с яркими сценами и контрольной копией без RPU, первый визуальный прогон остаётся UNCLEAR; пакеты `p13-dovi-p8-l4-20261102` и `p13-dovi-p8-bright-fixture-20261102`). L4 PASS 2026-11-02 (GNOME-AMD, Flatpak 1fdc5b19, Auto/legacy, новый 62-секундный P8.1-фрагмент с пламенем около 20 с: владелец сравнил тот же эпизод с нативным mpv и сообщил о сопоставимой яркости и деталях пламени; при Force SDR картинка стала немного тусклее, изменение заметно сразу. Copy Report: Profile 8 base-layer fallback, Auto gate allowed, Rec.2100 PQ/GL_RGBA16F, vaapi, decoder/FBO drops 0; 44 предупреждения о нескольких RPU в AU, но legacy их не применяет. Визуальный PASS, без фотометрии и без доказательства RPU-маппинга; пакет `p13-dovi-p8-bright-l4-20261102`). Прогон `gpu-next` (2026-12-16 `1f6199a`, Flatpak `d90a4320`, runtime 51, `1.9.3.0`, пакет `2026-12-16-gnome-amd-v1.9.3.0-fix`): L3p PASS (`dovi-p8-l3p.json`: `rec2100_pq`, `composite_toplevel_window`, `wl_surface#60`, `buffer#88`) и визуально аналогично эталону `mpv` по оценке владельца; `copy-report-dovi-p8.txt`: `gpu-next` active, RX 9060 XT, `Profile 8 — RPU metadata mapped to GPU Next`, `3840x2160 (vaapi)`, `Rec.2100 PQ`, `GL_RGBA16F`, `VO/Decoder/FBO drops: 0`, 333 текстуры (95 предупреждений о нескольких RPU в AU, воспроизведению не мешали; отдельная колориметрическая проверка RPU не проводилась)

### J-19

- Сценарий: DoVi Profile 5 → SDR с причиной
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-11-02 (GNOME-AMD, Flatpak 1fdc5b19, исходники b7f0d37 с рабочими изменениями, legacy/Auto; официальный локальный P5-образец, четыре изолированных прогона завершились exit 0 и сохранили ранний/поздний Copy Report. Оба снимка: `Profile 5 — unsupported by the current renderer; forced to SDR`, `Active (SDR Tone Mapping enabled)`, sRGB/GL_RGBA8, target auto/auto, decoder/FBO drops 0; в трёх прогонах число опубликованных текстур выросло между снимками. Владелец сообщил о необычном тёмном полосатом изображении в начале; оно совпадает с первым декодированным кадром исходного образца. PASS относится к SDR-гейту и диагностической причине, не к верности цветов Profile 5 или RPU; пакет `p13-dovi-p5-oebjzte0`, более ранние прогоны `p13-dovi-p5-mgglytv9`, `p13-dovi-p5-fubxgvi3`, `p13-dovi-p5-kowng2pk`)

### J-20

- Сценарий: `force-sdr` / `force-hdr` на лету
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-10-31 e7c4d221 (GNOME-AMD, установленный Flatpak e7c4d221 [исходники 74c17e2], legacy, DoVi P8 PQ/bt.2020 с base-layer fallback; четыре Copy Report 09:11:26–09:12:16 UTC согласуются с запрошенным Auto → Force SDR → Force HDR → Auto: GL_RGBA16F/Rec.2100 PQ → GL_RGBA8/sRGB → GL_RGBA16F/Rec.2100 PQ → GL_RGBA16F/Rec.2100 PQ; target TRC/Prim pq/bt.2020 → auto/auto → pq/bt.2020 → pq/bt.2020, Peak auto во всех снимках; FBO drops/failures и decoder drops 0, VO drops 16/21/25/25 — причина и идентичность сброса счётчика не установлены; владелец подтвердил изменение картинки при переключении и непрерывное воспроизведение без проблем; L3p/L4 не проверены)

### J-21

- Сценарий: `force-hdr` при выключенном HDR в DE — наблюдение задокументировано
- Уровень: L3
- Столбец: GNOME-AMD

PASS (наблюдение) 2026-11-02, Flatpak 1fdc5b19, GNOME-AMD, DoVi P8.1: при SDR на HDMI-1 Auto gate blocked, Auto опубликовал sRGB/GL_RGBA8 и target auto/auto; Force HDR при том же SDR-мониторе опубликовал Rec.2100 PQ/GL_RGBA16F и target pq/bt.2020, decoder/FBO drops 0. Владелец сообщил, что картинка выглядела почти одинаково, и вернул HDR в GNOME во включённое состояние. Ожидаемый выцветший негативный контроль визуально не подтверждён; факт передачи HDR до дисплея из этого сценария не следует. Между двумя SDR-снимками есть отдельный снимок при включённом HDR в GNOME; пакет `p13-force-hdr-de-sdr-20261102`

### J-22

- Сценарий: Ресайз + fullscreen во время проигрывания
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-10-31 0418a3d9 (GNOME-AMD, установленный Flatpak 0418a3d9 [исходники 8e4d820, исправление 95ecaa9], HLG Auto/legacy; изменение размера окна и вход/выход из fullscreen без искажений и зависаний; Copy Report после переключений: HDR Active, Auto gate allowed, GL_RGBA16F, Rec.2100 PQ, 283 опубликованных текстуры, 0 сбоев FBO; выход — код 0, лог p15-resize-20261031T080700Z; в stderr отсутствуют ошибки end-file; зафиксированные в конце лога строки «No render context set» → «Error opening/initializing the selected video_out» → «No video or audio streams selected» вызваны mpv_render_context_free() перед mpv.quit() [kill_video_async() на освобождённом контексте, vo_libmpv.c:253–269/723–730 и client.c:2145–2154], но из-за отсутствия временных меток у этих строк точный момент их появления остаётся аналитическим объяснением teardown, а не измеренным фактом); B3 PASS 2026-11-18 `ff9c8ac`, Flatpak `2663c8e9`, runtime 51 / GTK 4.24.1, пакет `20261118-081748-gnome-amd-b3-runtime51.y13cTm`: на HDR10 трасса фиксирует ресайз, вход и выход из fullscreen, подтверждение конфигураций и последующие коммиты поверхности. Приложение exit 0

### J-23

- Сценарий: Перенос окна HDR ↔ SDR панель
- Уровень: L3
- Столбец: GNOME-Intel

PASS 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `session-20261118T143425Z-58Rf` (один процесс Auto/legacy на Intel: три Copy Report, HDMI PQ/GL_RGBA16F→eDP sRGB/GL_RGBA8 с тон-маппингом→HDMI PQ/GL_RGBA16F; переходы выходов и смена описаний на одной поверхности conn#1 подтверждаются полной трассой; выход 0)

### J-24

- Сценарий: Переключение HDR в DE во время проигрывания
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-11-01 (Flatpak 1fdc5b19, рабочее дерево поверх b7f0d37, GNOME-AMD, GTK 4.22.5; шесть Copy Report подтвердили Auto gate allowed→blocked [monitor SDR]→allowed, GL_RGBA16F/PQ→GL_RGBA8/sRGB→GL_RGBA16F/PQ, target pq/bt.2020→auto/auto→pq/bt.2020; decoder/FBO drops и allocation failures 0; автоматическое закрытие после STEP 3, exit 0, без прежнего SIGSEGV и GLib critical; пакет `p15-gnome-toggle-serfgb9x`, хеши исходника окна и раннера в env.json. Владелец сообщил о завершении; отдельная визуальная оценка этого прогона не предоставлена. Прежний FAIL e7c4d221 сохранён в `2026-11-01-gnome-amd-hdr-toggle`; L3p/L4 не проверены)

### J-25

- Сценарий: Плейлист HDR → SDR → HDR (`tools/validation/run_playlist_smoke.py`)
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-11-01 (исходники 74c17e2, Flatpak e7c4d221; раннер 7d3f3b1; GNOME-AMD, Auto/legacy, Peak Auto; шесть снимков: GL_RGBA16F/Rec.2100 PQ → GL_RGBA8/sRGB → GL_RGBA16F/Rec.2100 PQ, target TRC/Prim pq/bt.2020 → auto/auto → pq/bt.2020; decoder/FBO drops и allocation failures 0; VO drops по этапам 13/13, 1/1, 1/1 — частота пропусков не измерена; владелец подтвердил оба перехода без проблем и закрытие окна; exit code 0, без end-file/VO initialization ошибок и shutdown timeout; пакет `2026-11-01-gnome-amd-playlist`; первый кадр перехода и L3p/L4 не проверены)

### J-26

- Сценарий: Выход во время проигрывания (нет краша)
- Уровень: L2
- Столбец: GNOME-AMD

PASS 2026-10-31 0418a3d9 (GNOME-AMD, установленный Flatpak 0418a3d9 [исходники 8e4d820, исправление 95ecaa9], HLG Auto/legacy; закрытие во время воспроизведения, видео двигалось нормально, окно закрылось без повторного открытия, exit code 0; Copy Report: GL_RGBA16F, Rec.2100 PQ, Auto gate allowed; в stderr отсутствуют mpv end-file error и таймаут shutdown; лог p15-shutdown-20261031T074014Z; ранее SDR PASS 2026-10-24 a24fe81); стресс-тест закрытия PASS 2026-12-16 `1f6199a`, Flatpak `d90a4320`, `1.9.3.0`, пакет `2026-12-16-gnome-amd-v1.9.3.0-fix/close-stress.log`: 10/10 запусков exit 0, 0/10 сбоев/SIGSEGV, 0 предупреждений `No render context set`, 0 новых coredump

### J-27

- Сценарий: Выход во время проигрывания (нет краша)
- Уровень: L2
- Столбец: KDE-NVIDIA

PASS 2026-11-19 `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T054207Z-plasma-lo3d4uqb` (владелец закрыл окно во время SDR 1080p, состояние playing подтверждено перед закрытием, exit 0. Текст о завершении видеовыхода появился при закрытии)

### J-28

- Сценарий: Отключение монитора во время проигрывания
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-11-02 (Flatpak 1fdc5b19, рабочее дерево поверх b7f0d37, GNOME-AMD; владелец выключил и включил AW3225QF кнопкой питания, кабель оставался подключённым. GDK подтвердил удаление единственного монитора [0] и возврат [1]; четыре Copy Report подтвердили исходный/восстановленный PQ, GL_RGBA16F, Auto allowed, target pq/bt.2020; после возврата публикации 1778→1874, decoder/FBO drops и allocation failures 0; автоматическое закрытие exit 0 без ERROR/CRITICAL. Пакет `p15-gnome-disconnect-lcum519e`. Проверено исчезновение/возврат выхода при выключении кнопкой; физическое переподключение кабеля и L3p/L4 этим прогоном не проверены)

### J-29

- Сценарий: 4K60 без пропусков кадров
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-12-16 `1f6199a`, Flatpak `d90a4320`, runtime 51, `1.9.3.0`, пакет `2026-12-16-gnome-amd-v1.9.3.0-fix/perf-bench.log`: 1080p60 и 4K60 HDR10 fullscreen (`GL_RGBA16F` 3840×2160, автовыбор `DRI_PRIME=pci-0000_03_00_0` RX 9060 XT, `vaapi`) — `pub=60.0/s`, `fbo_drops=0`, `p95=0.70–0.87 ms` для `gpu-next` и `legacy` (0 установившихся дропов по отчёту замера; в 4K60-строках лога дельта `drops=-2.6/s` от стартового кадра)

### J-30

- Сценарий: 4K60 без пропусков кадров
- Уровень: L3
- Столбец: GNOME-Intel

FAIL 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `2026-11-18-132651-gnome-both` (SDR HEVC 3840×2160/60 fps, оба режима воспроизводят файл и завершаются exit 0; за ~7,5 с между ранним и поздним снимками рост VO drops +15 с vaapi / +300 с vaapi-copy; дельты decoder/FBO drops 0. В обоих запусках рендер-таргет на первом кадре 1920×1080. GTK set_sync API доступен; FPS фактического показа и плавность не оценены. После позднего снимка в обоих запусках записаны предупреждения demuxer; причина не установлена); контроль (2026-11-19, `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T031630Z-p3-4k60.0xrjU4`): окно eDP-1, рендер 1920×1080, за ~8 с VO +0 с vaapi / +162 с vaapi-copy (порядок подпрогонов обратный); decoder/FBO 0, ошибок GL нет, exit 0. Нулевой прирост с vaapi подтверждён в одном интервале; Dell (2026-11-19, `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T042238Z-p3-dell-4k60-v2.0MbAf7`): Intel vaapi, fullscreen HDMI-1 3840×2160/60, рендер 3840×2160, SDR-источник при HDR, заявленном композитором. За 8,002 с в одном проходе клипа позиция выросла на 8,000 с, VO +16, decoder/FBO 0. По завершении libmpv сообщил об остановке рендера после деинициализации декодера, exit 0. Владелец не заметил визуальных проблем. Фактическая частота показа не измерена

### J-31

- Сценарий: 4K60 без пропусков кадров
- Уровень: L3
- Столбец: GNOME-NVIDIA

FAIL 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `cinehdr-p3-fedora-diagnostics-20261118T1342Z` (RTX 3050, HEVC 3840×2160/60 fps, nvdec, VO drops +15; decoder/FBO drops 0. Показ кадров не измерялся); контроль с CUDA interop (2026-11-19, `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T031630Z-p3-4k60.0xrjU4`): окно eDP-1, рендер 1920×1080, за ~8 с VO +13, decoder/FBO 0, ошибок GL нет, exit 0; Dell (2026-11-19, `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T042238Z-p3-dell-4k60-v2.0MbAf7`): RTX 3050 nvdec с CUDA interop, fullscreen HDMI-1 3840×2160/60, рендер 3840×2160, SDR-источник при HDR, заявленном композитором. За 8,004 с в одном проходе клипа позиция выросла на 8,000 с, VO +11, decoder/FBO 0. По завершении libmpv сообщил об остановке рендера после деинициализации декодера, exit 0. Владелец не заметил визуальных проблем. Фактическая частота показа не измерена

### J-32

- Сценарий: 4K60 без пропусков кадров
- Уровень: L3
- Столбец: KDE-NVIDIA

UNCLEAR 2026-11-19 `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T054207Z-plasma-lo3d4uqb` (SDR HEVC 3840×2160/60 с nvdec/CUDA на eDP-1 в окне, размер рендера 1920×1080. Подтверждён кадр и поздний одиночный снимок на 14,63 с: cumulative VO 104, decoder/FBO 0. Раннего снимка нет, дельта и частота показа неизвестны. Exit 0)

### J-33

- Сценарий: hwdec активен (vaapi / nvdec)
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-11-19 `04516d1`, Flatpak `bdd61665`, пакет `smoke-20261119T095240Z.lA3mR1` (GNOME Wayland, RX 9060 XT, HEVC Main 10 PQ 320×180, legacy/OpenGL, активен vaapi. Кадр JPEG 320×180 сохранён при аппаратном декодировании, exit 0. Холодный старт r2 FAIL: пять ошибок libmpv `No render context set` до успешного воспроизведения. Один Copy Report подтвердил PQ и GL_RGBA16F, L3p не снимался). Контроль исправления холодного старта 2026-11-19 `e157a0e`, Flatpak `b9708ef7`, пакет `smoke-20261119T101756Z.ZH0USM`: без прежних ошибок видеовыхода, три читаемых JPEG 320×180, exit 0. Активный декодер r4 не зафиксирован

### J-34

- Сценарий: hwdec активен (vaapi / nvdec)
- Уровень: L3
- Столбец: GNOME-Intel

PASS 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `2026-11-18-132651-gnome-both` (GNOME Wayland, в SDR 1080p активен vaapi при Auto; в 4K60 оба явно запрошенных режима vaapi и vaapi-copy подтверждены. Физическое устройство декодирования Unknown)

### J-35

- Сценарий: hwdec активен (vaapi / nvdec)
- Уровень: L3
- Столбец: GNOME-NVIDIA

PASS 2026-11-18 `63f62ba`, Flatpak `a788f1eb`, пакет `cinehdr-p3-fedora-diagnostics-20261118T1342Z` (RTX 3050 PRIME на GNOME, nvdec активен при Auto на SDR 1080p и 4K60. Физическое устройство декодирования Unknown)

### J-36

- Сценарий: hwdec активен (vaapi / nvdec)
- Уровень: L3
- Столбец: KDE-NVIDIA

PASS 2026-11-19 `63f62ba`, Flatpak `a788f1eb`, пакет `20261119T054207Z-plasma-lo3d4uqb` (RTX 3050 PRIME, nvdec с CUDA interop подтверждён на SDR 1080p, SDR 4K60 и HDR10. Физическое устройство декодирования отдельно не измерялось)

### J-37

- Сценарий: Автосценарий `publication` (`tools/validation`, P1.9)
- Уровень: L3
- Столбец: GNOME-AMD

PASS 2026-11-02 (GNOME-AMD, Flatpak 1fdc5b19, legacy, пакет `wayland-publication-20261102-200019-129125`: четыре состояния публикации PASS, FBO pixel oracle PASS для initial SDR→HDR→return SDR, exit 0, cleanup CLEAN. Отдельная Wayland L3p-трасса UNKNOWN из-за отсутствия connection tags и неоднозначного повторного wl_registry#2; это не протокольный PASS и не закрытие Gate 2W для двух backend)
