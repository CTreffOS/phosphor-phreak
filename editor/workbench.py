"""Timeline and maintenance panels for the GTK room editor."""

import copy
import http.client
import re
import struct
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from fleet import Fleet, TargetsChanged, reachable_targets, revision, validate_targets
from gi.repository import Adw, Gdk, GLib, Gtk
from maintenance import Maintenance
from plan import extend
from presets import PRESETS
from releases import Releases
from show import DEFAULT, DIRECTIONS, EFFECTS, image, preview_image
from simulation import SimulatedFleet
from stand_name import friendly_name, stand_label
from studio import confirmation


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
        self.label = Gtk.Label(xalign=0, hexpand=True)
        self.append(self.label)
        self.picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
        self.append(self.picker)
        self.white = Gtk.SpinButton.new_with_range(0, 255, 1)
        self.append(self.white)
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
        self.maintenance = None
        self.build_fleet(tabs)
        self.build_timeline(tabs)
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
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(page)
        tabs.append_page(scroll, Gtk.Label(label=name))
        tabs.get_page(scroll).set_property("tab-expand", True)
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
        track = self.room.track
        self.sequence = Gtk.DrawingArea(hexpand=True, content_height=50)
        self.sequence.set_draw_func(self.draw_sequence)
        click = Gtk.GestureClick()
        click.connect("pressed", self.select_segment)
        self.sequence.add_controller(click)
        self.sequence.set_cursor_from_name("pointer")
        strip = Gtk.Overlay(child=self.sequence)
        self.playhead = Gtk.DrawingArea(can_target=False, visible=False)
        self.playhead.set_draw_func(self.draw_playhead)
        strip.add_overlay(self.playhead)
        track.append(strip)
        self.length = Gtk.Label()
        track.append(self.length)
        self.build_presets(track)
        self.cue = combo([])
        self.cue.set_hexpand(True)
        self.cue.add_css_class("selected-cue")
        row = self.line(page, self.cue)
        self.add_menu = Gtk.MenuButton(icon_name="list-add-symbolic", tooltip_text="Add cue")
        popover = Gtk.Popover()
        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for effect in EFFECTS:
            self.room.button(options, effect, lambda _, e=effect: self.add(e))
        popover.set_child(options)
        self.add_menu.set_popover(popover)
        row.append(self.add_menu)
        self.order_buttons = []
        for icon, name, action in [
            ("go-previous", "Move cue earlier", lambda *_: self.reorder(-1)),
            ("go-next", "Move cue later", lambda *_: self.reorder(1)),
            ("user-trash", "Remove cue", self.remove),
        ]:
            self.order_buttons.append(self.room.icon_button(row, icon, name, action))
        self.effect = combo(EFFECTS)
        self.seconds = Gtk.SpinButton.new_with_range(0.1, 3600, 0.1)
        self.direction = combo(DIRECTIONS)
        self.width = Gtk.SpinButton.new_with_range(1, 100, 1)
        self.section(page, "Cue")
        self.field(page, "Effect", self.effect)
        self.field(page, "Duration (s)", self.seconds)
        self.motion = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(self.motion)
        self.field(self.motion, "Travel", self.direction)
        self.field(self.motion, "Pulse width (%)", self.width)
        self.section(page, "Colors")
        self.base, self.accent = CueColor(), CueColor()
        headers = self.line(page)
        headers.add_css_class("readout")
        headers.append(Gtk.Label(hexpand=True))
        for title, field in (("RGB", "picker"), ("White LED", "white"), ("RGBW hex", "hex")):
            label = Gtk.Label(label=title)
            headers.append(label)
            group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
            for widget in (label, getattr(self.base, field), getattr(self.accent, field)):
                group.add_widget(widget)
        page.append(self.base)
        page.append(self.accent)
        row = self.line(page)
        apply = self.room.button(row, "Apply cue", self.apply)
        apply.set_hexpand(True)
        apply.set_margin_top(6)
        apply.add_css_class("primary")
        self.effect.connect("changed", self.effect_controls)
        self.cue.connect("changed", self.edit)
        self.reset()

    def build_presets(self, track):
        self.preset_cues = None
        self.presets = Gtk.MenuButton(label="Presets", direction=Gtk.ArrowType.UP,
                                      valign=Gtk.Align.CENTER)
        track.append(self.presets)
        popup = Gtk.Popover(halign=Gtk.Align.END)
        self.presets.set_popover(popup)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        popup.set_child(panel)
        self.section(panel, "Timeline presets")
        self.loops = Gtk.ListBox(activate_on_single_click=False)
        self.loops.add_css_class("inventory")
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    propagate_natural_height=True, max_content_height=342)
        scroll.set_child(self.loops)
        panel.append(scroll)
        for name, cues in PRESETS.items():
            duration = sum(q["seconds"] for q in cues)
            strip = Gtk.DrawingArea(content_width=116, content_height=16)
            strip.set_draw_func(self.draw_preset, preview_image(cues), duration)
            row = Gtk.Box(spacing=12)
            row.append(strip)
            row.append(Gtk.Label(label=name, xalign=0, hexpand=True))
            row.append(Gtk.Label(label=f"{duration:g} s"))
            item = Gtk.ListBoxRow(child=row)
            item.cues = cues
            self.loops.append(item)
        actions = self.line(panel)
        self.append_preset = self.room.button(actions, "Append", lambda _: self.use_preset(False))
        self.append_preset.set_hexpand(True)
        self.room.button(actions, "Replace timeline", lambda _: self.use_preset(True)).add_css_class("primary")
        self.loops.connect("row-selected", self.preview_preset)
        popup.connect("map", lambda _: self.loops.select_row(self.loops.get_row_at_index(0)))
        popup.connect("unmap", self.end_preset)

    def draw_preset(self, _, cr, width, height, blob, duration):
        for x in range(width):
            ms = int((x + 0.5) * duration * 1000 / width)
            cr.set_source_rgb(*self.room.renderer.rgb(blob, 0.5, 0.5, ms, 100))
            cr.rectangle(x, 0, 1, height)
            cr.fill()

    def preview_preset(self, _, row):
        if row is None:
            return
        if self.preset_cues is None:
            self.previous_start = self.room.start
        self.preset_cues = row.cues
        self.room.blob = preview_image(self.preset_cues)
        if self.room.start is None:
            self.room.preview()
        else:
            self.room.start = time.monotonic()
        self.update_track()
        fits = len(self.room.cues) + len(self.preset_cues) <= 32
        self.append_preset.set_sensitive(fits)
        self.append_preset.set_tooltip_text(None if fits else "A timeline can hold 32 cues.")

    def end_preset(self, *_):
        if self.preset_cues is None:
            return
        self.preset_cues = None
        self.loops.unselect_all()
        if self.previous_start is None:
            if self.room.start is not None:
                self.room.preview()
        else:
            self.room.start = self.previous_start
        self.room.refresh_blob()
        self.update_track()

    def use_preset(self, replace):
        if not self.preset_cues or (not replace and len(self.room.cues) + len(self.preset_cues) > 32):
            return
        cues = copy.deepcopy(self.preset_cues)
        self.presets.popdown()
        self.end_preset()

        def apply():
            index = 0 if replace else len(self.room.cues)
            self.room.cues = self.room.cues[:index] + cues
            self.room.tabs.set_current_page(1)
            self.reset(index)
            if self.room.start is None:
                self.room.preview()
            self.room.start = time.monotonic() - sum(q["seconds"] for q in self.room.cues[:index])

        pending = self.cue_fields() != self.room.cues[self.cue.get_active()]
        if pending or (replace and self.room.cues != [DEFAULT]):
            dialog = confirmation(
                "Replace the current timeline?" if replace else "Append this preset?",
                "Unapplied cue edits will be lost." if pending else
                "The room and stand assignments will stay the same.",
                "Replace" if replace else "Append",
            )

            def response(_, choice):
                if choice == "accept":
                    apply()

            dialog.connect("response", response)
            dialog.present(self.room)
        else:
            apply()

    def update_track(self):
        cues = self.preset_cues or self.room.cues
        self.length.set_text(f"{sum(q['seconds'] for q in cues):g} s loop")
        self.sequence.queue_draw()

    @staticmethod
    def section(page, title):
        label = Gtk.Label(label=title, xalign=0, margin_top=8)
        label.add_css_class("section")
        page.append(label)

    def field(self, page, title, widget):
        self.line(page, Gtk.Label(label=title, xalign=0, hexpand=True), widget)
        widget.set_size_request(190, -1)
        widget.update_property([Gtk.AccessibleProperty.LABEL], [title])

    def draw_playhead(self, _, cr, width, height):
        if self.room.start is None:
            return
        duration = sum(q["seconds"] for q in (self.preset_cues or self.room.cues))
        x = (time.monotonic() - self.room.start) % duration / duration * width
        cr.set_source_rgb(0.012, 0.071, 0.008)
        cr.rectangle(x - 2, 0, 4, height)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.rectangle(x - 1, 0, 2, height)
        cr.fill()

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
                self.room.tabs.set_current_page(1)
                self.cue.set_active(i)
                break

    def reset(self, i=0):
        self.cue.remove_all()
        for j, q in enumerate(self.room.cues):
            self.cue.append_text(f"{j + 1}. {q['effect']} ({q['seconds']:g}s)")
        self.cue.set_active(i)
        self.update_track()
        self.room.refresh_blob()

    def draw_sequence(self, _, cr, width, height):
        cues = self.preset_cues or self.room.cues
        duration = sum(q["seconds"] for q in cues)
        x = 0
        for i, q in enumerate(cues):
            span = width * q["seconds"] / duration
            cr.set_source_rgb(
                *(
                    (0.72, 0.56, 0.75)
                    if i == (0 if self.preset_cues else self.cue.get_active())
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
            text = f"{i + 1:02}  {q['effect']}"
            if span > 135:
                text += f"  {q['seconds']:g}s"
            cr.show_text(text if span > 88 else f"{i + 1:02}")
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
        for button, enabled in zip(self.order_buttons, (i > 0, i < count - 1, count > 1)):
            button.set_sensitive(enabled)
        self.sequence.queue_draw()
        self.effect.set_active(EFFECTS.index(q["effect"]))
        self.direction.set_active(DIRECTIONS.index(q["direction"]))
        self.seconds.set_value(q["seconds"])
        self.width.set_value(q["width"])
        self.base.hex.set_text(q["base"])
        self.accent.hex.set_text(q["accent"])
        self.effect_controls()

    def cue_fields(self):
        i = self.cue.get_active()
        return {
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

    def apply(self, *_):
        i = self.cue.get_active()
        q = self.cue_fields()
        try:
            preview_image([q])
        except ValueError as e:
            self.room.message.set_text(str(e))
            return
        self.room.cues[i] = q
        self.reset(i)
        self.room.feedback(f"Applied changes to cue {i + 1}.")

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
        self.offline = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                               halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, vexpand=True)
        page.append(self.offline)
        self.offline.append(Gtk.Image(icon_name="network-wireless-symbolic", pixel_size=48))
        title = Gtk.Label(label="Connect stands")
        title.add_css_class("section")
        self.offline.append(title)
        self.offline.append(Gtk.Label(label="Join the maintenance WLAN first."))
        self.key_button = self.room.button(
            self.offline, "Open fleet key…", lambda _: self.action(self.keyfile)
        )
        self.key_button.add_css_class("primary")
        self.sim_button = self.room.button(
            self.offline, "Simulate 3 stands", lambda _: self.action(self.rehearse)
        )
        row = self.line(page)
        self.connected = row
        row.set_visible(False)
        self.fleet_heading = Gtk.Label(label="Stands", xalign=0, hexpand=True)
        self.fleet_heading.add_css_class("section")
        row.append(self.fleet_heading)
        self.change_key = self.room.icon_button(
            row, "document-open", "Open another fleet key", lambda _: self.action(self.keyfile)
        )
        self.change_key.set_visible(False)
        self.end_sim = self.room.button(row, "End simulation", lambda _: self.action(self.rehearse))
        self.end_sim.set_visible(False)
        self.fleet_hint = Gtk.Label(label="Listening for stands…", xalign=0, visible=False)
        page.append(self.fleet_hint)
        self.lights = Gtk.DrawingArea(hexpand=True, content_height=28)
        self.lights.set_draw_func(self.draw_lights)
        page.append(self.lights)
        self.lights.set_visible(False)
        self.operations = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.append(self.operations)
        self.operations.set_visible(False)
        page = self.operations
        self.devices = Gtk.ListBox(activate_on_single_click=False)
        self.devices.add_css_class("inventory")
        self.devices.update_property([Gtk.AccessibleProperty.LABEL], ["Stands"])
        self.devices.connect("row-selected", lambda *_: self.update_power())
        scroll = Gtk.ScrolledWindow(propagate_natural_height=True, max_content_height=180)
        scroll.set_child(self.devices)
        page.append(scroll)
        self.device_labels = {}
        row = self.line(page)
        self.room.button(row, "Assign to place", lambda _: self.action(self.assign)).set_hexpand(True)
        self.room.button(row, "Identify", lambda _: self.action(lambda: self.one("/identify")))
        self.power = self.room.button(
            row, "Take offline", lambda _: self.action(self.toggle_simulated)
        )
        self.power.set_visible(False)
        row = self.line(page, Gtk.Label(label="Test on stand", xalign=0, hexpand=True))
        self.room.icon_button(row, "media-playback-start", "Test on stand", lambda _: self.action(self.test))
        self.room.icon_button(row, "media-playback-stop", "End test", lambda _: self.action(lambda: self.one("/resume")))
        self.level = Gtk.SpinButton.new_with_range(1, 100, 1)
        self.level.set_value(25)
        row = self.line(page, Gtk.Label(label="Brightness (%)", xalign=0, hexpand=True), self.level)
        self.room.icon_button(row, "object-select", "Apply brightness", lambda _: self.action(self.brightness))
        row = self.line(page)
        row.set_margin_top(12)
        title = Gtk.Label(label="Show", xalign=0, hexpand=True)
        title.add_css_class("section")
        row.append(title)
        self.playback_status = Gtk.Label(xalign=1)
        self.playback_status.add_css_class("readout")
        row.append(self.playback_status)
        self.draft_status = Gtk.Label(xalign=0, wrap=True)
        page.append(self.draft_status)
        row = self.line(page)
        review = self.room.button(row, "Review release…", lambda _: self.action(lambda: self.release(False)))
        review.add_css_class("primary")
        review.set_hexpand(True)
        self.restore = self.room.icon_button(row, "edit-undo", "Restore previous release", lambda _: self.action(lambda: self.release(True)))
        self.summary = Gtk.Label(xalign=0, wrap=True, selectable=True)
        details = Gtk.Expander(label="Release details", margin_top=6)
        details.set_child(self.summary)
        page.append(details)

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
            self.room.feedback("Simulation ended. Your room plan is restored.")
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
            self.room.message.set_text("")
        enabled = bool(self.sim)
        self.clear_stands()
        self.offline.set_visible(not enabled)
        self.connected.set_visible(enabled)
        self.end_sim.set_visible(enabled)
        self.lights.set_visible(enabled)
        self.power.set_visible(enabled)
        self.operations.set_visible(enabled)
        self.fleet_heading.set_text("Simulation" if enabled else "Stands")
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

    def selected_mac(self):
        row = self.devices.get_selected_row()
        return row.mac if row else None

    def clear_stands(self):
        self.device_labels = {}
        while row := self.devices.get_row_at_index(0):
            self.devices.remove(row)

    def update_power(self):
        mac = self.selected_mac()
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

    def run(self, fn, finish=None, *, report=None):
        if self.busy or not self.net:
            raise ValueError("Open the fleet key first.")
        self.busy = True
        notify = report or self.notify

        def worker():
            try:
                result = fn()
            except TargetsChanged as error:
                changes = [f"{self.stand_label(m)} is now missing." for m in error.missing]
                changes += [f"{self.stand_label(m)} is now reachable." for m in error.returned]
                notify(" ".join([*changes, str(error)]))
            except (ValueError, OSError, http.client.HTTPException) as e:
                notify(f"Operation stopped: {e}")
            else:
                if finish:
                    GLib.idle_add(finish, result)
                else:
                    GLib.idle_add(self.room.feedback, "Device confirmed the operation.")
            finally:
                GLib.idle_add(setattr, self, "busy", False)

        threading.Thread(target=worker, daemon=True).start()

    def choose(self, title, callback, *, parent=None):
        d = Gtk.FileChooserNative.new(
            title, parent or self.room, Gtk.FileChooserAction.OPEN, "Open", "Cancel"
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
            if self.maintenance:
                self.maintenance.destroy()
                self.maintenance = None
            self.net = Fleet(key)
            self.offline.set_visible(False)
            self.connected.set_visible(True)
            self.releases = Releases(
                self.net, Path(GLib.get_user_data_dir()) / "phosphor-phreak"
            )
            self.change_key.set_visible(True)
            self.clear_stands()
            self.operations.set_visible(False)
            self.status()
            self.room.message.set_text("")

        self.choose("Open fleet key", open_key)

    def selected(self):
        mac = self.selected_mac()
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
        dialog = Adw.Dialog(title=title, follows_content_size=True)
        view = Adw.ToolbarView()
        view.add_css_class("release-review")
        dialog.set_child(view)
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        header.add_css_class("studio-header")
        heading = Gtk.Label(label=title)
        heading.add_css_class("wordmark")
        header.set_title_widget(heading)
        view.add_top_bar(header)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dialog.close())
        header.pack_start(cancel)
        confirm = Gtk.Button(label="Release", margin_start=16, margin_end=16, margin_bottom=16)
        confirm.add_css_class("suggested-action")
        view.add_bottom_bar(confirm)
        scroll = Gtk.ScrolledWindow(min_content_width=430, propagate_natural_height=True,
                                    max_content_height=300)
        details = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True)
        for side in ("top", "bottom", "start", "end"):
            getattr(details, "set_margin_" + side)(12)
        scroll.set_child(details)
        view.set_content(scroll)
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

        def respond(_):
            nonlocal approved
            current, lines = review()
            if current != approved:
                changes = [f"{self.stand_label(m)} is now missing." for m in sorted(approved - current)]
                changes += [f"{self.stand_label(m)} is now reachable." for m in sorted(current - approved)]
                details.set_text("\n".join(changes + ["Review the updated targets.", ""] + lines))
                approved = current
                return
            if confirm.get_sensitive():
                self.run(lambda: self.releases.publish(p, True, self.notify, approved=current),
                         self.room.feedback)
                dialog.close()

        def refresh_blocked_review():
            nonlocal approved
            if not confirm.get_sensitive():
                approved, lines = review()
                details.set_text("\n".join(lines))
            return True

        timer = GLib.timeout_add_seconds(1, refresh_blocked_review)
        dialog.connect("closed", lambda *_: GLib.source_remove(timer))
        confirm.connect("clicked", respond)
        dialog.present(self.room)

    def brightness(self):
        m = self.selected()
        b = self.level.get_value_as_int()
        v = revision(self.net)
        self.run(lambda: self.net.command(m, "/level", struct.pack("<QB", v, b)))

    def open_maintenance(self):
        if self.sim:
            raise ValueError("End simulation before opening Maintenance.")
        if not self.net:
            self.room.tabs.set_current_page(0)
            self.key_button.grab_focus()
            raise ValueError("Open your fleet key in Fleet to use Maintenance.")
        if not self.maintenance:
            self.maintenance = Maintenance(self)
        self.maintenance.refresh()
        self.maintenance.present()

    def stand_label(self, mac, version=None):
        if version is None and mac in self.device_labels:
            return self.device_labels[mac]
        if self.sim and mac in self.sim.stands:
            index = sorted(self.sim.stands).index(mac)
            return f"Stand {chr(65 + index)}"
        return stand_label(mac, version)

    def display_names(self, snapshot):
        names = {
            mac: self.stand_label(mac) if self.sim else friendly_name(mac, legacy=node.version == "0.3.1")
            for mac, node in snapshot.items()
        }
        counts = Counter(names.values())
        return {
            mac: name if counts[name] == 1 else self.stand_label(mac, snapshot[mac].version)
            for mac, name in names.items()
        }

    def status(self):
        if not self.net:
            return True
        snapshot = self.net.snapshot()
        if self.maintenance and self.maintenance.get_visible():
            self.maintenance.refresh()
        ids = sorted(snapshot)
        self.operations.set_visible(bool(ids or self.releases.entries))
        if not self.sim:
            self.fleet_hint.set_visible(not ids)
        labels = {mac: self.stand_label(mac, snapshot[mac].version) for mac in ids}
        if labels != self.device_labels:
            old = self.selected_mac()
            self.clear_stands()
            names = self.display_names(snapshot)
            for mac, label in labels.items():
                row = Gtk.ListBoxRow(tooltip_text=label)
                row.mac = mac
                row.state = Gtk.Image()
                row.place = Gtk.Label()
                box = Gtk.Box(spacing=10)
                box.append(row.state)
                box.append(Gtk.Label(label=names[mac], xalign=0, hexpand=True, wrap=True))
                box.append(row.place)
                row.set_child(box)
                self.devices.append(row)
            if ids:
                self.devices.select_row(self.devices.get_row_at_index(ids.index(old) if old in ids else 0))
            self.device_labels = labels
        assignments = {p["device"]: p["id"] for p in self.room.nodes if p.get("device")}
        for i, mac in enumerate(ids):
            row = self.devices.get_row_at_index(i)
            node = snapshot[mac]
            if not self.net.reachable(node):
                icon, state = "network-offline", "Offline"
            elif node.playing:
                icon, state = "media-playback-start", "Playing"
            else:
                icon, state = "media-playback-pause", "Idle"
            row.state.set_from_icon_name(icon + "-symbolic")
            row.state.set_tooltip_text(state)
            row.state.update_property([Gtk.AccessibleProperty.LABEL], [state])
            row.place.set_text(f"Place {assignments[mac]:02}" if mac in assignments else "Unassigned")
        rev, known, rows, playing = self.releases.playback(snapshot, time.monotonic())
        self.restore.set_visible(self.releases.can_restore)
        headline = "No release"
        if rev:
            if known:
                headline = f"{playing} of {len(rows)} playing"
            else:
                headline = f"{playing} playing"
        self.playback_status.set_text(headline)
        lines = [f"Release {rev}" if known else "Assigned total unknown."] if rev else []
        for place, mac, state, version in rows:
            prefix = f"Place {place:02} · " if place else ""
            lines.append(f"{prefix}{self.stand_label(mac)}: {state} {version}")
        try:
            draft = image(self.room.nodes, self.room.cues, rev)
        except ValueError as error:
            self.draft_status.set_text(str(error))
        else:
            if known:
                project = known["project"]
                released_places = [p["id"] for p in project["nodes"] if p["active"]]
                draft_places = [p["id"] for p in self.room.nodes if p["active"]]
                matches = (released_places == draft_places and
                           draft == image(project["nodes"], project["cues"], rev))
                self.draft_status.set_text("Up to date" if matches else "Unreleased changes")
            else:
                self.draft_status.set_text("")
        self.draft_status.set_visible(bool(self.draft_status.get_text()))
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
