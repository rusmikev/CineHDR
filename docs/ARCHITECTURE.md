# Архитектура конвейера CineHDR

Документ описывает сквозной конвейер рендеринга и управления цветом в CineHDR,
распределение инвариантов `AGENTS.md` (§3, §4, §5, §9) по модулям и точки
подключения инструментов валидации.

---

## 1. Сквозной конвейер рендеринга

```mermaid
flowchart TD
    subgraph MPV ["libmpv (vo=libmpv / Render API: opengl, renderer: gpu | gpu-next)"]
        Stream["Видеопоток (PQ / HLG / SDR / WCG-SDR / DoVi)"]
        Controller["HdrController (target-trc, target-prim, target-peak, CommittedOutputState)"]
        MPVRender["MpvRenderContext.render(opengl_fbo, depth=16|8)"]
    end

    subgraph Widget ["MpvVideoWidget + GLFramebufferPool (GTK4 / OpenGL)"]
        Pool["GLFramebufferPool (5 слотов: GL_RGBA16F для HDR, GL_RGBA8 для SDR)"]
        Fence["glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE) + glFlush()"]
        Builder["Gdk.GLTextureBuilder / Gdk.DmabufTextureBuilder (при активном GraphicsOffload)"]
    end

    subgraph GTK ["GTK 4 (GSK renderer = gl, GDK_DEBUG=color-mgmt)"]
        ColorState["Gdk.ColorState: get_rec2100_pq() | get_srgb()"]
        Offload["Gtk.GraphicsOffload (опционально) / композитный toplevel"]
    end

    subgraph Wayland ["Wayland-композитор (wp_color_manager_v1)"]
        SurfaceDesc["wp_color_management_surface_v1.set_image_description + wl_surface.commit"]
        DisplayOut["HDR-монитор (Rec.2100 PQ) или SDR тон-маппинг"]
    end

    Stream --> Controller --> MPVRender
    MPVRender --> Pool --> Fence --> Builder
    Builder --> ColorState --> Offload --> SurfaceDesc --> DisplayOut
```

---

## 2. Детекция, гейт `auto` и принятие решения (`CommittedOutputState`)

Решение о включении HDR-вывода принимается в `HdrController` на основании
фактов из `hdr_detection.py`, `gtk_cm_policy.py`, `wayland_cm_probe.py` и
`wayland_output_hdr.py` и фиксируется в неизменяемом снимке
`CommittedOutputState(epoch, is_hdr, is_float, fbo_format, gdk_color_state, target_trc, target_prim, target_peak)`:

1. **Защита от Dolby Vision Profile 5 (`DOVI_UNSUPPORTED_PROFILES = (5,)`):**
   проверяется **до** пользовательского режима `hdr-mode`. Профиль 5 использует
   собственное пространство `IPTPQc2`; без сертифицированного RPU reshaping
   разметка текстуры как `Rec.2100 PQ` даёт зелёно-пурпурные цвета и переводит
   монитор в HDR. Детекция контента сама по себе не может отсечь Profile 5:
   `libplacebo` (`pl_map_avdovi_metadata()`) переписывает `video-params` на
   `primaries=bt.2020` / `gamma=pq` для однослойных DoVi-потоков, поэтому
   `is_hdr_content()` возвращает `True` и для Profile 5. Гейт живёт в
   `HdrController` перед `hdr-mode`, поэтому Profile 5 принудительно остаётся в
   SDR даже при `force-hdr`. Источник профиля в `get_dovi_info()` — свойства
   трека `current-tracks/video/dolby-vision-profile` / `dolby-vision-level`
   (`video-params` профиль не несёт); `colormatrix == "dolbyvision"` используется
   только как признак присутствия (одинаков для P5 и P8), а при неизвестном
   профиле конвейер не блокируется. Profile 8 с HDR10-совместимым базовым слоем
   проходит по базовому PQ-слою (при этом CineHDR не читает
   `dv_bl_signal_compatibility_id`, поэтому диагностика не утверждает
   HDR10-совместимость для каждого P8). Реконструкция enhancement-layer/FEL
   Profile 7 не поддерживается ни в `gpu` (`opengl`), ни в `gpu-next`.
