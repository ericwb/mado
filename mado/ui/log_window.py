# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Help > Show Log: recent log messages, to copy or save."""
import os
import tkinter
from tkinter import filedialog
from tkinter import messagebox

from mado import logbuffer
from mado.ui import panel_position

# How often to look for new messages (ms)
POLL = 500


class LogWindow:
    """A window showing :mod:`mado.logbuffer`'s recent messages.

    :param debug_var: a BooleanVar shared with Help > Debug Logging
    """

    def __init__(self, master, debug_var, app_name="Mado"):
        self.handler = logbuffer.handler()
        self.debug_var = debug_var
        self._shown = 0
        self._job = None

        self.top = tkinter.Toplevel(master)
        self.top.title(f"{app_name} Log")
        self.top.geometry("820x420")
        self.top.protocol("WM_DELETE_WINDOW", self.close)

        buttons = tkinter.Frame(self.top)
        buttons.pack(side=tkinter.BOTTOM, fill=tkinter.X, padx=8, pady=6)
        tkinter.Checkbutton(
            buttons,
            text="Debug logging (protocol details)",
            variable=debug_var,
            command=self._toggle_debug,
        ).pack(side=tkinter.LEFT)
        for text, command in (
            ("Save…", self.save),
            ("Copy", self.copy),
            ("Clear", self.clear),
        ):
            tkinter.Button(buttons, text=text, command=command).pack(
                side=tkinter.RIGHT, padx=2
            )

        frame = tkinter.Frame(self.top)
        frame.pack(fill=tkinter.BOTH, expand=True)
        scrollbar = tkinter.Scrollbar(frame)
        scrollbar.pack(side=tkinter.RIGHT, fill=tkinter.Y)
        self.text = tkinter.Text(
            frame,
            wrap=tkinter.NONE,
            font="TkFixedFont",
            yscrollcommand=scrollbar.set,
            state=tkinter.DISABLED,
        )
        self.text.pack(fill=tkinter.BOTH, expand=True)
        scrollbar.config(command=self.text.yview)

        self.refresh()

    def show(self):
        """Bring the window to the front."""
        self.top.deiconify()
        self.top.lift()
        self.top.focus_set()

    @property
    def closed(self):
        return not self.top.winfo_exists()

    def close(self):
        if self._job is not None:
            self.top.after_cancel(self._job)
            self._job = None
        self.top.destroy()

    def contents(self):
        return self.text.get("1.0", "end-1c")

    def refresh(self):
        """Append messages logged since the last refresh."""
        self._job = None
        count, lines = self.handler.snapshot()
        new = count - self._shown
        if new > 0:
            # Follow the end unless the user has scrolled up to read
            follow = self.text.yview()[1] >= 0.999
            self.text.config(state=tkinter.NORMAL)
            if new >= len(lines):
                # Older lines dropped out of the buffer; start over
                self.text.delete("1.0", tkinter.END)
                new = len(lines)
            for line in lines[len(lines) - new :]:
                self.text.insert(tkinter.END, line + "\n")
            self._trim(len(lines))
            self.text.config(state=tkinter.DISABLED)
            if follow:
                self.text.see(tkinter.END)
            self._shown = count
        self._job = self.top.after(POLL, self.refresh)

    def _trim(self, keep):
        # Keep the text no longer than the buffer
        lines = int(self.text.index("end-1c").split(".", maxsplit=1)[0])
        excess = lines - 1 - keep
        if excess > 0:
            self.text.delete("1.0", f"{excess + 1}.0")

    def copy(self):
        self.top.clipboard_clear()
        self.top.clipboard_append(self.contents())

    def save(self):
        # No parent: with one, macOS shows the panel as a sheet that opens
        # truncated and grows a moment later.  It is centred instead.
        with panel_position.centered(self.top):
            path = filedialog.asksaveasfilename(
                title="Save Log",
                initialfile="mado.log",
                defaultextension=".log",
                filetypes=[("Log files", "*.log"), ("All files", "*")],
            )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(self.contents())
        except OSError as exc:
            messagebox.showerror(
                parent=self.top,
                title="Unable to save the log",
                message=f"Could not save {os.path.basename(path)}.",
                detail=exc.strerror or str(exc),
            )

    def clear(self):
        self.handler.clear()
        self.text.config(state=tkinter.NORMAL)
        self.text.delete("1.0", tkinter.END)
        self.text.config(state=tkinter.DISABLED)

    def _toggle_debug(self):
        logbuffer.set_debug(self.debug_var.get())
