#!/usr/bin/env python3
"""Desktop widget (below windows) showing 5h / 7d usage of every Claude account."""
import math
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

import common  # noqa: E402

FONT = "JetBrainsMono Nerd Font Mono"
ORANGE = (0.851, 0.467, 0.341)
AMBER = (0.96, 0.70, 0.26)
RED = (0.90, 0.33, 0.33)

CSS = f"""
window {{ background: transparent; }}
#card {{
  background: rgba(24, 22, 21, 0.90);
  border: 1px solid rgba(217, 119, 87, 0.45);
  border-radius: 16px;
  padding: 14px 16px 12px 16px;
  color: #EDE6DF;
  font-family: "{FONT}";
}}
#head {{ font-size: 10pt; color: #D97757; font-weight: bold; }}
#upd {{ font-size: 8pt; color: #8d847c; }}
.acc {{ font-size: 10pt; font-weight: bold; color: #F3ECE6; }}
.src {{ font-size: 7.5pt; color: #8d847c; }}
.lbl {{ font-size: 8.5pt; color: #b8aea6; }}
.pct {{ font-size: 9pt; font-weight: bold; }}
.reset {{ font-size: 7.5pt; color: #8d847c; }}
.off {{ font-size: 8.5pt; color: #8d847c; font-style: italic; }}
"""


def color_for(pct):
    return RED if pct >= 85 else AMBER if pct >= 60 else ORANGE


def hexcolor(c):
    return "#%02x%02x%02x" % tuple(int(v * 255) for v in c)


def until(iso):
    if not iso:
        return ""
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return ""
    s = max(0, int(t - time.time()))
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    if d:
        return f"↻ {d}d {h}h"
    return f"↻ {h}h {m:02d}m" if h else f"↻ {m}m"


def ago(ts):
    s = int(time.time() - ts)
    if s < 90:
        return "ahora"
    if s < 3600:
        return f"hace {s // 60} min"
    if s < 86400:
        return f"hace {s // 3600} h"
    return f"hace {s // 86400} d"