2. **Пользовательский режим (`hdr-mode`):**
   - `force-sdr` → всегда SDR (`GL_RGBA8`, `Gdk.ColorState.get_srgb()`, `target-trc=auto`, `target-prim=auto`, `target-peak=auto`);
   - `force-hdr` → при наличии базовой системной поддержки (`check_hdr_support()`) принудительно включает HDR-конвейер (используется пользователем осознанно, а также в L3p-проверках);
   - `auto` → требует одновременного выполнения:
     - **критерия контента (`is_hdr_content` в `hdr_detection.py`, `AGENTS.md` §5.4):** трансфер потока `gamma ∈ {"pq", "hlg"}`. Широкий охват (`primaries=bt.2020` на трансфере `bt.1886`/`srgb`, т.е. WCG-SDR) и метаданные `sig-peak > 1.0` сами по себе HDR **не включают**;
     - **гейта качества вывода (`hdr_output_allowed` / `evaluate_hdr_gate`, ADR-0007 / ADR-0008):**
       1. Композитор объявляет глобал `wp_color_manager_v1` (`wayland_cm_probe.py`);
       2. Включён opt-in GTK `GDK_DEBUG=color-mgmt` до `Gtk.init()` и не задан `CINEHDR_NO_COLOR_MGMT=1` (`gtk_cm_policy.py`);
       3. Возможности композитора (`CmCaps` из `wayland_output_hdr.py`) удовлетворяют требованиям GTK (`gtk_color_managed`: `INTENT_PERCEPTUAL`, `FEAT_PARAMETRIC`, `TF_SRGB`, `PRIM_SRGB` или `FEAT_SET_PRIMARIES`) и позволяют тегировать HDR (`gtk_can_tag_hdr`: `PRIM_BT2020` + `TF_PQ`);
       4. Монитор, на котором находится окно (`connector` из `Gdk.Display.get_monitor_at_surface`), находится в режиме HDR (`classify_hdr`: `st2084_pq`/`hlg` либо `max_lum > reference_lum`). При нескольких мониторах и неизвестном коннекторе гейт закрыт (fail-closed).

---

## 3. Ключевые архитектурные инварианты и где они живут

