import copy

from studio import confirmation, window_content
from gi.repository import Adw, GLib, Gtk

from fleet import firmware_version


class Maintenance(Adw.Window):
    def __init__(self, tools):
        super().__init__(
            title="Firmware", transient_for=tools.room, modal=True,
            destroy_with_parent=True, hide_on_close=True, default_width=680,
            default_height=520,
        )
        self.tools = tools
        self.blob = self.verified = None
        self.inventory = None
        self.connect("close-request", lambda *_: tools.busy)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.add_css_class("studio")
        head = window_content(self, root)
        self.choose = Gtk.Button(label="Choose image…")
        self.choose.connect("clicked", self.pick)
        head.pack_start(self.choose)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.add_css_class("workspace")
        root.append(page)
        self.image = Gtk.Label(xalign=0, wrap=True, visible=False)
        page.append(self.image)
        header = self.row("Stand", "Place", "Firmware", "Playback")
        header.add_css_class("readout")
        page.append(header)
        self.stands = Gtk.ListBox(activate_on_single_click=False)
        self.stands.add_css_class("inventory")
        self.stands.set_placeholder(Gtk.Label(label="Listening for stands…"))
        self.stands.connect("row-selected", lambda *_: self.update_actions())
        scroll = Gtk.ScrolledWindow(vexpand=True, min_content_height=100)
        scroll.set_child(self.stands)
        page.append(scroll)
        self.hint = Gtk.Label(xalign=0, wrap=True)
        page.append(self.hint)
        actions = tools.line(page)
        self.test = tools.room.button(actions, "Test firmware…", self.review)
        self.rollout = tools.room.button(actions, "Roll out firmware…", self.review)
        self.message = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.message.connect("notify::label", lambda label, _: label.set_visible(bool(label.get_text())))
        self.message.add_css_class("status")
        root.append(self.message)

    @staticmethod
    def row(name, place, version, playback):
        row = Gtk.Box(spacing=8)
        for value, width in ((name, 30), (place, 7), (version, 12), (playback, 11)):
            row.append(Gtk.Label(label=value, width_chars=width, xalign=0,
                                 hexpand=width == 30, wrap=True))
        return row

    def refresh(self):
        net = self.tools.net
        snapshot = net.snapshot()
        places = {p["device"]: str(p["id"]) for p in self.tools.room.nodes if p.get("device")}
        inventory = {}
        self.playing = set()
        for mac, node in sorted(snapshot.items()):
            state = "Offline"
            if net.reachable(node):
                state = "Idle"
                if node.playing and node.live:
                    self.playing.add(mac)
                    state = "Playing"
            inventory[mac] = (self.tools.stand_label(mac, node.version),
                              places.get(mac, "None"), node.version, state)
        if inventory != self.inventory:
            selected = self.selected() or self.tools.selected_mac()
            self.inventory = inventory
            while child := self.stands.get_row_at_index(0):
                self.stands.remove(child)
            names = self.tools.display_names(snapshot)
            for mac, values in inventory.items():
                row = Gtk.ListBoxRow(child=self.row(names[mac], *values[1:]), tooltip_text=values[0])
                row.mac = mac
                self.stands.append(row)
                if mac == selected:
                    self.stands.select_row(row)
        self.update_actions()

    def selected(self):
        row = self.stands.get_selected_row()
        return row.mac if row else None

    def targets(self):
        return [p.get("device") for p in self.tools.room.nodes
                if p["active"] and p.get("device") != self.verified]

    def update_actions(self):
        ready = self.blob is not None and not self.tools.busy
        self.choose.set_sensitive(not self.tools.busy)
        self.image.set_visible(self.blob is not None)
        self.test.set_sensitive(ready and self.selected() in self.playing)
        targets = self.targets()
        self.rollout.set_sensitive(False)
        if self.tools.busy:
            text = ""
        elif not self.blob:
            text = "Choose an ESP32-C3 application image (.bin)." if not self.message.get_text() else ""
        elif not self.verified:
            text = "Test on one playing stand to unlock rollout."
        elif not all(targets):
            text = "Assign every active place in Fleet before rollout."
        elif not targets:
            text = "No other active places to update."
        elif not self.playing.issuperset(targets):
            text = "All remaining stands must be online and playing before rollout."
        else:
            count = len(targets)
            text = f"Test passed. Ready to update {count} remaining {'stand' if count == 1 else 'stands'}."
            self.rollout.set_sensitive(ready)
        self.hint.set_text(text)
        self.hint.set_visible(bool(text))

    def pick(self, *_):
        self.tools.choose("Open OTA application image", self.load, parent=self)

    def load(self, path):
        self.blob = self.verified = None
        try:
            blob = path.read_bytes()
            version = firmware_version(blob)
        except (ValueError, OSError) as error:
            self.image.set_text("No firmware image selected.")
            self.message.set_text(str(error))
        else:
            self.blob = blob
            self.image.set_text(f"{path.name}  /  Version {version}")
            self.message.set_text("")
        self.update_actions()

    def review(self, button):
        self.refresh()
        if not button.get_sensitive():
            return
        device = self.selected() if button is self.test else None
        targets = [device] if device else self.targets()
        places = copy.deepcopy(self.tools.room.nodes)
        dialog = confirmation(
            "Install firmware?",
            self.image.get_text() + "\nThese stands will restart and briefly stop playing:",
            "Install firmware",
        )
        scroll = Gtk.ScrolledWindow(max_content_height=260, propagate_natural_height=True)
        names = "\n".join(self.inventory[mac][0] for mac in targets)
        scroll.set_child(Gtk.Label(label=names, xalign=0))
        dialog.set_extra_child(scroll)

        def respond(_, response):
            if response != "accept":
                return
            if device:
                self.verified = None
            self.message.set_text("Checking playback…")

            def progress(text):
                GLib.idle_add(self.message.set_text, text)

            def done(_):
                if device:
                    self.verified = device
                    self.message.set_text("")
                else:
                    self.blob = self.verified = None
                    self.image.set_text("No firmware image selected.")
                    self.message.set_text("Rollout complete. All updated stands resumed playback.")

            self.tools.run(
                lambda: self.tools.net.install_firmware(
                    self.blob, test_device=device, places=places, progress=progress
                ),
                done, report=progress,
            )
            self.update_actions()

        dialog.connect("response", respond)
        dialog.present(self)
