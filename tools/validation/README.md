# Инструменты валидации CineHDR

Руководство по валидационным инструментам в `tools/validation/` (решения `D7`, `D10`, `D11` в `docs/adr/0008-release-scope-and-evidence.md`). Реестр исторических дефектов, ссылок на коммиты и регрессионных тестов вынесен в [`tools/validation/KNOWN_DEFECTS.md`](KNOWN_DEFECTS.md).

## 1. Граница продукта и сборка с `-Dvalidation=true`

- По умолчанию (`-Dvalidation=false`, продуктовый Flatpak) модули `tools/validation/*.py` **не устанавливаются** в `cinehdr.validation`. Граница проверяется тестом `product_boundary_tests` (`tests/test_product_boundary.py`) и инвариантом `AGENTS.md` §2 №3.
- Единый сборщик фактов и форматтер `Copy Report` (`collect_video_output_facts`, `build_video_output_report`) остаются в продукте (`src/diagnostics_report.py`).
- При запуске с `CINEHDR_GPU_VALIDATION` или `CINEHDR_DIAGNOSTICS_EXPORT_*` в сборке без `-Dvalidation=true` приложение завершается fail-closed (`SystemExit(2)`).
- Для запуска инструментальных сценариев (`publication`, `gradient`, `DiagnosticsExporter`) нужна сборка с `-Dvalidation=true`:
  - Нативно: `meson configure build -Dvalidation=true && meson compile -C build`
  - Во Flatpak: через временную копию манифеста рядом с `build-aux/flatpak/io.github.rusmikev.CineHDR.json` с `"config-opts": ["-Dvalidation=true"]` и её удалением через `trap`.

---

## 2. Карта инструментов: что доказывает каждый тест

| Инструмент | Уровень | Что доказывает | Чего НЕ доказывает | Автотесты |
|---|---|---|---|---|
| `parse_wayland_color_trace.py` + `wayland_conn_tagger.c` | L3p | На видеоповерхности приложения (`composite_window`, `primary_composite`, `strict_multiphase`) после `ready`/`ready2` отправлено распознанное HDR-описание (`PQ`, `HLG`, `windows_scrgb`, `ext_linear` с `max_lum > reference_lum`) и выполнен `wl_surface.commit()` без ошибки протокола; либо в `sdr_fallback` (KDE D8) — отсутствие `TF_SRGB`, teardown `wp_color_manager_v1` без цветовых вызовов и ненулевой SDR-коммит. | Что композитор применил описание; физическую яркость/цвет на экране (L4). | `tools/validation/test_wayland_color_trace.py`, `tools/validation/test_wayland_conn_tagger.py` |
| `gpu_validation.py` (`PausedTransitionPixelOracle`, режимы `publication` / `gradient`) | L3 | На паузе первый опубликованный кадр каждой фазы (`initial_sdr → hdr → return_sdr`) отрендерен в нужный FBO (`GL_RGBA8` / `GL_RGBA16F`), пиксели 8 патчей (`glReadPixels`) в `hdr` отличаются от `initial_sdr` ≥ `0.150`, а в `return_sdr` возвращаются к `initial_sdr` в пределах ≤ `0.020`. | Отправку `wp_image_description_v1` композитору (L3p) и физический HDR на дисплее (L4). | `tests/test_hdr.py` (`TestPaused*`), `tests/test_gpu_validation.py` |
| `run_wayland_publication_validation.sh` | L3 / L3p | В установленном Flatpak (`legacy` / `gpu-next`) 4-шаговый паузовый цикл `SDR → HDR → SDR → HDR` проходит с ростом `render_frame_generation`, проверкой размеров дробного масштаба, `PausedTransitionPixelOracle`, опциональной трассой Wayland и чистым завершением (`CLEAN`) без затрагивания пользовательских экземпляров. | Отсутствие дропов при длительном 60 fps воспроизведении; физический вывод (L4). | `tools/validation/test_wayland_publication_scenario.py`, `tests/test_gpu_validation.py` |
| `diagnostics_export.py` (`DiagnosticsExporter`) | L3 | В том же живом процессе после публикации первого декодированного медиа-кадра (`MediaFrameEvidence`) сохранён снимок `collect_video_output_facts` (`CONFIRMED`) в том же поколении контекста/загрузки; при закрытии до первого кадра — `INCOMPLETE`. Повторяет текст `Copy Report`. | Что поля `collect_video_output_facts` считаны синхронно внутри GL-колбэка (сбор идёт в `idle_add_once`); пиксели FBO; протокол L3p; L4. | `tests/test_diagnostics_export.py` |
| `run_gnome_full_trace_validation.sh` / `.py` + `gnome_trace_observer.py` | L3 / L3p | Нативный `run_dev.py` (GNOME, `legacy`, `auto`): подтверждённый медиа-кадр + Copy Report (`GL_RGBA16F`/PQ для HDR, `GL_RGBA8`/sRGB для SDR) + `composite_window` L3p PASS для HDR + штатное закрытие (exit 0). | Flatpak-манифест, физический HDR (L4), переходы режимов, утечки FBO. | `tests/test_gnome_pipeline_trace.py` |
| `run_playlist_smoke.py` | L3 | В установленном Flatpak (`legacy`, `Auto`, изолированные XDG и memory GSettings) плейлист `HDR → SDR → HDR` (~55 с) снимает 6 канонических Copy Report и штатно закрывается (exit 0). | Первый кадр перехода, L3p, L4, точную частоту показа кадров. | — (ручной/аппаратный smoke P1.5) |
| `run_gpu_validation.sh` | L3 | Обёртка запуска `gpu_validation.py` в действующих после C4 режимах `publication` (по умолчанию) и `gradient`. | L3p, L4. | `tests/test_gpu_validation.py` |
| `run_gate2_extended_matrix.py` + `test_pixel_pipeline.py` | Offscreen EGL | Вспомогательные проверки генератора паттернов `generate_patterns.py`, контрактов EGL-пробника и снимков W3/W4/W5 (исторический offscreen Gate 2 для `gpu-next`; не входят в release gates 1.0). | Живой GTK/Wayland-вывод продукта. | `tools/validation/test_pixel_pipeline.py` |

