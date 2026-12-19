import gi

gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk


def window_content(window, content):
    title = Gtk.Label(label=window.get_title())
    title.add_css_class("wordmark")
    header = Adw.HeaderBar(title_widget=title)
    header.add_css_class("studio-header")
    view = Adw.ToolbarView(content=content)
    view.add_top_bar(header)
    window.set_content(view)
    return header


def confirmation(heading, body, accept):
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("accept", accept)
    dialog.set_default_response("cancel")
    dialog.set_close_response("cancel")
    dialog.set_response_appearance("accept", Adw.ResponseAppearance.DESTRUCTIVE)
    return dialog
