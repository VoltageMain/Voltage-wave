import json
import os

from java import dynamic_proxy

from base_plugin import BasePlugin, HookResult, HookStrategy, MenuItemData, MenuItemType
from android_utils import log, run_on_ui_thread
from client_utils import get_last_fragment, run_on_queue
from ui.bulletin import BulletinHelper
from ui.settings import Divider, Header, Selector, Switch
from ui.settings import Text as SettingText
from org.telegram.messenger import ApplicationLoader, MediaController, NotificationCenter

from vw.engine import PlayerEngine
from vw.screen import WaveUI
from vw.updater import Updater

__id__ = "voltage_wave"
__min_version__ = ">=13.1.1"
try:
    from elyx import metainfo as _metainfo

    __version__ = str(_metainfo.get("version") or "2.8.1")
except Exception:
    __version__ = "2.8.1"

PREFETCH_LIMITS = [0, 2, 3, 5, 8]
REQUEST_WALLPAPER_IMAGE = 7101
REQUEST_WALLPAPER_VIDEO = 7102


class PlaybackSyncDelegate(dynamic_proxy(NotificationCenter.NotificationCenterDelegate)):
    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin

    def didReceivedNotification(self, notification_id, account, args):
        try:
            self.plugin._on_playback_notification(int(notification_id), int(account), args)
        except Exception:
            pass


