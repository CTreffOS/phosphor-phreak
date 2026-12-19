#!/usr/bin/env python3
import ctypes
import json
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk
from plan import MAX_PLACES, extend
from room_map import RoomMap
from show import DEFAULT, Renderer, document, preview_image
from studio import window_content
from workbench import Workbench


class Room(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Phosphor Phreak")
        self.set_default_size(1120, 800)
        self.nodes = []
        extend(self.nodes, 1)
        self.cues = [DEFAULT.copy()]
        self.renderer = Renderer()
        self.selected = 0
        self.start = None
        self.drag_origin = None
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = window_content(self, root)
        menu = Gio.Menu()
        for name, label, callback in (
            ("open", "Open plan…", lambda *_: self.file(False)),
            ("save", "Save plan…", lambda *_: self.file(True)),
            ("maintenance", "Maintenance…", lambda *_: self.tools.action(self.tools.open_maintenance)),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            menu.append(label, "win." + name)
        app.set_accels_for_action("win.open", ["<Control>o"])
        app.set_accels_for_action("win.save", ["<Control>s"])
        main_menu = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Main menu", menu_model=menu)
        head.pack_end(main_menu)
        workspace = Gtk.Box(spacing=14, vexpand=True)
        workspace.add_css_class("studio")
        workspace.add_css_class("workspace")
        self.toasts = Adw.ToastOverlay(child=workspace, vexpand=True)
        self.toast = None
        root.append(self.toasts)
        room = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
        workspace.append(room)
        controls = Gtk.Box(spacing=10)
        controls.add_css_class("sectionbar")
        room.append(controls)
        heading = Gtk.Label(label="Room map", xalign=0)
        heading.add_css_class("section")
        controls.append(heading)
        self.count = Gtk.Label(xalign=0, hexpand=True)
        self.count.add_css_class("readout")
        controls.append(self.count)
        resize = Gtk.MenuButton(icon_name="list-add-symbolic", tooltip_text="Add places")
        controls.append(resize)
        self.resize_pop = Gtk.Popover()
        resize.set_popover(self.resize_pop)
        sizes = Gtk.Box(spacing=8)
        self.resize_pop.set_child(sizes)
        sizes.append(Gtk.Label(label="Total places"))
        self.size = Gtk.SpinButton.new_with_range(1, MAX_PLACES, 1)
        self.size.set_value(1)
        sizes.append(self.size)
        self.button(sizes, "Set plan size", self.grow)
        self.canvas = Gtk.DrawingArea(hexpand=True, vexpand=True)
        self.canvas.set_content_height(160)
        self.canvas.set_draw_func(self.draw)
        map_layer = Gtk.Overlay()
        map_layer.set_child(self.canvas)
        room.append(map_layer)
        self.reference = Gtk.Entry(
            max_length=40, placeholder_text="e.g. Stage or main entrance"
        )
        marker = Gtk.MenuButton(
            label="↑ Set room reference",
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.START,
        )
        marker.add_css_class("room-reference")
        marker.set_tooltip_text("Name the landmark at the top edge of this room map")
        pop = Gtk.Popover()
        fields = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        fields.append(Gtk.Label(label="Top edge faces", xalign=0))
        fields.append(self.reference)
        pop.set_child(fields)
        marker.set_popover(pop)
        map_layer.add_overlay(marker)
        self.reference.connect(
            "changed",
            lambda entry: marker.set_label(
                "↑ " + (entry.get_text().strip() or "Set room reference")
            ),
        )
        self.reference.connect("activate", lambda *_: pop.popdown())
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.pick)
        drag.connect("drag-update", self.move)
        self.canvas.add_controller(drag)
        row = Gtk.Box(spacing=8)
        room.append(row)
        row.append(Gtk.Label(label="Place"))
        self.place = Gtk.SpinButton.new_with_range(1, MAX_PLACES, 1)
        self.place.connect("value-changed", self.select)
        row.append(self.place)
        self.active = Gtk.CheckButton(label="In this show")
        self.active.connect("toggled", self.toggle)
        row.append(self.active)
        self.track = Gtk.Box(spacing=14)
        self.track.add_css_class("studio")
        self.track.add_css_class("track")
        root.append(self.track)
        self.play = self.icon_button(self.track, "media-playback-start", "Preview timeline", self.preview)
        self.play.set_valign(Gtk.Align.CENTER)
        self.play.add_css_class("primary")
        self.message = Gtk.Label(xalign=0, wrap=True)
        self.message.add_css_class("status")
        self.tabs = Gtk.Notebook(hexpand=False)
        workspace.append(self.tabs)
        self.tools = Workbench(self, self.tabs)
        root.append(self.message)
        self.canvas.set_tooltip_text("Drag a numbered light to move it.")
        self.message.set_visible(False)
        self.message.connect("notify::label", lambda label, _: label.set_visible(bool(label.get_text())))
        self.sync()

    def feedback(self, text):
        self.message.set_text("")
        if self.toast is not None:
            self.toast.dismiss()
        self.toast = Adw.Toast(title=text, use_markup=False)
        self.toasts.add_toast(self.toast)

    def button(self, box, text, callback):
        button = Gtk.Button(label=text)
        button.connect("clicked", callback)
        box.append(button)
        return button

    @staticmethod
    def set_icon(button, icon, text):
        button.set_icon_name(icon + "-symbolic")
        button.set_tooltip_text(text)
        button.update_property([Gtk.AccessibleProperty.LABEL], [text])

    def icon_button(self, box, icon, text, callback):
        button = self.button(box, text, callback)
        self.set_icon(button, icon, text)
        return button

    def sync(self):
        self.size.set_range(len(self.nodes), MAX_PLACES)
        self.size.set_value(len(self.nodes))
        self.place.set_range(1, len(self.nodes))
        self.place.set_value(self.selected + 1)
        self.active.set_active(self.nodes[self.selected]["active"])
        self.count.set_text(
            f"{sum(n['active'] for n in self.nodes)} of {len(self.nodes)} active"
        )
        self.canvas.queue_draw()

    def grow(self, *_):
        extend(self.nodes, self.size.get_value_as_int() - len(self.nodes))
        self.sync()
        self.resize_pop.popdown()

    def select(self, *_):
        self.selected = self.place.get_value_as_int() - 1
        self.active.set_active(self.nodes[self.selected]["active"])
        self.canvas.queue_draw()

    def toggle(self, *_):
        self.nodes[self.selected]["active"] = self.active.get_active()
        self.sync()

    def viewport(self):
        return RoomMap(self.canvas.get_width(), self.canvas.get_height())

    def pick(self, _, x, y):
        self.drag_origin = None
        i = self.viewport().pick(self.nodes, x, y)
        if i is not None:
            self.place.set_value(i + 1)
            n = self.nodes[i]
            self.drag_origin = n["x"], n["y"]

    def move(self, _, dx, dy):
        if self.drag_origin:
            n = self.nodes[self.selected]
            n["x"], n["y"] = self.viewport().moved(self.drag_origin, dx, dy)
            self.canvas.queue_draw()

    def draw(self, _, cr, width, height):
        ms = int((time.monotonic() - self.start) * 1000) if self.start else 0
        brightness = self.tools.level.get_value_as_int()

        def color(node):
            mac = node.get("device")
            if self.start is None and self.tools.sim and mac in self.tools.sim.stands:
                return self.tools.sim.light(mac, self.renderer)
            return self.renderer.rgb(self.blob, node["x"], node["y"], ms, brightness)

        RoomMap(width, height).draw(
            cr,
            self.nodes,
            self.selected,
            color,
        )

    def preview(self, *_):
        if self.start is None:
            self.start = time.monotonic()
            self.timer = GLib.timeout_add(33, self.frame)
            self.set_icon(self.play, "media-playback-stop", "Stop preview")
        else:
            GLib.source_remove(self.timer)
            self.start = None
            self.set_icon(self.play, "media-playback-start", "Preview timeline")
            self.canvas.queue_draw()
        self.tools.playhead.set_visible(self.start is not None)

    def frame(self):
        self.canvas.queue_draw()
        self.tools.playhead.queue_draw()
        return True

    def refresh_blob(self):
        self.blob = preview_image(self.cues)
        self.canvas.queue_draw()

    def file(self, save):
        dialog = Gtk.FileChooserNative.new(
            "Save room plan" if save else "Open room plan",
            self,
            Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN,
            "Save" if save else "Open",
            "Cancel",
        )
        if save:
            dialog.set_current_name("room-plan.json")

        def done(d, response):
            if response == Gtk.ResponseType.ACCEPT:
                try:
                    path = Path(d.get_file().get_path())
                    if save:
                        path.write_text(
                            json.dumps(
                                {
                                    "format": "phosphor-show/1",
                                    "nodes": self.nodes,
                                    "cues": self.cues,
                                    "top_edge": self.reference.get_text().strip(),
                                },
                                indent=2,
                            )
                            + "\n",
                            encoding="utf-8",
                        )
                    else:
                        self.nodes, self.cues, reference = document(
                            path.read_text(encoding="utf-8")
                        )
                        self.reference.set_text(reference)
                        self.selected = 0
                        self.sync()
                        self.tools.reset()
                    self.feedback(
                        f"{'Saved' if save else 'Opened'} {path.name}"
                    )
                except (OSError, ValueError, TypeError) as error:
                    self.message.set_text(
                        f"Could not {'save' if save else 'open'} plan: {error}"
                    )
            d.destroy()

        dialog.connect("response", done)
        dialog.show()


def setup(app):
    fc = ctypes.CDLL("libfontconfig.so.1")
    fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    for font in Path(__file__).with_name("fonts").glob("*.ttf"):
        fc.FcConfigAppFontAddFile(None, bytes(font))
    css = Gtk.CssProvider()

    def update_style(manager, *_):
        filename = "studio-dark.css" if manager.get_dark() else "studio.css"
        css.load_from_path(str(Path(__file__).with_name(filename)))

    manager = app.get_style_manager()
    manager.connect("notify::dark", update_style)
    update_style(manager)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 600)


def launch(app):
    Room(app).present()


if __name__ == "__main__":
    app = Adw.Application(application_id="de.aufsteller.PhosphorPhreak")
    app.connect("startup", setup)
    app.connect("activate", launch)
    app.run()
