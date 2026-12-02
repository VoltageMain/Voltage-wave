import io
import json
import os
import threading
import time
import urllib.request
import zipfile

try:
    from android_utils import copy_to_clipboard, log, run_on_ui_thread
except Exception:
    def log(*args):
        print("[voltage_wave]", *args)

    def run_on_ui_thread(func, delay=0):
        func()

    def copy_to_clipboard(text):
        pass

try:
    from client_utils import get_last_fragment, run_on_queue
except Exception:
    def get_last_fragment():
        return None

    run_on_queue = None

try:
    from ui.alert import AlertDialogBuilder
except Exception:
    AlertDialogBuilder = None

try:
    from ui.bulletin import BulletinHelper
except Exception:
    BulletinHelper = None

try:
    from file_utils import get_cache_dir, get_documents_dir, get_plugins_dir
except Exception:
    get_plugins_dir = None
    get_cache_dir = None
    get_documents_dir = None

try:
    from hook_utils import find_class
except Exception:
    def find_class(name):
        return None

try:
    from com.exteragram.messenger.plugins import PluginsController
except Exception:
    PluginsController = None


REPO_URL = "https://github.com/VoltageMain/Voltage-wave"
UPDATE_URL = "https://raw.githubusercontent.com/VoltageMain/Voltage-wave/main/update.json"
UPDATE_INTERVAL = 6 * 60 * 60
MAX_PACKAGE_SIZE = 16 * 1024 * 1024
PLUGIN_ID = "voltage_wave"


def parse_version(text):
    parts = []
    for chunk in str(text).split(".")[:3]:
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def client_version():
    try:
        build = find_class("org.telegram.messenger.BuildVars")
        if build is None:
            return ""
        return str(getattr(build, "BUILD_VERSION_STRING", "") or "")
    except Exception:
        return ""


def client_too_old(required):
    if not required:
        return False
    running = client_version()
    if not running:
        return False
    return parse_version(running) < parse_version(required)


def fetch_update_info(timeout=10):
    try:
        url = UPDATE_URL + "?ts=" + str(int(time.time()))
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "VoltageWave",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            },
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
        data = json.loads(raw.decode("utf-8", "replace"))
        if isinstance(data, dict) and data.get("version"):
            return data
    except Exception as error:
        log("[voltage_wave] update check failed: " + str(error))
    return None


def _looks_like_our_package(content):
    if not content or len(content) > MAX_PACKAGE_SIZE:
        return False
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except Exception:
        return False
    try:
        names = archive.namelist()
    except Exception:
        return False
    refmap = None
    metainfo = None
    for name in names:
        clean = name.strip("/")
        if clean in ("refmap.yml", "refmap.yaml", "refmap.json"):
            refmap = clean
        if clean in ("metainfo.yml", "metainfo.yaml", "metainfo.json"):
            metainfo = clean
    if not refmap or not metainfo:
        return False
    try:
        meta = archive.read(metainfo).decode("utf-8", "replace")
    except Exception:
        return False
    return PLUGIN_ID in meta


