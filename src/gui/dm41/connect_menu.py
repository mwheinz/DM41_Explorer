"""
DM41_Explorer's Connect menu: the DM41L serial console's actions, their
keyboard shortcuts and their section of Help > Keyboard Shortcuts (GitHub
issues #9, #43 and #91).

The shared menu bar (gui/common/menus.py) asks the main window for its own menus;
DM41ExplorerApp answers with this one. Every entry needs a serial console,
so the whole menu is greyed out in a mode without one.
"""

from gui.common.menus import AppMenu


class ConnectMenu:
    """The Connect menu for `connection` (a gui/dm41/connection.py Connection),
    added to `menubar`. `accelerator` is "Command" or "Control"."""

    def __init__(self, menubar, connection, accelerator: str):
        acc = accelerator
        menu = AppMenu(menubar, tearoff=0)
        menu.add_command(
            label="Connect / Reconnect...",
            command=connection.show_connect_dialog,
            accelerator=f"{acc}+K",
            underline=0,
        )
        menu.add_command(
            label="Disconnect",
            command=connection.disconnect,
            accelerator=f"{acc}+D",
            underline=0,
        )
        menu.add_separator()
        menu.add_command(
            label="Set Calculator Time",
            command=connection.set_calculator_time,
            accelerator=f"{acc}+T",
            underline=4,
        )
        menu.add_separator()
        menu.add_command(
            label="Get State from DM41L",
            command=connection.get_state_from_calculator,
            accelerator=f"{acc}+G",
            underline=0,
        )
        menu.add_command(
            label="Send State to DM41L",
            command=connection.send_state_to_calculator,
            accelerator=f"{acc}+U",
            underline=0,
        )
        # Every entry in this menu needs a serial console, so the whole
        # menu is gated by the mode (see set_serial_enabled). The indices
        # are collected from the entries rather than hard-coded, so
        # inserting an entry later cannot silently gate the wrong one.
        self.menu = menu
        self.serial_menu_indices = [
            index
            for index in range(menu.index("end") + 1)
            if menu.type(index) == "command"
        ]
        menubar.add_cascade(label="Connect", menu=menu)

    @staticmethod
    def bind_shortcuts(app, accelerator: str):
        """Binds the Connect menu's shortcuts on `app`. Each of these
        already no-ops with a "Not Connected" warning (or, for
        disconnect(), silently) when the serial port isn't open, exactly
        like clicking the menu item itself would, so binding them globally
        doesn't open up any new not-connected crash path. Each looks
        app.connection up when the key is pressed."""
        acc = accelerator
        app.bind(f"<{acc}-k>", lambda e: app.connection.show_connect_dialog())
        app.bind(f"<{acc}-d>", lambda e: app.connection.disconnect())
        app.bind(f"<{acc}-t>", lambda e: app.connection.set_calculator_time())
        app.bind(f"<{acc}-g>", lambda e: app.connection.get_state_from_calculator())
        app.bind(f"<{acc}-u>", lambda e: app.connection.send_state_to_calculator())

    @staticmethod
    def shortcut_section(accelerator: str):
        """The menu's section of Help > Keyboard Shortcuts. DM41L mode only:
        a DM41X has no serial console, so in DM41X mode these menu items are
        disabled and the shortcuts say so rather than acting (GitHub issue
        #43)."""
        acc = accelerator
        return (
            "Connect (DM41L mode only)",
            [
                ("Connect / Reconnect...", f"{acc}+K"),
                ("Disconnect", f"{acc}+D"),
                ("Set Calculator Time", f"{acc}+T"),
                ("Get State from DM41L", f"{acc}+G"),
                ("Send State to DM41L", f"{acc}+U"),
            ],
        )

    def set_serial_enabled(self, enabled: bool):
        """Greys out the serial actions in a mode whose calculator has no
        serial console -- disabled rather than hidden, so the user can see
        the app has them and why they are unavailable.

        The keyboard shortcuts bypass menu state entirely, so every one of
        these actions also guards itself with
        Connection.require_serial_mode()."""
        state = "normal" if enabled else "disabled"
        for index in self.serial_menu_indices:
            self.menu.entryconfigure(index, state=state)
