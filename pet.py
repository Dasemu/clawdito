#!/usr/bin/env python3
"""Clawdito: a draggable ASCII desktop pet that answers with Claude Haiku."""
import json
import os
import random
import re
import signal
import subprocess
import sys
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

import common  # noqa: E402

ORANGE = "#D97757"
DARK = "#2b1d17"
PINK = "#F2728C"
YELLOW = "#F5C542"
FX = "#E8E0D8"
FONT = "JetBrainsMono Nerd Font Mono"

WORKDIR = os.path.join(os.path.expanduser("~"), ".local", "share", "clawdito", "workdir")

PERSONA = (
    "Eres Clawdito, una mascota de escritorio mitad Claude mitad pokémon, hecha de arte ASCII "
    "naranja, que vive flotando en el escritorio Hyprland/NixOS del usuario. Respondes preguntas "
    "sencillas y rápidas: breve, claro y en el idioma en que te hablen. Usa texto plano; como mucho "
    "**negrita** y `código`. Nada de tablas ni encabezados. Solo puedes buscar en la web y leer "
    "páginas; no tienes acceso a la shell ni a archivos. Prefiere responder directamente."
)

# ---------------------------------------------------------------- art
# Placeholders: E = eye, M = mouth (2 cells), C = cheek. Row 0 holds the ear tips,
# columns from TAIL_COL on hold the lightning tail.
BODY = [
    "   ▗▖        ▗▖          ",
    "   ▐█▖      ▗█▌     ▗▄▖  ",
    "   ▐▛████████▜▌    ▗██▘  ",
    "  ▗███E████E███▖  ▝▜█▄   ",
    " ▝▜█C███MM███C█▛▘  ▟▛▘   ",
    "    ▜██████████▛ ▄▟▛     ",
    "{legs}",
]
TAIL_COL = 17
LEGS = ["     ▘▘      ▝▝          ", "     ▝▘      ▘▝          "]
EYES = {"open": "●", "blink": "━", "happy": "^", "think": "▀", "sleep": "━", "error": "x", "wow": "◉"}
MOUTHS = {"closed": "▀▀", "open": "▄▄", "smile": "◡◡"}


def esc(s):
    return GLib.markup_escape_text(s)


def render(eyes="open", mouth="closed", legs=0, fx=""):
    rows = [r.replace("{legs}", LEGS[legs]) for r in BODY]
    out = []
    w = len(BODY[0])
    out.append(f'<span foreground="{FX}">{esc(fx.center(w))}</span>')
    for y, row in enumerate(rows):
        parts = []
        mouth_i = 0
        for x, ch in enumerate(row):
            if ch == "E":
                parts.append(f'<span background="{ORANGE}" foreground="{DARK}"><b>{esc(EYES[eyes])}</b></span>')
            elif ch == "M":
                m = MOUTHS[mouth][mouth_i]
                mouth_i += 1
                if mouth == "closed":
                    parts.append(f'<span foreground="{ORANGE}">{m}</span>')
                else:
                    parts.append(f'<span background="{ORANGE}" foreground="{DARK}">{esc(m)}</span>')
            elif ch == "C":
                parts.append(f'<span background="{ORANGE}" foreground="{PINK}">●</span>')
            elif ch == " ":
                parts.append(" ")
            elif y == 0:
                parts.append(f'<span foreground="{DARK}">{ch}</span>')
            elif x >= TAIL_COL:
                parts.append(f'<span foreground="{YELLOW}">{ch}</span>')
            else:
                parts.append(f'<span foreground="{ORANGE}">{ch}</span>')
        out.append("".join(parts))
    return "\n".join(out)