| Инвариант (`AGENTS.md`) | Модуль и механизм |
|---|---|
| **§4.1 Пул текстур и `destroy-notify`** | `src/gl_renderer.py` (`GLFramebufferPool`, 5 слотов) + `src/video_widget.py`. Текстура, переданная в `Gdk.GLTextureBuilder.build(destroy=..., data=...)` или `Gdk.DmabufTextureBuilder.build(destroy=..., data=...)`, помечается `in_use` и возвращается в пул только из `destroy-notify` GTK. `glFenceSync` + `glFlush()` + `builder.set_sync(fence)` (для `Gdk.GLTextureBuilder`) либо ожидание fence до публикации синхронизируют GPU-команды между контекстом GLArea и рендерером GSK, но не заменяют владение слотом пула. |
| **Graphics Offload и явные DMA-BUF модификаторы** | `src/gl_renderer.py` (`GbmDmabufAllocator`) + `src/video_widget_lifecycle.py` + `src/video_widget_render.py`. При активном `Gtk.GraphicsOffload` FBO экспортируются через GBM DMA-BUF в `Gdk.DmabufTextureBuilder` с явными DRM-модификаторами: при cross-GPU `DRI_PRIME` принудительно используется `DRM_FORMAT_MOD_LINEAR`, а в single/same-GPU режиме — поддерживаемые композитором явные модификаторы с исключением `DRM_FORMAT_MOD_INVALID`. Если в cross-GPU режиме аллокация откатывается к `glTexImage2D`, `Gtk.GraphicsOffload` выключается fail-closed. |
| **§4.2 Чистый `do_snapshot`** | `src/video_widget.py:do_snapshot`. Выполняет только `snapshot.append_texture(self.current_texture, rect)`. Рендер кадра mpv и GL-вызовы происходят исключительно в idle-обработчике `_render_pending_frame`, планируемом из `mpv_ctx.update_cb`. |
| **§4.3 Горячий путь без системных запросов** | `src/video_widget.py:_render_pending_frame`. Не вызывает `check_hdr_support()`, Wayland roundtrip или чтение свойств mpv (кроме `mpv_ctx.update()` и однократного `media_frame_evidence` до первого медиа-кадра). Использует атомарный снимок `hdr_controller.committed_output_state` и кэшированные при `realize`/`size-allocate`/`enter-monitor` масштаб и габариты монитора. |
| **§4.5 Порядок завершения libmpv** | `src/window.py` (`do_close_request`) → `src/video_widget.py` (`shutdown_render_context`). Строгий порядок: отключение `update_cb` → `area.make_current()` → `mpv_ctx.free()` → `fbo_pool.release_all()` → `mpv.quit()` / `wait_for_shutdown()`. |
| **§4.6 Неизменяемость backend на сессию** | `src/render_backend.py` (`ProcessRenderSelection`). По умолчанию выбран официальный `gpu-next` (`MPV_RENDER_RENDERER_GPU_NEXT = "gpu-next"` поверх `MPV_RENDER_API_TYPE_OPENGL`, API 2.7); `legacy` (`MPV_RENDER_RENDERER_GPU = "gpu"`, активный идентификатор `"opengl"`) доступен в настройках и служит единственным стартовым fallback при неудаче создания контекста в `_on_realize`. Живое переключение в сессии запрещено. |
| **§5.2, ADR-0007 Републикация на паузе и эпохи** | `src/hdr_controller.py` + `src/video_widget.py`. Каждое изменение целевого состояния вывода увеличивает `CommittedOutputState.epoch`. Во время переконфигурации свойств mpv (`is_publication_pending`) публикация промежуточных кадров подавляется; после коммита новой эпохи виджет вызывает `_schedule_render(force_redraw=True)`, чтобы перерисовать даже поставленный на паузу кадр в новый формат FBO (`GL_RGBA16F` ↔ `GL_RGBA8`) и новый `Gdk.ColorState`. |
| **Фиксация `target-prim=bt.2020` и конвертация HLG → PQ** | `src/hdr_controller.py:apply_hdr_settings`. В режиме HDR текстура всегда помечается `Gdk.ColorState.get_rec2100_pq()` (BT.2020 + ST.2084 PQ). Поэтому для любого HDR-потока (как HDR10, так и HLG) в mpv устанавливаются `target-prim=bt.2020` и `target-trc=pq` (mpv преобразует HLG в PQ до записи в `GL_RGBA16F` FBO). |
| **Политика `target-peak` (P1.6 / ADR-0007)** | `src/hdr_controller.py`. По умолчанию в `Auto` передаётся `target-peak=auto` (pass-through без клиентского клиппинга под угаданный пик); ручные пресеты (например, `400`, `600`, `1000` нит) применяются явно по выбору пользователя. |
| **Политика `GSK_RENDERER`, `GDK_DEBUG` и Niri** | `src/gtk_cm_policy.py` + `src/main.py`. GDK читает `GDK_DEBUG` один раз в `gdk_pre_parse()` при `Gtk.init()` (при импорте `gi.repository.Gtk`), поэтому лаунчеры вызывают `apply_color_mgmt_opt_in` и `apply_gsk_renderer_policy` **до** импорта GTK. `gtk_cm_opted_in()` повторяет парсер GDK (разделители `:;, \t`, без учёта регистра, `all` инвертирует перечисленные флаги, т.е. `all:color-mgmt` выключает color management). На GTK ≥ 4.18 выбирается `GSK_RENDERER=gl` (современный NGL-рендерер, поддерживающий `Gdk.ColorState` и `R16G16B16A16_FLOAT` и разделяющий GL-контекст с `Gtk.GLArea` без дорогостоящего импорта текстур в Vulkan). Обходной пин upstream Cine для Niri применяется точечно в `main.py` только при наличии `NIRI_SOCKET` и незаданном пользовательском `GSK_RENDERER` (у Niri нет color management, поэтому CineHDR штатно уходит в SDR). |
| **Ограничение GTK + KWin ≥ 6.7 (D8)** | `src/gtk_cm_policy.py:gtk_color_managed`. Пассивная трасса Gate 2 на `GTK 4.22.4 / KWin 6.7.4` (зафиксирована также в `docs/TESTING.md` и `docs/adr/0008-release-scope-and-evidence.md` D8) показала, что объявления глобала `wp_color_manager_v1` и capability burst недостаточно: GTK уничтожил `wp_color_manager_v1` без `get_surface` и `set_image_description`, даже при включённом `GDK_DEBUG=color-mgmt`. Причина подтверждена в исходниках `gdk/wayland/gdkwaylandcolor.c:693-709` (GTK 4.22.5 и 4.24.1): `gdk_wayland_color_prepare` жёстко требует `TF_SRGB` (9), который KWin начиная с Plasma 6.7 не объявляет (deprecated в `color-management-v1` v2 в пользу `gamma22`). `gtk_color_managed()` точно отражает это условие и закрывает гейт `auto` с причиной `"GTK cannot create sRGB image description: missing TF srgb"`. |
| **Совместимость `python-mpv 1.0.8` (`depth`)** | `src/render_backend.py:install_python_mpv_depth_compat`. Пиннованный `python-mpv 1.0.8` содержит баг в `MpvRenderParam.__init__`: целочисленный параметр `MPV_RENDER_PARAM_DEPTH` (`(5, int)`) вызывается как `int(**value)` и падает с `TypeError`. Шим точечно исправляет конструктор для `name == "depth"` при инициализации контекста и обязателен, пока используется `python-mpv 1.0.8`. |
| **Общий `wl_display` у GTK и пробников Wayland** | `src/wayland_cm_probe.py:_get_wl_display_ptr`, `src/wayland_output_hdr.py` (`wayland_output_hdr_async.py`, `wayland_output_hdr_sync.py`, `wayland_cm_protocol.py`). Оба модуля **не открывают нового соединения**: они получают существующий указатель `wl_display*` GTK через `utils.get_display_param()` (`gdk_wayland_display_get_wl_display`) и создают на нём изолированную очередь `wl_event_queue` с `wl_proxy_create_wrapper`. `wayland_cm_probe` возвращает три состояния (`True` / `False` / `None`; с `ee2d333` значение `None` передаётся в fail-closed гейт GTK CM). `wayland_output_hdr` биндит только ратифицированный `wp_color_manager_v1` (базовый минимум GNOME 48+ / Plasma 6.3+; `xx_color_manager_v4` учитывается только в `wayland_cm_probe` как признак наличия), использует ctypes-таблицы `wl_interface`/`wl_message` (зафиксированы тестом `test_interface_tables_match_protocol`) и немедленно закрывает fd `icc_file` при доставке события. Дополнительные соединения `wl_display` в `WAYLAND_DEBUG=1` создаются подсистемами Mesa (EGL / Vulkan WSI / `libva-wayland`) и `libmpv` — для отделения соединения GTK (`conn#1`) в режиме `--trace-only` используется `tools/validation/wayland_conn_tagger.c`. |
| **§9 Единственный сборщик диагностики** | `src/diagnostics_report.py` (`collect_video_output_facts`, `build_video_output_report`). Используется и окном `HDR Diagnostics` (`src/hdr_diagnostics.py`), и кнопкой `Copy Report`, и валидационным автоэкспортом. |

