import json
import re
import time
import urllib.parse
import urllib.request

UA_DESKTOP = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"



def _http_bytes(url, headers=None, timeout=30):
    request = urllib.request.Request(url, headers=headers or {"User-Agent": UA_DESKTOP})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _http_text(url, headers=None, timeout=15):
    return _http_bytes(url, headers, timeout).decode("utf-8", "replace")


def _absolute(base, url):
    return url if url.startswith("http") else base + url


class SoundCloudAPI:
    def __init__(self):
        self._client_id = None

    def headers(self):
        return {
            "User-Agent": UA_DESKTOP,
            "Referer": "https://soundcloud.com/",
            "Accept": "*/*",
        }

    def _get(self, url, timeout=15):
        return _http_text(url, self.headers(), timeout)

    def client_id(self):
        if self._client_id:
            return self._client_id
        html = self._get("https://soundcloud.com/")
        assets = []
        for match in re.findall(r"https://a-v2\.sndcdn\.com/assets/[A-Za-z0-9_.-]+\.js", html):
            if match not in assets:
                assets.append(match)
            if len(assets) >= 12:
                break
        if not assets:
            raise RuntimeError("soundcloud assets not found")

        def probe(asset):
            try:
                found = re.search(r"client_id[^A-Za-z0-9]{1,8}([A-Za-z0-9]{32})", self._get(asset))
                return found.group(1) if found else None
            except Exception:
                return None

        from concurrent.futures import ThreadPoolExecutor

        result = None
        with ThreadPoolExecutor(max_workers=8) as pool:
            for value in pool.map(probe, assets):
                if value:
                    result = value
                    break
        if not result:
            raise RuntimeError("soundcloud client_id not found")
        self._client_id = result
        return result

    def search(self, query, limit=20):
        url = "https://api-v2.soundcloud.com/search/tracks?limit=%d&q=%s&client_id=%s" % (
            limit,
            urllib.parse.quote(query),
            self.client_id(),
        )
        data = json.loads(self._get(url))
        tracks = []
        for item in data.get("collection") or []:
            track = self._track(item)
            if track:
                tracks.append(track)
        return tracks

    def resolve_link(self, link):
        url = "https://api-v2.soundcloud.com/resolve?url=%s&client_id=%s" % (
            urllib.parse.quote(link, safe=""),
            self.client_id(),
        )
        data = json.loads(self._get(url))
        tracks = []
        if data.get("kind") == "track":
            track = self._track(data)
            if track:
                tracks.append(track)
        else:
            for item in data.get("tracks") or []:
                track = self._track(item)
                if track:
                    tracks.append(track)
        return tracks

    def _track(self, item):
        media = item.get("media") or {}
        streams = self._pick(media.get("transcodings") or [])
        if not streams:
            return None
        title = item.get("title") or "?"
        user = item.get("user") or {}
        artist = user.get("username") or "?"
        seconds = int(((item.get("full_duration") or item.get("duration") or 0)) // 1000)
        authorization = item.get("track_authorization")
        artwork = item.get("artwork_url") or user.get("avatar_url")
        if artwork:
            artwork = artwork.replace("-large", "-t500x500")
        for stream in streams:
            stream["auth"] = authorization
        return {
            "title": title,
            "artist": artist,
            "seconds": seconds,
            "artwork": artwork,
            "streams": streams,
            "source": "sc",
            "cid": item.get("id"),
        }

    def _pick(self, transcodings):
        candidates = []
        for item in transcodings:
            if item.get("snipped"):
                continue
            fmt = item.get("format") or {}
            protocol = fmt.get("protocol") or ""
            preset = item.get("preset") or ""
            if protocol == "progressive" and preset.startswith("mp3"):
                score = 50
            elif protocol == "hls" and preset == "aac_160k":
                score = 40
            elif protocol == "hls" and preset == "aac_96k":
                score = 30
            elif protocol == "hls" and preset.startswith("aac"):
                score = 20
            elif protocol == "hls" and preset == "abr_sq":
                score = 10
            else:
                continue
            kind = "mp3" if protocol == "progressive" else "hls"
            candidates.append(
                (
                    score,
                    {
                        "url": item.get("url"),
                        "kind": kind,
                        "preset": preset,
                        "auth": None,
                    },
                )
            )
        candidates.sort(key=lambda pair: -pair[0])
        return [pair[1] for pair in candidates]

    def resolve(self, stream):
        base = stream.get("url") or ""
        separator = "&" if "?" in base else "?"
        url = base + separator + "client_id=" + self.client_id()
        if stream.get("auth"):
            url += "&track_authorization=" + urllib.parse.quote(stream["auth"], safe="")
        data = json.loads(self._get(url))
        if not data.get("url"):
            raise RuntimeError("no stream url")
        return data["url"]




class YouTubeAPI:
    KEY = "AIzaSyA8eiZmM1FaDVjRy-df2KTyQ_vz_yYM39w"
    VR_UA = "com.google.android.apps.youtube.vr.oculus/1.60.19 (Linux; U; Android 12; GB) gzip"
    IOS_UA = "com.google.ios.youtube/20.10.4 (iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)"
    WEB_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    PLAYLIST_LIMIT = 500

    def headers(self):
        return {"User-Agent": self.VR_UA}

    def _post(self, url, body, user_agent):
        payload = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": user_agent,
                "Accept-Language": "en-US,en;q=0.9",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.read().decode("utf-8", "replace")

    def _context(self, client):
        entry = {"clientName": client}
        if client == "IOS":
            entry.update(
                {
                    "clientVersion": "20.10.4",
                    "deviceMake": "Apple",
                    "deviceModel": "iPhone16,2",
                    "osName": "iPhone",
                    "osVersion": "18.3.2.22D82",
                }
            )
        elif client == "WEB_REMIX":
            entry.update({"clientVersion": "1.20240726.00.00"})
        else:
            entry.update(
                {
                    "clientVersion": "1.60.19",
                    "androidSdkVersion": 32,
                    "osName": "Android",
                    "osVersion": "12",
                }
            )
        entry.update({"hl": "en", "gl": "US"})
        return {"client": entry}

    def _ua(self, client):
        if client == "IOS":
            return self.IOS_UA
        if client == "WEB_REMIX":
            return self.WEB_UA
        return self.VR_UA

    def _text(self, value):
        if value is None:
            return None
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            if "simpleText" in value:
                return value["simpleText"]
            if "runs" in value:
                return "".join(run.get("text", "") for run in value["runs"])
        return None

    def _duration(self, text):
        if not text:
            return 0
        total = 0
        for part in text.split(":"):
            try:
                total = total * 60 + int(part.strip())
            except Exception:
                return 0
        return total

    def search(self, query, limit=20):
        body = {"context": self._context("ANDROID_VR"), "query": query}
        root = json.loads(
            self._post(
                "https://www.youtube.com/youtubei/v1/search?key=%s&prettyPrint=false" % self.KEY,
                body,
                self.VR_UA,
            )
        )
        tracks = []
        self._collect(root, tracks, limit)
        return tracks

    def _collect(self, element, out, limit):
        if len(out) >= limit:
            return
        if isinstance(element, list):
            for child in element:
                self._collect(child, out, limit)
            return
        if not isinstance(element, dict):
            return
        if "videoId" in element and "title" in element and (
            "lengthText" in element or "lengthSeconds" in element
        ):
            track = self._track(element)
            if track:
                out.append(track)
        for value in element.values():
            if len(out) >= limit:
                return
            self._collect(value, out, limit)

    def _track(self, item):
        video_id = item.get("videoId") or ""
        if not video_id:
            return None
        title = self._text(item.get("title"))
        if title is None:
            return None
        artist = (
            self._text(item.get("longBylineText"))
            or self._text(item.get("ownerText"))
            or self._text(item.get("shortBylineText"))
            or "YouTube"
        )
        seconds = 0
        if "lengthSeconds" in item:
            try:
                seconds = int(item["lengthSeconds"])
            except Exception:
                seconds = 0
        elif "lengthText" in item:
            seconds = self._duration(self._text(item["lengthText"]))
        return {
            "title": title,
            "artist": artist,
            "seconds": seconds,
            "artwork": "https://i.ytimg.com/vi/%s/mqdefault.jpg" % video_id,
            "streams": [
                {"url": "yt:" + video_id, "kind": "yt", "preset": "yt_aac", "auth": None}
            ],
            "source": "yt",
            "video_id": video_id,
        }

    def _player(self, video_id, client):
        body = {
            "context": self._context(client),
            "videoId": video_id,
            "contentCheckOk": True,
            "racyCheckOk": True,
        }
        return json.loads(
            self._post(
                "https://www.youtube.com/youtubei/v1/player?key=%s&prettyPrint=false" % self.KEY,
                body,
                self._ua(client),
            )
        )

    def stream_url(self, video_id):
        for client in ("ANDROID_VR", "IOS"):
            try:
                root = self._player(video_id, client)
            except Exception:
                continue
            streaming = root.get("streamingData") or {}
            best = None
            best_bitrate = -1
            for fmt in streaming.get("adaptiveFormats") or []:
                mime = fmt.get("mimeType") or ""
                if mime.startswith("audio/mp4") and fmt.get("url"):
                    bitrate = fmt.get("bitrate") or 0
                    if bitrate > best_bitrate:
                        best_bitrate = bitrate
                        best = fmt["url"]
            if best:
                return best
            for fmt in streaming.get("formats") or []:
                mime = fmt.get("mimeType") or ""
                if "mp4" in mime and fmt.get("url"):
                    return fmt["url"]
        return None

    def playlist(self, list_id):
        tracks = []
        seen = set()
        title = None
        for client in ("WEB_REMIX", "ANDROID_VR", "IOS"):
            if len(tracks) >= self.PLAYLIST_LIMIT:
                break
            try:
                found_title, found = self._playlist_page(client, list_id, seen)
            except Exception:
                continue
            if found and title is None:
                title = found_title
            tracks.extend(found)
        if not tracks:
            raise RuntimeError("playlist is empty")
        return title or ("YouTube " + list_id[:6]), tracks

    def _browse(self, client, body):
        return json.loads(
            self._post(
                "https://www.youtube.com/youtubei/v1/browse?key=%s&prettyPrint=false" % self.KEY,
                body,
                self._ua(client),
            )
        )

    def _playlist_page(self, client, list_id, seen):
        root = self._browse(
            client, {"context": self._context(client), "browseId": "VL" + list_id}
        )
        tracks = []
        self._collect_playlist(root, tracks, seen)
        token = self._continuation(root)
        while token and len(tracks) < self.PLAYLIST_LIMIT:
            try:
                page = self._browse(client, {"context": self._context(client), "continuation": token})
            except Exception:
                break
            before = len(tracks)
            self._collect_playlist(page, tracks, seen)
            token = self._continuation(page)
            if len(tracks) == before:
                break
        return self._playlist_title(root), tracks

    def _continuation(self, element):
        if isinstance(element, list):
            for child in element:
                found = self._continuation(child)
                if found:
                    return found
            return None
        if not isinstance(element, dict):
            return None
        renderer = element.get("continuationItemRenderer")
        if renderer:
            endpoint = renderer.get("continuationEndpoint") or {}
            command = endpoint.get("continuationCommand") or {}
            token = command.get("token")
            if token:
                return token
        for value in element.values():
            found = self._continuation(value)
            if found:
                return found
        return None

    def _playlist_title(self, element):
        if isinstance(element, list):
            for child in element:
                found = self._playlist_title(child)
                if found:
                    return found
            return None
        if not isinstance(element, dict):
            return None
        for key in ("playlistMetadataRenderer", "playlistHeaderRenderer"):
            renderer = element.get(key)
            if renderer:
                value = self._text(renderer.get("title"))
                if value:
                    return value
        microformat = element.get("microformat")
        if isinstance(microformat, dict):
            data = microformat.get("microformatDataRenderer") or {}
            value = data.get("title")
            if isinstance(value, str) and value:
                return value
        for value in element.values():
            found = self._playlist_title(value)
            if found:
                return found
        return None

    def _music_item(self, renderer):
        data = renderer.get("playlistItemData") or {}
        video_id = data.get("videoId")
        if not video_id:
            return None
        title = ""
        artist = ""
        columns = renderer.get("flexColumns") or []
        for index, column in enumerate(columns):
            inner = column.get("musicResponsiveListItemFlexColumnRenderer") or {}
            value = self._text(inner.get("text"))
            if not value:
                continue
            if index == 0:
                title = value
            elif index == 1:
                artist = value
        if not title:
            return None
        seconds = 0
        fixed = renderer.get("fixedColumns") or []
        for column in fixed:
            inner = column.get("musicResponsiveListItemFixedColumnRenderer") or {}
            seconds = self._duration(self._text(inner.get("text")))
            if seconds:
                break
        return {
            "title": title,
            "artist": artist or "YouTube",
            "seconds": seconds,
            "artwork": "https://i.ytimg.com/vi/%s/mqdefault.jpg" % video_id,
            "streams": [
                {"url": "yt:" + video_id, "kind": "yt", "preset": "yt_aac", "auth": None}
            ],
            "source": "yt",
            "video_id": video_id,
        }

    def _collect_playlist(self, element, out, seen):
        if isinstance(element, list):
            for child in element:
                self._collect_playlist(child, out, seen)
            return
        if not isinstance(element, dict):
            return
        renderer = element.get("musicResponsiveListItemRenderer")
        if renderer:
            track = self._music_item(renderer)
            if track and track["video_id"] not in seen:
                seen.add(track["video_id"])
                out.append(track)
        renderer = element.get("playlistVideoRenderer")
        if renderer:
            video_id = renderer.get("videoId")
            title = self._text(renderer.get("title"))
            if video_id and title and video_id not in seen:
                seen.add(video_id)
                seconds = self._duration(self._text(renderer.get("lengthText")))
                out.append(
                    {
                        "title": title,
                        "artist": "YouTube",
                        "seconds": seconds,
                        "artwork": "https://i.ytimg.com/vi/%s/mqdefault.jpg" % video_id,
                        "streams": [
                            {
                                "url": "yt:" + video_id,
                                "kind": "yt",
                                "preset": "yt_aac",
                                "auth": None,
                            }
                        ],
                        "source": "yt",
                        "video_id": video_id,
                    }
                )
        for value in element.values():
            self._collect_playlist(value, out, seen)

    def video_id(self, url):
        if url.startswith("yt:"):
            return url[3:]
        if "v=" in url:
            return url.split("v=", 1)[1].split("&", 1)[0]
        if "youtu.be/" in url:
            return url.split("youtu.be/", 1)[1].split("?", 1)[0]
        return None

    def list_id(self, url):
        if "list=" in url:
            return url.split("list=", 1)[1].split("&", 1)[0]
        return None

    def is_link(self, text):
        return (
            "youtube.com/" in text
            or "youtu.be/" in text
            or "music.youtube.com/" in text
        )

    def resolve_link(self, url):
        if not self.is_link(url):
            return []
        list_id = self.list_id(url)
        video_id = self.video_id(url)
        if list_id and "playlist" in url:
            return self.playlist(list_id)[1]
        if video_id:
            details = self.video_details(video_id)
            title = details.get("title") or ("YouTube " + video_id)
            try:
                seconds = int(details.get("lengthSeconds") or 0)
            except Exception:
                seconds = 0
            return [
                {
                    "title": title,
                    "artist": details.get("author") or "YouTube",
                    "seconds": seconds,
                    "artwork": "https://i.ytimg.com/vi/%s/mqdefault.jpg" % video_id,
                    "streams": [
                        {
                            "url": "yt:" + video_id,
                            "kind": "yt",
                            "preset": "yt_aac",
                            "auth": None,
                        }
                    ],
                    "source": "yt",
                    "video_id": video_id,
                }
            ]
        if list_id:
            return self.playlist(list_id)[1]
        return []

    def video_details(self, video_id):
        for client in ("ANDROID_VR", "IOS"):
            try:
                root = self._player(video_id, client)
            except Exception:
                continue
            details = root.get("videoDetails") or {}
            if details:
                return details
        return {}