---

## 3. Герметичные автотесты (L1, без GPU и дисплея)

```bash
# Полный зарегистрированный прогон Meson
meson test -C build --print-errorlogs

# Парсер Wayland-трассы (L3p) и интерпозер соединений
python3 -m unittest tools/validation/test_wayland_color_trace.py -v
python3 tools/validation/test_wayland_conn_tagger.py -v

# Пиксельный оракул FBO и паузовая републикация
python3 -m unittest \
  tests.test_hdr.TestPausedHdrOutputRepublication \
  tests.test_hdr.TestPausedTransitionPixelOracle \
  tests.test_gpu_validation.TestPublicationFboPixelValidationPipeline -v

# Сценарий publication и его shell-раннер
python3 -m unittest tests.test_gpu_validation tools.validation.test_wayland_publication_scenario -v

# Автоэкспорт диагностики первого кадра
python3 -m unittest tests.test_diagnostics_export -v

# Offscreen-тесты генератора паттернов и EGL-контрактов
python3 -m unittest tools.validation.test_pixel_pipeline -v
```

---

## 4. Сборка и самопроверка `wayland_conn_tagger.c`

В `--trace-only` режиме парсер требует атомарную маркировку `[conn#<id> fd#<fd>]` на каждой строке `WAYLAND_DEBUG=1`, чтобы отделить соединение GTK (`conn#1`) от соединений Mesa (EGL / Vulkan WSI / `libva-wayland`) и `libmpv`.

```bash
# Вариант A: сборка хостовым компилятором (glibc ≥ 2.34)
gcc -Wall -Wextra -shared -fPIC -o /tmp/libwayland_conn_tag.so \
  tools/validation/wayland_conn_tagger.c -ldl -lwayland-client -lpthread

# Вариант B: герметичная сборка внутри Flatpak SDK (51 или 50)
flatpak run --user --filesystem="$(pwd)":ro --filesystem=/tmp:rw --command=gcc org.gnome.Sdk//51 \
  -Wall -Wextra -shared -fPIC -o /tmp/libwayland_conn_tag.so \
  "$(pwd)/tools/validation/wayland_conn_tagger.c" -ldl -lwayland-client -lpthread

# Сборка тестового стенда и автономная самопроверка (без дисплея)
gcc -Wall -Wextra -o /tmp/test_conn_tagger_harness \
  tools/validation/test_conn_tagger_harness.c -lwayland-client -ldl
python3 tools/validation/test_wayland_conn_tagger.py -v
```

**Ограничения `LD_PRELOAD` для нативного `mpv`:** работает только с динамически слинкованным `libwayland-client.so.0`; во Flatpak требуется `--filesystem=/tmp/libwayland_conn_tag.so:ro` и `--env=LD_PRELOAD=...`; библиотеки, открытые через `dlopen(..., RTLD_DEEPBIND)`, могут обходить перехват; дочерние процессы `mpv` наследуют `LD_PRELOAD`/`WAYLAND_DEBUG`; логи `mpv` в `stderr` отделяются перенаправлением `2> wayland_tagged.log` и `--msg-level=vo=v`.