class VoltageWavePlugin(BasePlugin):
    engine = None
    ui = None
    menu_id = None
    sync_delegate = None
    sync_accounts = None
    result_unhooks = None
    result_guard = None
    updater = None

    def on_plugin_load(self):
        try:
            self.engine = PlayerEngine(self)
            default_source = self.get_setting("default_source", 0)
            self.engine.source = "yt" if int(default_source or 0) == 1 else "sc"
            self.engine.auto_next = bool(self.get_setting("auto_next", True))
            self.engine.prefetch_count = self._prefetch_value(self.get_setting("prefetch_count", 1))
        except Exception:
            self.logger.exception("voltage wave engine init failed")
        try:
            self.updater = Updater(self, __version__)
            self.updater.maybe_check()
        except Exception:
            self.logger.exception("voltage wave updater init failed")
        try:
            self.add_on_send_message_hook()
        except Exception:
            self.logger.exception("voltage wave hook init failed")
        self._install_playback_sync()
        self._install_result_hook()
        for menu_type in (MenuItemType.CHAT_ACTION_MENU, MenuItemType.MAIN_MENU):
            try:
                item_id = self.add_menu_item(
                    MenuItemData(
                        menu_type=menu_type,
                        text="Voltage Wave",
                        subtext="Плеер",
                        on_click=self._on_menu_click,
                        priority=10,
                    )
                )
                if self.menu_id is None:
                    self.menu_id = item_id
            except Exception:
                pass

    def on_send_message_hook(self, account, params):
        try:
            if not self.get_setting("command_open", True):
                return HookResult()
            text = getattr(params, "message", None)
            if not isinstance(text, str):
                return HookResult()
            if text.strip().lower() in (".wave", "/wave", "!wave"):
                run_on_ui_thread(self.open_player)
                return HookResult(strategy=HookStrategy.CANCEL)
        except Exception:
            pass
        return HookResult()

    def on_plugin_unload(self):
        try:
            if self.ui is not None:
                self.ui.close()
        except Exception:
            pass
        try:
            if self.engine is not None:
                self.engine.stop()
        except Exception:
            pass
        self._remove_playback_sync()
        self.result_unhooks = None

    def _on_menu_click(self, context):
        run_on_ui_thread(self.open_player)

    def _open_from_settings(self, view):
        run_on_ui_thread(self.open_player)

    def _open_interface(self, view):
        def task():
            self.open_player()
            try:
                if self.ui is not None:
                    self.ui._switch(4)
            except Exception:
                pass

        run_on_ui_thread(task)

    def _install_playback_sync(self):
        if self.sync_delegate is not None:
            return
        try:
            delegate = PlaybackSyncDelegate(self)
        except Exception:
            return
        self.sync_delegate = delegate
        self.sync_accounts = []
        try:
            ids = (
                NotificationCenter.messagePlayingDidStart,
                NotificationCenter.messagePlayingPlayStateChanged,
                NotificationCenter.messagePlayingDidReset,
            )
        except Exception:
            ids = ()
        for account in range(16):
            try:
                center = NotificationCenter.getInstance(account)
                for notification_id in ids:
                    center.addObserver(delegate, notification_id)
                self.sync_accounts.append(account)
            except Exception:
                break
        try:
            activity_key = NotificationCenter.onActivityResultReceived
            NotificationCenter.getGlobalInstance().addObserver(delegate, activity_key)
        except Exception:
            pass

    def _remove_playback_sync(self):
        delegate = self.sync_delegate
        accounts = self.sync_accounts or []
        try:
            ids = (
                NotificationCenter.messagePlayingDidStart,
                NotificationCenter.messagePlayingPlayStateChanged,
                NotificationCenter.messagePlayingDidReset,
            )
        except Exception:
            ids = ()
        for account in accounts:
            try:
                center = NotificationCenter.getInstance(account)
                for notification_id in ids:
                    center.removeObserver(delegate, notification_id)
            except Exception:
                pass
        try:
            activity_key = NotificationCenter.onActivityResultReceived
            NotificationCenter.getGlobalInstance().removeObserver(delegate, activity_key)
        except Exception:
            pass
        self.sync_delegate = None
        self.sync_accounts = None

    def _on_playback_notification(self, notification_id, account, args):
        engine = self.engine
        if engine is None:
            return
        try:
            values = list(args) if args is not None else []
        except Exception:
            values = []
        activity_key = getattr(NotificationCenter, "onActivityResultReceived", -1000)
        start_key = getattr(NotificationCenter, "messagePlayingDidStart", -1001)
        reset_key = getattr(NotificationCenter, "messagePlayingDidReset", -1002)
        state_key = getattr(NotificationCenter, "messagePlayingPlayStateChanged", -1003)
        if notification_id == activity_key:
            try:
                request = int(values[0])
                result = int(values[1])
                data = values[2]
            except Exception:
                return
            self._on_activity_result(ApplicationLoader.applicationContext, request, result, data)
            return
        if notification_id == start_key:
            message = values[0] if values else None
            message_id = 0
            title = ""
            try:
                if message is not None:
                    message_id = int(message.getId())
                    title = message.getMusicTitle() or ""
            except Exception:
                pass
            ours = engine.telegram_message_id()
            if ours and message_id == ours:
                return
            engine.on_foreign_telegram_started(title)
            return
        if notification_id == reset_key:
            message_id = 0
            try:
                if values:
                    message_id = int(values[0])
            except Exception:
                message_id = 0
            ours = engine.telegram_message_id()
            if ours and message_id == ours:
                engine.on_telegram_finished()
            return
        if notification_id == state_key:
            message_id = 0
            try:
                if values:
                    message_id = int(values[0])
            except Exception:
                message_id = 0
            ours = engine.telegram_message_id()
            if ours and message_id == ours:
                try:
                    paused = MediaController.getInstance(account).isMessagePaused()
                except Exception:
                    paused = True
                engine.on_telegram_play_state(paused)
            return

    def _install_result_hook(self):
        if self.result_unhooks is not None:
            return
        self.result_unhooks = []
        try:
            from base_plugin import MethodHook
            from hook_utils import get_method

            plugin = self

            class ResultHook(MethodHook):
                def after_hooked_method(self, param):
                    try:
                        activity = param.thisObject
                        context = ApplicationLoader.applicationContext
                        try:
                            if hasattr(activity, "getApplicationContext"):
                                context = activity.getApplicationContext() or context
                        except Exception:
                            pass
                        plugin._on_activity_result(
                            context,
                            int(param.args[0]),
                            int(param.args[1]),
                            param.args[2],
                        )
                    except Exception:
                        pass

            for class_name in ("org.telegram.ui.LaunchActivity", "org.telegram.ui.ActionBar.BaseFragment"):
                try:
                    method = get_method(
                        class_name,
                        "onActivityResult"
                        if class_name.endswith("LaunchActivity")
                        else "onActivityResultFragment",
                        "int",
                        "int",
                        "android.content.Intent",
                    )
                    if method is None:
                        continue
                    unhook = self.hook_method(method, ResultHook())
                    if unhook is not None:
                        self.result_unhooks.append(unhook)
                except Exception:
                    continue
            log("[voltage_wave] result hooks: " + str(len(self.result_unhooks)))
        except Exception as error:
            log("[voltage_wave] result hooks failed: " + str(error))

    def _pick_wallpaper(self, kind):
        try:
            from android.content import Intent

            log("[voltage_wave] wallpaper pick " + str(kind))
            activity = self._activity()
            if activity is None:
                log("[voltage_wave] wallpaper pick: no activity")
                return
            intent = Intent(Intent.ACTION_GET_CONTENT)
            intent.setType("video/*" if kind == "video" else "image/*")
            try:
                intent.addCategory(Intent.CATEGORY_OPENABLE)
            except Exception:
                pass
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            request = REQUEST_WALLPAPER_VIDEO if kind == "video" else REQUEST_WALLPAPER_IMAGE
            activity.startActivityForResult(intent, request)
            log("[voltage_wave] wallpaper picker started")
        except Exception as error:
            log("[voltage_wave] wallpaper pick failed: " + str(error))

    def _on_activity_result(self, context, request, result, data):
        if request not in (REQUEST_WALLPAPER_IMAGE, REQUEST_WALLPAPER_VIDEO):
            return
        import time as _time

        now = _time.time()
        guard = self.result_guard
        if guard is not None and guard[0] == request and now - guard[1] < 2.0:
            return
        self.result_guard = (request, now)
        log("[voltage_wave] wallpaper result " + str(request) + " " + str(result))
        if result != -1 or data is None:
            return
        uri = data.getData()
        if uri is None:
            log("[voltage_wave] wallpaper result: no uri")
            return
        kind = "video" if request == REQUEST_WALLPAPER_VIDEO else "image"
        self._copy_wallpaper_from_uri(context, uri, kind)

    def _copy_wallpaper_from_uri(self, context, uri, kind):
        try:
            resolver = context.getContentResolver()
            mime = resolver.getType(uri) or ""
            extension = self._wallpaper_extension(kind, mime, uri)
            directory = context.getFilesDir().getAbsolutePath()
            path = os.path.join(directory, "voltage_wallpaper" + extension)
        except Exception as error:
            log("[voltage_wave] wallpaper path failed: " + str(error))
            return

        def work():
            stream = None
            copied = False
            try:
                stream = resolver.openInputStream(uri)
                copied = self._copy_stream(stream, path)
            except Exception as error:
                log("[voltage_wave] wallpaper copy failed: " + str(error))
            finally:
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass
            if not copied:
                log("[voltage_wave] wallpaper copy failed")
                return
            log("[voltage_wave] wallpaper saved " + path)
            run_on_ui_thread(lambda: self._finish_wallpaper(path, kind))

        run_on_queue(work)

    def _copy_stream(self, stream, path):
        try:
            from java import jarray
            from java.nio.file import Files, Paths, StandardCopyOption

            options = jarray(StandardCopyOption)([StandardCopyOption.REPLACE_EXISTING])
            Files.copy(stream, Paths.get(path), options)
            return True
        except Exception:
            pass
        try:
            from android.os import FileUtils
            from java.io import FileOutputStream

            output = FileOutputStream(path)
            try:
                FileUtils.copy(stream, output)
            finally:
                output.close()
            return True
        except Exception:
            return False

    def _wallpaper_extension(self, kind, mime, uri):
        if "png" in mime:
            return ".png"
        if "webp" in mime:
            return ".webp"
        if "jpeg" in mime or "jpg" in mime:
            return ".jpg"
        if "webm" in mime:
            return ".webm"
        if "video" in mime or kind == "video":
            return ".mp4"
        try:
            name = uri.getLastPathSegment() or ""
            if "." in name:
                return "." + name.rsplit(".", 1)[1]
        except Exception:
            pass
        return ".jpg"

    def _finish_wallpaper(self, path, kind):
        try:
            self.set_setting("wallpaper_path", path)
            self.set_setting("wallpaper_type", kind)
        except Exception:
            pass
        try:
            BulletinHelper.show_info("Обои установлены")
        except Exception:
            pass
        self._apply_ui_changes(4)

    def _clear_wallpaper(self, view):
        try:
            path = self.get_setting("wallpaper_path", "")
        except Exception:
            path = ""
        if path:
            try:
                os.remove(path)
            except Exception:
                pass
        try:
            self.set_setting("wallpaper_path", "")
            self.set_setting("wallpaper_type", "")
        except Exception:
            pass
        try:
            BulletinHelper.show_info("Обои сброшены")
        except Exception:
            pass
        self._apply_ui_changes(4)

    def _apply_ui_changes(self, screen=4):
        def task():
            if self.ui is None or self.ui.dialog is None or not self.ui.dialog.isShowing():
                return
            try:
                self.ui.rebuild(screen)
                return
            except Exception:
                pass
            self._reload_ui(screen)

        run_on_ui_thread(task)

    def _reload_ui(self, screen=0):
        def task():
            if self.ui is None:
                return
            try:
                if self.ui.dialog is None or not self.ui.dialog.isShowing():
                    return
                self.ui.close()
            except Exception:
                return
            self.ui = None
            self.open_player()
            try:
                if self.ui is not None:
                    self.ui._switch(screen)
            except Exception:
                pass

        run_on_ui_thread(task)

    def _activity(self):
        try:
            fragment = get_last_fragment()
            if fragment is not None:
                activity = fragment.getParentActivity()
                if activity is not None:
                    return activity
        except Exception:
            pass
        try:
            from org.telegram.ui import LaunchActivity

            activity = LaunchActivity.instance
            if activity is not None:
                return activity
        except Exception:
            pass
        return None

    def open_player(self):
        try:
            activity = self._activity()
            if activity is None:
                return
            if self.ui is not None and self.ui.dialog is not None and self.ui.dialog.isShowing():
                return
            if self.engine is None:
                self.engine = PlayerEngine(self)
            self.ui = WaveUI(self)
            self.ui.open(activity)
        except Exception:
            self.logger.exception("voltage wave open failed")

    def load_playlists(self):
        try:
            raw = self.get_setting("playlists_json", "[]")
            data = json.loads(raw) if raw else []
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def save_playlists(self, playlists):
        try:
            self.set_setting("playlists_json", json.dumps(playlists, ensure_ascii=False))
        except Exception:
            pass

    def _on_source_change(self, index):
        if self.engine is not None:
            self.engine.source = "yt" if int(index) == 1 else "sc"

    def _on_auto_next_change(self, value):
        if self.engine is not None:
            self.engine.auto_next = bool(value)

    def _prefetch_value(self, index):
        try:
            index = int(index)
        except Exception:
            index = 1
        if index < 0 or index >= len(PREFETCH_LIMITS):
            index = 1
        return PREFETCH_LIMITS[index]

    def _on_prefetch_change(self, index):
        if self.engine is not None:
            self.engine.prefetch_count = self._prefetch_value(index)

    def _clear_cache(self, view):
        removed = 0
        try:
            if self.engine is not None:
                removed = int(self.engine.clear_cache() or 0)
        except Exception:
            removed = 0
        try:
            BulletinHelper.show_info("Кэш очищен: %d файл(ов)" % removed)
        except Exception:
            pass

    def _check_updates(self, view):
        updater = self.updater
        if updater is None:
            updater = Updater(self, __version__)
            self.updater = updater
        updater.check(manual=True)

    def create_settings(self):
        return [
            Header(text="Voltage Wave"),
            Selector(
                key="default_source",
                text="Источник по умолчанию",
                default=0,
                items=["SoundCloud", "YouTube"],
                icon="msg_list",
                on_change=self._on_source_change,
            ),
            Switch(
                key="auto_next",
                text="Автовоспроизведение",
                default=True,
                subtext="Включать следующий трек после окончания",
                icon="msg_settings",
                on_change=self._on_auto_next_change,
            ),
            Selector(
                key="prefetch_count",
                text="Предзагрузка треков",
                default=1,
                items=["Выключена", "2 трека", "3 трека", "5 треков", "8 треков"],
                icon="msg_settings",
                on_change=self._on_prefetch_change,
            ),
            SettingText(
                text="Очистить кэш",
                subtext="Удалить предзагруженные потоки",
                icon="msg_settings",
                on_click=self._clear_cache,
            ),
            Divider(),
            SettingText(
                text="Интерфейс и фон",
                subtext="Стиль, обои, размытие и эффекты",
                icon="msg_settings",
                on_click=self._open_interface,
            ),
            Divider(),
            Switch(
                key="check_updates",
                text="Проверять обновления",
                default=True,
                subtext="Искать новые версии плагина на GitHub",
                icon="msg_settings",
            ),
            SettingText(
                text="Проверить обновления",
                subtext="Текущая версия: " + __version__,
                icon="msg_settings",
                on_click=self._check_updates,
            ),
            Divider(),
            SettingText(
                text="Открыть плеер",
                subtext="Нажмите, чтобы запустить",
                icon="msg_arrow_forward",
                on_click=self._open_from_settings,
            ),
            Switch(
                key="command_open",
                text="Открытие командой .wave",
                default=True,
                subtext="Отправьте .wave в любом чате, чтобы открыть плеер",
                icon="msg_settings",
            ),
            SettingText(text="Автор", subtext="@endware", icon="msg_info"),
        ]