class Bar(Gtk.DrawingArea):
    def __init__(self, pct):
        super().__init__()
        self.pct = pct
        self.set_size_request(150, 8)
        self.set_valign(Gtk.Align.CENTER)
        self.connect("draw", self.draw)

    def draw(self, _w, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        r = h / 2

        def pill(x, width):
            if width <= 0:
                return
            width = max(width, h)
            cr.new_sub_path()
            cr.arc(x + width - r, r, r, -math.pi / 2, math.pi / 2)
            cr.arc(x + r, r, r, math.pi / 2, 3 * math.pi / 2)
            cr.close_path()
        cr.set_source_rgba(1, 1, 1, 0.09)
        pill(0, w)
        cr.fill()
        if self.pct > 0:
            cr.set_source_rgb(*color_for(self.pct))
            pill(0, w * min(self.pct, 100) / 100)
            cr.fill()


class UsageWidget(Gtk.Window):
    def __init__(self):
        super().__init__()
        self.cfg = common.load_config()
        self.data = None
        self.loading = False
        self.set_app_paintable(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)

        wcfg = self.cfg.get("usage_widget", {})
        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "clawdito-usage")
        GtkLayerShell.set_layer(self, getattr(GtkLayerShell.Layer, wcfg.get("layer", "bottom").upper()))
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(self, -1)
        anchor = wcfg.get("anchor", "top-right")
        v = GtkLayerShell.Edge.TOP if "top" in anchor else GtkLayerShell.Edge.BOTTOM
        hz = GtkLayerShell.Edge.RIGHT if "right" in anchor else GtkLayerShell.Edge.LEFT
        for e, mg in ((v, wcfg.get("margin_y", 48)), (hz, wcfg.get("margin_x", 24))):
            GtkLayerShell.set_anchor(self, e, True)
            GtkLayerShell.set_margin(self, e, mg)

        prov = Gtk.CssProvider()
        prov.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        ebox = Gtk.EventBox()
        ebox.set_visible_window(False)
        ebox.connect("button-press-event", lambda *_: self.refresh(force=True))
        ebox.set_tooltip_text("Clic para actualizar")
        self.add(ebox)
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, name="card")
        ebox.add(self.card)

        self.connect("destroy", Gtk.main_quit)
        threading.Thread(target=self._watch_layers, daemon=True).start()
        self.build()
        self.show_all()
        self.refresh()
        GLib.timeout_add_seconds(max(60, self.cfg.get("usage_refresh_seconds", 300)), self.refresh)
        GLib.timeout_add_seconds(30, self._rebuild_tick)  # keep countdowns fresh

    def _watch_layers(self):
        """Hyprland stacks same-layer surfaces by creation order, so a wallpaper that opens later
        (e.g. linux-wallpaperengine on the bottom layer) would cover us: remap on top when it does."""
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not sig:
            return
        path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"),
                            "hypr", sig, ".socket2.sock")
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                    sock.connect(path)
                    for line in sock.makefile(encoding="utf-8", errors="replace"):
                        if line.startswith("openlayer>>") and not line.startswith("openlayer>>clawdito"):
                            GLib.timeout_add(500, self._raise)
            except OSError:
                time.sleep(5)

    def _raise(self):
        self.hide()
        self.show_all()
        return False

    def _rebuild_tick(self):
        self.build()
        return True

    def refresh(self, force=False):
        if self.loading:
            return True
        self.loading = True
        self.upd_text = "actualizando…"
        self.build()

        def work():
            try:
                data = common.all_usage(self.cfg, max_age=0 if force else None)
            except Exception as e:
                data = [{"name": "error", "error": str(e)}]
            GLib.idle_add(self._loaded, data)
        threading.Thread(target=work, daemon=True).start()
        return True

    def _loaded(self, data):
        self.data = data
        self.loading = False
        self.loaded_at = time.time()
        self.build()
        return False

    def build(self):
        for c in self.card.get_children():
            self.card.remove(c)
        head = Gtk.Box(spacing=8)
        h = Gtk.Label(name="head", xalign=0, label="✻ claude · uso")
        head.pack_start(h, True, True, 0)
        upd = Gtk.Label(name="upd", xalign=1)
        upd.set_text("actualizando…" if self.loading else
                     ago(self.loaded_at) if self.data else "")
        head.pack_end(upd, False, False, 0)
        self.card.pack_start(head, False, False, 0)

        for acc in self.data or []:
            self.card.pack_start(self._account_block(acc), False, False, 0)
        self.card.show_all()

    def _account_block(self, acc):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top = Gtk.Box(spacing=8)
        name = Gtk.Label(label=acc["name"], xalign=0)
        name.get_style_context().add_class("acc")
        top.pack_start(name, False, False, 0)
        src = acc.get("source")
        note = {"live": "en vivo", "desktop": "app escritorio · " + ago(acc.get("fetched", 0))}.get(src, "")
        if acc.get("error") and src:
            note += f" · {acc['error']}"
        s = Gtk.Label(label=note, xalign=1)
        s.get_style_context().add_class("src")
        top.pack_end(s, False, False, 0)
        box.pack_start(top, False, False, 0)

        if not src:
            off = Gtk.Label(xalign=0, label=f"sin datos — clawdito login \"{acc['name']}\"")
            off.get_style_context().add_class("off")
            box.pack_start(off, False, False, 0)
            return box

        for key, label in (("five_hour", "5h"), ("seven_day", "7d"),
                           ("seven_day_opus", "op"), ("seven_day_sonnet", "so")):
            w = acc.get(key)
            if not w or (key.startswith("seven_day_") and not w.get("pct")):
                continue
            row = Gtk.Box(spacing=8)
            lb = Gtk.Label(label=label, xalign=0, width_chars=2)
            lb.get_style_context().add_class("lbl")
            row.pack_start(lb, False, False, 0)
            row.pack_start(Bar(w["pct"]), True, True, 0)
            pct = Gtk.Label(xalign=1, width_chars=4)
            pct.set_markup(f'<span foreground="{hexcolor(color_for(w["pct"]))}">{w["pct"]:.0f}%</span>')
            pct.get_style_context().add_class("pct")
            row.pack_start(pct, False, False, 0)
            rs = Gtk.Label(label=until(w.get("resets_at")), xalign=1, width_chars=8)
            rs.get_style_context().add_class("reset")
            row.pack_start(rs, False, False, 0)
            box.pack_start(row, False, False, 0)
        return box


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    UsageWidget()
    Gtk.main()


if __name__ == "__main__":
    sys.exit(main())