---

## 5. Команды живых проверок (выполняет владелец на железе)

### 5.1. Парсер трассы Wayland (`parse_wayland_color_trace.py`)

```bash
# Автономный режим (--trace-only, требует теги [conn#... fd#...])
# Доступные --oracle в --trace-only: composite_window, primary_composite, sdr_fallback
python3 tools/validation/parse_wayland_color_trace.py \
  --trace-only \
  --trace validation-reports/<TS>-cinehdr-tagged-wayland.log \
  --app-id io.github.rusmikev.CineHDR \
  --oracle composite_window \
  --output validation-reports/<TS>-cinehdr-l3p.json

# Режим с отчётом публикации (для run_wayland_publication_validation.sh)
# Доступные --oracle: composite_window, primary_composite, sdr_fallback, strict_multiphase, legacy
python3 tools/validation/parse_wayland_color_trace.py \
  --trace /path/to/wayland-client.raw.log \
  --publication-report /path/to/gate2-wayland-publication-gpu-next.txt \
  --backend gpu-next \
  --oracle composite_window \
  --output /path/to/gate2-wayland-color-management-gpu-next.json
```

### 5.2. Эталонный запуск нативного `mpv` с маркировкой соединений (P1.3, шаг 0)

```bash
# 1. Preflight: проверка SHA-256 синтетического HDR10-паттерна
EXPECTED_SHA="cdee467e93298eb5bad11c408edbe1138edf046bc845580fc97ae0f250eb4b50"
COMMON_DIR="$(git rev-parse --git-common-dir 2>/dev/null)"
REPO_ROOT="$(dirname "$COMMON_DIR")"
RESOLVED_PATTERN=""
for cand in "${PATTERN_PATH:-}" \
            "validation-reports/fixtures/cinehdr-gate2-hdr.mkv" \
            "${REPO_ROOT}/validation-reports/fixtures/cinehdr-gate2-hdr.mkv" \
            "../validation-reports/fixtures/cinehdr-gate2-hdr.mkv"; do
  if [ -n "$cand" ] && [ -r "$cand" ] && [ "$(sha256sum "$cand" | awk '{print $1}')" = "$EXPECTED_SHA" ]; then
    RESOLVED_PATTERN="$cand"; break
  fi
done
[ -n "$RESOLVED_PATTERN" ] || { echo "Missing HDR10 pattern ($EXPECTED_SHA); set PATTERN_PATH" >&2; exit 1; }

# 2. Запуск эталонного mpv (--loop-file=inf; закрыть клавишей q)
mkdir -p validation-reports
TS=$(date +%Y%m%dT%H%M%SZ)
WAYLAND_DEBUG=1 LD_PRELOAD=/tmp/libwayland_conn_tag.so \
  mpv --vo=gpu-next --gpu-api=vulkan --gpu-context=waylandvk \
      --target-colorspace-hint=yes --loop-file=inf --msg-level=vo=v \
      --log-file="validation-reports/${TS}-mpv-runtime.log" \
      "$RESOLVED_PATTERN" \
      2> "validation-reports/${TS}-mpv-tagged-wayland.log"

# 3. Быстрая проверка меток и swapchain + разбор парсером
grep -c '\[conn#' "validation-reports/${TS}-mpv-tagged-wayland.log"
grep -E 'gpu-next|waylandvk|VK_COLOR_SPACE|surface caps' "validation-reports/${TS}-mpv-runtime.log"
python3 tools/validation/parse_wayland_color_trace.py \
  --trace-only \
  --trace "validation-reports/${TS}-mpv-tagged-wayland.log" \
  --app-id mpv \
  --oracle composite_window \
  --output "validation-reports/${TS}-mpv-l3p.json"
```

*Что возвращает владелец:* при `PASS` (exit 0) — SHA-256 обоих логов, `mpv-l3p.json` и строки `waylandvk`/`VK_COLOR_SPACE_HDR10_ST2084_EXT` из runtime-лога; при `UNKNOWN`/`FAIL` (exit 1) — SHA-256, `"reason"` из JSON, `stderr` и первые 50 строк трассы с `xdg_toplevel.set_app_id`.

### 5.3. Подготовка 60-секундных фикстур HEVC Main10 и захват L3p во Flatpak

