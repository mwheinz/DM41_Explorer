"""
PX41_Explorer's Calculator menu (GitHub issue #94): Get State and Send
State over the PX-41CX's USB serial port, their keyboard shortcuts and
their section of Help > Keyboard Shortcuts, and Set Clock (#99).

The shared menu bar (gui/common/menus.py) asks the main window for its own
menus; PX41ExplorerApp answers with this one. The shortcuts are the ones
DM41_Explorer's Connect menu uses for the same actions.
"""

from gui.common.menus import AppMenu

GET_LABEL = "Get State from PX-41CX..."
SEND_LABEL = "Send State to PX-41CX..."
CLOCK_LABEL = "Set Clock..."


class CalculatorMenu:
    """The Calculator menu for `transfer` (a gui/px41/transfer.py
    Transfer) and `clock` (a gui/px41/clock.py SetClock), added to
    `menubar`. `accelerator` is "Command" or "Control"."""

    def __init__(self, menubar, transfer, accelerator: str, clock=None):
        acc = accelerator
        menu = AppMenu(menubar, tearoff=0)
        menu.add_command(
            label=GET_LABEL,
            command=transfer.get_state,
            accelerator=f"{acc}+G",
            underline=0,
        )
        menu.add_command(
            label=SEND_LABEL,
            command=transfer.send_state,
            accelerator=f"{acc}+U",
            underline=0,
        )
        if clock is not None:
            menu.add_separator()
            menu.add_command(label=CLOCK_LABEL, command=clock.set_clock)
        self.menu = menu
        menubar.add_cascade(label="Calculator", menu=menu)

    @staticmethod
    def bind_shortcuts(app, accelerator: str):
        """Binds the menu's shortcuts on `app`, looking app.transfer up
        when the key is pressed."""
        acc = accelerator
        app.bind(f"<{acc}-g>", lambda e: app.transfer.get_state())
        app.bind(f"<{acc}-u>", lambda e: app.transfer.send_state())

    @staticmethod
    def shortcut_section(accelerator: str):
        """The menu's section of Help > Keyboard Shortcuts."""
        acc = accelerator
        return (
            "Calculator",
            [
                (GET_LABEL.rstrip("."), f"{acc}+G"),
                (SEND_LABEL.rstrip("."), f"{acc}+U"),
            ],
        )
