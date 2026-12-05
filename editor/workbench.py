"""Timeline and maintenance panels for the GTK room editor."""

import copy
import http.client
import re
import struct
import tempfile
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from fleet import Fleet, TargetsChanged, reachable_targets, revision, validate_targets
from gi.repository import Gdk, GLib, Gtk
from plan import extend
from releases import Releases
from show import DEFAULT, DIRECTIONS, EFFECTS, image, preview_image
from simulation import SimulatedFleet
from stand_name import stand_label


def combo(values):
    widget = Gtk.ComboBoxText()
    for value in values:
        widget.append_text(value)
    widget.set_active(0)
    return widget


class CueColor(Gtk.Box):
    """Edit a strip color without treating its white emitter as opacity."""

    def __init__(self):
        super().__init__(spacing=8)
        self.label = Gtk.Label(xalign=0, width_chars=12)
        self.append(self.label)
        self.picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
        self.append(self.picker)
        self.append(Gtk.Label(label="White LED"))
        self.white = Gtk.SpinButton.new_with_range(0, 255, 1)
        self.append(self.white)
        self.append(Gtk.Label(label="RGBW hex"))
        self.hex = Gtk.Entry(max_length=8, width_chars=8, max_width_chars=8)
        self.append(self.hex)
        self.syncing = False
        self.hex.connect("changed", self.read_hex)
        self.picker.connect("notify::rgba", self.write_hex)
        self.white.connect("value-changed", self.write_hex)

    def set_role(self, role):
        self.label.set_text(role)
        for widget, text in ((self.picker, role + " RGB"), (self.white, role + " white LED"),
                             (self.hex, role + " RGBW hex")):
            widget.update_property([Gtk.AccessibleProperty.LABEL], [text])
        self.picker.get_dialog().set_title("Choose " + role.lower())

    def read_hex(self, *_):
        text = self.hex.get_text()
        if self.syncing or not re.fullmatch("[0-9a-fA-F]{8}", text):
            return
        red, green, blue, white = bytes.fromhex(text)
        color = Gdk.RGBA()
        color.red, color.green, color.blue, color.alpha = red / 255, green / 255, blue / 255, 1
        self.syncing = True
        self.picker.set_rgba(color)
        self.white.set_value(white)
        self.syncing = False

    def write_hex(self, *_):
        if self.syncing:
            return
        color = self.picker.get_rgba()
        channels = [round(v * 255) for v in (color.red, color.green, color.blue)]
        self.syncing = True
        self.hex.set_text(bytes([*channels, self.white.get_value_as_int()]).hex())
        self.syncing = False


