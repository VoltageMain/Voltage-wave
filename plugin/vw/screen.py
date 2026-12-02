import math
import os
import random
import threading
import time

from android.app import Dialog
from android.graphics import (
    Bitmap,
    BitmapFactory,
    Canvas,
    Color,
    Paint,
    Path,
    PorterDuff,
    RadialGradient,
    Shader,
    Typeface,
)
from android.graphics.drawable import ColorDrawable, GradientDrawable
from android.text import TextUtils
from android.view import Gravity, Surface, TextureView, View, Window
from android.widget import EditText, FrameLayout, HorizontalScrollView, ImageView, LinearLayout, ScrollView, TextView, VideoView
from java import dynamic_proxy, jarray, jclass, jfloat, jint, jlong

from android_utils import OnClickListener, log, run_on_ui_thread
from client_utils import get_last_fragment, run_on_queue
from extera_utils.classes import Base, java_subclass, joverride
from org.telegram.messenger import AndroidUtilities
from org.telegram.ui.ActionBar import Theme

from .net import UA_DESKTOP, _http_bytes

try:
    from elyx import assets as _ASSETS
except Exception:
    _ASSETS = None

MATCH = -1
WRAP = -2
SCREEN_BG = 0xFF06060A
INK = 0xFFFFFFFF
DIM = 0x99A8AEC4
GLASS = 0x17FFFFFF
GLASS_HI = 0x26FFFFFF
STROKE = 0x14FFFFFF

_TYPEFACES = {}
_BITMAPS = {}


def _sgn(color):
    color = int(color) & 0xFFFFFFFF
    return color - 0x100000000 if color & 0x80000000 else color


def _alpha(color, alpha):
    return _sgn((max(0, min(255, int(alpha * 255))) << 24) | (int(color) & 0xFFFFFF))


def _mix(first, second, amount):
    out = 0xFF000000
    for shift in (16, 8, 0):
        a = (int(first) >> shift) & 255
        b = (int(second) >> shift) & 255
        out |= int(a + (b - a) * amount) << shift
    return _sgn(out)