```bash
# Генерация 1-секундных фикстур (.mp4) и закольцовывание в 60 с без перекодирования
mkdir -p validation-reports/fixtures
for MODE in hdr hlg wcg-sdr; do
  python3 tests/generate_patterns.py --fixture-profile hevc-main10-yuv420p10-lossless \
    --mode "$MODE" --cache-dir validation-reports/fixtures
  ffmpeg -y -stream_loop 59 \
    -i "validation-reports/fixtures/cinehdr-gate2-hevc-main10-yuv420p10-lossless-${MODE}.mp4" \
    -c copy \
    "validation-reports/fixtures/cinehdr-gate2-hevc-main10-yuv420p10-lossless-${MODE}-60s.mp4"
done

# Fail-fast верификация фикстур через ffprobe
for MODE in hdr hlg wcg-sdr; do
  FILE="validation-reports/fixtures/cinehdr-gate2-hevc-main10-yuv420p10-lossless-${MODE}-60s.mp4"
  INFO=$(ffprobe -v error -select_streams v:0 \
    -show_entries stream=codec_name,pix_fmt,color_transfer,color_primaries \
    -show_entries format=duration -of default=noprint_wrappers=1:nokey=0 "$FILE")
  echo "$MODE: $(echo "$INFO" | tr '\n' ' ')"
done
# Ожидается: hevc, yuv420p10le, bt2020, duration >= 59.9s;
# transfer: hdr=smpte2084, hlg=arib-std-b67, wcg-sdr=bt709|iec61966-2-1.
# Для визуального L4 HLG: python3 tests/generate_patterns.py --mode l4-hlg --cache-dir validation-reports/fixtures
```

Запуск установленного Flatpak с временными GSettings и автоматическим восстановлением (поменяйте `MODE=hdr` на `hlg` или `wcg-sdr`; для KDE fallback используйте `--oracle sdr_fallback`):

```bash
bash <<'CINEHDR_VALIDATION'
set -euo pipefail
APP=io.github.rusmikev.CineHDR
SCHEMA=io.github.rusmikev.CineHDR
MODE=hdr

ORIG_OFFLOAD=$(flatpak run --command=gsettings "$APP" get "$SCHEMA" graphics-offload)
ORIG_MODE=$(flatpak run --command=gsettings "$APP" get "$SCHEMA" hdr-mode)
[ -n "$ORIG_OFFLOAD" ] && [ -n "$ORIG_MODE" ] || { echo "Cannot read original GSettings" >&2; exit 1; }
printf 'Original GSettings: graphics-offload=%s hdr-mode=%s\n' "$ORIG_OFFLOAD" "$ORIG_MODE"

restore_gsettings() {
  status=$?
  trap - EXIT INT TERM
  set +e
  flatpak run --command=gsettings "$APP" set "$SCHEMA" graphics-offload "$ORIG_OFFLOAD"
  offload_rc=$?
  flatpak run --command=gsettings "$APP" set "$SCHEMA" hdr-mode "$ORIG_MODE"
  mode_rc=$?
  if [ "$offload_rc" -ne 0 ] || [ "$mode_rc" -ne 0 ]; then
    echo "GSettings restoration failed; restore printed original values manually" >&2
    status=1
  fi
  exit "$status"
}
trap restore_gsettings EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

flatpak run --command=gsettings "$APP" set "$SCHEMA" graphics-offload false
flatpak run --command=gsettings "$APP" set "$SCHEMA" hdr-mode 'auto'

mkdir -p validation-reports
TS=$(date +%Y%m%dT%H%M%SZ)
TEST_FILE=$(realpath "validation-reports/fixtures/cinehdr-gate2-hevc-main10-yuv420p10-lossless-${MODE}-60s.mp4")
echo "Run ID: $TS (use Video Output Diagnostics -> Copy Report, then close CineHDR)"

flatpak run \
  --filesystem=/tmp/libwayland_conn_tag.so:ro \
  --filesystem="$TEST_FILE":ro \
  --env=LD_PRELOAD=/tmp/libwayland_conn_tag.so \
  --env=WAYLAND_DEBUG=1 \
  --env=CINEHDR_NON_UNIQUE=1 \
  --env=CINEHDR_EXPERIMENTAL_COLOR_MGMT=1 \
  --env=GDK_DEBUG=color-mgmt \
  "$APP" "$TEST_FILE" \
  2> "validation-reports/${TS}-cinehdr-tagged-wayland.log"

python3 tools/validation/parse_wayland_color_trace.py \
  --trace-only \
  --trace "validation-reports/${TS}-cinehdr-tagged-wayland.log" \
  --app-id "$APP" \
  --oracle composite_window \
  --output "validation-reports/${TS}-cinehdr-l3p.json"
CINEHDR_VALIDATION
```