def md_to_markup(text):
    """Tiny markdown → Pango: `code`, **bold**, *italic*."""
    s = esc(text)
    s = re.sub(r"```\w*\n?(.*?)```", lambda m: f"<tt>{m.group(1).rstrip()}</tt>", s, flags=re.S)
    s = re.sub(r"`([^`\n]+)`", r'<tt><span background="#00000055">\1</span></tt>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", s)
    s = re.sub(r"^#+\s*(.*)$", r"<b>\1</b>", s, flags=re.M)
    return s


CSS = f"""
window {{ background: transparent; }}
#pet {{ font-family: "{FONT}"; }}
#bubble {{
  background: rgba(31, 28, 26, 0.96);
  border: 2px solid {ORANGE};
  border-radius: 16px;
  padding: 10px;
  color: #EDE6DF;
}}
#bubble label {{ font-family: "Inter", sans-serif; font-size: 10.5pt; }}
#title {{ font-family: "{FONT}"; font-size: 9pt; color: {ORANGE}; }}
#hint {{ font-size: 8pt; color: #9a8f86; }}
.msg-user {{ background: rgba(217, 119, 87, 0.22); border-radius: 12px; padding: 6px 10px; }}
.msg-bot {{ background: rgba(255, 255, 255, 0.06); border-radius: 12px; padding: 6px 10px; }}
.msg-err {{ background: rgba(220, 60, 60, 0.25); border-radius: 12px; padding: 6px 10px; }}
entry {{
  background: rgba(0, 0, 0, 0.35); color: #fff; border-radius: 10px;
  border: 1px solid rgba(217, 119, 87, 0.5); padding: 6px 10px; caret-color: {ORANGE};
}}
button.send {{
  background: {ORANGE}; color: #1a1a1a; border-radius: 10px; border: none;
  font-weight: bold; min-width: 34px; box-shadow: none; text-shadow: none;
}}
button.send:hover {{ background: #e88a6b; }}
#say {{
  background: rgba(31, 28, 26, 0.92); color: #EDE6DF; border-radius: 10px;
  border: 1px solid {ORANGE}; padding: 4px 9px; font-size: 9.5pt;
}}
scrollbar slider {{ background: rgba(217,119,87,0.5); min-width: 4px; border-radius: 4px; }}
"""

IDLE_LINES = [
    "¿alguna pregunta?", "pika… ¿claude?", "*mueve la cola*", "aquí sigo ✦",
    "clic para hablar", "doble clic = mini", "⚡ ⚡ ⚡",
]


class Pet(Gtk.Window):
    def __init__(self):
        super().__init__()
        self.cfg = common.load_config()
        self.state = common.load_state()
        self.mini = self.state.get("mini", False)
        self.session_id = None
        self.proc = None
        self.busy = False
        self.mood = "idle"          # idle | think | talk | happy | sleep | error
        self.tick = 0
        self.last_activity = time.time()
        self.blink_until = 0
        self.drag = None
        self.last_press = self.last_dbl = 0.0
        self.say_until = 0
        self.bot_label = None
        self.bot_text = ""

        self.set_title("Clawdito")
        self.set_app_paintable(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "clawdito")
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        self.mx = self.state.get("right", 40)
        self.my = self.state.get("bottom", 40)
        self._apply_margins()

        prov = Gtk.CssProvider()
        prov.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.add(root)

        # chat bubble
        self.revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP,
                                     transition_duration=180)
        root.pack_start(self.revealer, False, False, 0)
        self._build_bubble()
        self.revealer.set_no_show_all(True)

        # one-line speech bubble used while the chat is closed
        self.say = Gtk.Label(name="say", halign=Gtk.Align.END)
        self.say.set_no_show_all(True)
        root.pack_start(self.say, False, False, 0)

        # the pet itself
        self.pet_box = Gtk.EventBox(halign=Gtk.Align.END)
        self.pet_box.set_visible_window(False)
        self.pet_box.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                                | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK)
        self.pet_box.connect("button-press-event", self.on_press)
        self.pet_box.connect("button-release-event", self.on_release)
        self.pet_box.connect("motion-notify-event", self.on_motion)
        self.pet_box.connect("enter-notify-event", self.on_enter)
        self.pet = Gtk.Label(name="pet")
        self.pet.set_justify(Gtk.Justification.LEFT)
        self.pet_box.add(self.pet)
        root.pack_start(self.pet_box, False, False, 0)

        self.connect("destroy", self.quit)
        self.show_all()
        self.redraw()
        GLib.timeout_add(220, self.on_tick)

    # ------------------------------------------------------------ layout
    def _build_bubble(self):
        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, name="bubble")
        frame.set_size_request(380, -1)
        frame.set_margin_start(6)
        frame.set_margin_end(6)

        head = Gtk.Box(spacing=6)
        self.title = Gtk.Label(name="title", xalign=0)
        head.pack_start(self.title, True, True, 0)
        for icon, tip, cb in (("view-refresh-symbolic", "Nueva conversación", self.new_chat),
                              ("window-close-symbolic", "Cerrar (Esc)", lambda *_: self.toggle_chat(False))):
            b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.set_tooltip_text(tip)
            b.connect("clicked", cb)
            head.pack_end(b, False, False, 0)
        frame.pack_start(head, False, False, 0)

        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroll.set_size_request(-1, 300)
        self.msgs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.msgs.set_margin_end(6)
        self.scroll.add(self.msgs)
        frame.pack_start(self.scroll, True, True, 0)

        row = Gtk.Box(spacing=6)
        self.entry = Gtk.Entry(placeholder_text="Pregúntale algo a Clawdito…")
        self.entry.connect("activate", self.on_send)
        self.entry.connect("key-press-event", self.on_key)
        row.pack_start(self.entry, True, True, 0)
        self.send_btn = Gtk.Button(label="➤")
        self.send_btn.get_style_context().add_class("send")
        self.send_btn.connect("clicked", self.on_send)
        row.pack_start(self.send_btn, False, False, 0)
        frame.pack_start(row, False, False, 0)

        self.hint = Gtk.Label(name="hint", xalign=0)
        frame.pack_start(self.hint, False, False, 0)
        self.revealer.add(frame)
        self._update_title()
        self._add_msg("bot", "¡Hola! Soy **Clawdito** ⚡ Pregúntame lo que quieras, "
                             "cosas rápidas mejor. Arrástrame, doble clic para hacerme mini.")

    def _update_title(self):
        acc = common.pick_chat_account(self.cfg)
        self.account = acc
        name = acc["name"] if acc else "sin cuenta"
        self.title.set_text(f"✻ clawdito · {self.cfg.get('model', 'haiku')} · {name}")
        self.hint.set_text("Enter envía · Esc cierra · solo búsqueda web" if acc else
                           "Sin cuenta: ejecuta  clawdito login <cuenta>")

    def _apply_margins(self):
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, int(self.mx))
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, int(self.my))

    def _screen_size(self):
        display = Gdk.Display.get_default()
        win = self.get_window()
        mon = (display.get_monitor_at_window(win) if win else None) or display.get_monitor(0)
        g = mon.get_geometry()
        return g.width, g.height

    # ------------------------------------------------------------ pet drawing
    def redraw(self):
        legs = (self.tick // 3) % 2 if self.mood in ("idle", "happy", "talk") else 0
        eyes, mouth, fx = "open", "closed", ""
        if self.mood == "think":
            eyes = "think"
            fx = ["·    ", "· ·  ", "· · ·", "  · ·", "    ·", "     "][self.tick % 6]
        elif self.mood == "talk":
            mouth = "open" if self.tick % 2 else "closed"
        elif self.mood == "happy":
            eyes, mouth, fx = "happy", "smile", "✦"
        elif self.mood == "sleep":
            eyes = "sleep"
            fx = ["z      ", " z     ", "  Z    ", "   z Z ", "    Z  "][(self.tick // 3) % 5]
        elif self.mood == "error":
            eyes, fx = "error", "!?"
        if eyes == "open" and time.time() < self.blink_until:
            eyes = "blink"
        markup = render(eyes, mouth, legs, fx)
        size = 4.5 if self.mini else 10
        self.pet.set_markup(f'<span font_family="{FONT}" size="{int(size * 1024)}" '
                            f'line_height="0.92">{markup}</span>')

    def on_tick(self):
        self.tick += 1
        now = time.time()
        if self.mood == "idle" and random.random() < 0.04:
            self.blink_until = now + 0.25
        if self.mood == "idle" and now - self.last_activity > 300:
            self.mood = "sleep"
        if self.mood in ("happy", "error") and now - self.last_activity > 4:
            self.mood = "idle"
        if (self.mood == "idle" and not self.revealer.get_reveal_child() and not self.mini
                and now > self.say_until + 60 and random.random() < 0.004):
            self.speak(random.choice(IDLE_LINES))
        if self.say.get_visible() and now > self.say_until:
            self.say.hide()
        self.redraw()
        return True

    def speak(self, text, secs=4):
        self.say.set_text(text)
        self.say.show()
        self.say_until = time.time() + secs

    def wake(self):
        self.last_activity = time.time()
        if self.mood == "sleep":
            self.mood = "idle"

    # ------------------------------------------------------------ input
    def on_enter(self, *_):
        if self.mood == "sleep":
            self.wake()
            self.speak("¡¿eh?! estaba durmiendo…")

    def on_press(self, _w, ev):
        self.wake()
        self.last_press = time.time()
        if ev.button == 3:
            self.show_menu(ev)
            return True
        if ev.button == 1 and ev.type == Gdk.EventType._2BUTTON_PRESS:
            self.last_dbl = time.time()
            self.toggle_mini()
            return True
        if ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self.drag = {"x": ev.x, "y": ev.y, "moved": 0.0}
        return True

    def on_motion(self, _w, ev):
        if not self.drag:
            return False
        dx, dy = ev.x - self.drag["x"], ev.y - self.drag["y"]
        self.drag["moved"] += abs(dx) + abs(dy)
        sw, sh = self._screen_size()
        w, h = self.get_size()
        self.mx = max(0, min(sw - 40, self.mx - dx))
        self.my = max(0, min(sh - h, self.my - dy))
        self._apply_margins()
        return True

    def on_release(self, _w, ev):
        if ev.button != 1 or not self.drag:
            return False
        moved = self.drag["moved"]
        self.drag = None
        if moved < 4:
            # delay so a double-click can cancel it
            GLib.timeout_add(260, self._single_click, time.time())
        else:
            self.save()
        return True

    def _single_click(self, t):
        if self.last_press <= t and time.time() - self.last_dbl > 0.7:
            self.toggle_chat()
        return False

    def on_key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.toggle_chat(False)
            return True
        return False

    def show_menu(self, ev):
        m = Gtk.Menu()

        def item(label, cb):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", lambda *_: cb())
            m.append(it)
        item("Cerrar chat" if self.revealer.get_reveal_child() else "Abrir chat", self.toggle_chat)
        item("Tamaño normal" if self.mini else "Hacer mini", self.toggle_mini)
        item("Nueva conversación", self.new_chat)

        sub = Gtk.Menu()
        group = []
        for name in ["auto"] + [a["name"] for a in self.cfg["accounts"]]:
            logged = name == "auto" or common.is_logged_in(next(a for a in self.cfg["accounts"] if a["name"] == name))
            r = Gtk.RadioMenuItem.new_with_label(group, name + ("" if logged else "  (sin login)"))
            group = r.get_group()
            r.set_active(self.cfg.get("chat_account", "auto") == name)
            r.set_sensitive(logged)
            r.connect("toggled", lambda w, n=name: w.get_active() and self.set_account(n))
            sub.append(r)
        acc = Gtk.MenuItem(label="Cuenta")
        acc.set_submenu(sub)
        m.append(acc)
        m.append(Gtk.SeparatorMenuItem())
        item("Adiós", self.quit)
        m.show_all()
        m.popup_at_pointer(ev)

    def set_account(self, name):
        self.cfg["chat_account"] = name
        with open(common.CONFIG_FILE, "w") as f:
            json.dump(self.cfg, f, indent=2, ensure_ascii=False)
        self.new_chat()
        self._update_title()

    def toggle_mini(self):
        self.mini = not self.mini
        if self.mini:
            self.toggle_chat(False)
        self.redraw()
        self.save()

    def toggle_chat(self, show=None):
        show = not self.revealer.get_reveal_child() if show is None else show
        if show and self.mini:
            self.mini = False
            self.redraw()
        if show:
            self._update_title()
            self.say.hide()
        if show:
            # grab the keyboard once so the entry gets focus, then let other windows take it back
            GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)
            GLib.timeout_add(400, lambda: self.revealer.get_reveal_child() and GtkLayerShell.set_keyboard_mode(
                self, GtkLayerShell.KeyboardMode.ON_DEMAND) and False)
        else:
            GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        if show:
            self.revealer.get_child().show_all()
            self.revealer.show()
            GLib.idle_add(lambda: self.revealer.set_reveal_child(True) and False)
            self.present()
            self.entry.grab_focus()
        else:
            self.revealer.set_reveal_child(False)
            GLib.timeout_add(220, self._collapse)

    def _collapse(self):
        if not self.revealer.get_reveal_child():
            self.revealer.hide()
            self.resize(1, 1)
        return False

    def save(self):
        self.state.update({"right": int(self.mx), "bottom": int(self.my), "mini": self.mini})
        common.save_state(self.state)

    # ------------------------------------------------------------ chat
    def _add_msg(self, who, text):
        lbl = Gtk.Label(xalign=0, wrap=True, selectable=True)
        lbl.set_line_wrap_mode(2)  # WORD_CHAR
        lbl.set_max_width_chars(44)
        lbl.set_markup(md_to_markup(text) if who != "user" else esc(text))
        lbl.get_style_context().add_class({"user": "msg-user", "bot": "msg-bot"}.get(who, "msg-err"))
        lbl.set_halign(Gtk.Align.END if who == "user" else Gtk.Align.START)
        lbl.set_can_focus(False)
        self.msgs.pack_start(lbl, False, False, 0)
        lbl.show()
        GLib.idle_add(self._scroll_bottom)
        return lbl

    def _scroll_bottom(self):
        adj = self.scroll.get_vadjustment()
        adj.set_value(adj.get_upper())
        return False

    def new_chat(self, *_):
        self.cancel()
        self.session_id = None
        for c in self.msgs.get_children():
            self.msgs.remove(c)
        self._add_msg("bot", "Conversación nueva ✦ ¿qué quieres saber?")

    def cancel(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except OSError:
                pass

    def on_send(self, *_):
        if self.busy:
            self.cancel()
            return
        text = self.entry.get_text().strip()
        if not text:
            return
        self.entry.set_text("")
        self.wake()
        self._add_msg("user", text)
        claude = common.find_claude()
        if not claude:
            self._add_msg("err", "No encuentro el CLI `claude`.")
            self.mood = "error"
            return
        if not self.account:
            self._update_title()
        if not self.account:
            self._add_msg("err", "No hay ninguna cuenta con sesión. En una terminal: `clawdito login Principal`")
            self.mood = "error"
            return
        self.busy = True
        self.mood = "think"
        self.send_btn.set_label("■")
        self.bot_label, self.bot_text = None, ""
        threading.Thread(target=self._run, args=(claude, text), daemon=True).start()

    def _run(self, claude, text):
        os.makedirs(WORKDIR, exist_ok=True)
        cmd = [claude, "-p", text,
               "--model", self.cfg.get("model", "haiku"),
               # no YOLO: only web lookups, no shell, no file access
               "--tools", "WebSearch,WebFetch",
               "--allowedTools", "WebSearch,WebFetch",
               # no CLAUDE.md, memory, skills, plugins, hooks or MCP: just a plain Haiku
               "--safe-mode",
               "--output-format", "stream-json", "--verbose", "--include-partial-messages",
               "--append-system-prompt", PERSONA]
        if self.session_id:
            cmd += ["--resume", self.session_id]
        env = common.clean_env(self.account["config_dir"])
        env.update(CLAUDE_CODE_DISABLE_CLAUDE_MDS="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1")
        err = None
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=WORKDIR, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                text=True, start_new_session=True)
            for line in self.proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                self._handle_event(ev)
            self.proc.wait()
            if self.proc.returncode not in (0, None) and not self.bot_text:
                err = (self.proc.stderr.read() or "").strip()[-400:] or f"exit {self.proc.returncode}"
                if self.proc.returncode < 0:
                    err = "(cancelado)"
        except Exception as e:
            err = str(e)
        GLib.idle_add(self._done, err)

    def _handle_event(self, ev):
        t = ev.get("type")
        if ev.get("session_id"):
            self.session_id = ev["session_id"]
        if t == "stream_event":
            e = ev.get("event", {})
            if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                GLib.idle_add(self._append, e["delta"]["text"])
            elif e.get("type") == "content_block_start" and e.get("content_block", {}).get("type") == "tool_use":
                GLib.idle_add(self._tool, e["content_block"].get("name", "?"))
        elif t == "result" and ev.get("is_error"):
            GLib.idle_add(self._append, "\n⚠ " + str(ev.get("result") or ev.get("subtype")))

    def _tool(self, name):
        self.mood = "think"
        if self.bot_text and not self.bot_text.endswith("\n"):
            self._append("\n")
        self._append(f"`⚙ {name}…`\n")
        return False

    def _append(self, chunk):
        self.mood = "talk"
        self.last_activity = time.time()
        self.bot_text += chunk
        if not self.bot_label:
            self.bot_label = self._add_msg("bot", self.bot_text)
        else:
            self.bot_label.set_markup(md_to_markup(self.bot_text))
            GLib.idle_add(self._scroll_bottom)
        return False

    def _done(self, err):
        self.busy = False
        self.proc = None
        self.send_btn.set_label("➤")
        self.last_activity = time.time()
        if err:
            self._add_msg("err", err)
            self.mood = "error"
        else:
            self.mood = "happy"
            if not self.revealer.get_reveal_child():
                self.speak("¡respuesta lista! ✦", 6)
        return False

    def quit(self, *_):
        self.cancel()
        self.save()
        Gtk.main_quit()


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    pet = Pet()
    # `clawdito toggle` sends SIGUSR1: handy for a Hyprland keybind
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1,
                         lambda: (pet.wake(), pet.toggle_chat(), True)[-1])
    Gtk.main()


if __name__ == "__main__":
    sys.exit(main())
