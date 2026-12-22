"""Small, dependency-free terminal views for the local CLI."""

import os
import shutil
import sys
import textwrap
from pathlib import Path

# Only fixed commands can be selected. No shell input or model calls.
ACTIONS = (
    ("demo", "Find five hidden equations offline"),
    ("doctor", "Check this installation"),
    ("setup --help", "Configure local models"),
    ("data", "List registered datasets"),
    ("usage", "Review agent usage and costs"),
    ("benchmark teams", "Preview a solo vs. team experiment"),
    ("investigate --help", "Plan a research campaign"),
    ("prior-art --help", "Search for earlier results"),
    ("lab --help", "Explore hidden equations"),
    ("memory --help", "Find past research"),
    ("eval --help", "Evaluate agents"),
    ("--help", "View the full command reference"),
)


class Terminal:
    def __init__(self):
        self.tty = sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
        self.style = self.tty and not os.environ.get("NO_COLOR")
        self.width = shutil.get_terminal_size().columns if self.tty else 80
        self.unicode = (sys.stdout.encoding or "utf-8").lower() in ("utf-8", "utf8")
        self.dot = "  ·  " if self.unicode else "  |  "

    def paint(self, text, code):
        return f"\033[{code}m{text}\033[0m" if self.style else text

    def bold(self, text):
        return self.paint(text, "1")

    def dim(self, text):
        return self.paint(text, "2")

    def mark(self, ok, *, optional=False):
        if ok:
            return self.paint("✓" if self.unicode else "+", "32")
        if optional:
            return self.dim("○" if self.unicode else "-")
        return self.paint("!", "31;1")

    def heading(self, title, detail=""):
        badge = self.paint(" = ", "7;1")
        line = f"  {badge}  {self.bold('eql')}  {title}"
        if detail and self.width >= 12 + len(title) + len(self.dot) + len(detail):
            line += self.dim(self.dot + detail)
        print("\n" + line)

    def actions(self, items):
        pad = max(len(command) for command, _ in items) + 2
        stacked = self.width < 6 + pad + max(len(description) for _, description in items)
        for command, description in items:
            label = "eql " + command
            if stacked:
                print("  " + self.bold(label))
                for line in textwrap.wrap(description, max(1, self.width - 4)):
                    print("    " + self.dim(line))
            else:
                print("  " + self.bold(label) + " " * (pad - len(command)) + self.dim(description))


def display_path(path):
    path = Path(path)
    if path.is_relative_to(Path.home()):
        path = "~" / path.relative_to(Path.home())
    # A project directory can contain control characters, including terminal escapes.
    return "".join(c if c.isprintable() else "?" for c in str(path))


def welcome(version):
    ui = Terminal()
    ui.heading("Local research notebook", f"v{version}")
    if ui.tty:
        path = display_path(Path.cwd())
        if len(path) > ui.width - 7:
            path = "..." + path[-max(1, ui.width - 10) :]
        print(ui.dim("       " + path))
    print()
    ui.actions(
        [
            ("chat", "Open a research session"),
            ("menu", "Search commands with the keyboard"),
            *ACTIONS[:2],
            ("setup", "List local models"),
            ('investigate "Question"', "Start a research team"),
        ]
    )
    print()
    print("  " + ui.dim("All commands  ") + ui.bold("eql --help") + "\n")


def menu():
    ui = Terminal()
    if ui.tty and sys.stdin.isatty() and os.environ.get("TERM"):
        try:
            import curses
        except ImportError:
            pass
        else:
            try:
                curses.setupterm()
                return curses.wrapper(_choose, curses)
            except curses.error:
                pass
            except KeyboardInterrupt:
                raise SystemExit(130) from None
    ui.heading("Commands")
    print()
    ui.actions(ACTIONS)
    print()
    return None


def _key(screen, curses):
    key = screen.getch()
    if key != 27:
        return key
    # Some terminals send normal cursor sequences even in application mode.
    screen.nodelay(True)
    try:
        if screen.getch() in (ord("["), ord("O")):
            return {ord("A"): curses.KEY_UP, ord("B"): curses.KEY_DOWN}.get(screen.getch(), 27)
        return 27
    finally:
        screen.nodelay(False)


def _choose(screen, curses):
    """Keep keyboard input confined to this optional, one-shot picker."""
    if hasattr(curses, "set_escdelay"):
        curses.set_escdelay(50)

    def line(row, value, style=0):
        if 0 <= row < height and width > 2:
            screen.addnstr(row, 1, value, width - 2, style)

    query, selected = "", 0
    while True:
        height, width = screen.getmaxyx()
        screen.erase()
        matches = [(cmd, hint) for cmd, hint in ACTIONS if query in (cmd + " " + hint).lower()]
        matches.sort(key=lambda item: not item[0].lstrip("-").startswith(query))
        visible = max(1, min(len(ACTIONS), height - 7))
        start = max(0, selected - visible + 1)

        line(0, " =  eql   Commands", curses.A_BOLD)
        line(2, " / " + query)
        if not matches:
            line(4, " No matches. Backspace to edit.")
        for i, (cmd, hint) in enumerate(matches[start : start + visible], start):
            prefix = " > " if i == selected else "   "
            text = f"{prefix}eql {cmd:<20}  {hint}" if width >= 56 else f"{prefix}eql {cmd}"
            line(4 + i - start, text, curses.A_REVERSE if i == selected else 0)
        footer = " Type to filter   Up/Down select   Enter run   Esc exit"
        line(
            min(5 + visible, height - 1),
            footer if width >= 57 else " Up/Down   Enter   Esc",
            curses.A_DIM,
        )
        screen.move(min(2, height - 1), min(4 + len(query), width - 1))
        screen.refresh()
        key = _key(screen, curses)
        if key in (-1, 27, 3, 4):
            return None
        if key in (10, 13, curses.KEY_ENTER) and matches:
            return matches[selected][0]
        if key in (curses.KEY_DOWN, curses.KEY_UP) and matches:
            selected = (selected + (1 if key == curses.KEY_DOWN else -1)) % len(matches)
        elif key in (8, 127, curses.KEY_BACKSPACE):
            query, selected = query[:-1], 0
        elif 32 <= key <= 126 and key != ord("/") and len(query) < 64:
            query, selected = query + chr(key).lower(), 0