def _clock(seconds):
    try:
        seconds = max(0, int(seconds))
    except Exception:
        seconds = 0
    return "%d:%02d" % (seconds // 60, seconds % 60)


def _thumb(url):
    if not url:
        return None
    return url.replace("-t500x500", "-t200x200").replace("-large", "-t200x200")


def _asset_path(name, context):
    try:
        if _ASSETS is None:
            return None
        asset = _ASSETS[name]
        path = str(asset.path_str)
        if path and os.path.exists(path):
            return path
        data = bytes(asset.content_bytes())
        base = str(context.getCacheDir().getAbsolutePath())
        out = os.path.join(base, "vw_" + name.replace("/", "_"))
        if not os.path.exists(out) or os.path.getsize(out) != len(data):
            with open(out + ".tmp", "wb") as handle:
                handle.write(data)
            os.replace(out + ".tmp", out)
        return out
    except Exception:
        return None


def display_font(context):
    if "display" not in _TYPEFACES:
        face = None
        path = _asset_path("fonts/unbounded.ttf", context)
        if path:
            try:
                face = Typeface.createFromFile(path)
            except Exception:
                face = None
        _TYPEFACES["display"] = face
    return _TYPEFACES["display"]


def wave_bitmap(name):
    key = "wave/" + name
    if key in _BITMAPS:
        return _BITMAPS[key]
    bitmap = None
    path = _asset_path(key, _CONTEXT) if _CONTEXT is not None else None
    if path:
        try:
            bitmap = BitmapFactory.decodeFile(path)
        except Exception:
            bitmap = None
    _BITMAPS[key] = bitmap
    return bitmap


try:
    @java_subclass(View)
    class _ParticleView(Base):
        def __init__(self, screen, kind):
            self.screen = screen
            self.kind = kind
            self.particles = []
            self.last = 0.0
            self.paint = Paint(1)

        def _spawn(self, width, height, initial):
            x = random.random() * width
            y = random.random() * height if initial else -random.random() * height * 0.2
            if self.kind == "rain":
                return [x, y, 900.0 + random.random() * 700.0, 18.0 + random.random() * 26.0]
            return [x, y, 30.0 + random.random() * 70.0, 1.2 + random.random() * 2.4, random.random() * 6.28]

        def _setup(self):
            width = self.getWidth() or 1
            height = self.getHeight() or 1
            count = 70 if self.kind == "rain" else 60
            self.particles = [self._spawn(width, height, True) for _ in range(count)]

        @joverride()
        def onDraw(self, canvas):
            try:
                if not self.particles:
                    self._setup()
                width = self.getWidth() or 1
                height = self.getHeight() or 1
                now = time.time()
                dt = 0.0 if not self.last else min(0.05, now - self.last)
                self.last = now
                if self.kind == "rain":
                    self.paint.setStyle(Paint.Style.STROKE)
                    self.paint.setStrokeWidth(jfloat(self.screen.dp(1.1)))
                    self.paint.setColor(jint(_sgn(0x55DDE7FF)))
                    for p in self.particles:
                        p[1] += p[2] * dt
                        p[0] -= p[2] * dt * 0.12
                        if p[1] > height + 40:
                            p[0] = random.random() * width
                            p[1] = -random.random() * 80
                            p[2] = 900.0 + random.random() * 700.0
                            p[3] = 18.0 + random.random() * 26.0
                        canvas.drawLine(
                            jfloat(p[0]),
                            jfloat(p[1]),
                            jfloat(p[0] + p[3] * 0.12),
                            jfloat(p[1] + p[3]),
                            self.paint,
                        )
                else:
                    self.paint.setStyle(Paint.Style.FILL)
                    self.paint.setColor(jint(_sgn(0xAAFFFFFF)))
                    for p in self.particles:
                        p[1] += p[2] * dt
                        p[4] += dt
                        p[0] += math.sin(p[4]) * dt * 18.0
                        if p[1] > height + 12:
                            p[0] = random.random() * width
                            p[1] = -random.random() * 60
                        canvas.drawCircle(jfloat(p[0]), jfloat(p[1]), jfloat(p[3]), self.paint)
                self.postInvalidateOnAnimation()
            except Exception:
                pass
except Exception:
    _ParticleView = None


_CONTEXT = None


class WaveUI:
    TICK_MS = 400
    TAB_LABELS = ("Волна", "Поиск", "Плейлисты")
    TAB_ICONS = ("wave", "search", "list")

    def __init__(self, plugin):
        self.plugin = plugin
        self.engine = plugin.engine
        self.activity = None
        self.dialog = None
        self.root = None
        self.screen = 0
        self.screens = []
        self.tabs = []
        self.seeking = False
        self.seek_frac = 0.0
        self.seek_value = None
        self.vol_seeking = False
        self.vol_frac = 0.8
        self.res_sig = None
        self.pl_sig = None
        self.strip_sig = None
        self.strip_cards = []
        self.strip_tracks = []
        self.strip_active = -1
        self.strip_src = None
        self.add_target = None
        self.add_hint = None
        self.last_track = None
        self.art_url = None
        self.art_gen = 0
        self.art_cache = {}
        self.thumbs = {}
        self.thumb_fail = {}
        self.ticking = False
        self.prompt_cb = None
        self.detail_id = None
        self._touch = None
        self._vol_touch = None
        self._cap_keep = None
        self._vol_keep = None
        self._source = plugin.engine.source if plugin.engine is not None else "sc"
        self.accent = _sgn(0xFF4C8DFF)
        self.effect_view = None
        self.effect_image = None
        self.effect_bitmap = None
        self.effect_canvas = None
        self.effect_paint = None
        self.effect_particles = []
        self.effect_size = (0, 0)
        self.effect_last = 0.0
        self.effect_running = False
        self.video_view = None
        self.video_player = None
        self.video_texture = None
        self.media_picker = None
        self.media_kind = "image"
        self._load_visual_settings()

    def _load_visual_settings(self):
        try:
            self.style = int(self.plugin.get_setting("ui_style", 1) or 0)
        except Exception:
            self.style = 1
        try:
            self.wallpaper_path = self.plugin.get_setting("wallpaper_path", "") or ""
        except Exception:
            self.wallpaper_path = ""
        try:
            self.wallpaper_type = self.plugin.get_setting("wallpaper_type", "") or ""
        except Exception:
            self.wallpaper_type = ""
        try:
            self.bg_blur = int(self.plugin.get_setting("bg_blur", 0) or 0)
        except Exception:
            self.bg_blur = 0
        try:
            self.bg_effect = self.plugin.get_setting("bg_effect", "") or ""
        except Exception:
            self.bg_effect = ""

    def rebuild(self, screen=None):
        target = self.screen if screen is None else int(screen)
        self._stop_video()
        self.effect_view = None
        self.effect_image = None
        self.last_track = None
        self.art_url = None
        self.art_gen = self.art_gen + 1
        self.seek_value = None
        self.res_sig = None
        self.pl_sig = None
        self.strip_sig = None
        self.strip_cards = []
        self.strip_tracks = []
        self.strip_active = -1
        self.strip_src = None
        self.strip_mode = ""
        self._load_visual_settings()
        self.accent = self._accent()
        self._build()
        try:
            self.dialog.setContentView(self.root)
            window = self.dialog.getWindow()
            window.setBackgroundDrawable(ColorDrawable(Color.argb(0, 0, 0, 0)))
            window.setLayout(MATCH, MATCH)
        except Exception:
            pass
        try:
            self._switch(target)
        except Exception:
            pass
        self.refresh(True)
        self._start_effect()

    def dp(self, value):
        return int(AndroidUtilities.dp(float(value)))

    def _round(self, color, radius, stroke=None, oval=False):
        glass = int(color) in (GLASS, GLASS_HI)
        liquid = self.style == 0
        drawable = GradientDrawable()
        if oval:
            drawable.setShape(1)
        else:
            value = float(radius) * 1.25 if liquid and radius else float(radius)
            drawable.setCornerRadius(jfloat(value))
        if glass and not oval and liquid:
            colors = [0x4AFFFFFF, 0x24FFFFFF, 0x12FFFFFF, 0x32FFFFFF]
            try:
                drawable.setGradientType(GradientDrawable.LINEAR_GRADIENT)
                drawable.setOrientation(GradientDrawable.Orientation.TL_BR)
                drawable.setColors(jarray(jint)([int(value) for value in colors]))
            except Exception:
                drawable.setColor(jint(_sgn(color)))
        else:
            drawable.setColor(jint(_sgn(color)))
        if stroke is not None:
            width = 1
            value = 0x55FFFFFF if (glass and liquid) else _sgn(stroke)
            drawable.setStroke(jint(width), jint(_sgn(value)))
        return drawable

    def _text(self, value, size, color, weight="regular", center=False, lines=1):
        view = TextView(self.activity)
        view.setText(value)
        view.setTextSize(float(size))
        view.setTextColor(jint(_sgn(color)))
        if weight == "display":
            face = display_font(self.activity)
            if face is not None:
                view.setTypeface(face)
            else:
                view.setTypeface(Typeface.create("sans-serif-black", Typeface.NORMAL))
        elif weight == "black":
            view.setTypeface(Typeface.create("sans-serif-black", Typeface.NORMAL))
        elif weight == "medium":
            view.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL))
        elif weight == "bold":
            try:
                view.setTypeface(AndroidUtilities.bold())
            except Exception:
                view.setTypeface(Typeface.DEFAULT_BOLD)
        if center:
            view.setGravity(Gravity.CENTER)
        view.setMaxLines(lines)
        try:
            view.setEllipsize(TextUtils.TruncateAt.END)
        except Exception:
            pass
        return view

    def _icon(self, kind, size, color):
        n = max(8, int(size))
        key = (kind, n, _sgn(color))
        if key in _BITMAPS:
            return _BITMAPS[key]
        bitmap = None
        try:
            bitmap = Bitmap.createBitmap(n, n, Bitmap.Config.ARGB_8888)
            canvas = Canvas(bitmap)
            canvas.scale(jfloat(n / 24.0), jfloat(n / 24.0))
            paint = Paint(1)
            paint.setColor(jint(_sgn(color)))
            stroked = kind in ("close", "search", "list", "wave", "plus", "trash", "shuffle", "repeat", "volume", "settings")
            if stroked:
                paint.setStyle(Paint.Style.STROKE)
                paint.setStrokeWidth(jfloat(2.1))
                try:
                    paint.setStrokeCap(Paint.Cap.ROUND)
                    paint.setStrokeJoin(Paint.Join.ROUND)
                except Exception:
                    pass
            path = Path()
            if kind == "play":
                path.moveTo(jfloat(7.5), jfloat(4.6))
                path.lineTo(jfloat(20.0), jfloat(12.0))
                path.lineTo(jfloat(7.5), jfloat(19.4))
                path.close()
                canvas.drawPath(path, paint)
            elif kind == "pause":
                canvas.drawRoundRect(jfloat(6.2), jfloat(4.6), jfloat(10.2), jfloat(19.4), jfloat(1.2), jfloat(1.2), paint)
                canvas.drawRoundRect(jfloat(13.8), jfloat(4.6), jfloat(17.8), jfloat(19.4), jfloat(1.2), jfloat(1.2), paint)
            elif kind == "stop":
                canvas.drawRoundRect(jfloat(6.5), jfloat(6.5), jfloat(17.5), jfloat(17.5), jfloat(2.2), jfloat(2.2), paint)
            elif kind == "next":
                path.moveTo(jfloat(5.5), jfloat(5.2))
                path.lineTo(jfloat(14.5), jfloat(12.0))
                path.lineTo(jfloat(5.5), jfloat(18.8))
                path.close()
                canvas.drawPath(path, paint)
                path = Path()
                path.moveTo(jfloat(14.5), jfloat(5.2))
                path.lineTo(jfloat(20.5), jfloat(12.0))
                path.lineTo(jfloat(14.5), jfloat(18.8))
                path.close()
                canvas.drawPath(path, paint)
            elif kind == "prev":
                path.moveTo(jfloat(18.5), jfloat(5.2))
                path.lineTo(jfloat(9.5), jfloat(12.0))
                path.lineTo(jfloat(18.5), jfloat(18.8))
                path.close()
                canvas.drawPath(path, paint)
                path = Path()
                path.moveTo(jfloat(9.5), jfloat(5.2))
                path.lineTo(jfloat(3.5), jfloat(12.0))
                path.lineTo(jfloat(9.5), jfloat(18.8))
                path.close()
                canvas.drawPath(path, paint)
            elif kind == "close":
                canvas.drawLine(jfloat(6.5), jfloat(6.5), jfloat(17.5), jfloat(17.5), paint)
                canvas.drawLine(jfloat(17.5), jfloat(6.5), jfloat(6.5), jfloat(17.5), paint)
            elif kind == "search":
                canvas.drawCircle(jfloat(10.8), jfloat(10.8), jfloat(6.4), paint)
                canvas.drawLine(jfloat(15.6), jfloat(15.6), jfloat(20.0), jfloat(20.0), paint)
            elif kind == "list":
                for y in (7.0, 12.0, 17.0):
                    canvas.drawCircle(jfloat(5.0), jfloat(y), jfloat(1.5), paint)
                    canvas.drawLine(jfloat(9.5), jfloat(y), jfloat(19.0), jfloat(y), paint)
            elif kind == "wave":
                for y in (9.2, 14.8):
                    path = Path()
                    path.moveTo(jfloat(3.0), jfloat(y))
                    path.cubicTo(jfloat(7.0), jfloat(y - 4.6), jfloat(9.0), jfloat(y - 4.6), jfloat(12.0), jfloat(y))
                    path.cubicTo(jfloat(15.0), jfloat(y + 4.6), jfloat(17.0), jfloat(y + 4.6), jfloat(21.0), jfloat(y))
                    canvas.drawPath(path, paint)
            elif kind == "plus":
                canvas.drawLine(jfloat(12.0), jfloat(5.0), jfloat(12.0), jfloat(19.0), paint)
                canvas.drawLine(jfloat(5.0), jfloat(12.0), jfloat(19.0), jfloat(12.0), paint)
            elif kind == "trash":
                canvas.drawLine(jfloat(4.5), jfloat(7.0), jfloat(19.5), jfloat(7.0), paint)
                canvas.drawRoundRect(jfloat(6.5), jfloat(7.0), jfloat(17.5), jfloat(20.0), jfloat(2.0), jfloat(2.0), paint)
                canvas.drawLine(jfloat(9.5), jfloat(10.5), jfloat(9.5), jfloat(16.5), paint)
                canvas.drawLine(jfloat(14.5), jfloat(10.5), jfloat(14.5), jfloat(16.5), paint)
            elif kind == "shuffle":
                path = Path()
                path.moveTo(jfloat(3.0), jfloat(7.5))
                path.cubicTo(jfloat(8.0), jfloat(7.5), jfloat(9.0), jfloat(16.5), jfloat(16.5), jfloat(16.5))
                canvas.drawPath(path, paint)
                path = Path()
                path.moveTo(jfloat(3.0), jfloat(16.5))
                path.cubicTo(jfloat(8.0), jfloat(16.5), jfloat(9.0), jfloat(7.5), jfloat(16.5), jfloat(7.5))
                canvas.drawPath(path, paint)
                for y in (7.5, 16.5):
                    path = Path()
                    path.moveTo(jfloat(21.0), jfloat(y))
                    path.lineTo(jfloat(16.0), jfloat(y - 3.0))
                    path.lineTo(jfloat(16.0), jfloat(y + 3.0))
                    path.close()
                    canvas.drawPath(path, paint)
            elif kind == "repeat":
                canvas.drawArc(jfloat(4.0), jfloat(5.0), jfloat(20.0), jfloat(19.0), jfloat(35.0), jfloat(300.0), False, paint)
                path = Path()
                path.moveTo(jfloat(20.2), jfloat(9.4))
                path.lineTo(jfloat(15.6), jfloat(7.8))
                path.lineTo(jfloat(17.4), jfloat(12.2))
                path.close()
                canvas.drawPath(path, paint)
            elif kind == "settings":
                for y, knob in ((7.0, 9.0), (12.0, 15.0), (17.0, 11.0)):
                    canvas.drawLine(jfloat(4.0), jfloat(y), jfloat(20.0), jfloat(y), paint)
                    canvas.drawCircle(jfloat(knob), jfloat(y), jfloat(1.8), paint)
            elif kind == "volume":
                path = Path()
                path.moveTo(jfloat(4.0), jfloat(9.5))
                path.lineTo(jfloat(7.5), jfloat(9.5))
                path.lineTo(jfloat(11.5), jfloat(5.5))
                path.lineTo(jfloat(11.5), jfloat(18.5))
                path.lineTo(jfloat(7.5), jfloat(14.5))
                path.lineTo(jfloat(4.0), jfloat(14.5))
                path.close()
                canvas.drawPath(path, paint)
                canvas.drawArc(jfloat(10.0), jfloat(8.0), jfloat(15.0), jfloat(16.0), jfloat(-50.0), jfloat(100.0), False, paint)
                canvas.drawArc(jfloat(10.0), jfloat(5.0), jfloat(19.5), jfloat(19.0), jfloat(-50.0), jfloat(100.0), False, paint)
            else:
                canvas.drawCircle(jfloat(12.0), jfloat(12.0), jfloat(7.0), paint)
        except Exception:
            bitmap = None
        _BITMAPS[key] = bitmap
        return bitmap

    def _image(self, bitmap, size):
        view = ImageView(self.activity)
        view.setScaleType(ImageView.ScaleType.CENTER)
        if bitmap is not None:
            view.setImageBitmap(bitmap)
        return view

    def _click(self, view, fn, refresh=True):
        def handler(_view):
            try:
                _view.animate().cancel()
                _view.setScaleX(jfloat(0.94))
                _view.setScaleY(jfloat(0.94))
                _view.animate().scaleX(jfloat(1.0)).scaleY(jfloat(1.0)).setDuration(jlong(160)).start()
            except Exception:
                pass
            try:
                fn()
            except Exception:
                pass
            if refresh:
                run_on_ui_thread(lambda: self.refresh(True), 120)

        view.setOnClickListener(OnClickListener(handler))
        return view

    def _circle(self, kind, size, background, ink, fn, icon_ratio=0.46, refresh=True):
        box = FrameLayout(self.activity)
        box.setBackground(self._round(background, 0, oval=True))
        icon = self._image(self._icon(kind, self.dp(size * icon_ratio), ink), size)
        box.addView(icon, self._frame(MATCH, MATCH))
        self._click(box, fn, refresh)
        return box, icon

    def _frame(self, width, height, gravity=None, left=0, top=0, right=0, bottom=0):
        params = FrameLayout.LayoutParams(int(width), int(height))
        if gravity is not None:
            params.gravity = int(gravity)
        params.setMargins(self.dp(left), self.dp(top), self.dp(right), self.dp(bottom))
        return params

    def _linear(self, width, height, weight=None, left=0, top=0, right=0, bottom=0, gravity=None):
        if weight is None:
            params = LinearLayout.LayoutParams(int(width), int(height))
        else:
            params = LinearLayout.LayoutParams(int(width), int(height), float(weight))
        if gravity is not None:
            params.gravity = int(gravity)
        params.setMargins(self.dp(left), self.dp(top), self.dp(right), self.dp(bottom))
        return params

    def _glow(self):
        if "glow" in _BITMAPS:
            return _BITMAPS["glow"]
        bitmap = None
        try:
            n = 160
            bitmap = Bitmap.createBitmap(n, n, Bitmap.Config.ARGB_8888)
            paint = Paint(1)
            from java import jarray

            colors = jarray(jint)([_sgn(0xFFFFFFFF), _sgn(0x88FFFFFF), _sgn(0x22FFFFFF), _sgn(0x00FFFFFF)])
            stops = jarray(jfloat)([0.0, 0.35, 0.7, 1.0])
            paint.setShader(
                RadialGradient(
                    jfloat(n / 2.0),
                    jfloat(n / 2.0),
                    jfloat(n / 2.0),
                    colors,
                    stops,
                    Shader.TileMode.CLAMP,
                )
            )
            Canvas(bitmap).drawCircle(jfloat(n / 2.0), jfloat(n / 2.0), jfloat(n / 2.0), paint)
        except Exception:
            bitmap = None
        _BITMAPS["glow"] = bitmap
        return bitmap

    def _spawn_effect(self, initial=True):
        width, height = self.effect_size
        x = random.random() * width
        y = random.random() * height if initial else -random.random() * height * 0.15
        if self.effect_kind == "rain":
            return [x, y, 200.0 + random.random() * 220.0, 8.0 + random.random() * 10.0]
        return [x, y, 20.0 + random.random() * 40.0, 1.0 + random.random() * 1.6, random.random() * 6.28]

    def _draw_effect(self):
        if self.effect_bitmap is None or self.effect_canvas is None:
            return
        width, height = self.effect_size
        try:
            self.effect_canvas.drawColor(0, PorterDuff.Mode.CLEAR)
        except Exception:
            self.effect_canvas.drawColor(0)
        now = time.time()
        dt = min(0.06, now - self.effect_last) if self.effect_last else 0.016
        self.effect_last = now
        paint = self.effect_paint
        if not self.effect_particles:
            for _ in range(60):
                self.effect_particles.append(self._spawn_effect(True))
        if self.effect_kind == "rain":
            paint.setStyle(Paint.Style.STROKE)
            paint.setStrokeWidth(jfloat(max(1.0, width / 520.0)))
            paint.setColor(jint(_sgn(0x66DDE7FF)))
            for particle in self.effect_particles:
                particle[1] += particle[2] * dt
                particle[0] -= particle[2] * dt * 0.12
                if particle[1] > height + 20:
                    particle[0] = random.random() * width
                    particle[1] = -random.random() * 30
                    particle[2] = 200.0 + random.random() * 220.0
                    particle[3] = 8.0 + random.random() * 10.0
                self.effect_canvas.drawLine(
                    jfloat(particle[0]),
                    jfloat(particle[1]),
                    jfloat(particle[0] + particle[3] * 0.12),
                    jfloat(particle[1] + particle[3]),
                    paint,
                )
        else:
            paint.setStyle(Paint.Style.FILL)
            paint.setColor(jint(_sgn(0xCCFFFFFF)))
            for particle in self.effect_particles:
                particle[1] += particle[2] * dt
                particle[4] += dt
                particle[0] += math.sin(particle[4]) * dt * 10.0
                if particle[1] > height + 6:
                    particle[0] = random.random() * width
                    particle[1] = -random.random() * 20
                self.effect_canvas.drawCircle(
                    jfloat(particle[0]), jfloat(particle[1]), jfloat(particle[3]), paint
                )
        self.effect_image.invalidate()

    def _effect_tick(self):
        try:
            if self.effect_image is None or self.dialog is None or not self.dialog.isShowing():
                self.effect_running = False
                return
            self._draw_effect()
        except Exception:
            pass
        run_on_ui_thread(self._effect_tick, 45)

    def _start_effect(self):
        if self.effect_image is None:
            return
        self.effect_last = 0.0
        if not self.effect_running:
            self.effect_running = True
            self._effect_tick()

    def _blur_radius(self):
        if self.bg_blur == 1:
            return 16.0
        if self.bg_blur == 2:
            return 40.0
        return 0.0

    def _render_effect_available(self):
        try:
            from android.graphics import RenderEffect

            return True
        except Exception:
            return False

    def _apply_view_blur(self, view):
        radius = self._blur_radius()
        if radius <= 0:
            return False
        try:
            from android.graphics import RenderEffect

            view.setRenderEffect(
                RenderEffect.createBlurEffect(
                    float(radius), float(radius), Shader.TileMode.CLAMP
                )
            )
            return True
        except Exception:
            return False

    def _fit_video(self, texture, player):
        try:
            video_width = player.getVideoWidth()
            video_height = player.getVideoHeight()
            width = texture.getWidth()
            height = texture.getHeight()
            if video_width <= 0 or video_height <= 0 or width <= 0 or height <= 0:
                return
            from android.graphics import Matrix

            scale = max(float(width) / video_width, float(height) / video_height)
            matrix = Matrix()
            matrix.setScale(scale, scale)
            matrix.postTranslate(
                (width - video_width * scale) / 2.0,
                (height - video_height * scale) / 2.0,
            )
            texture.setTransform(matrix)
        except Exception:
            pass

    def _stop_video(self):
        if self.video_player is not None:
            try:
                self.video_player.stop()
            except Exception:
                pass
            try:
                self.video_player.release()
            except Exception:
                pass
            self.video_player = None
        if self.video_texture is not None:
            try:
                self.video_texture.setSurfaceTextureListener(None)
            except Exception:
                pass
            self.video_texture = None
        if self.video_view is not None:
            try:
                self.video_view.stopPlayback()
            except Exception:
                pass
            self.video_view = None

    def _wallpaper_view(self):
        path = self.wallpaper_path
        if not path or not os.path.exists(path):
            return None
        log("[voltage_wave] wallpaper: " + str(self.wallpaper_type) + " " + str(path))
        if self.wallpaper_type == "video":
            try:
                from android.media import MediaPlayer

                screen = self
                texture = TextureView(self.activity)
                holder = {"player": None}

                class _Surface(dynamic_proxy(jclass("android.view.TextureView$SurfaceTextureListener"))):
                    def onSurfaceTextureAvailable(self, surface, width, height):
                        try:
                            player = MediaPlayer()
                            player.setDataSource(path)
                            player.setSurface(Surface(surface))

                            class _Ready(dynamic_proxy(jclass("android.media.MediaPlayer$OnPreparedListener"))):
                                def onPrepared(self, player):
                                    try:
                                        player.setVolume(0.0, 0.0)
                                        player.setLooping(True)
                                        player.start()
                                        screen._fit_video(texture, player)
                                    except Exception:
                                        pass

                            screen._video_ready = _Ready()
                            player.setOnPreparedListener(screen._video_ready)
                            player.prepareAsync()
                            holder["player"] = player
                            screen.video_player = player
                        except Exception as error:
                            log("[voltage_wave] video wallpaper failed: " + str(error))

                    def onSurfaceTextureSizeChanged(self, surface, width, height):
                        try:
                            if screen.video_player is not None:
                                screen._fit_video(texture, screen.video_player)
                        except Exception:
                            pass

                    def onSurfaceTextureDestroyed(self, surface):
                        return True

                    def onSurfaceTextureUpdated(self, surface):
                        pass

                self._surface_listener = _Surface()
                texture.setSurfaceTextureListener(self._surface_listener)
                self.video_texture = texture
                self._apply_view_blur(texture)
                return texture
            except Exception as error:
                log("[voltage_wave] video wallpaper failed: " + str(error))
                return None
        options = None
        if self.bg_blur and not self._render_effect_available():
            try:
                options = BitmapFactory.Options()
                options.inSampleSize = 4 if self.bg_blur == 1 else 8
            except Exception:
                options = None
        try:
            if options is not None:
                bitmap = BitmapFactory.decodeFile(path, options)
            else:
                bitmap = BitmapFactory.decodeFile(path)
        except Exception:
            bitmap = None
        if bitmap is None:
            log("[voltage_wave] wallpaper decode failed")
            return None
        view = ImageView(self.activity)
        view.setScaleType(ImageView.ScaleType.CENTER_CROP)
        view.setImageBitmap(bitmap)
        self._apply_view_blur(view)
        return view

    def _background(self, root):
        layer = FrameLayout(self.activity)
        root.addView(layer, self._frame(MATCH, MATCH))
        wallpaper = self._wallpaper_view()
        if wallpaper is not None:
            layer.addView(wallpaper, self._frame(MATCH, MATCH))
        try:
            metrics = self.activity.getResources().getDisplayMetrics()
            width = int(metrics.widthPixels)
            height = int(metrics.heightPixels)
        except Exception:
            width, height = 1080, 1920
        glow = self._glow()
        specs = (
            (0.10, 0.06, 1.30, 0.55, self.accent),
            (0.86, 0.18, 1.10, 0.42, _mix(self.accent, _sgn(0xFF7B61FF), 0.55)),
            (0.45, 0.72, 1.35, 0.34, _mix(self.accent, _sgn(0xFF2BD9C6), 0.45)),
            (-0.05, 0.48, 0.95, 0.30, _mix(self.accent, _sgn(0xFFFF3CA0), 0.5)),
        )
        for fx, fy, fs, alpha, color in specs:
            if glow is None or wallpaper is not None:
                break
            size = int(width * fs)
            view = ImageView(self.activity)
            view.setScaleType(ImageView.ScaleType.FIT_XY)
            view.setImageBitmap(glow)
            try:
                view.setColorFilter(jint(_sgn(color)))
            except Exception:
                pass
            view.setAlpha(jfloat(alpha))
            layer.addView(
                view,
                self._frame(
                    size,
                    size,
                    51,
                    int(width * fx - size * 0.35),
                    int(height * fy - size * 0.35),
                    0,
                    0,
                ),
            )
        for name, alpha, top in (("bg_smoke_a.webp", 0.34, 0.02), ("bg_smoke_b.webp", 0.26, 0.44)):
            if wallpaper is not None:
                break
            bitmap = wave_bitmap(name)
            if bitmap is None:
                continue
            view = ImageView(self.activity)
            view.setScaleType(ImageView.ScaleType.CENTER_CROP)
            view.setImageBitmap(bitmap)
            view.setAlpha(jfloat(alpha))
            try:
                view.setColorFilter(jint(_mix(self.accent, _sgn(0xFFFFFFFF), 0.55)))
            except Exception:
                pass
            layer.addView(view, self._frame(width, int(height * 0.62), 51, 0, int(height * top), 0, 0))
        scrim = View(self.activity)
        scrim.setBackgroundColor(jint(_sgn(0x66000000)))
        layer.addView(scrim, self._frame(MATCH, MATCH))
        if self.style == 0:
            try:
                glare = View(self.activity)
                drawable = GradientDrawable()
                drawable.setGradientType(GradientDrawable.LINEAR_GRADIENT)
                drawable.setOrientation(GradientDrawable.Orientation.TL_BR)
                drawable.setColors(jarray(jint)([0x00FFFFFF, 0x1AFFFFFF, 0x00FFFFFF, 0x12FFFFFF]))
                glare.setBackground(drawable)
                layer.addView(glare, self._frame(MATCH, MATCH))
            except Exception:
                pass
        if self.bg_effect in ("rain", "snow"):
            try:
                effect_width = max(1, int(width / 2))
                effect_height = max(1, int(height / 2))
                bitmap = Bitmap.createBitmap(effect_width, effect_height, Bitmap.Config.ARGB_8888)
                view = ImageView(self.activity)
                view.setScaleType(ImageView.ScaleType.FIT_XY)
                view.setImageBitmap(bitmap)
                layer.addView(view, self._frame(MATCH, MATCH))
                self.effect_image = view
                self.effect_bitmap = bitmap
                self.effect_canvas = Canvas(bitmap)
                self.effect_paint = Paint(1)
                self.effect_particles = []
                self.effect_size = (effect_width, effect_height)
                self.effect_kind = self.bg_effect
                self.effect_last = 0.0
                log("[voltage_wave] background effect: " + self.bg_effect)
            except Exception as error:
                log("[voltage_wave] background effect failed: " + str(error))
                self.effect_image = None

    def open(self, activity):
        global _CONTEXT
        _CONTEXT = activity
        self.activity = activity
        self.accent = self._accent()
        self._build()
        dialog = Dialog(activity)
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE)
        dialog.setContentView(self.root)
        dialog.setCanceledOnTouchOutside(False)
        window = dialog.getWindow()
        window.setBackgroundDrawable(ColorDrawable(Color.argb(0, 0, 0, 0)))
        window.setDimAmount(0.0)
        self.dialog = dialog
        dialog.show()
        window.setLayout(MATCH, MATCH)
        self.engine.context = activity
        self.engine.set_ui(self.refresh)
        self._switch(0)
        self.refresh(True)
        self._start_effect()
        if not self.ticking:
            self.ticking = True
            self._tick()

    def close(self):
        self._stop_video()
        self.effect_image = None
        self.effect_running = False
        if self.dialog is not None:
            try:
                self.dialog.dismiss()
            except Exception:
                pass

    def _accent(self):
        try:
            value = Theme.getColor(Theme.key_progressCircle)
            if value:
                return _sgn(int(value))
        except Exception:
            pass
        return _sgn(0xFF4C8DFF)

    def _build(self):
        root = FrameLayout(self.activity)
        root.setBackgroundColor(jint(_sgn(SCREEN_BG)))
        self.root = root
        self._background(root)

        column = LinearLayout(self.activity)
        column.setOrientation(1)
        root.addView(column, self._frame(MATCH, MATCH))

        top = LinearLayout(self.activity)
        top.setOrientation(0)
        top.setGravity(16)
        column.addView(top, self._linear(MATCH, self.dp(52), 0, 6, 0, 6, 0))

        close_box = FrameLayout(self.activity)
        close_box.addView(self._image(self._icon("close", self.dp(22), INK), 22), self._frame(MATCH, MATCH))
        self._click(close_box, self.close, refresh=False)
        top.addView(close_box, self._linear(self.dp(40), self.dp(40), 0, 0, 0, 4, 0))

        self.top_title = self._text("Voltage Wave", 17, INK, "display", center=True)
        top.addView(self.top_title, self._linear(0, WRAP, 1.0))

        self.source_chip = self._text("", 11, DIM, "medium", center=True)
        self.source_chip.setPadding(self.dp(10), self.dp(5), self.dp(10), self.dp(5))
        self.source_chip.setBackground(self._round(GLASS, self.dp(14), STROKE))
        self._click(self.source_chip, self._toggle_source)

        top_right = LinearLayout(self.activity)
        top_right.setOrientation(0)
        top_right.setGravity(16)
        top_right.addView(self.source_chip, self._linear(WRAP, WRAP, 0, 0, 0, 6, 0))

        gear = FrameLayout(self.activity)
        gear.addView(self._image(self._icon("settings", self.dp(20), INK), 20), self._frame(MATCH, MATCH))
        self._click(gear, lambda: self._switch(4), refresh=False)
        top_right.addView(gear, self._linear(self.dp(36), self.dp(36)))
        top.addView(top_right, self._linear(WRAP, WRAP))

        content = FrameLayout(self.activity)
        column.addView(content, self._linear(MATCH, 0, 1.0))
        self.content = content

        self.screens = [self._build_wave(), self._build_search(), self._build_playlists()]
        self.screens.append(self._build_detail_screen())
        self.screens.append(self._build_interface_screen())
        for screen in self.screens:
            content.addView(screen, self._frame(MATCH, MATCH))

        self._build_tabs(column)
        self._build_picker()
        self._build_media_picker()
        self._build_prompt()

    def _build_wave(self):
        scroll = ScrollView(self.activity)
        scroll.setFillViewport(True)
        scroll.setVerticalScrollBarEnabled(False)

        body = LinearLayout(self.activity)
        body.setOrientation(1)
        body.setGravity(1)
        body.setPadding(self.dp(24), self.dp(6), self.dp(24), self.dp(10))
        scroll.addView(body, self._frame(MATCH, MATCH))
        self.wave_body = body

        self.big_title = self._text("", 34, INK, "display", center=True, lines=2)
        try:
            self.big_title.setLetterSpacing(jfloat(-0.02))
            self.big_title.setLineSpacing(jfloat(0.0), jfloat(0.92))
            self.big_title.setAutoSizeTextTypeUniformWithConfiguration(18, 34, 1, 2)
        except Exception:
            pass
        try:
            self.big_title.setMinHeight(self.dp(40))
        except Exception:
            pass
        try:
            self.big_title.setVisibility(View.GONE)
        except Exception:
            pass
        body.addView(self.big_title, self._linear(MATCH, WRAP, 0, 0, 6, 0, 0))

        self.sub_title = self._text("выберите трек", 13, DIM, "medium", center=True)
        body.addView(self.sub_title, self._linear(MATCH, WRAP, 0, 0, 6, 0, 0))

        stage = FrameLayout(self.activity)
        stage.setClipChildren(False)
        body.addView(stage, self._linear(MATCH, self.dp(228), 0, 0, 4, 0, 4))
        self.stage = stage

        self.cover_glow = ImageView(self.activity)
        self.cover_glow.setScaleType(ImageView.ScaleType.FIT_XY)
        self.cover_glow.setAlpha(jfloat(0.34))
        try:
            self.cover_glow.setColorFilter(jint(self.accent))
        except Exception:
            pass
        stage.addView(self.cover_glow, self._frame(self.dp(228), self.dp(228), 17))
        halo = self._glow()
        if halo is not None:
            try:
                self.cover_glow.setImageBitmap(halo)
            except Exception:
                pass

        cover_frame = FrameLayout(self.activity)
        cover_frame.setBackground(self._round(GLASS, self.dp(20), STROKE))
        cover_frame.setClipToOutline(True)
        try:
            cover_frame.setElevation(float(self.dp(10)))
        except Exception:
            pass
        stage.addView(cover_frame, self._frame(self.dp(168), self.dp(168), 17))
        self.cover_frame = cover_frame

        self.cover = ImageView(self.activity)
        self.cover.setScaleType(ImageView.ScaleType.CENTER_CROP)
        cover_frame.addView(self.cover, self._frame(MATCH, MATCH))

        self.cover_ph = self._image(self._icon("wave", self.dp(56), _mix(INK, self.accent, 0.35)), 56)
        self.cover_ph.setAlpha(jfloat(0.85))
        cover_frame.addView(self.cover_ph, self._frame(MATCH, MATCH, 17))

        self._click(cover_frame, self._toggle_play, refresh=False)

        self.cap = FrameLayout(self.activity)
        self.cap.setBackground(self._round(GLASS, self.dp(24), STROKE))
        self.cap.setClipToOutline(True)
        body.addView(self.cap, self._linear(MATCH, self.dp(46), 0, 0, 12, 0, 0))

        self.cap_fill = View(self.activity)
        self.cap_fill.setBackgroundColor(jint(_sgn(GLASS_HI)))
        self.cap_fill.setPivotX(jfloat(0.0))
        self.cap_fill.setScaleX(jfloat(0.0))
        self.cap.addView(self.cap_fill, self._frame(MATCH, MATCH))

        self.cap_text = self._text("0:00 / 0:00", 12, INK, "medium", center=True)
        self.cap.addView(self.cap_text, self._frame(MATCH, MATCH))
        self._bind_capsule(self.cap)

        controls = LinearLayout(self.activity)
        controls.setOrientation(0)
        controls.setGravity(17)
        body.addView(controls, self._linear(MATCH, WRAP, 0, 0, 12, 0, 0))

        prev_box, _ = self._circle("prev", 50, GLASS, INK, self._go_previous, 0.5, refresh=False)
        controls.addView(prev_box, self._linear(self.dp(50), self.dp(50), 0, 0, 0, 8, 0))

        play_box, self.play_icon = self._circle("play", 68, self.accent, self._ink_on(self.accent), self._toggle_play, 0.42, refresh=False)
        controls.addView(play_box, self._linear(self.dp(68), self.dp(68), 0, 0, 0, 16, 0))

        next_box, _ = self._circle("next", 50, GLASS, INK, self._go_next, 0.5, refresh=False)
        controls.addView(next_box, self._linear(self.dp(50), self.dp(50), 0, 8, 0, 0, 0))

        extras = LinearLayout(self.activity)
        extras.setOrientation(0)
        extras.setGravity(17)
        body.addView(extras, self._linear(MATCH, WRAP, 0, 0, 10, 0, 0))

        self.shuffle_icon = self._image(self._icon("shuffle", self.dp(18), DIM), 18)
        shuffle_box = FrameLayout(self.activity)
        shuffle_box.setBackground(self._round(GLASS, 0, oval=True))
        shuffle_box.addView(self.shuffle_icon, self._frame(MATCH, MATCH))
        self._click(shuffle_box, self._toggle_shuffle, refresh=False)
        extras.addView(shuffle_box, self._linear(self.dp(40), self.dp(40), 0, 0, 0, 5, 0))

        self.repeat_icon = self._image(self._icon("repeat", self.dp(18), DIM), 18)
        repeat_box = FrameLayout(self.activity)
        repeat_box.setBackground(self._round(GLASS, 0, oval=True))
        repeat_box.addView(self.repeat_icon, self._frame(MATCH, MATCH))
        self._click(repeat_box, self._toggle_repeat, refresh=False)
        extras.addView(repeat_box, self._linear(self.dp(40), self.dp(40), 0, 0, 0, 5, 0))

        self.vol = FrameLayout(self.activity)
        self.vol.setBackground(self._round(GLASS, self.dp(20), STROKE))
        self.vol.setClipToOutline(True)
        extras.addView(self.vol, self._linear(0, self.dp(40), 1.0, 5, 0, 0, 0))

        self.vol_fill = View(self.activity)
        self.vol_fill.setBackgroundColor(jint(_sgn((0x3A << 24) | (self.accent & 0xFFFFFF))))
        self.vol_fill.setPivotX(jfloat(0.0))
        self.vol_fill.setScaleX(jfloat(self.engine.volume))
        self.vol.addView(self.vol_fill, self._frame(MATCH, MATCH))

        vol_icon = self._image(self._icon("volume", self.dp(16), INK), 16)
        vol_icon.setPadding(self.dp(12), 0, 0, 0)
        self.vol.addView(vol_icon, self._frame(WRAP, MATCH, 3 | 16))
        self._bind_volume(self.vol)

        self.strip_wrap = FrameLayout(self.activity)
        try:
            self.strip_wrap.setVisibility(View.GONE)
        except Exception:
            pass
        body.addView(self.strip_wrap, self._linear(MATCH, 0, 1.0, 0, 8, 0, 0))

        self.strip_scroll = HorizontalScrollView(self.activity)
        self.strip_scroll.setHorizontalScrollBarEnabled(False)
        self.strip_scroll.setFillViewport(False)
        try:
            self.strip_scroll.setOverScrollMode(View.OVER_SCROLL_NEVER)
        except Exception:
            pass
        self.strip_wrap.addView(self.strip_scroll, self._frame(MATCH, MATCH, 17))

        self.strip_box = LinearLayout(self.activity)
        self.strip_box.setOrientation(0)
        self.strip_box.setGravity(16)
        self.strip_scroll.addView(self.strip_box, self._frame(WRAP, MATCH, 16))

        return scroll

    def _ink_on(self, color):
        r = (int(color) >> 16) & 255
        g = (int(color) >> 8) & 255
        b = int(color) & 255
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        return _sgn(0xFF0A0A0F) if lum > 150 else _sgn(0xFFFFFFFF)

    def _bind_capsule(self, view):
        screen = self
        state = {"x0": 0.0, "y0": 0.0, "mode": None}

        class _Touch(dynamic_proxy(jclass("android.view.View$OnTouchListener"))):
            def onTouch(self, target, event):
                try:
                    return screen._cap_touch(target, event, state)
                except Exception:
                    return False

        self._cap_keep = _Touch()
        view.setOnTouchListener(self._cap_keep)

    def _cap_touch(self, view, event, state):
        action = int(event.getActionMasked())
        rx, ry = float(event.getRawX()), float(event.getRawY())
        if action == 0:
            state.update(x0=rx, y0=ry, mode=None)
            return True
        if action == 2:
            dx, dy = rx - state["x0"], ry - state["y0"]
            if state["mode"] is None and max(abs(dx), abs(dy)) > self.dp(5):
                state["mode"] = "seek" if abs(dx) >= abs(dy) else "scroll"
                if state["mode"] == "seek":
                    self.seeking = True
                    try:
                        view.getParent().requestDisallowInterceptTouchEvent(True)
                    except Exception:
                        pass
            if state["mode"] == "seek":
                self._seek_preview(float(event.getX()))
            return True
        if action in (1, 3):
            mode, state["mode"] = state["mode"], None
            if mode == "seek":
                if action == 1:
                    self.engine.seek(self.seek_frac * max(0.0, self.engine.duration))
                self.seeking = False
                self.seek_value = int(self.seek_frac * 1000)
        return True

    def _seek_preview(self, x):
        width = float(self.cap.getWidth() or 1)
        frac = max(0.0, min(1.0, x / width))
        self.seek_frac = frac
        try:
            self.cap_fill.animate().cancel()
        except Exception:
            pass
        self.cap_fill.setScaleX(jfloat(frac))
        total = self.engine.duration
        self.cap_text.setText("%s / %s" % (_clock(total * frac), _clock(total)))

    def _bind_volume(self, view):
        screen = self
        state = {"active": False}

        class _Touch(dynamic_proxy(jclass("android.view.View$OnTouchListener"))):
            def onTouch(self, target, event):
                try:
                    action = int(event.getActionMasked())
                    if action == 0:
                        state["active"] = True
                        screen._volume_preview(target, event)
                        return True
                    if action == 2 and state["active"]:
                        screen._volume_preview(target, event)
                        return True
                    if action in (1, 3):
                        state["active"] = False
                        return True
                except Exception:
                    return False
                return False

        self._vol_keep = _Touch()
        view.setOnTouchListener(self._vol_keep)

    def _volume_preview(self, view, event):
        width = float(view.getWidth() or 1)
        frac = max(0.0, min(1.0, float(event.getX()) / width))
        self.vol_fill.setScaleX(jfloat(frac))
        self.engine.set_volume(frac)

    def _build_search(self):
        container = LinearLayout(self.activity)
        container.setOrientation(1)
        container.setPadding(self.dp(20), self.dp(4), self.dp(20), 0)

        search_card = LinearLayout(self.activity)
        search_card.setOrientation(0)
        search_card.setGravity(16)
        search_card.setPadding(self.dp(14), self.dp(2), self.dp(6), self.dp(2))
        search_card.setBackground(self._round(GLASS, self.dp(23), STROKE))
        container.addView(search_card, self._linear(MATCH, self.dp(46)))

        self.query = EditText(self.activity)
        self.query.setHint("Трек, ссылка или плейлист")
        self.query.setSingleLine(True)
        self.query.setBackground(None)
        self.query.setTextSize(14.0)
        self.query.setTextColor(jint(_sgn(INK)))
        self.query.setHintTextColor(jint(_sgn(DIM)))
        self.query.setPadding(0, 0, self.dp(6), 0)
        search_card.addView(self.query, self._linear(0, MATCH, 1.0))

        find = FrameLayout(self.activity)
        find.setBackground(self._round(GLASS_HI, 0, oval=True))
        find.addView(self._image(self._icon("search", self.dp(18), INK), 18), self._frame(MATCH, MATCH))
        self._click(find, self._do_search, refresh=False)
        search_card.addView(find, self._linear(self.dp(38), self.dp(38)))

        chips = LinearLayout(self.activity)
        chips.setOrientation(0)
        chips.setGravity(16)
        container.addView(chips, self._linear(MATCH, WRAP, 0, 0, 10, 0, 0))

        self.chip_sc = self._text("SoundCloud", 12, INK, "medium", center=True)
        self.chip_sc.setPadding(self.dp(14), self.dp(7), self.dp(14), self.dp(7))
        self._click(self.chip_sc, lambda: self._set_source("sc"), refresh=False)
        chips.addView(self.chip_sc, self._linear(WRAP, WRAP, 0, 0, 0, 6, 0))

        self.chip_yt = self._text("YouTube", 12, DIM, "medium", center=True)
        self.chip_yt.setPadding(self.dp(14), self.dp(7), self.dp(14), self.dp(7))
        self._click(self.chip_yt, lambda: self._set_source("yt"), refresh=False)
        chips.addView(self.chip_yt, self._linear(WRAP, WRAP, 0, 6, 0, 0, 0))

        self.add_hint = self._text("", 11, INK, "medium", center=True)
        self.add_hint.setPadding(self.dp(10), self.dp(7), self.dp(10), self.dp(7))
        self.add_hint.setBackground(self._round(GLASS_HI, self.dp(14), STROKE))
        self.add_hint.setVisibility(View.GONE)
        self._click(self.add_hint, self._finish_target, refresh=False)
        container.addView(self.add_hint, self._linear(MATCH, WRAP, 0, 0, 8, 0, 0))

        self.status = self._text("", 11, DIM, "regular")
        self.status.setPadding(self.dp(2), self.dp(6), 0, self.dp(4))
        container.addView(self.status, self._linear(MATCH, WRAP))

        scroll = ScrollView(self.activity)
        scroll.setFillViewport(True)
        scroll.setVerticalScrollBarEnabled(False)
        container.addView(scroll, self._linear(MATCH, 0, 1.0))

        self.results_box = LinearLayout(self.activity)
        self.results_box.setOrientation(1)
        self.results_box.setPadding(0, self.dp(2), 0, self.dp(12))
        scroll.addView(self.results_box, self._frame(MATCH, WRAP))

        self._style_source()
        return container

    def _build_playlists(self):
        container = LinearLayout(self.activity)
        container.setOrientation(1)
        container.setPadding(self.dp(20), self.dp(4), self.dp(20), 0)

        actions = LinearLayout(self.activity)
        actions.setOrientation(0)
        container.addView(actions, self._linear(MATCH, WRAP))

        create = self._pill("Создать", "plus")
        self._click(create, self._create_playlist, refresh=False)
        actions.addView(create, self._linear(0, self.dp(44), 1.0, 0, 0, 5, 0))

        imp = self._pill("Импорт YT Music", "wave")
        self._click(imp, self._import_youtube, refresh=False)
        actions.addView(imp, self._linear(0, self.dp(44), 1.0, 5, 0, 0, 0))

        scroll = ScrollView(self.activity)
        scroll.setFillViewport(True)
        scroll.setVerticalScrollBarEnabled(False)
        container.addView(scroll, self._linear(MATCH, 0, 1.0, 0, 10, 0, 0))

        self.playlists_box = LinearLayout(self.activity)
        self.playlists_box.setOrientation(1)
        self.playlists_box.setPadding(0, self.dp(2), 0, self.dp(12))
        scroll.addView(self.playlists_box, self._frame(MATCH, WRAP))
        return container

    def _pill(self, label, kind):
        box = LinearLayout(self.activity)
        box.setOrientation(0)
        box.setGravity(17)
        box.setBackground(self._round(GLASS, self.dp(22), STROKE))
        box.addView(self._image(self._icon(kind, self.dp(16), INK), 16), self._linear(self.dp(16), self.dp(16), 0, 0, 0, 7, 0))
        box.addView(self._text(label, 12, INK, "medium"), self._linear(WRAP, WRAP))
        return box

    def _build_tabs(self, parent):
        holder = FrameLayout(self.activity)
        holder.setPadding(self.dp(20), self.dp(6), self.dp(20), self.dp(14))
        parent.addView(holder, self._linear(MATCH, self.dp(84)))

        bar = LinearLayout(self.activity)
        bar.setOrientation(0)
        bar.setGravity(16)
        bar.setPadding(self.dp(8), self.dp(6), self.dp(8), self.dp(6))
        bar.setBackground(self._round(GLASS, self.dp(30), STROKE))
        try:
            bar.setElevation(float(self.dp(8)))
        except Exception:
            pass
        holder.addView(bar, self._frame(MATCH, MATCH))

        self.tabs = []
        for index, kind in enumerate(self.TAB_ICONS):
            item = LinearLayout(self.activity)
            item.setOrientation(1)
            item.setGravity(17)
            item.setPadding(self.dp(4), self.dp(4), self.dp(4), self.dp(4))
            icon = self._image(self._icon(kind, self.dp(20), DIM), 20)
            item.addView(icon, self._linear(self.dp(20), self.dp(20), gravity=17))
            label = self._text(self.TAB_LABELS[index], 11, DIM, "medium", center=True)
            try:
                label.setIncludeFontPadding(False)
            except Exception:
                pass
            item.addView(label, self._linear(MATCH, WRAP, 0, 0, 4, 0, 0))
            self._click(item, lambda i=index: self._switch(i), refresh=False)
            bar.addView(item, self._linear(0, MATCH, 1.0))
            self.tabs.append((item, icon, label))

    def _build_prompt(self):
        prompt = FrameLayout(self.activity)
        prompt.setBackgroundColor(Color.argb(210, 4, 4, 8))
        prompt.setClickable(True)
        prompt.setVisibility(View.GONE)

        card = LinearLayout(self.activity)
        card.setOrientation(1)
        card.setPadding(self.dp(20), self.dp(18), self.dp(20), self.dp(12))
        card.setBackground(self._round(0xFF15161F, self.dp(22), STROKE))
        try:
            card.setElevation(float(self.dp(16)))
        except Exception:
            pass

        self.prompt_title = self._text("", 16, INK, "display")
        card.addView(self.prompt_title, self._linear(MATCH, WRAP, 0, 0, 0, 0, 10))

        self.prompt_input = EditText(self.activity)
        self.prompt_input.setSingleLine(True)
        self.prompt_input.setTextSize(14.0)
        self.prompt_input.setTextColor(jint(_sgn(INK)))
        self.prompt_input.setHintTextColor(jint(_sgn(DIM)))
        self.prompt_input.setBackground(self._round(GLASS, self.dp(14), STROKE))
        self.prompt_input.setPadding(self.dp(12), self.dp(9), self.dp(12), self.dp(9))
        card.addView(self.prompt_input, self._linear(MATCH, WRAP))

        buttons = LinearLayout(self.activity)
        buttons.setOrientation(0)
        buttons.setGravity(5)
        card.addView(buttons, self._linear(MATCH, WRAP, 0, 0, 14, 0, 0))

        cancel = self._text("Отмена", 14, DIM, "medium")
        cancel.setPadding(self.dp(12), self.dp(9), self.dp(12), self.dp(9))
        self._click(cancel, self._hide_prompt, refresh=False)
        buttons.addView(cancel, self._linear(WRAP, WRAP, 0, 0, 0, 4, 0))

        ok = self._text("Готово", 14, INK, "medium")
        ok.setPadding(self.dp(14), self.dp(9), self.dp(14), self.dp(9))
        ok.setBackground(self._round(GLASS_HI, self.dp(18), STROKE))
        self._click(ok, self._confirm_prompt, refresh=False)
        buttons.addView(ok, self._linear(WRAP, WRAP, 0, 4, 0, 0, 0))

        params = FrameLayout.LayoutParams(MATCH, WRAP)
        params.gravity = 17
        params.setMargins(self.dp(24), 0, self.dp(24), 0)
        prompt.addView(card, params)
        self.root.addView(prompt, self._frame(MATCH, MATCH))
        self.prompt = prompt

    def _build_picker(self):
        overlay = FrameLayout(self.activity)
        overlay.setBackgroundColor(Color.argb(210, 4, 4, 8))
        overlay.setClickable(True)
        overlay.setVisibility(View.GONE)

        card = LinearLayout(self.activity)
        card.setOrientation(1)
        card.setPadding(self.dp(18), self.dp(16), self.dp(18), self.dp(10))
        card.setBackground(self._round(0xFF15161F, self.dp(22), STROKE))
        try:
            card.setElevation(float(self.dp(16)))
        except Exception:
            pass

        self.picker_title = self._text("", 16, INK, "display")
        card.addView(self.picker_title, self._linear(MATCH, WRAP, 0, 0, 0, 0, 10))

        scroll = ScrollView(self.activity)
        scroll.setVerticalScrollBarEnabled(False)
        card.addView(scroll, self._linear(MATCH, self.dp(260)))

        self.picker_box = LinearLayout(self.activity)
        self.picker_box.setOrientation(1)
        scroll.addView(self.picker_box, self._frame(MATCH, WRAP))

        params = FrameLayout.LayoutParams(MATCH, WRAP)
        params.gravity = 17
        params.setMargins(self.dp(24), 0, self.dp(24), 0)
        overlay.addView(card, params)
        self.root.addView(overlay, self._frame(MATCH, MATCH))
        self.picker = overlay

    def _interface_option(self, label, active, on_click):
        box = self._pill(label, "settings")
        if active:
            box.setBackground(self._round(GLASS_HI, self.dp(22), STROKE))
        self._click(box, on_click, refresh=False)
        return box

    def _interface_section(self, body, title):
        label = self._text(title, 12, DIM, "medium")
        body.addView(label, self._linear(MATCH, WRAP, 0, 0, 8, 0, 6))

    def _interface_row(self, body, options, active, on_pick):
        row = LinearLayout(self.activity)
        row.setOrientation(0)
        row.setGravity(16)
        body.addView(row, self._linear(MATCH, WRAP, 0, 0, 0, 0, 10))
        last = len(options) - 1
        for index, label in enumerate(options):
            pill = self._interface_option(label, index == active, lambda i=index: on_pick(i))
            row.addView(pill, self._linear(0, self.dp(40), 1.0, 0, 0, 4 if index < last else 0, 0, 0))

    def _build_interface_screen(self):
        scroll = ScrollView(self.activity)
        scroll.setFillViewport(True)
        scroll.setVerticalScrollBarEnabled(False)

        body = LinearLayout(self.activity)
        body.setOrientation(1)
        body.setPadding(self.dp(24), self.dp(6), self.dp(24), self.dp(10))
        scroll.addView(body, self._frame(MATCH, MATCH))

        top = LinearLayout(self.activity)
        top.setOrientation(0)
        top.setGravity(16)
        body.addView(top, self._linear(MATCH, WRAP, 0, 0, 4, 0, 8))

        back = FrameLayout(self.activity)
        back.addView(self._image(self._icon("prev", self.dp(20), INK), 20), self._frame(MATCH, MATCH))
        self._click(back, lambda: self._switch(0), refresh=False)
        top.addView(back, self._linear(self.dp(40), self.dp(40)))

        title = self._text("Интерфейс", 18, INK, "display", center=True)
        top.addView(title, self._linear(0, WRAP, 1.0))
        top.addView(View(self.activity), self._linear(self.dp(40), self.dp(40)))

        self._interface_section(body, "Стиль")
        self._interface_row(
            body,
            ["Жидкое стекло", "Минималистичный"],
            self.style,
            self._choice_style,
        )

        self._interface_section(body, "Фон")
        background_row = LinearLayout(self.activity)
        background_row.setOrientation(0)
        background_row.setGravity(16)
        body.addView(background_row, self._linear(MATCH, WRAP, 0, 0, 0, 0, 6))
        for index, (label, kind) in enumerate((("Фото", "image"), ("Видео", "video"), ("Сброс", ""))):
            pill = self._interface_option(label, False, lambda k=kind: self._choice_background(k))
            background_row.addView(
                pill, self._linear(0, self.dp(40), 1.0, 0, 0, 4 if index < 2 else 0, 0, 0)
            )
        self.bg_hint = self._text("", 11, DIM, "regular", center=True)
        body.addView(self.bg_hint, self._linear(MATCH, WRAP, 0, 0, 0, 0, 10))
        self._refresh_bg_hint()

        self._interface_section(body, "Размытие фона")
        self._interface_row(
            body,
            ["Выкл", "Лёгкое", "Сильное"],
            self.bg_blur,
            self._choice_blur,
        )

        self._interface_section(body, "Эффекты фона")
        if self.bg_effect == "rain":
            effect_index = 1
        elif self.bg_effect == "snow":
            effect_index = 2
        else:
            effect_index = 0
        self._interface_row(
            body,
            ["Нет", "Дождь", "Снег"],
            effect_index,
            self._choice_effect,
        )

        return scroll

    def _refresh_bg_hint(self):
        try:
            if self.wallpaper_path and os.path.exists(self.wallpaper_path):
                kind = "видео" if self.wallpaper_type == "video" else "фото"
                self.bg_hint.setText("Свои обои: " + kind)
            else:
                self.bg_hint.setText("Стандартный фон")
        except Exception:
            pass

    def _choice_style(self, index):
        try:
            self.plugin.set_setting("ui_style", int(index))
        except Exception:
            pass
        self.rebuild(4)

    def _choice_blur(self, index):
        try:
            self.plugin.set_setting("bg_blur", int(index))
        except Exception:
            pass
        self.rebuild(4)

    def _choice_effect(self, index):
        value = ("", "rain", "snow")[max(0, min(2, int(index)))]
        try:
            self.plugin.set_setting("bg_effect", value)
        except Exception:
            pass
        self.rebuild(4)

    def _choice_background(self, kind):
        try:
            if kind:
                self._show_media_picker(kind)
            else:
                self.plugin._clear_wallpaper(None)
        except Exception:
            pass

    def _build_detail_screen(self):
        scroll = ScrollView(self.activity)
        scroll.setFillViewport(True)
        scroll.setVerticalScrollBarEnabled(False)

        body = LinearLayout(self.activity)
        body.setOrientation(1)
        body.setPadding(self.dp(24), self.dp(6), self.dp(24), self.dp(10))
        scroll.addView(body, self._frame(MATCH, MATCH))

        top = LinearLayout(self.activity)
        top.setOrientation(0)
        top.setGravity(16)
        body.addView(top, self._linear(MATCH, WRAP, 0, 0, 4, 0, 4))

        back = FrameLayout(self.activity)
        back.addView(self._image(self._icon("prev", self.dp(20), INK), 20), self._frame(MATCH, MATCH))
        self._click(back, self._close_detail, refresh=False)
        top.addView(back, self._linear(self.dp(40), self.dp(40)))

        self.detail_top_title = self._text("Плейлист", 16, INK, "display", center=True, lines=1)
        top.addView(self.detail_top_title, self._linear(0, WRAP, 1.0))
        top.addView(View(self.activity), self._linear(self.dp(40), self.dp(40)))

        stage = FrameLayout(self.activity)
        stage.setClipChildren(False)
        body.addView(stage, self._linear(MATCH, self.dp(170)))

        glow = ImageView(self.activity)
        glow.setScaleType(ImageView.ScaleType.FIT_XY)
        glow.setAlpha(jfloat(0.30))
        try:
            glow.setColorFilter(jint(self.accent))
        except Exception:
            pass
        glow.setImageBitmap(self._glow())
        stage.addView(glow, self._frame(self.dp(190), self.dp(190), 17))

        frame = FrameLayout(self.activity)
        frame.setBackground(self._round(GLASS, self.dp(18), STROKE))
        frame.setClipToOutline(True)
        stage.addView(frame, self._frame(self.dp(120), self.dp(120), 17))

        self.detail_cover = ImageView(self.activity)
        self.detail_cover.setScaleType(ImageView.ScaleType.CENTER_CROP)
        frame.addView(self.detail_cover, self._frame(MATCH, MATCH))

        self.detail_cover_ph = self._image(self._icon("wave", self.dp(44), _mix(INK, self.accent, 0.35)), 44)
        self.detail_cover_ph.setAlpha(jfloat(0.85))
        frame.addView(self.detail_cover_ph, self._frame(MATCH, MATCH, 17))

        self.detail_title = self._text("Плейлист", 24, INK, "display", center=True, lines=2)
        body.addView(self.detail_title, self._linear(MATCH, WRAP, 0, 0, 8, 0, 2))

        self.detail_sub = self._text("0 треков", 12, DIM, "medium", center=True)
        body.addView(self.detail_sub, self._linear(MATCH, WRAP, 0, 0, 2, 0, 10))

        actions = LinearLayout(self.activity)
        actions.setOrientation(0)
        actions.setGravity(17)
        body.addView(actions, self._linear(MATCH, WRAP, 0, 0, 4, 0, 10))

        play = self._pill("Играть", "play")
        self._click(play, self._play_detail, refresh=False)
        actions.addView(play, self._linear(0, self.dp(42), 1.0, 0, 0, 4, 0, 0))

        rename = self._pill("Имя", "plus")
        self._click(rename, self._rename_detail, refresh=False)
        actions.addView(rename, self._linear(0, self.dp(42), 1.0, 0, 0, 4, 0, 0))

        remove = self._pill("Удалить", "trash")
        self._click(remove, self._delete_detail, refresh=False)
        actions.addView(remove, self._linear(0, self.dp(42), 1.0, 0, 0, 4, 0, 0))

        self.detail_box = LinearLayout(self.activity)
        self.detail_box.setOrientation(1)
        self.detail_box.setPadding(0, self.dp(2), 0, self.dp(12))
        body.addView(self.detail_box, self._linear(MATCH, WRAP))

        return scroll

    def _detail_playlist(self):
        if not self.detail_id:
            return None
        for item in self.plugin.load_playlists():
            if item.get("id") == self.detail_id:
                return item
        return None

    def _show_detail(self, item):
        self.detail_id = item.get("id")
        self._render_detail()
        self._switch(3)

    def _close_detail(self):
        self._switch(2)

    def _render_detail(self):
        item = self._detail_playlist()
        if item is None:
            self.detail_id = None
            return
        name = item.get("name") or "Плейлист"
        tracks = item.get("tracks") or []
        self.detail_title.setText(name)
        self.detail_top_title.setText(name)
        self.detail_sub.setText("%d треков" % len(tracks))
        artwork = tracks[0].get("artwork") if tracks else None
        if artwork:
            self.detail_cover_ph.setVisibility(View.VISIBLE)
            self._thumb(self.detail_cover, artwork)
        else:
            try:
                self.detail_cover.setImageDrawable(None)
            except Exception:
                pass
            self.detail_cover_ph.setVisibility(View.VISIBLE)
        self.detail_box.removeAllViews()
        if not tracks:
            empty = self._text("Плейлист пуст — добавьте треки кнопкой + в поиске", 12, DIM, "regular", center=True)
            empty.setPadding(0, self.dp(18), 0, 0)
            self.detail_box.addView(empty, self._linear(MATCH, WRAP))
        for index, track in enumerate(tracks):
            subtitle = "%s · %s" % (
                track.get("artist") or "",
                _clock(track.get("seconds") or 0),
            )
            row = self._row(
                track.get("title") or "",
                subtitle,
                track.get("artwork"),
                lambda i=index: self._play_detail_from(i),
                action_kind="trash",
                action=lambda i=index: self._remove_detail_track(i),
            )
            self.detail_box.addView(row, self._linear(MATCH, WRAP, 0, 0, 5, 0, 5))

    def _play_detail_from(self, index):
        item = self._detail_playlist()
        if item is None:
            return
        tracks = list(item.get("tracks") or [])
        if not tracks:
            return
        self.engine.play_queue(tracks, max(0, min(index, len(tracks) - 1)))
        self._switch(0)

    def _play_detail(self):
        self._play_detail_from(0)

    def _remove_detail_track(self, index):
        item = self._detail_playlist()
        if item is None:
            return
        tracks = list(item.get("tracks") or [])
        if index < 0 or index >= len(tracks):
            return
        tracks.pop(index)
        playlists = self.plugin.load_playlists()
        for entry in playlists:
            if entry.get("id") == item.get("id"):
                entry["tracks"] = tracks
        self.plugin.save_playlists(playlists)
        self.pl_sig = None
        self._render_detail()
        self._render_playlists(True)

    def _rename_detail(self):
        item = self._detail_playlist()
        if item is None:
            return

        def callback(name):
            title = (name or "").strip() or (item.get("name") or "Плейлист")
            playlists = self.plugin.load_playlists()
            for entry in playlists:
                if entry.get("id") == item.get("id"):
                    entry["name"] = title
            self.plugin.save_playlists(playlists)
            self.pl_sig = None
            self._render_detail()
            self._render_playlists(True)

        self._ask("Название плейлиста", item.get("name") or "Мой плейлист", callback)

    def _delete_detail(self):
        item = self._detail_playlist()
        if item is None:
            return
        self._delete_playlist(item)

    def _build_media_picker(self):
        overlay = FrameLayout(self.activity)
        overlay.setBackgroundColor(Color.argb(210, 4, 4, 8))
        overlay.setClickable(True)
        overlay.setVisibility(View.GONE)

        card = LinearLayout(self.activity)
        card.setOrientation(1)
        card.setPadding(self.dp(18), self.dp(16), self.dp(18), self.dp(12))
        card.setBackground(self._round(0xFF15161F, self.dp(22), STROKE))
        try:
            card.setElevation(float(self.dp(16)))
        except Exception:
            pass

        head = LinearLayout(self.activity)
        head.setOrientation(0)
        head.setGravity(16)
        card.addView(head, self._linear(MATCH, WRAP))

        self.media_title = self._text("Фото", 16, INK, "display", lines=1)
        head.addView(self.media_title, self._linear(0, WRAP, 1.0))

        close = FrameLayout(self.activity)
        close.addView(self._image(self._icon("close", self.dp(18), DIM), 18), self._frame(MATCH, MATCH))
        self._click(close, self._hide_media_picker, refresh=False)
        head.addView(close, self._linear(self.dp(32), self.dp(32)))

        scroll = ScrollView(self.activity)
        scroll.setVerticalScrollBarEnabled(False)
        card.addView(scroll, self._linear(MATCH, self.dp(360)))

        self.media_box = LinearLayout(self.activity)
        self.media_box.setOrientation(1)
        self.media_box.setPadding(0, self.dp(8), 0, 0)
        scroll.addView(self.media_box, self._frame(MATCH, WRAP))

        params = FrameLayout.LayoutParams(MATCH, WRAP)
        params.gravity = 17
        params.setMargins(self.dp(24), 0, self.dp(24), 0)
        overlay.addView(card, params)
        self.root.addView(overlay, self._frame(MATCH, MATCH))
        self.media_picker = overlay

    def _show_media_picker(self, kind):
        self.media_kind = kind
        self.media_title.setText("Видео" if kind == "video" else "Фото")
        self.media_box.removeAllViews()
        loading = self._text("Загрузка…", 12, DIM, "regular", center=True)
        loading.setPadding(0, self.dp(16), 0, 0)
        self.media_box.addView(loading, self._linear(MATCH, WRAP))
        self.media_picker.setVisibility(View.VISIBLE)

        def work():
            items = self._query_media(kind)
            run_on_ui_thread(lambda: self._render_media_items(items))

        run_on_queue(work)

    def _hide_media_picker(self):
        try:
            self.media_picker.setVisibility(View.GONE)
        except Exception:
            pass

    def _query_media(self, kind):
        try:
            from android.content import ContentUris
            from android.provider import MediaStore

            if kind == "video":
                collection = MediaStore.Video.Media.EXTERNAL_CONTENT_URI
            else:
                collection = MediaStore.Images.Media.EXTERNAL_CONTENT_URI
            resolver = self.activity.getContentResolver()
            cursor = resolver.query(collection, None, None, None, "date_added DESC")
            items = []
            if cursor is not None:
                try:
                    id_index = cursor.getColumnIndex("_id")
                    name_index = cursor.getColumnIndex("display_name")
                    while cursor.moveToNext() and len(items) < 30:
                        identifier = cursor.getLong(id_index)
                        name = ""
                        if name_index >= 0:
                            name = cursor.getString(name_index) or ""
                        uri = ContentUris.withAppendedId(collection, identifier)
                        items.append((uri, name or ("Видео" if kind == "video" else "Фото")))
                finally:
                    cursor.close()
            return items
        except Exception as error:
            log("[voltage_wave] media query failed: " + str(error))
            return []

    def _render_media_items(self, items):
        self.media_box.removeAllViews()
        if not items:
            self._hide_media_picker()
            self.plugin._pick_wallpaper(self.media_kind)
            return
        for uri, name in items:
            row = LinearLayout(self.activity)
            row.setOrientation(0)
            row.setGravity(16)
            row.setPadding(self.dp(10), self.dp(8), self.dp(10), self.dp(8))
            row.setBackground(self._round(GLASS, self.dp(14), STROKE))

            thumb = ImageView(self.activity)
            thumb.setScaleType(ImageView.ScaleType.CENTER_CROP)
            thumb.setBackground(self._round(GLASS, self.dp(10)))
            thumb.setClipToOutline(True)
            self._media_thumb(thumb, uri)
            row.addView(thumb, self._linear(self.dp(52), self.dp(52), 0, 0, 0, 10, 0))

            label = self._text(name, 12, INK, "medium", lines=1)
            row.addView(label, self._linear(0, WRAP, 1.0))

            self._click(row, lambda u=uri: self._pick_media(u), refresh=False)
            self.media_box.addView(row, self._linear(MATCH, WRAP, 0, 0, 0, 5, 0))

    def _media_thumb(self, view, uri):
        def work():
            try:
                stream = self.activity.getContentResolver().openInputStream(uri)
                bitmap = BitmapFactory.decodeStream(stream)
                stream.close()
            except Exception:
                bitmap = None
            if bitmap is not None:
                run_on_ui_thread(lambda: view.setImageBitmap(bitmap))

        threading.Thread(target=work, daemon=True).start()

    def _pick_media(self, uri):
        kind = self.media_kind
        self._hide_media_picker()
        try:
            self.plugin._copy_wallpaper_from_uri(self.activity, uri, kind)
        except Exception:
            pass

    def _show_picker(self, title, playlists, on_pick, on_new=None):
        self.picker_title.setText(title)
        self.picker_box.removeAllViews()

        if on_new is not None:
            new_row = self._picker_row("Новый плейлист…", "plus")
            self._click(new_row, lambda: (self._hide_picker(), on_new()), refresh=False)
            self.picker_box.addView(new_row, self._linear(MATCH, WRAP, 0, 0, 0, 4, 0))

        for item in playlists:
            name = item.get("name") or "Плейлист"
            count = len(item.get("tracks") or [])
            row = self._picker_row("%s  ·  %d" % (name, count), "list")
            self._click(row, lambda pid=item.get("id"): on_pick(pid), refresh=False)
            self.picker_box.addView(row, self._linear(MATCH, WRAP, 0, 0, 0, 4, 0))

        self.picker.setVisibility(View.VISIBLE)

    def _picker_row(self, label, kind):
        row = LinearLayout(self.activity)
        row.setOrientation(0)
        row.setGravity(16)
        row.setPadding(self.dp(12), self.dp(11), self.dp(12), self.dp(11))
        row.setBackground(self._round(GLASS, self.dp(16), STROKE))
        row.addView(self._image(self._icon(kind, self.dp(16), DIM), 16), self._linear(self.dp(16), self.dp(16), 0, 0, 0, 9, 0))
        row.addView(self._text(label, 13, INK, "medium", lines=1), self._linear(0, WRAP, 1.0))
        return row

    def _hide_picker(self):
        try:
            self.picker.setVisibility(View.GONE)
        except Exception:
            pass

    def _create_playlist(self):
        def callback(name):
            title = (name or "").strip() or "Плейлист"
            pid = str(int(time.time() * 1000))
            playlists = self.plugin.load_playlists()
            playlists.append({"id": pid, "name": title, "tracks": []})
            self.plugin.save_playlists(playlists)
            self.pl_sig = None
            self._render_playlists(True)
            self.add_target = pid
            self._style_target()
            self._switch(1)
            self._toast("«%s» создан — добавляйте треки" % title)

        self._ask("Новый плейлист", "Название", callback)

    def _style_target(self):
        label = self.add_hint
        if label is None:
            return
        if not self.add_target:
            label.setVisibility(View.GONE)
            return
        name = None
        count = 0
        for item in self.plugin.load_playlists():
            if item.get("id") == self.add_target:
                name = item.get("name")
                count = len(item.get("tracks") or [])
                break
        if name is None:
            self.add_target = None
            label.setVisibility(View.GONE)
            return
        label.setText("+ в «%s» · %d · готово" % (name, count))
        label.setVisibility(View.VISIBLE)

    def _finish_target(self):
        self.add_target = None
        self._style_target()

    def _add_to_target(self, track):
        if self.add_target:
            self._append_track(self.add_target, track)
        else:
            self._pick_playlist(track)

    def _pick_playlist(self, track):
        playlists = self.plugin.load_playlists()

        def on_pick(pid):
            self._hide_picker()
            self._append_track(pid, track)

        def on_new():
            def callback(name):
                title = (name or "").strip() or "Плейлист"
                items = self.plugin.load_playlists()
                pid = str(int(time.time() * 1000))
                items.append({"id": pid, "name": title, "tracks": [track]})
                self.plugin.save_playlists(items)
                self.pl_sig = None
                self._toast("Добавлено в «%s»" % title)

            self._ask("Новый плейлист", "Название", callback)

        if not playlists:
            on_new()
            return
        self._show_picker("Добавить в плейлист", playlists, on_pick, on_new)

    def _same_track(self, first, second):
        if not first or not second:
            return False
        for field in ("video_id", "cid"):
            left = first.get(field)
            right = second.get(field)
            if left and right:
                return str(left) == str(right)
        left_title = (first.get("title") or "").strip().lower()
        right_title = (second.get("title") or "").strip().lower()
        left_artist = (first.get("artist") or "").strip().lower()
        right_artist = (second.get("artist") or "").strip().lower()
        return bool(left_title) and left_title == right_title and left_artist == right_artist

    def _dedupe(self, tracks):
        unique = []
        for track in tracks:
            if not any(self._same_track(track, existing) for existing in unique):
                unique.append(track)
        return unique

    def _append_track(self, pid, track):
        playlists = self.plugin.load_playlists()
        name = None
        duplicate = False
        for entry in playlists:
            if entry.get("id") == pid:
                name = entry.get("name")
                tracks = entry.setdefault("tracks", [])
                if any(self._same_track(track, existing) for existing in tracks):
                    duplicate = True
                else:
                    tracks.append(track)
        self.plugin.save_playlists(playlists)
        self.pl_sig = None
        self._style_target()
        if duplicate:
            self._toast("Уже в «%s»" % (name or "плейлист"))
        else:
            self._toast("Добавлено в «%s»" % (name or "плейлист"))

    def _switch(self, index):
        self.screen = index
        for position, screen in enumerate(self.screens):
            screen.setVisibility(View.VISIBLE if position == index else View.GONE)
        for position, (item, icon, label) in enumerate(self.tabs):
            active = position == index
            bitmap = self._icon(self.TAB_ICONS[position], self.dp(20), INK if active else DIM)
            if bitmap is not None:
                icon.setImageBitmap(bitmap)
            label.setTextColor(jint(_sgn(INK if active else DIM)))
            item.setBackground(self._round(GLASS_HI, self.dp(24)) if active else None)
        if index == 0:
            self.refresh(True)
        elif index == 1:
            self._render_results(True)
        elif index == 2:
            self._render_playlists(True)

    def _set_source(self, source):
        self._source = source
        self.engine.source = source
        self._style_source()

    def _toggle_source(self):
        self._set_source("yt" if self._source == "sc" else "sc")

    def _style_source(self):
        sc = self._source == "sc"
        self.chip_sc.setBackground(self._round(GLASS_HI if sc else GLASS, self.dp(16), STROKE))
        self.chip_yt.setBackground(self._round(GLASS if sc else GLASS_HI, self.dp(16), STROKE))
        self.chip_sc.setTextColor(jint(_sgn(INK if sc else DIM)))
        self.chip_yt.setTextColor(jint(_sgn(DIM if sc else INK)))
        self.source_chip.setText("SC" if sc else "YT")

    def _do_search(self):
        self.engine.search(self.query.getText().toString(), self._source)

    def _toggle_shuffle(self):
        self.engine.shuffle = not self.engine.shuffle
        bitmap = self._icon("shuffle", self.dp(18), INK if self.engine.shuffle else DIM)
        if bitmap is not None:
            self.shuffle_icon.setImageBitmap(bitmap)

    def _toggle_repeat(self):
        self.engine.repeat = not self.engine.repeat
        bitmap = self._icon("repeat", self.dp(18), INK if self.engine.repeat else DIM)
        if bitmap is not None:
            self.repeat_icon.setImageBitmap(bitmap)

    def _tick(self):
        try:
            self.engine.tick()
            if self.dialog is not None and self.dialog.isShowing():
                self.refresh()
        except Exception:
            pass
        try:
            showing = self.dialog is not None and self.dialog.isShowing()
            if showing or self.engine.mp is not None:
                run_on_ui_thread(self._tick, self.TICK_MS)
            else:
                self.ticking = False
        except Exception:
            self.ticking = False

    def refresh(self, force=False):
        if self.dialog is None or not self.dialog.isShowing():
            return
        try:
            state = self.engine.state()
        except Exception:
            return
        try:
            self._sync_track(state)
        except Exception:
            pass
        try:
            self._sync_progress(state)
        except Exception:
            pass
        try:
            self.status.setText(state.get("status") or "")
        except Exception:
            pass
        try:
            self._render_results()
        except Exception:
            pass
        if self.screen == 2:
            try:
                self._render_playlists()
            except Exception:
                pass
        try:
            self._render_strip()
        except Exception:
            pass

    def _toggle_play(self):
        try:
            self.engine.toggle()
        except Exception:
            pass
        self.refresh(True)

    def _go_next(self):
        try:
            self.engine.next()
        except Exception:
            pass
        self.refresh(True)

    def _go_previous(self):
        try:
            self.engine.previous()
        except Exception:
            pass
        self.refresh(True)

    def _clear_art(self):
        try:
            self.cover.setImageDrawable(None)
        except Exception:
            pass
        try:
            self.cover_glow.setImageBitmap(self._glow())
        except Exception:
            pass
        try:
            self.cover_ph.setVisibility(View.VISIBLE)
        except Exception:
            pass

    def _sync_track(self, state):
        track = state.get("track")
        playing = bool(state.get("playing"))
        try:
            bitmap = self._icon("pause" if playing else "play", self.dp(28), self._ink_on(self.accent))
            if bitmap is not None:
                self.play_icon.setImageBitmap(bitmap)
        except Exception:
            pass
        if not track:
            if self.last_track is not None:
                self.last_track = None
                self.art_url = None
                self._clear_art()
            try:
                if self.big_title.getText().toString() != "":
                    self.big_title.setText("")
            except Exception:
                pass
            try:
                self.big_title.setVisibility(View.GONE)
            except Exception:
                pass
            try:
                if self.sub_title.getText().toString() != "выберите трек":
                    self.sub_title.setText("выберите трек")
            except Exception:
                pass
            return
        title = track.get("title") or ""
        artist = track.get("artist") or ""
        try:
            if self.big_title.getVisibility() != View.VISIBLE:
                self.big_title.setVisibility(View.VISIBLE)
        except Exception:
            pass
        try:
            if track is not self.last_track:
                self.last_track = track
                self.seek_value = None
                self.seek_frac = 0.0
                self.art_url = None
                self.art_gen = self.art_gen + 1
                self._clear_art()
                self.cap_fill.setScaleX(jfloat(0.0))
                self.cap_text.setText("0:00 / 0:00")
        except Exception:
            pass
        try:
            if self.big_title.getText().toString() != title:
                self.big_title.setText(title)
        except Exception:
            pass
        try:
            line = "%s · %s" % (artist, "YouTube" if track.get("source") == "yt" else "SoundCloud")
            if self.sub_title.getText().toString() != line:
                self.sub_title.setText(line)
        except Exception:
            pass
        try:
            artwork = track.get("artwork")
            if artwork and artwork != self.art_url:
                self.art_url = artwork
                self._thumb(self.cover, artwork)
        except Exception:
            pass

    def _sync_progress(self, state):
        if self.seeking:
            return
        duration = float(state.get("duration") or 0)
        position = float(state.get("position") or 0)
        if duration > 0:
            position = min(position, duration)
            frac = max(0.0, min(1.0, position / duration))
            value = int(frac * 1000)
            if value != self.seek_value:
                self.seek_value = value
                self.cap_fill.setScaleX(jfloat(frac))
                self.cap_text.setText("%s / %s" % (_clock(position), _clock(duration)))
        else:
            self.cap_text.setText(state.get("status") or "0:00 / 0:00")

    def _art_variants(self, url):
        variants = []

        def add(candidate):
            if candidate and candidate not in variants:
                variants.append(candidate)

        add(url)
        add(_thumb(url))
        base = url
        for suffix in ("-t500x500", "-t200x200", "-t120x120", "-large", "-badge"):
            base = base.replace(suffix, "")
        add(base)
        stem, dot, ext = base.rpartition(".")
        if dot:
            for suffix in ("-t500x500", "-t200x200"):
                add(stem + suffix + "." + ext)
        return variants

    def _load_art(self, url):
        generation = self.art_gen = self.art_gen + 1
        variants = self._art_variants(url)
        headers = {
            "User-Agent": UA_DESKTOP,
            "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
            "Referer": "https://soundcloud.com/",
        }

        def work():
            for candidate in variants:
                if generation != self.art_gen:
                    return
                try:
                    data = _http_bytes(candidate, headers, 25)
                except Exception:
                    continue
                if not data:
                    continue
                try:
                    bitmap = BitmapFactory.decodeByteArray(data, 0, len(data))
                except Exception:
                    bitmap = None
                if bitmap is None:
                    continue
                if generation != self.art_gen:
                    return
                self.art_cache[url] = bitmap
                run_on_ui_thread(lambda b=bitmap: self._apply_art(b))
                return

        threading.Thread(target=work, daemon=True).start()

    def _apply_art(self, bitmap):
        applied = False
        try:
            self.cover.setImageBitmap(bitmap)
            applied = True
        except Exception:
            applied = False
        if not applied:
            try:
                from android.graphics.drawable import BitmapDrawable

                self.cover.setImageDrawable(BitmapDrawable(self.activity.getResources(), bitmap))
                applied = True
            except Exception:
                applied = False
        if applied:
            try:
                self.cover_ph.setVisibility(View.GONE)
            except Exception:
                pass
            try:
                self.cover.bringToFront()
            except Exception:
                pass

    def _thumb(self, view, url):
        small = _thumb(url)
        if not small:
            return
        try:
            view.setTag(small)
        except Exception:
            pass
        cached = self.thumbs.get(small)
        if cached is not None:
            self._apply_thumb(view, small, cached)
            return
        if self.thumb_fail.get(small, 0) > time.time():
            return

        headers = {
            "User-Agent": UA_DESKTOP,
            "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
            "Referer": "https://soundcloud.com/",
        }

        def work():
            for candidate in self._art_variants(small):
                try:
                    data = _http_bytes(candidate, headers, 20)
                except Exception:
                    continue
                try:
                    bitmap = BitmapFactory.decodeByteArray(data, 0, len(data))
                except Exception:
                    bitmap = None
                if bitmap is None:
                    continue
                self.thumbs[small] = bitmap
                self.thumb_fail.pop(small, None)
                run_on_ui_thread(lambda b=bitmap: self._apply_thumb(view, small, b))
                return
            if view is self.cover:
                log("[voltage_wave] cover download failed: " + str(small))
                self.thumb_fail[small] = time.time() + 6
                run_on_ui_thread(lambda: self._retry_art(small))

        threading.Thread(target=work, daemon=True).start()

    def _retry_art(self, url):
        if self.art_url and (_thumb(self.art_url) or self.art_url) == url:
            self.art_url = None

    def _apply_thumb(self, view, url, bitmap):
        try:
            tag = view.getTag()
            if tag is None or str(tag) != url:
                return
        except Exception:
            return
        if view is self.cover:
            log("[voltage_wave] cover bitmap applied")
            self._apply_art(bitmap)
            return
        try:
            view.setImageBitmap(bitmap)
        except Exception:
            pass
        try:
            if view is self.detail_cover:
                self.detail_cover_ph.setVisibility(View.GONE)
        except Exception:
            pass

    def _row(self, title, subtitle, artwork, on_click, action_kind=None, action=None, active=False):
        card = LinearLayout(self.activity)
        card.setOrientation(0)
        card.setGravity(16)
        card.setPadding(self.dp(8), self.dp(8), self.dp(8), self.dp(8))
        card.setBackground(self._round(GLASS_HI if active else GLASS, self.dp(18), STROKE))
        try:
            card.setElevation(float(self.dp(1)))
        except Exception:
            pass

        thumb = ImageView(self.activity)
        thumb.setScaleType(ImageView.ScaleType.CENTER_CROP)
        thumb.setBackground(self._round(GLASS, self.dp(12)))
        thumb.setClipToOutline(True)
        self._thumb(thumb, artwork)
        card.addView(thumb, self._linear(self.dp(50), self.dp(50), 0, 0, 0, 10, 0))

        column = LinearLayout(self.activity)
        column.setOrientation(1)
        column.setGravity(16)
        name = self._text(title or "", 14, INK if not active else INK, "medium", lines=2)
        column.addView(name, self._linear(MATCH, WRAP))
        sub = self._text(subtitle or "", 11, DIM, "regular")
        sub.setSingleLine(True)
        column.addView(sub, self._linear(MATCH, WRAP, 0, 0, 3, 0, 0))
        card.addView(column, self._linear(0, WRAP, 1.0))

        if action_kind and action:
            icon = self._image(self._icon(action_kind, self.dp(16), DIM), 16)
            holder = FrameLayout(self.activity)
            holder.addView(icon, self._frame(MATCH, MATCH))
            self._click(holder, action, refresh=False)
            card.addView(holder, self._linear(self.dp(34), self.dp(34)))

        self._click(card, on_click, refresh=False)
        return card

    def _render_strip(self, force=False):
        source, mode = self._strip_source()
        tracks = list(source) if source else []
        signature = (
            mode,
            len(tracks),
            tracks[0].get("title") if tracks else None,
            tracks[-1].get("title") if tracks else None,
        )
        if not force and signature == self.strip_sig and source is self.strip_src:
            self._strip_highlight()
            return
        self.strip_sig = signature
        self.strip_src = source
        self.strip_mode = mode
        self.strip_tracks = tracks
        self.strip_cards = []
        self.strip_box.removeAllViews()
        if not tracks:
            self.strip_wrap.setVisibility(View.GONE)
            return
        self.strip_wrap.setVisibility(View.VISIBLE)
        for index, track in enumerate(tracks):
            card = self._strip_card(track, index, mode)
            self.strip_cards.append(card)
            self.strip_box.addView(card, self._linear(self.dp(136), MATCH, 0, 0, 0, 0, 10))
        self._strip_highlight(force=True)

    def _strip_source(self):
        if self.engine.queue:
            return self.engine.queue, "queue"
        if self.engine.results:
            return self.engine.results, "results"
        return None, ""

    def _strip_card(self, track, index, mode):
        card = LinearLayout(self.activity)
        card.setOrientation(1)
        card.setGravity(1)
        card.setPadding(self.dp(6), self.dp(6), self.dp(6), self.dp(9))
        card.setBackground(self._round(GLASS, self.dp(18), STROKE))

        art = ImageView(self.activity)
        art.setScaleType(ImageView.ScaleType.CENTER_CROP)
        art.setBackground(self._round(GLASS, self.dp(14)))
        art.setClipToOutline(True)
        art.setMinimumHeight(self.dp(48))
        self._thumb(art, track.get("artwork"))
        card.addView(art, self._linear(MATCH, 0, 1.0, 0, 0, 0, 7))

        title = self._text(track.get("title") or "", 12, INK, "medium", center=True, lines=2)
        card.addView(title, self._linear(MATCH, self.dp(34), 0, 0, 0, 0, 0))
        artist = self._text(track.get("artist") or "", 10, DIM, "regular", center=True)
        artist.setSingleLine(True)
        card.addView(artist, self._linear(MATCH, self.dp(14)))

        def play():
            if mode == "queue":
                self.engine.play_index(index)
            else:
                self.engine.play_from_results(index)

        self._click(card, play, refresh=False)
        return card

    def _strip_highlight(self, force=False):
        if not self.strip_cards:
            return
        active = -1
        if self.strip_mode == "queue":
            index = self.engine.index
            if 0 <= index < len(self.strip_tracks):
                active = index
        else:
            current = self.engine.current()
            for index, track in enumerate(self.strip_tracks):
                if track is current:
                    active = index
                    break
        if not force and active == self.strip_active:
            return
        self.strip_active = active
        for index, card in enumerate(self.strip_cards):
            if index == active:
                card.setBackground(self._round(GLASS_HI, self.dp(18), self.accent))
            else:
                card.setBackground(self._round(GLASS, self.dp(18), STROKE))
        if active >= 0:
            run_on_ui_thread(lambda: self._strip_scroll_to(active), 120)

    def _strip_scroll_to(self, index):
        try:
            child = self.strip_box.getChildAt(index)
            if child is None:
                return
            left = int(child.getLeft())
            self.strip_scroll.smoothScrollTo(left - self.dp(16), 0)
        except Exception:
            pass

    def _render_results(self, force=False):
        results = self.engine.results
        current = self.engine.current()
        signature = (
            len(results),
            results[0].get("title") if results else None,
            results[-1].get("title") if results else None,
            self.engine.index,
            id(current),
        )
        if not force and signature == self.res_sig:
            return
        self.res_sig = signature
        self.results_box.removeAllViews()
        if not results:
            empty = self._text("Найдите трек — SoundCloud или YouTube", 12, DIM, "regular", center=True)
            empty.setPadding(0, self.dp(28), 0, 0)
            self.results_box.addView(empty, self._linear(MATCH, WRAP))
            return
        for index, track in enumerate(results):
            subtitle = "%s · %s" % (
                track.get("artist") or "",
                _clock(track.get("seconds") or 0),
            )
            row = self._row(
                track.get("title") or "",
                subtitle,
                track.get("artwork"),
                lambda i=index: self.engine.play_from_results(i),
                action_kind="plus",
                action=lambda t=track: self._add_to_target(t),
                active=track is current,
            )
            self.results_box.addView(row, self._linear(MATCH, WRAP, 0, 0, 5, 0, 5))

    def _render_playlists(self, force=False):
        playlists = self.plugin.load_playlists()
        signature = tuple(
            (item.get("id"), item.get("name"), len(item.get("tracks") or [])) for item in playlists
        )
        if not force and signature == self.pl_sig:
            return
        self.pl_sig = signature
        self.playlists_box.removeAllViews()
        if not playlists:
            empty = self._text("Плейлистов пока нет", 12, DIM, "regular", center=True)
            empty.setPadding(0, self.dp(28), 0, 0)
            self.playlists_box.addView(empty, self._linear(MATCH, WRAP))
            return
        for item in playlists:
            tracks = item.get("tracks") or []
            artwork = tracks[0].get("artwork") if tracks else None
            row = self._row(
                item.get("name") or "Плейлист",
                "%d треков" % len(tracks),
                artwork,
                lambda i=item: self._show_detail(i),
                action_kind="trash",
                action=lambda i=item: self._delete_playlist(i),
            )
            self.playlists_box.addView(row, self._linear(MATCH, WRAP, 0, 0, 5, 0, 5))

    def _ask(self, title, hint, callback):
        self.prompt_title.setText(title)
        self.prompt_input.setText("")
        self.prompt_input.setHint(hint)
        self.prompt_cb = callback
        self.prompt.setVisibility(View.VISIBLE)

    def _hide_prompt(self):
        self.prompt.setVisibility(View.GONE)

    def _confirm_prompt(self):
        value = self.prompt_input.getText().toString()
        callback = self.prompt_cb
        self._hide_prompt()
        if callback:
            callback(value)

    def _toast(self, text):
        try:
            from ui.bulletin import BulletinHelper

            BulletinHelper.show_info(text)
            return
        except Exception:
            pass
        try:
            self.status.setText(text)
        except Exception:
            pass

    def _save_queue(self):
        if not self.engine.queue:
            self._toast("Очередь пуста")
            return

        def callback(name):
            title = (name or "").strip() or "Плейлист"
            playlists = self.plugin.load_playlists()
            playlists.append(
                {
                    "id": str(int(time.time() * 1000)),
                    "name": title,
                    "tracks": self._dedupe(list(self.engine.queue)),
                }
            )
            self.plugin.save_playlists(playlists)
            self.pl_sig = None
            self._render_playlists(True)
            self._toast("Сохранено: " + title)

        self._ask("Название плейлиста", "Мой плейлист", callback)

    def _import_youtube(self):
        def callback(url):
            link = (url or "").strip()
            if not link:
                return
            self._toast("Импорт плейлиста...")

            def work():
                try:
                    list_id = self.engine.yt.list_id(link)
                    if not list_id:
                        raise RuntimeError("в ссылке нет list=")
                    name, tracks = self.engine.yt.playlist(list_id)
                    tracks = self._dedupe(tracks)
                    if not tracks:
                        raise RuntimeError("плейлист пуст")
                    playlists = self.plugin.load_playlists()
                    playlists.append(
                        {
                            "id": str(int(time.time() * 1000)),
                            "name": name or ("YouTube " + list_id[:6]),
                            "tracks": tracks,
                        }
                    )
                    self.plugin.save_playlists(playlists)
                    self.pl_sig = None
                    run_on_ui_thread(lambda: (self._toast("Импортировано: %d" % len(tracks)), self._render_playlists(True)))
                except Exception as error:
                    message = "Ошибка импорта: " + str(error)
                    run_on_ui_thread(lambda: self._toast(message))

            run_on_queue(work)

        self._ask("Ссылка на плейлист YouTube Music", "https://music.youtube.com/playlist?list=...", callback)

    def _delete_playlist(self, item):
        if item is None:
            return

        def callback(_):
            playlists = [
                entry for entry in self.plugin.load_playlists() if entry.get("id") != item.get("id")
            ]
            self.plugin.save_playlists(playlists)
            self.pl_sig = None
            if self.detail_id == item.get("id"):
                self.detail_id = None
                if self.screen == 3:
                    self._switch(2)
            self._render_playlists(True)
            self._toast("Удалено")

        self._ask("Удалить «%s»?" % (item.get("name") or ""), "Нажмите «Готово» для удаления", callback)