class Workbench:
    def __init__(self, room, tabs):
        self.room = room
        self.busy = False
        self.net = None
        self.sim = None
        self.build_timeline(tabs)
        self.build_fleet(tabs)
        self.tick = GLib.timeout_add_seconds(1, self.status)
        room.connect("close-request", self.close)

    def close(self, *_):
        if self.busy:
            self.room.message.set_text(
                "Wait for the fleet operation to finish before closing."
            )
            return True
        if self.room.start is not None:
            self.room.preview()
        GLib.source_remove(self.tick)
        if self.net:
            self.net.close()
        if self.sim:
            GLib.source_remove(self.sim_tick)
            self.sim_dir.cleanup()
        return False

    @staticmethod
    def page(tabs, name):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("top", "bottom", "start", "end"):
            getattr(page, "set_margin_" + side)(12)
        tabs.append_page(page, Gtk.Label(label=name))
        return page

    @staticmethod
    def line(page, *items):
        row = Gtk.Box(spacing=8)
        for item in items:
            row.append(Gtk.Label(label=item) if isinstance(item, str) else item)
        page.append(row)
        return row

    def build_timeline(self, tabs):
        page = self.page(tabs, "Timeline")
        track = Gtk.Box(spacing=10)
        track.add_css_class("track")
        page.append(track)
        label = Gtk.Label(label="Cue sequence")
        label.add_css_class("track-title")
        track.append(label)
        self.sequence = Gtk.DrawingArea(hexpand=True, content_height=36)
        self.sequence.set_draw_func(self.draw_sequence)
        click = Gtk.GestureClick()
        click.connect("pressed", self.select_segment)
        self.sequence.add_controller(click)
        self.sequence.set_cursor_from_name("pointer")
        track.append(self.sequence)
        self.length = Gtk.Label()
        track.append(self.length)
        self.cue = combo([])
        row = self.line(page, "Cue", self.cue)
        self.add_menu = Gtk.MenuButton(label="Add cue")
        popover = Gtk.Popover()
        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for effect in EFFECTS:
            self.room.button(options, effect, lambda _, e=effect: self.add(e))
        popover.set_child(options)
        self.add_menu.set_popover(popover)
        row.append(self.add_menu)
        self.order_buttons = []
        for name, action in [
            ("Remove", self.remove),
            ("Earlier", lambda *_: self.reorder(-1)),
            ("Later", lambda *_: self.reorder(1)),
        ]:
            self.order_buttons.append(self.room.button(row, name, action))
        self.effect = combo(EFFECTS)
        self.seconds = Gtk.SpinButton.new_with_range(0.1, 3600, 0.1)
        self.direction = combo(DIRECTIONS)
        self.width = Gtk.SpinButton.new_with_range(1, 100, 1)
        self.line(page, "Effect", self.effect, "Duration (s)", self.seconds)
        self.motion = self.line(page, "Travel", self.direction, "Pulse width (%)", self.width)
        self.base, self.accent = CueColor(), CueColor()
        page.append(self.base)
        page.append(self.accent)
        row = self.line(page)
        self.room.button(row, "Apply cue", self.apply).add_css_class("primary")
        self.effect.connect("changed", self.effect_controls)
        self.cue.connect("changed", self.edit)
        self.reset()

    def effect_controls(self, *_):
        effect = self.effect.get_active_text()
        self.motion.set_visible(effect == "Pulse")
        self.accent.set_visible(effect != "Solid")
        self.base.set_role({"Solid": "Color", "Fade": "Start color", "Pulse": "Base color"}[effect])
        self.accent.set_role("End color" if effect == "Fade" else "Pulse color")

    def select_segment(self, gesture, count, x, y):
        total = sum(q["seconds"] for q in self.room.cues)
        clicked = total * x / max(1, self.sequence.get_width())
        end = 0
        for i, cue in enumerate(self.room.cues):
            end += cue["seconds"]
            if clicked < end:
                self.cue.set_active(i)
                break

    def reset(self, i=0):
        self.cue.remove_all()
        for j, q in enumerate(self.room.cues):
            self.cue.append_text(f"{j + 1}. {q['effect']} ({q['seconds']:g}s)")
        self.cue.set_active(i)
        self.length.set_text(f"{sum(q['seconds'] for q in self.room.cues):g} s loop")
        self.room.refresh_blob()

    def draw_sequence(self, _, cr, width, height):
        cues = self.room.cues
        duration = sum(q["seconds"] for q in cues)
        x = 0
        for i, q in enumerate(cues):
            span = width * q["seconds"] / duration
            cr.set_source_rgb(
                *(
                    (0.72, 0.56, 0.75)
                    if i == self.cue.get_active()
                    else (0.46, 0.71, 0.29)
                )
            )
            cr.rectangle(x, 3, max(1, span - 2), height - 12)
            cr.fill()
            cr.save()
            cr.rectangle(x, 3, max(0, span - 2), height - 6)
            cr.clip()
            cr.set_source_rgb(0.012, 0.071, 0.008)
            cr.select_font_face("Hack")
            cr.set_font_size(12)
            cr.move_to(x + 8, height / 2)
            cr.show_text(f"{i + 1:02}  {q['effect']}")
            # Show the cue as seen by a stand at the center of the room.
            blob = preview_image([q])
            samples = max(1, min(64, int(span)))
            for step in range(samples):
                ms = int(q["seconds"] * 1000 * (step + 0.5) / samples)
                cr.set_source_rgb(*self.room.renderer.rgb(blob, 0.5, 0.5, ms, 100))
                cr.rectangle(x + span * step / samples, height - 8, span / samples + 1, 5)
                cr.fill()
            cr.restore()
            x += span

    def edit(self, *_):
        i = self.cue.get_active()
        if i < 0:
            return
        q = self.room.cues[i]
        count = len(self.room.cues)
        self.add_menu.set_sensitive(count < 32)
        for button, enabled in zip(self.order_buttons, (count > 1, i > 0, i < count - 1)):
            button.set_sensitive(enabled)
        self.sequence.queue_draw()
        self.effect.set_active(EFFECTS.index(q["effect"]))
        self.direction.set_active(DIRECTIONS.index(q["direction"]))
        self.seconds.set_value(q["seconds"])
        self.width.set_value(q["width"])
        self.base.hex.set_text(q["base"])
        self.accent.hex.set_text(q["accent"])
        self.effect_controls()

    def apply(self, *_):
        i = self.cue.get_active()
        q = {
            "effect": self.effect.get_active_text(),
            "direction": self.direction.get_active_text(),
            "seconds": self.seconds.get_value(),
            "width": self.width.get_value_as_int(),
            "base": self.base.hex.get_text(),
            "accent": (
                self.accent.hex.get_text()
                if self.accent.get_visible()
                else self.room.cues[i]["accent"]
            ),
        }
        try:
            preview_image([q])
        except ValueError as e:
            self.room.message.set_text(str(e))
            return
        self.room.cues[i] = q
        self.reset(i)
        self.room.message.set_text(f"Applied changes to cue {i + 1}.")

    def add(self, effect):
        self.add_menu.popdown()
        if len(self.room.cues) < 32:
            i = self.cue.get_active() + 1
            self.room.cues.insert(i, dict(DEFAULT, effect=effect))
            self.reset(i)

    def remove(self, *_):
        if len(self.room.cues) > 1:
            i = self.cue.get_active()
            self.room.cues.pop(i)
            self.reset(min(i, len(self.room.cues) - 1))

    def reorder(self, delta):
        i = self.cue.get_active()
        j = i + delta
        if 0 <= j < len(self.room.cues):
            c = self.room.cues
            c[i], c[j] = c[j], c[i]
            self.reset(j)

    def build_fleet(self, tabs):
        page = self.page(tabs, "Fleet")
        self.fleet_heading = Gtk.Label(label="Connect your fleet", xalign=0)
        self.fleet_heading.add_css_class("section")
        page.append(self.fleet_heading)
        self.fleet_hint = Gtk.Label(
            label="Join the maintenance WLAN, then open the key for your stands.",
            xalign=0,
            wrap=True,
        )
        page.append(self.fleet_hint)
        row = self.line(page)
        self.key_button = self.room.button(
            row, "Open fleet key…", lambda _: self.action(self.keyfile)
        )
        self.key_button.add_css_class("primary")
        self.sim_button = self.room.button(
            row, "Simulate 3 stands", lambda _: self.action(self.rehearse)
        )
        self.lights = Gtk.DrawingArea(hexpand=True, content_height=28)
        self.lights.set_draw_func(self.draw_lights)
        row.append(self.lights)
        self.lights.set_visible(False)
        self.operations = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(self.operations)
        self.operations.set_visible(False)
        page = self.operations
        self.devices = Gtk.ComboBoxText()
        self.device_labels = {}
        row = self.line(page, "Stand", self.devices)
        for text, fn in [
            ("Assign to place", self.assign),
            ("Identify", lambda: self.one("/identify")),
        ]:
            self.room.button(row, text, lambda _, f=fn: self.action(f))
        self.power = self.room.button(
            row, "Take offline", lambda _: self.action(self.toggle_simulated)
        )
        self.power.set_visible(False)
        self.devices.connect("changed", lambda *_: self.update_power())
        row = self.line(page)
        for text, fn in [
            ("Test on device", self.test),
            ("End test", lambda: self.one("/resume")),
        ]:
            self.room.button(row, text, lambda _, f=fn: self.action(f))
        self.room.button(row, "Review release…", lambda _: self.action(lambda: self.release(False)))
        self.restore = self.room.button(row, "Restore previous…", lambda _: self.action(lambda: self.release(True)))
        self.restore_hint = Gtk.Label(xalign=0, wrap=True)
        page.append(self.restore_hint)
        self.level = Gtk.SpinButton.new_with_range(1, 100, 1)
        self.level.set_value(25)
        row = self.line(page, "Brightness %", self.level)
        self.room.button(
            row, "Apply brightness", lambda _: self.action(self.brightness)
        )
        self.ota_test = self.room.button(
            row, "Test firmware…", lambda _: self.action(lambda: self.firmware(False))
        )
        self.ota_batch = self.room.button(
            row,
            "Roll out firmware…",
            lambda _: self.action(lambda: self.firmware(True)),
        )
        self.playback_status = Gtk.Label(xalign=0, wrap=True)
        self.draft_status = Gtk.Label(xalign=0, wrap=True)
        page.append(self.playback_status)
        page.append(self.draft_status)
        self.summary = Gtk.Label(xalign=0, wrap=True, selectable=True)
        scroll = Gtk.ScrolledWindow(min_content_height=85)
        scroll.set_child(self.summary)
        page.append(scroll)
        self.summary.set_text(
            "Open your fleet key to discover stands on the maintenance WLAN."
        )

    def rehearse(self):
        if self.sim:
            GLib.source_remove(self.sim_tick)
            self.sim_dir.cleanup()
            self.sim = None
            self.net = None
            (
                self.room.nodes,
                self.room.selected,
                self.room.cues,
                reference,
                brightness,
            ) = self.before_sim
            self.room.reference.set_text(reference)
            self.level.set_value(brightness)
            self.room.message.set_text("Simulation ended. Your room plan is restored.")
        else:
            self.before_sim = (
                self.room.nodes,
                self.room.selected,
                self.room.cues,
                self.room.reference.get_text(),
                self.level.get_value(),
            )
            self.room.nodes = []
            extend(self.room.nodes, 3)
            self.room.selected = 0
            self.room.cues = copy.deepcopy(self.room.cues)
            self.sim_dir = tempfile.TemporaryDirectory()
            self.sim = self.net = SimulatedFleet()
            self.releases = Releases(self.net, Path(self.sim_dir.name))
            self.sim_tick = GLib.timeout_add(50, self.sim_frame)
            self.room.message.set_text(
                "Practice plan • Assign a virtual stand to each place, then release the show."
            )
        enabled = bool(self.sim)
        self.device_labels = {}
        self.devices.remove_all()
        self.key_button.set_visible(not enabled)
        self.sim_button.set_label("End simulation" if enabled else "Simulate 3 stands")
        self.ota_test.set_visible(not enabled)
        self.ota_batch.set_visible(not enabled)
        self.lights.set_visible(enabled)
        self.power.set_visible(enabled)
        self.operations.set_visible(enabled)
        self.fleet_heading.set_text(
            "Simulated fleet" if enabled else "Connect your fleet"
        )
        self.fleet_hint.set_text(
            "Live simulated output. Identify a stand to see it blink."
            if enabled
            else "Join the maintenance WLAN, then open the key for your stands."
        )
        self.room.sync()
        self.reset()
        self.status()

    def sim_frame(self):
        self.lights.queue_draw()
        self.room.canvas.queue_draw()
        return True

    def draw_lights(self, _, cr, width, height):
        if not self.sim:
            return
        cr.set_source_rgb(0.012, 0.071, 0.008)
        cr.paint()
        cr.select_font_face("Hack")
        cr.set_font_size(13)
        for i, mac in enumerate(self.sim.stands):
            x = i * width / 3 + 18
            cr.set_source_rgb(*self.sim.light(mac, self.room.renderer))
            cr.arc(x, height / 2, 9, 0, 6.284)
            cr.fill()
            cr.set_source_rgb(0.875, 0.933, 0.835)
            cr.move_to(x + 15, height / 2 + 5)
            cr.show_text(f"Stand {chr(65 + i)}")

    def toggle_simulated(self):
        self.sim.toggle(self.selected())
        self.update_power()
        self.status()

    def update_power(self):
        mac = self.devices.get_active_id()
        if self.sim and mac:
            self.power.set_label(
                "Take offline" if self.sim.stands[mac].online else "Bring online"
            )

    def action(self, fn):
        if self.busy:
            self.room.message.set_text("A fleet operation is already running.")
            return
        try:
            fn()
        except (ValueError, OSError) as e:
            self.room.message.set_text(str(e))

    def notify(self, text):
        GLib.idle_add(self.room.message.set_text, text)

    def run(self, fn, finish=None):
        if self.busy or not self.net:
            raise ValueError("Open the fleet key first.")
        self.busy = True

        def worker():
            try:
                result = fn()
            except TargetsChanged as error:
                changes = [f"{self.stand_label(m)} is now missing." for m in error.missing]
                changes += [f"{self.stand_label(m)} is now reachable." for m in error.returned]
                self.notify(" ".join([*changes, str(error)]))
            except (ValueError, OSError, http.client.HTTPException) as e:
                self.notify(f"Operation stopped: {e}")
            else:
                if finish:
                    GLib.idle_add(finish, result)
                else:
                    self.notify("Device confirmed the operation.")
            finally:
                GLib.idle_add(setattr, self, "busy", False)

        threading.Thread(target=worker, daemon=True).start()

    def choose(self, title, callback):
        d = Gtk.FileChooserNative.new(
            title, self.room, Gtk.FileChooserAction.OPEN, "Open", "Cancel"
        )

        def response(d, r):
            if r == Gtk.ResponseType.ACCEPT:
                self.action(lambda: callback(Path(d.get_file().get_path())))
            d.destroy()

        d.connect("response", response)
        d.show()

    def keyfile(self):
        def open_key(path):
            key = bytes.fromhex(path.read_text().strip())
            if len(key) != 32:
                raise ValueError("Expected a 32-byte fleet key.")
            if self.net:
                self.net.close()
            self.net = Fleet(key)
            self.sim_button.set_visible(False)
            self.releases = Releases(
                self.net, Path(GLib.get_user_data_dir()) / "phosphor-phreak"
            )
            self.fleet_heading.set_text("Fleet discovery")
            self.fleet_hint.set_text("Listening for stands on the maintenance WLAN.")
            self.device_labels = {}
            self.devices.remove_all()
            self.operations.set_visible(False)
            self.status()
            self.room.message.set_text("Listening for authenticated stands.")

        self.choose("Open fleet key", open_key)

    def selected(self):
        mac = self.devices.get_active_id()
        if not self.net or not mac:
            raise ValueError("Select a discovered stand first.")
        return mac

    def assign(self):
        mac = self.selected()
        for n in self.room.nodes:
            if n.get("device") == mac:
                n.pop("device")
        self.room.nodes[self.room.selected]["device"] = mac
        self.status()

    def one(self, path):
        m = self.selected()
        self.run(lambda: self.net.command(m, path))

    def project(self):
        return copy.deepcopy({"nodes": self.room.nodes, "cues": self.room.cues})

    def test(self):
        m = self.selected()
        p = self.project()
        n = dict(p["nodes"][self.room.selected], device=m, active=True)
        blob = image([n], p["cues"], revision(self.net))

        def work():
            self.net.command(m, "/stage", blob)
            self.net.command(m, "/test", blob[4:12])

        self.run(work)

    def release(self, previous):
        if not self.net:
            raise ValueError("Open the fleet key first.")
        p = self.releases.previous() if previous else self.project()
        title = "Restore previous release" if previous else "Review release"
        dialog = Gtk.Dialog(title=title, transient_for=self.room, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        confirm = dialog.add_button("Release", Gtk.ResponseType.ACCEPT)
        area = dialog.get_content_area()
        scroll = Gtk.ScrolledWindow(min_content_width=390, max_content_height=350,
                                    propagate_natural_height=True)
        details = Gtk.Label(xalign=0, wrap=True, selectable=True)
        for side in ("top", "bottom", "start", "end"):
            getattr(details, "set_margin_" + side)(12)
        scroll.set_child(details)
        area.append(scroll)
        included = [place for place in p["nodes"] if place["active"]]

        def review():
            snapshot = self.net.snapshot()
            assigned = [place.get("device") for place in included]
            targets = set(reachable_targets(assigned, snapshot, self.net.reachable))
            lines = []
            if previous:
                lines.append("Restore uses the previous assignments and keeps your draft.")
            for place in included:
                mac = place.get("device")
                if not mac:
                    name, state = "Not assigned", "Assign a stand or exclude this place"
                else:
                    name = self.stand_label(mac)
                    if mac in targets:
                        state = "Reachable"
                    else:
                        state = "Missing"
                lines.append(f"Place {place['id']:02} · {name}: {state}")
            try:
                image(p["nodes"], p["cues"], 1)
                validate_targets(assigned, targets, snapshot, True)
            except ValueError as error:
                lines.append(str(error))
                confirm.set_sensitive(False)
            else:
                confirm.set_sensitive(True)
                if len(targets) < len(included):
                    lines.append("Missing stands can receive this release from a peer later.")
            verb = "Restore" if previous else "Release"
            confirm.set_label(f"{verb} to {len(targets)} of {len(included)} stands")
            return targets, lines

        approved, lines = review()
        details.set_text("\n".join(lines))

        def respond(_, response):
            nonlocal approved
            if response == Gtk.ResponseType.ACCEPT:
                current, lines = review()
                if current != approved:
                    changes = [f"{self.stand_label(m)} is now missing." for m in sorted(approved - current)]
                    changes += [f"{self.stand_label(m)} is now reachable." for m in sorted(current - approved)]
                    details.set_text("\n".join(changes + ["Review the updated targets.", ""] + lines))
                    approved = current
                    return
                self.run(lambda: self.releases.publish(p, True, self.notify, approved=current),
                         self.room.message.set_text)
            dialog.destroy()

        def refresh_blocked_review():
            nonlocal approved
            if not confirm.get_sensitive():
                approved, lines = review()
                details.set_text("\n".join(lines))
            return True

        timer = GLib.timeout_add_seconds(1, refresh_blocked_review)
        dialog.connect("unmap", lambda *_: GLib.source_remove(timer))
        dialog.connect("response", respond)
        dialog.present()

    def brightness(self):
        m = self.selected()
        b = self.level.get_value_as_int()
        v = revision(self.net)
        self.run(lambda: self.net.command(m, "/level", struct.pack("<QB", v, b)))

    def firmware(self, batch):
        if not self.net:
            raise ValueError("Open the fleet key first.")

        def upload(path):
            blob = path.read_bytes()
            device = None if batch else self.selected()
            places = copy.deepcopy(self.room.nodes)
            self.run(
                lambda: self.net.install_firmware(
                    blob, test_device=device, places=places, progress=self.notify
                ),
                self.room.message.set_text,
            )

        self.choose("Open OTA application image", upload)

    def stand_label(self, mac, version=None):
        if version is None and mac in self.device_labels:
            return self.device_labels[mac]
        if self.sim and mac in self.sim.stands:
            index = sorted(self.sim.stands).index(mac)
            return f"Stand {chr(65 + index)}"
        return stand_label(mac, version)

    def status(self):
        if not self.net:
            return True
        snapshot = self.net.snapshot()
        ids = sorted(snapshot)
        self.operations.set_visible(bool(ids or self.releases.entries))
        if ids and not self.sim:
            self.fleet_heading.set_text("Fleet control")
            self.fleet_hint.set_text(
                "Select a stand to identify it or assign it to a place on the map."
            )
        labels = {mac: self.stand_label(mac, snapshot[mac].version) for mac in ids}
        if labels != self.device_labels:
            old = self.devices.get_active_id()
            self.devices.remove_all()
            for mac, label in labels.items():
                self.devices.append(mac, label)
            self.devices.set_active(
                ids.index(old) if old in ids else (0 if ids else -1)
            )
            self.device_labels = labels
        rev, known, rows, playing = self.releases.playback(snapshot, time.monotonic())
        self.restore.set_sensitive(self.releases.can_restore)
        self.restore_hint.set_text("No previous release saved on this computer.")
        self.restore_hint.set_visible(not self.restore.get_sensitive())
        headline = "Playback: no release reported or saved."
        if rev:
            if known:
                headline = f"Playback: {playing} of {len(rows)} stands report playing release {rev}."
            else:
                headline = f"Playback: {playing} stands report playing. Total assigned unknown."
        self.playback_status.set_text(headline)
        lines = []
        for place, mac, state, version in rows:
            prefix = f"Place {place:02} · " if place else ""
            lines.append(f"{prefix}{self.stand_label(mac)}: {state}   {version}")
        try:
            draft = image(self.room.nodes, self.room.cues, rev)
        except ValueError as error:
            self.draft_status.set_text(f"Draft: {error}")
        else:
            if known:
                project = known["project"]
                released_places = [p["id"] for p in project["nodes"] if p["active"]]
                draft_places = [p["id"] for p in self.room.nodes if p["active"]]
                matches = (released_places == draft_places and
                           draft == image(project["nodes"], project["cues"], rev))
                self.draft_status.set_text("Draft matches release." if matches else "Draft has unreleased changes.")
            else:
                self.draft_status.set_text("Draft: review assignments before release.")
        if not known or not rev or known["project"]["nodes"] != self.room.nodes:
            for place in self.room.nodes:
                if place["active"]:
                    mac = place.get("device")
                    name = self.stand_label(mac) if mac else "Not assigned"
                    lines.append(f"Draft place {place['id']:02}: {name}")
        last = self.releases.last_delivery
        if last and last.get("delivery"):
            lines.append(f"Delivery of release {last['revision']}:")
            lines.extend(f"{self.stand_label(mac)}: {state}" for mac, state in last["delivery"].items())
        self.summary.set_text("\n".join(lines))
        return True
