import json
import os
import random
import re
import threading
import time

from android.media import MediaPlayer
from android.net import Uri
from java import jclass
from java.lang import Object
from java.util import HashMap

from android_utils import log, run_on_ui_thread
from client_utils import run_on_queue
from extera_utils.classes import Base, java_subclass, joverride

from .net import SoundCloudAPI, YouTubeAPI, _absolute, _http_bytes, _http_text


try:
    MpPrepared = jclass("android.media.MediaPlayer$OnPreparedListener")
    MpCompletion = jclass("android.media.MediaPlayer$OnCompletionListener")
    MpError = jclass("android.media.MediaPlayer$OnErrorListener")

    @java_subclass(Object, MpPrepared, MpCompletion, MpError)
    class _MpProxy(Base):
        def __init__(self, engine, generation):
            self.engine = engine
            self.generation = generation

        @joverride()
        def onPrepared(self, player):
            self.engine._on_prepared(player, self.generation)

        @joverride()
        def onCompletion(self, player):
            self.engine._on_completion(self.generation, player)

        @joverride()
        def onError(self, player, what, extra):
            self.engine._on_error(self.generation, what, extra, player)
            return True
except Exception:
    _MpProxy = None



class PlayerEngine:
    def __init__(self, plugin):
        self.plugin = plugin
        self.sc = SoundCloudAPI()
        self.yt = YouTubeAPI()
        self.source = "sc"
        self.queue = []
        self.results = []
        self.index = -1
        self.mp = None
        self.preparing = False
        self.paused = False
        self.status = ""
        self.error = ""
        self.duration = 0.0
        self.position = 0.0
        self.volume = 0.8
        self.auto_next = True
        self.shuffle = False
        self.repeat = False
        self._gen = 0
        self._ended = False
        self._mp_proxy = None
        self._streams = []
        self._stream_pos = 0
        self._local_mode = False
        self._active_stream = None
        self._active_url = None
        self._local_path = None
        self._fallback_tried = set()
        self._prep_started = 0.0
        self._downloading = False
        self._cache = {}
        self._tg_message = None
        self._tg_account = -1
        self._cache_ready = False
        self._cache_lock = threading.Lock()
        self._prefetch_gen = 0
        self.prefetch_count = 0
        self.context = None
        self.ui_refresh = None

    def set_ui(self, callback):
        self.ui_refresh = callback

    def _changed(self):
        callback = self.ui_refresh
        if callback:
            run_on_ui_thread(callback)

    def current(self):
        if 0 <= self.index < len(self.queue):
            return self.queue[self.index]
        return None

    def state(self):
        return {
            "track": self.current(),
            "playing": self.is_playing(),
            "preparing": self.preparing,
            "paused": self.paused,
            "position": self.position,
            "duration": self.duration,
            "status": self.status,
            "error": self.error,
            "results": self.results,
            "queue_len": len(self.queue),
        }

    def search(self, query, source):
        text = (query or "").strip()
        if not text:
            self.status = "Пустой запрос"
            self._changed()
            return
        self.source = source
        self.status = "Поиск: " + text
        self._changed()

        def work():
            try:
                if self.yt.is_link(text):
                    found = self.yt.resolve_link(text)
                elif text.startswith("http") or "soundcloud.com/" in text:
                    found = self.sc.resolve_link(text)
                elif source == "yt":
                    found = self.yt.search(text, 20)
                else:
                    found = self.sc.search(text, 20)
            except Exception:
                try:
                    found = self.yt.search(text, 20) if source == "yt" else self.sc.search(text, 20)
                except Exception as error:
                    self.error = str(error)
                    self.status = "Ошибка: " + str(error)
                    self._changed()
                    return
            self.results = found
            self.status = "Найдено: %d" % len(found) if found else "Ничего не найдено"
            self._changed()

        run_on_queue(work)

    def play_queue(self, tracks, start=0):
        if not tracks:
            return
        self.queue = list(tracks)
        self.play_index(start)

    def play_from_results(self, position):
        self.queue = list(self.results)
        self.play_index(position)

    def play_index(self, position):
        if not self.queue:
            return
        self.index = position % len(self.queue)
        track = self.queue[self.index]
        self.status = "Загрузка: " + (track.get("title") or "")
        self.error = ""
        self._changed()
        self._gen += 1
        self._streams = list(track.get("streams") or [])
        self._stream_pos = 0
        self._local_mode = False
        self._downloading = False
        self._active_stream = None
        self._active_url = None
        self._prefetch_gen += 1
        self._pause_telegram()
        self._play_stream(track, self._gen)
        self._schedule_prefetch()

    def _play_stream(self, track, generation):
        if generation != self._gen:
            return
        if self._stream_pos >= len(self._streams):
            self._fail(track, generation)
            return
        stream = self._streams[self._stream_pos]
        cached = self._cached(track, stream)
        if cached:
            self.status = "Играет: " + (track.get("title") or "")
            self._start_local(cached, track, generation)
            return

        self.status = "Загрузка: " + (track.get("title") or "")
        self._changed()

        def work():
            try:
                url = self._resolve_stream(track, stream)
            except Exception:
                self._stream_pos += 1
                if generation == self._gen:
                    run_on_ui_thread(lambda: self._play_stream(track, generation))
                return
            if generation != self._gen:
                return
            path = None
            if stream.get("kind") != "yt":
                try:
                    data = self._download(stream, url)
                    path = self._write_temp(stream, data)
                    self._set_cached(track, stream, path)
                except Exception:
                    path = None
            if generation != self._gen:
                return
            if path:
                run_on_ui_thread(lambda: self._start_local(path, track, generation))
            else:
                run_on_ui_thread(lambda: self._start_stream(url, stream, track, generation))

        run_on_queue(work)

    def _resolve_stream(self, track, stream):
        if track.get("source") == "yt" or (stream.get("url") or "").startswith("yt:"):
            video_id = (stream.get("url") or "")[3:]
            url = self.yt.stream_url(video_id)
            if not url:
                raise RuntimeError("no youtube stream")
            return url
        url = self.sc.resolve(stream)
        if not url:
            raise RuntimeError("no soundcloud stream")
        return url

    def _prepare_player(self, player, generation):
        try:
            player.setAudioStreamType(3)
        except Exception:
            pass
        player.setVolume(self.volume, self.volume)
        self.mp = player
        self.preparing = True
        self.paused = False
        self._ended = False
        self.position = 0.0
        self._mp_proxy = None
        self._prep_started = time.time()
        if _MpProxy is not None:
            try:
                proxy = _MpProxy.new_instance(init_args=[self, generation])
                player.setOnPreparedListener(proxy.java)
                player.setOnCompletionListener(proxy.java)
                player.setOnErrorListener(proxy.java)
                self._mp_proxy = proxy
            except Exception:
                self._mp_proxy = None
        player.prepareAsync()

    def _start_stream(self, url, stream, track, generation):
        if generation != self._gen:
            return
        self._release()
        self._local_mode = False
        self._active_stream = stream
        self._active_url = url
        try:
            player = MediaPlayer()
            if track.get("source") == "yt" and self.context is not None:
                values = HashMap()
                values.put("User-Agent", self.yt.VR_UA)
                player.setDataSource(self.context, Uri.parse(url), values)
            else:
                player.setDataSource(url)
            self.duration = float(track.get("seconds") or 0)
            self.status = "Буферизация: " + (track.get("title") or "")
            self._prepare_player(player, generation)
        except Exception:
            self._on_error(generation, 0, 0)
            return
        self._changed()

    def _build_tg_object(self, account, path, track):
        from org.telegram.messenger import MessageObject, UserConfig
        from org.telegram.tgnet import TLRPC

        try:
            size = os.path.getsize(path)
        except Exception:
            size = 0
        extension = (os.path.splitext(path)[1] or "").lower()
        if extension == ".mp3":
            mime = "audio/mpeg"
        elif extension in (".m4a", ".mp4"):
            mime = "audio/mp4"
        elif extension == ".webm":
            mime = "audio/webm"
        else:
            mime = "audio/mpeg"
        now = int(time.time())
        identifier = int(time.time() * 1000) & 0x7FFFFFFFFFFFFFFF
        document = TLRPC.TL_document()
        document.id = identifier
        document.access_hash = 0
        document.file_reference = b""
        document.date = now
        document.mime_type = mime
        document.size = size
        document.dc_id = 0
        audio = TLRPC.TL_documentAttributeAudio()
        audio.voice = False
        try:
            audio.duration = int(track.get("seconds") or 0)
        except Exception:
            audio.duration = 0
        audio.title = (track.get("title") or "Unknown")[:160]
        audio.performer = (track.get("artist") or "Unknown")[:160]
        document.attributes.add(audio)
        media = TLRPC.TL_messageMediaDocument()
        media.document = document
        message = TLRPC.TL_message()
        message.id = int(identifier)
        message.date = now
        message.out = False
        message.message = ""
        message.media = media
        self_id = 0
        try:
            self_id = int(UserConfig.getInstance(account).getClientUserId())
        except Exception:
            self_id = 0
        message.dialog_id = self_id
        message.attachPath = path
        peer = TLRPC.TL_peerUser()
        peer.user_id = self_id
        message.peer_id = peer
        sender = TLRPC.TL_peerUser()
        sender.user_id = self_id
        message.from_id = sender
        return MessageObject(account, message, False, False)

    def _play_via_telegram(self, path, track, generation):
        if generation != self._gen:
            return False
        try:
            from org.telegram.messenger import MediaController, UserConfig

            account = int(UserConfig.selectedAccount)
            obj = self._build_tg_object(account, path, track)
            if obj is None:
                return False
            controller = MediaController.getInstance(account)
            self._tg_message = obj
            self._tg_account = account
            if not controller.playMessage(obj):
                log("[voltage_wave] telegram playMessage returned false")
                self._tg_message = None
                return False
            self.preparing = False
            self.paused = False
            self._ended = False
            self.position = 0.0
            self.duration = self._resolve_duration(obj.getDuration())
            self.status = "Играет: " + (track.get("title") or "")
            self._changed()
            log("[voltage_wave] telegram mini player started: " + (track.get("title") or ""))
            return True
        except Exception as error:
            log("[voltage_wave] telegram playback failed: " + str(error))
            self._tg_message = None
            return False

    def _start_local(self, path, track, generation):
        if generation != self._gen:
            return
        self._release()
        self._local_path = path
        self._local_mode = True
        if self._play_via_telegram(path, track, generation):
            return
        try:
            player = MediaPlayer()
            player.setDataSource(path)
            self.duration = float(track.get("seconds") or 0)
            self.status = "Играет: " + (track.get("title") or "")
            self._prepare_player(player, generation)
        except Exception:
            self._on_error(generation, 0, 0)
            return
        self._changed()

    def _headers_for(self, stream):
        return self.yt.headers() if stream.get("kind") == "yt" else self.sc.headers()

    def _download(self, stream, url, report=True):
        headers = self._headers_for(stream)
        if stream.get("kind") == "hls" or ".m3u8" in url.split("?")[0]:
            return self._download_hls(url, headers, report)
        return _http_bytes(url, headers, 60)

    def _download_hls(self, url, headers=None, report=True):
        if headers is None:
            headers = self.sc.headers()
        text = _http_text(url, headers, 20)
        base = url.split("?")[0].rsplit("/", 1)[0] + "/"
        if "#EXT-X-STREAM-INF" in text:
            lines = text.splitlines()
            variant = None
            for index, raw in enumerate(lines):
                if raw.startswith("#EXT-X-STREAM-INF"):
                    for candidate in lines[index + 1:]:
                        candidate = candidate.strip()
                        if candidate and not candidate.startswith("#"):
                            variant = candidate
                            break
                    break
            if variant:
                return self._download_hls(_absolute(base, variant), headers, report)
        init = None
        segments = []
        for raw in text.splitlines():
            value = raw.strip()
            if value.startswith("#EXT-X-MAP:"):
                found = re.search(r'URI="([^"]+)"', value)
                if found:
                    init = found.group(1)
            elif value and not value.startswith("#"):
                segments.append(value)
        total = len(segments)
        data = bytearray()
        if init:
            data.extend(_http_bytes(_absolute(base, init), headers, 30))
        for index, segment in enumerate(segments):
            data.extend(_http_bytes(_absolute(base, segment), headers, 30))
            if report and total and index % 3 == 2:
                self.status = "Загрузка потока %d%%" % min(99, int((index + 1) * 100 / total))
                self._changed()
        if not data:
            raise RuntimeError("empty hls")
        return bytes(data)

    def _cache_root(self):
        base = None
        if self.context is not None:
            try:
                base = self.context.getCacheDir().getAbsolutePath()
            except Exception:
                base = None
        if not base:
            base = "/tmp"
        return os.path.join(base, "voltage_wave")

    def _cache_index_path(self):
        return os.path.join(self._cache_root(), "index.json")

    def _ensure_cache(self):
        if self._cache_ready:
            return
        root = self._cache_root()
        try:
            os.makedirs(root, exist_ok=True)
        except Exception:
            pass
        try:
            with open(self._cache_index_path(), "r", encoding="utf-8") as handle:
                stored = json.load(handle)
        except Exception:
            stored = {}
        if isinstance(stored, dict):
            for key, name in stored.items():
                if not isinstance(name, str):
                    continue
                path = os.path.join(root, name)
                if os.path.exists(path):
                    self._cache[key] = path
        self._cache_ready = True

    def _save_cache(self):
        try:
            root = self._cache_root()
            payload = {}
            for key, path in list(self._cache.items()):
                if path and os.path.exists(path):
                    payload[key] = os.path.basename(path)
            tmp = self._cache_index_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
            os.replace(tmp, self._cache_index_path())
        except Exception:
            pass

    def _temp_path(self, stream):
        extension = ".mp3" if stream.get("kind") == "mp3" else ".mp4"
        root = self._cache_root()
        try:
            os.makedirs(root, exist_ok=True)
        except Exception:
            pass
        return os.path.join(
            root, "vw_%d_%d%s" % (int(time.time() * 1000), random.randint(0, 9999), extension)
        )

    def _write_temp(self, stream, data):
        path = self._temp_path(stream)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def _cache_key(self, track, stream):
        value = (
            track.get("video_id")
            or track.get("cid")
            or stream.get("url")
            or ((track.get("artist") or "") + "|" + (track.get("title") or ""))
        )
        return str(value)

    def _cached(self, track, stream):
        self._ensure_cache()
        key = self._cache_key(track, stream)
        path = self._cache.get(key)
        if path and os.path.exists(path):
            return path
        if path:
            self._cache.pop(key, None)
        return None

    def _set_cached(self, track, stream, path):
        self._ensure_cache()
        with self._cache_lock:
            self._cache[self._cache_key(track, stream)] = path
            self._cleanup_cache()
            self._save_cache()

    def _cleanup_cache(self):
        for key in list(self._cache.keys()):
            path = self._cache.get(key)
            if not path or not os.path.exists(path):
                self._cache.pop(key, None)
        while len(self._cache) > 40:
            key = next(iter(self._cache))
            path = self._cache.pop(key)
            if path == self._local_path:
                self._cache[key] = path
                break
            try:
                os.remove(path)
            except Exception:
                pass

    def clear_cache(self):
        self._ensure_cache()
        root = self._cache_root()
        keep = self._local_path
        removed = 0
        with self._cache_lock:
            for key, path in list(self._cache.items()):
                if path == keep:
                    continue
                try:
                    if path and os.path.exists(path):
                        os.remove(path)
                        removed += 1
                except Exception:
                    pass
                self._cache.pop(key, None)
            try:
                for name in os.listdir(root):
                    if not name.startswith("vw_"):
                        continue
                    path = os.path.join(root, name)
                    if path != keep and os.path.exists(path):
                        try:
                            os.remove(path)
                            removed += 1
                        except Exception:
                            pass
            except Exception:
                pass
            self._save_cache()
        return removed

    def _schedule_prefetch(self):
        count = int(self.prefetch_count or 0)
        if count <= 0 or len(self.queue) < 2:
            return
        self._prefetch_gen += 1
        generation = self._prefetch_gen
        upcoming = []
        for offset in range(1, min(count, len(self.queue) - 1) + 1):
            upcoming.append(self.queue[(self.index + offset) % len(self.queue)])

        def work():
            for track in upcoming:
                if generation != self._prefetch_gen:
                    return
                for stream in list(track.get("streams") or []):
                    if generation != self._prefetch_gen:
                        return
                    if stream.get("kind") == "yt":
                        continue
                    if self._cached(track, stream):
                        break
                    try:
                        url = self._resolve_stream(track, stream)
                    except Exception:
                        continue
                    if not url:
                        continue
                    try:
                        data = self._download(stream, url, report=False)
                        path = self._write_temp(stream, data)
                        self._set_cached(track, stream, path)
                        break
                    except Exception:
                        continue

        run_on_queue(work, delay=3500)

    def tick(self):
        if self._tg_message is not None:
            try:
                self.duration = self._resolve_duration(self._tg_message.getDuration())
                self.position = max(0.0, float(self._tg_message.audioProgressSec or 0))
                if self.duration > 0 and self.position > self.duration:
                    self.position = self.duration
            except Exception:
                pass
            return
        player = self.mp
        if player is None:
            return
        try:
            if self.preparing:
                if time.time() - self._prep_started > 8:
                    self._on_error(self._gen, 0, 0)
                    return
                if self._mp_proxy is None:
                    duration = player.getDuration()
                    if duration > 0:
                        player.start()
                        self.preparing = False
                        self.paused = False
                        self.duration = self._resolve_duration(duration / 1000.0)
                        self.status = "Играет: " + ((self.current() or {}).get("title") or "")
                        self._changed()
                return
            self.position = max(0.0, player.getCurrentPosition() / 1000.0)
            self.duration = self._resolve_duration(player.getDuration() / 1000.0)
            if self.duration > 0 and self.position > self.duration:
                self.position = self.duration
        except Exception:
            pass

    def _resolve_duration(self, reported):
        try:
            reported = float(reported or 0)
        except Exception:
            reported = 0.0
        track = self.current() or {}
        try:
            known = float(track.get("seconds") or 0)
        except Exception:
            known = 0.0
        if known > 0:
            return known
        if reported > 0:
            return reported
        return self.duration

    def _on_prepared(self, player, generation):
        if generation != self._gen or player is not self.mp:
            return
        try:
            player.start()
            self.preparing = False
            self.paused = False
            self.duration = self._resolve_duration(player.getDuration() / 1000.0)
            self.status = "Играет: " + ((self.current() or {}).get("title") or "")
        except Exception:
            pass
        self._changed()

    def _on_completion(self, generation, player=None):
        if generation != self._gen or self._ended:
            return
        if player is not None and player is not self.mp:
            return
        self._ended = True
        self._on_end()

    def _on_error(self, generation, what, extra, player=None):
        if generation != self._gen:
            return
        if player is not None and player is not self.mp:
            return
        if self._downloading:
            return
        self.preparing = False
        track = self.current()
        if track is None:
            return
        if not self._local_mode and self._active_stream is not None and self._active_url:
            stream = self._active_stream
            url = self._active_url
            cached = self._cached(track, stream)
            if cached:
                self._local_mode = True
                self.status = "Играет: " + (track.get("title") or "")
                self._changed()
                self._start_local(cached, track, generation)
                return
            self._local_mode = True
            self._downloading = True
            self.preparing = True
            self._prep_started = time.time()
            self.status = "Загрузка потока..."
            self._changed()

            def work():
                path = None
                try:
                    data = self._download(stream, url)
                    path = self._write_temp(stream, data)
                except Exception:
                    path = None
                if path:
                    self._set_cached(track, stream, path)
                self._downloading = False
                if path is None:
                    self._local_mode = False
                    self._stream_pos += 1
                    if generation == self._gen:
                        run_on_ui_thread(lambda: self._play_stream(track, generation))
                    return
                if generation == self._gen:
                    run_on_ui_thread(lambda: self._start_local(path, track, generation))

            run_on_queue(work)
            return
        self._local_mode = False
        self._stream_pos += 1
        if self._stream_pos < len(self._streams):
            self._play_stream(track, generation)
            return
        self._fail(track, generation)

    def _fail(self, track, generation):
        if generation != self._gen:
            return
        video_id = track.get("video_id")
        if track.get("source") == "yt" and video_id and video_id not in self._fallback_tried:
            self._fallback_tried.add(video_id)
            self.status = "YouTube не отдал поток, ищу на SoundCloud..."
            self._changed()

            def work():
                try:
                    alternative = self.sc.search(
                        (track.get("title") or "") + " " + (track.get("artist") or ""), 5
                    )
                    if alternative and generation == self._gen:
                        self.queue[self.index] = alternative[0]
                        self.play_index(self.index)
                        return
                except Exception:
                    pass
                if generation == self._gen:
                    self.status = "Не удалось воспроизвести трек"
                    self._changed()

            run_on_queue(work)
            return
        self.status = "Не удалось воспроизвести трек"
        self._changed()

    def _on_end(self):
        if self.repeat:
            self.play_index(self.index)
        elif self.auto_next:
            self.next()
        else:
            self.stop()

    def is_playing(self):
        if self._tg_message is not None:
            try:
                from org.telegram.messenger import MediaController

                controller = MediaController.getInstance(self._tg_account)
                playing = controller.getPlayingMessageObject()
                if playing is None or playing.getId() != self._tg_message.getId():
                    return False
                return not controller.isMessagePaused()
            except Exception:
                return not self.paused
        if self.mp is None or self.preparing:
            return False
        return not self.paused

    def pause_external(self):
        if self.mp is None or self.preparing or self.paused:
            return
        try:
            self.mp.pause()
        except Exception:
            pass
        self.paused = True
        self._changed()

    def _pause_telegram(self):
        try:
            from org.telegram.messenger import MediaController
        except Exception:
            return
        for account in range(16):
            try:
                controller = MediaController.getInstance(account)
                message = controller.getPlayingMessageObject()
                if message is not None and not controller.isMessagePaused():
                    controller.pauseMessage(message)
            except Exception:
                continue

    def telegram_message_id(self):
        try:
            return int(self._tg_message.getId())
        except Exception:
            return 0

    def on_telegram_finished(self):
        if self._tg_message is None or self._ended:
            return
        self._ended = True
        self._tg_message = None
        self._on_end()

    def on_telegram_play_state(self, paused):
        if self._tg_message is None:
            return
        self.paused = bool(paused)
        self._changed()

    def on_foreign_telegram_started(self, title=""):
        if self._tg_message is None:
            self.pause_external()
            return
        self._tg_message = None
        self.preparing = False
        self.paused = True
        self.status = "Играет Telegram" + ((": " + title) if title else "")
        self._changed()

    def toggle(self):
        if self._tg_message is not None:
            try:
                from org.telegram.messenger import MediaController

                controller = MediaController.getInstance(self._tg_account)
                playing = controller.getPlayingMessageObject()
                if playing is None or playing.getId() != self._tg_message.getId():
                    self._tg_message = None
                    self.play_index(self.index)
                    return
                if controller.isMessagePaused():
                    controller.playMessage(self._tg_message)
                    self.paused = False
                else:
                    controller.pauseMessage(self._tg_message)
                    self.paused = True
                self._changed()
                return
            except Exception:
                pass
        if self.mp is None:
            if self.queue:
                self.play_index(max(0, self.index))
            return
        if self.preparing:
            return
        try:
            if self.mp.isPlaying():
                self.mp.pause()
                self.paused = True
            else:
                self._pause_telegram()
                self.mp.start()
                self.paused = False
        except Exception:
            try:
                if self.paused:
                    self.mp.start()
                    self.paused = False
                else:
                    self.mp.pause()
                    self.paused = True
            except Exception:
                pass
        self._changed()

    def next(self):
        if not self.queue:
            return
        if self.shuffle and len(self.queue) > 1:
            target = self.index
            while target == self.index:
                target = random.randrange(len(self.queue))
            self.play_index(target)
        else:
            self.play_index(self.index + 1)

    def previous(self):
        if not self.queue:
            return
        self.play_index(self.index - 1)

    def seek(self, seconds):
        if self._tg_message is not None:
            try:
                from org.telegram.messenger import MediaController

                controller = MediaController.getInstance(self._tg_account)
                if controller.getPlayingMessageObject() is not None:
                    controller.seekToProgressMs(self._tg_message, int(max(0.0, seconds) * 1000))
                self.position = max(0.0, seconds)
            except Exception:
                pass
            return
        if self.mp is None or self.preparing:
            return
        try:
            self.mp.seekTo(int(max(0.0, seconds) * 1000))
            self.position = max(0.0, seconds)
        except Exception:
            pass

    def set_volume(self, value):
        self.volume = max(0.0, min(1.0, value))
        if self._tg_message is not None and self.context is not None:
            try:
                from android.content import Context
                from android.media import AudioManager

                manager = self.context.getSystemService(Context.AUDIO_SERVICE)
                maximum = manager.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
                manager.setStreamVolume(AudioManager.STREAM_MUSIC, int(self.volume * maximum), 0)
            except Exception:
                pass
            return
        if self.mp is not None:
            try:
                self.mp.setVolume(self.volume, self.volume)
            except Exception:
                pass

    def _release(self):
        if self._tg_message is not None:
            try:
                from org.telegram.messenger import MediaController

                controller = MediaController.getInstance(self._tg_account)
                playing = controller.getPlayingMessageObject()
                if playing is not None and playing.getId() == self._tg_message.getId() and not controller.isMessagePaused():
                    controller.pauseMessage(self._tg_message)
            except Exception:
                pass
            self._tg_message = None
        player = self.mp
        self.mp = None
        self._mp_proxy = None
        if player is not None:
            try:
                player.reset()
            except Exception:
                pass
            try:
                player.release()
            except Exception:
                pass
        path = self._local_path
        self._local_path = None
        if path and path not in self._cache.values():
            try:
                os.remove(path)
            except Exception:
                pass

    def stop(self):
        self._gen += 1
        self._prefetch_gen += 1
        self._release()
        self.preparing = False
        self.paused = False
        self.position = 0.0
        self.status = "Остановлено"
        self._changed()