**Критерии по сценариям:**
- **HDR10:** `status: PASS` (PQ `tf=11`); Copy Report: `Auto gate: allowed`, `HDR Status: Active`, `Gdk.ColorState: Rec.2100 PQ`, `Transfer Characteristics: pq`, `Color Primaries: bt.2020`.
- **HLG:** `status: PASS` с выходным PQ `tf=11` (mpv конвертирует HLG → PQ); Copy Report: вход `hlg`/`bt.2020`, выход `Rec.2100 PQ`. Для L4 (`cinehdr-l4-hlg-bt2020-60s.mkv`): scene-light градации `0.05, 0.18, 0.50, 0.75, 0.88, 1.0`, верхние ступени различимы без клиппинга, нижняя полоса — HLG reference white (75% кода = 767 в 10-бит, между 18% и 50%).
- **WCG-SDR (отрицательный контроль):** **только** доказанный `status: FAIL` (`only SDR color descriptions were committed ...` с ненулевым `wl_buffer`) + SDR Copy Report (`HDR Status: Disabled`, `Gdk.ColorState: sRGB`). `UNKNOWN` не засчитывается как отрицательный контроль.
- **KDE fallback (`--oracle sdr_fallback`):** `status: PASS` (manager без `TF_SRGB`, teardown без цветовых вызовов поверхности, ненулевой буфер после teardown) + Copy Report `Auto gate: blocked: GTK cannot create sRGB image description: missing TF srgb`.

### 5.4. Автосценарий `publication` (`run_wayland_publication_validation.sh`)

```bash
# Синтаксис
bash tools/validation/run_wayland_publication_validation.sh \
  [--protocol-trace|--no-protocol-trace] \
  [--backend legacy|gpu-next|all] \
  [--dry-run] [-h|--help]

# Пример dry-run проверки префлайта без запуска контейнера
EXPECTED_APP_COMMIT="$(flatpak info --show-commit io.github.rusmikev.CineHDR)" \
  bash tools/validation/run_wayland_publication_validation.sh \
  --dry-run --protocol-trace --backend legacy
```

**Предусловия:**
1. `EXPECTED_APP_COMMIT` — 64-символьный SHA-256 установленного Flatpak (совпадает с `flatpak info --show-commit io.github.rusmikev.CineHDR`).
2. `EXPECTED_RUNTIME_COMMIT` — опциональный 64-символьный коммит рантайма.
3. Активный `WAYLAND_DISPLAY` (вне `--dry-run`); уже запущенные пользовательские экземпляры фиксируются в `user_instances` и не завершаются.
4. Две детерминированные HEVC Main10 lossless фикстуры в `validation-reports/fixtures/`:
   - `cinehdr-gate2-hevc-main10-yuv420p10-lossless-sdr.mp4` (`SHA-256: 41393a0ee9dd887a1f11d4b21946fef3d1f49e72127719eefd1ac40aa9d5e360`)
   - `cinehdr-gate2-hevc-main10-yuv420p10-lossless-hdr.mp4` (`SHA-256: bc437162b00b6565ca486ecc0a67704b6f099ebccf03cf671b2a0f87e94e021d`)
5. Артефакты пишутся в `validation-reports/wayland-publication-<YYYYMMDD-HHMMSS>-<pid>/` (`legacy/`, `gpu-next/`, `gate2w_summary.json`).

### 5.5. Нативный прогон GNOME (`run_gnome_full_trace_validation.sh`)

```bash
bash tools/validation/run_gnome_full_trace_validation.sh --duration 4.5
```

Запускает **нативный `run_dev.py`** (`legacy`, `Auto`, memory GSettings, временные каталоги XDG, очищенные dev-переменные) на двух фикстурах из `validation-reports/fixtures/`. Требует подтверждённого медиа-кадра, совпадения Copy Report (`GL_RGBA16F`/PQ для HDR, `GL_RGBA8`/sRGB для SDR), `composite_window` L3p PASS для HDR и exit 0.

### 5.6. Плейлист HDR → SDR → HDR во Flatpak (`run_playlist_smoke.py`, P1.5)