---

## 4. Точки подключения измерений в продукте (`AGENTS.md` §9, `PLAN` C4c)

Чтобы инструменты из `tools/validation/` могли проверять реальный FBO и
состояние конвейера в момент публикации кадра, не попадая в устанавливаемый
продукт, в продуктовом коде сохраняются минимальные пассивные точки подключения
(по умолчанию `None`/выключены, при `None` не выполняют работы и не импортируют
валидационные модули).

Точная карта вхождений на `5962f4f` (`grep -n "_fbo_pixel_oracle\|_media_load_generation\|on_first_media_frame_published" src/*.py tools/validation/gpu_validation.py`):

| Точка подключения | Файл и строки (`5962f4f`) | Назначение |
|---|---|---|
| `_fbo_pixel_oracle_cb`, `_fbo_pixel_oracle_sampler`, `_fbo_pixel_oracle_error_cb` | `src/video_widget.py:105-107, 158-160` (объявление `None`), `src/video_widget.py:521, 599` → `src/video_widget_render.py:46-65, 185-218` (сэмплирование того же `slot.resource.fbo_id` сразу после `mpv_ctx.render` и передача `slot`, `epoch`, `frame_generation`, `fbo_format`, `is_float`, `width`, `height`, `patch_samples` после сборки `Gdk.Texture`); установка/снятие в валидаторе: `tools/validation/gpu_validation.py:1717-1722, 2232-2233, 2256-2257, 2945-2947` | Измерение пикселей FBO в момент публикации кадра для `PausedTransitionPixelOracle` (режим `publication`). |
| `on_first_media_frame_published` | `src/video_widget_render.py` (вызов через `idle_add_once` при публикации первого декодированного медиа-кадра с `media_frame_evidence`), `src/window.py` (`on_first_media_frame_published` → `window_diagnostics.handle_first_media_frame_published`) | Автоснятие диагностического снимка и фиксация состояния конвейера именно на первом опубликованном медиа-кадре. |
| `_media_load_generation` | `src/window.py:301` (инициализация `0`), `src/window_observers.py:25` (инкремент при загрузке медиа), `src/window_diagnostics.py:95, 111`, `src/video_widget.py:434`, `src/video_widget_render.py:236` | Отслеживание поколения загрузки медиа в паре `(render_context_generation, _media_load_generation)`, чтобы первокадровый снимок срабатывал ровно один раз на каждое загруженное видео. |
| `CommittedOutputState.epoch` | `src/hdr_controller.py` → `src/video_widget.py` / `src/video_widget_render.py` | Сопоставление каждого опубликованного FBO-кадра с зафиксированной эпохой целевого состояния (`SDR → HDR → SDR` на паузе) и отбраковка устаревших кадров (`superseded`). |