class Updater:
    def __init__(self, plugin, version):
        self.plugin = plugin
        self.version = str(version or "0.0.0")
        self._progress = None

    def setting(self, key, default=None):
        try:
            return self.plugin.get_setting(key, default)
        except Exception:
            return default

    def store(self, key, value):
        try:
            self.plugin.set_setting(key, value)
        except Exception:
            pass

    def _background(self, func):
        def safe():
            try:
                func()
            except Exception as error:
                log("[voltage_wave] update task failed: " + str(error))

        if run_on_queue is not None:
            try:
                run_on_queue(safe)
                return
            except Exception:
                pass
        threading.Thread(target=safe, daemon=True).start()

    def maybe_check(self):
        if not self.setting("check_updates", True):
            return
        try:
            last = float(self.setting("update_checked_at", 0) or 0)
        except Exception:
            last = 0
        if time.time() - last < UPDATE_INTERVAL:
            return
        self._background(lambda: self.check(manual=False))

    def check(self, manual=False):
        info = fetch_update_info()
        self.store("update_checked_at", time.time())
        if not info:
            if manual:
                self._toast("Не удалось проверить обновления")
            return
        remote = str(info.get("version", ""))
        if not remote:
            if manual:
                self._toast("Сервер обновлений ответил некорректно")
            return
        required = str(info.get("min_app_version", "") or "")
        if client_too_old(required):
            if manual:
                self._toast("Нужна версия exteraGram " + required)
            return
        if parse_version(remote) <= parse_version(self.version):
            if manual:
                self._toast("Установлена последняя версия " + self.version)
            return
        changelog = info.get("changelog", "")
        if isinstance(changelog, (list, tuple)):
            changelog = "\n".join("• " + str(item).strip() for item in changelog if str(item).strip())
        else:
            changelog = "\n".join(
                line.strip(" -•\t") for line in str(changelog).splitlines() if line.strip()
            )
        self.store("update_version", remote)
        self.store("update_changelog", changelog)
        self.store("update_url", str(info.get("url") or REPO_URL))
        run_on_ui_thread(lambda: self._show_update(info, remote))

    def _toast(self, text):
        def task():
            if BulletinHelper is not None:
                try:
                    BulletinHelper.show_info(text)
                    return
                except Exception:
                    pass
            log("[voltage_wave] " + text)

        run_on_ui_thread(task)

    def _format_changelog(self, info):
        raw = info.get("changelog", "")
        if isinstance(raw, (list, tuple)):
            items = [str(item).strip() for item in raw if str(item).strip()]
        else:
            items = [line.strip(" -•\t") for line in str(raw).splitlines() if line.strip()]
        if not items:
            return ""
        return "Что нового:\n" + "\n".join("• " + item for item in items)

    def _activity(self):
        try:
            fragment = get_last_fragment()
            if fragment is not None:
                activity = fragment.getParentActivity()
                if activity is not None:
                    return activity
        except Exception:
            pass
        return None

    def _show_update(self, info, remote, attempt=0):
        activity = self._activity()
        if activity is None or AlertDialogBuilder is None:
            if attempt < 5:
                run_on_ui_thread(lambda: self._show_update(info, remote, attempt + 1), 3000)
            else:
                self._toast("Доступна версия " + remote)
            return
        link = str(info.get("url") or REPO_URL)
        body = "Установлена версия " + self.version + "\nДоступна версия " + remote
        changelog = self._format_changelog(info)
        if changelog:
            body = body + "\n\n" + changelog
        body = body + "\n\n" + link
        try:
            builder = AlertDialogBuilder(activity)
            builder.set_title("Обновление " + remote)
            builder.set_message(body)
            builder.set_positive_button(
                "Установить", lambda dialog, which: (dialog.dismiss(), self.install(link, remote))
            )
            builder.set_negative_button("Позже", lambda dialog, which: dialog.dismiss())
            builder.show()
        except Exception as error:
            log("[voltage_wave] update dialog failed: " + str(error))
            self._toast("Доступна версия " + remote)

    def install(self, link, remote):
        self._show_progress()
        self._background(lambda: self._download(link, remote))

    def _show_progress(self):
        activity = self._activity()
        if activity is None or AlertDialogBuilder is None:
            return
        try:
            builder = AlertDialogBuilder(activity, AlertDialogBuilder.ALERT_TYPE_SPINNER)
            builder.set_title("Загрузка обновления")
            builder.set_cancelable(False)
            builder.show()
            self._progress = builder
        except Exception as error:
            log("[voltage_wave] update progress failed: " + str(error))

    def _hide_progress(self):
        dialog = self._progress
        self._progress = None
        if dialog is not None:
            try:
                dialog.dismiss()
            except Exception:
                pass

    def _download(self, link, remote):
        path = None
        reason = ""
        try:
            request = urllib.request.Request(link, headers={"User-Agent": "VoltageWave"})
            with urllib.request.urlopen(request, timeout=60) as response:
                content = response.read()
            if not _looks_like_our_package(content):
                reason = "Файл не похож на Voltage Wave"
            else:
                path = self._store(content, remote)
                if not path:
                    reason = "Нет доступа к папке приложения"
        except Exception as error:
            reason = str(error)
            log("[voltage_wave] update download failed: " + str(error))
        run_on_ui_thread(lambda: self._finish(path, reason, link, remote))

    def _folders(self):
        found = []
        for getter in (get_cache_dir, get_documents_dir, get_plugins_dir):
            if getter is None:
                continue
            try:
                value = str(getter() or "").rstrip("/")
                if value:
                    found.append(value)
            except Exception:
                continue
        try:
            from org.telegram.messenger import ApplicationLoader

            found.append(str(ApplicationLoader.applicationContext.getCacheDir().getAbsolutePath()))
        except Exception:
            pass
        try:
            import tempfile

            found.append(tempfile.gettempdir())
        except Exception:
            pass
        return [item for item in dict.fromkeys(found) if item]

    def _store(self, content, remote):
        name = "Voltage_Wave_%s.elyx" % str(remote).replace(".", "_")
        for folder in self._folders():
            path = os.path.join(folder, name)
            try:
                if not os.path.isdir(folder):
                    os.makedirs(folder, exist_ok=True)
                with open(path, "wb") as handle:
                    handle.write(content)
                if os.path.exists(path) and os.path.getsize(path) == len(content):
                    return path
            except Exception as error:
                log("[voltage_wave] update write failed: " + str(error))
        return None

    def _finish(self, path, reason, link, remote):
        self._hide_progress()
        if not path:
            copy_to_clipboard(link)
            self._toast("Скачать вручную: " + (reason or "ошибка")[:70])
            return
        if self._launch_install(path):
            self._toast("Обновление " + remote + " готово к установке")
            return
        copy_to_clipboard(link)
        self._toast("Скачано в " + path)

    def _launch_install(self, path):
        try:
            fragment = get_last_fragment()
            if fragment is not None and PluginsController is not None:
                PluginsController.getInstance().showInstallDialog(fragment, path, True)
                return True
        except Exception as error:
            log("[voltage_wave] install dialog failed: " + str(error))
        return self._open_file(path)

    def _open_file(self, path):
        try:
            from android.content import Intent
            from android.net import Uri
            from java.io import File as JavaFile
            from org.telegram.messenger import ApplicationLoader

            context = ApplicationLoader.applicationContext
            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(Uri.fromFile(JavaFile(path)), "application/zip")
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            intent.setPackage(context.getPackageName())
            context.startActivity(intent)
            return True
        except Exception as error:
            log("[voltage_wave] install intent failed: " + str(error))
            return False