```bash
# Подготовка и проверка 20-секундных фикстур без дисплея
python3 tools/validation/run_playlist_smoke.py --prepare
python3 tools/validation/run_playlist_smoke.py --check

# Живой прогон в Wayland-терминале при включённом HDR в GNOME (~55 с, таймаут 90 с)
python3 tools/validation/run_playlist_smoke.py
```

Запускает установленный `/app/bin/cinehdr` (`legacy`, memory GSettings `Auto` / `Peak Auto`, изолированные XDG) и сохраняет 6 Copy Report (через 3 и 10 с после каждой загрузки) в `validation-reports/p15-playlist-*/`. Код 0 означает полноту захвата; PASS требует сверки всех 6 снимков и наблюдения владельца.

### 5.7. Автоэкспорт снимка первого кадра (`DiagnosticsExporter`)

В `src/main.py` CLI-флаг `--export-diagnostics` отсутствует; автоэкспорт включается только переменными окружения (в сборке с `-Dvalidation=true`):
- `CINEHDR_DIAGNOSTICS_EXPORT_DIR=/path/to/dir` или `CINEHDR_DIAGNOSTICS_EXPORT_PATH=/path/to/video_output_diagnostics.txt` (рядом создаётся `.json`);
- опционально: `CINEHDR_EXPECTED_FLATPAK_INSTANCE`, `CINEHDR_EXPECTED_APP_COMMIT`, `CINEHDR_EXPECTED_RUNTIME_COMMIT`, `CINEHDR_DIAGNOSTICS_SESSION_ID`.

### 5.8. Offscreen Gate 2 (`run_gate2_extended_matrix.py`, вне release gates 1.0)

```bash
python3 tools/validation/run_gate2_extended_matrix.py --help
python3 tools/validation/run_gate2_extended_matrix.py --only-w4 --software-only
python3 tools/validation/run_gate2_extended_matrix.py --mpv-source <path> --mpv-prefix <path>
```

---

## 6. Точки подключения измерений в продукте (`AGENTS.md` §9, `docs/ARCHITECTURE.md` §4)

Все точки по умолчанию `None` / выключены; при выключенном состоянии не импортируют `tools/validation`, не аллоцируют и не делают `glReadPixels`. Удаление любой точки — только по правилу `docs/PLAN.md` §6.

1. **Пиксельный оракул FBO (`src/video_widget.py`, `src/video_widget_render.py`):**
   - Слоты `_fbo_pixel_oracle_cb`, `_fbo_pixel_oracle_sampler`, `_fbo_pixel_oracle_error_cb` (объявлены `None` в `MpvVideoWidget`).
   - `sample_fbo_pixel_oracle()` вызывает `self._fbo_pixel_oracle_sampler(...)` (куда `GpuValidationSession` передаёт `read_fbo_patch_samples` / `read_fbo_gradient_samples`) сразу после `mpv_ctx.render()` при привязанном FBO слота.
   - `notify_fbo_pixel_oracle()` вызывается только после успешного `builder.build(...)` и публикации `current_texture`; отброшенные кадры в оракул не попадают.
2. **Первокадровый автоэкспорт (`src/video_widget_render.py`, `src/window.py`, `src/window_observers.py`, `src/window_diagnostics.py`):**
   - После публикации первого декодированного медиа-кадра (`media_frame_evidence(self.mpv)`) планируется `idle_add_once(window.on_first_media_frame_published, rendered_media_frame, ctx_gen, load_gen)` (без дискового I/O в GL-колбэке).
   - `_media_load_generation` инкрементируется на `start-file` и сверяется вместе с `render_context_generation` при экспорте.
   - При `_diagnostics_exporter is None` оба вызова (`on_first_media_frame_published`, `do_close_request`) являются no-op.
3. **Запуск валидационного режима (`src/main.py`, `src/window.py`):**
   - `CINEHDR_GPU_VALIDATION` добавляет `Gio.ApplicationFlags.NON_UNIQUE`, отключает `restore_last_playlist` и `quit_watch_later`, сохраняет `pause=True` для `publication`, лениво импортирует `cinehdr.validation.gpu_validation` (или завершается `SystemExit(2)` при `-Dvalidation=false`).
   - В `do_close_request` гарантирован порядок `shutdown_render_context()` → `mpv.quit()` / `wait_for_shutdown()`.
4. **Opt-in `GDK_DEBUG=color-mgmt` (`src/cinehdr.in`, `run_dev.py`, `src/gtk_cm_policy.py`):**
   - Трасса L3p собирается внешне через `WAYLAND_DEBUG=1`; в горячем рендер-пути продукта точек подключения для L3p нет.
