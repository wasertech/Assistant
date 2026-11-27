"""Render a tool action as two stacked boxes sharing one edge.

The top box holds the command (header); the bottom box holds the output.
The title (tool name) sits on the top border, left-aligned; the footer
(wall time, timeout, artifact) sits on the bottom border, left-aligned.
The bottom border of the top box and the top border of the bottom box are
merged into a single shared divider line — the two boxes are "stuck
together sharing one edge."

Both boxes use the same border style (green = ok, red = error) and plain
text content (no syntax background), so the input and output backgrounds are
consistent and span the full box width.
"""

import time

from rich.box import Box
from rich.panel import Panel
from rich.segment import Segment
from rich.text import Text

# Box grid layout (8 lines x 4 cols):
#   top / head / head_row / mid / row / foot_row / foot / bottom
# FLAT_BOTTOM: normal top border, flat (no) bottom border.
FLAT_BOTTOM = Box("""\
╭─┬╮
│ ││
╟─┼╢
│ ││
╟─┼╢
╟─┼╢
│ ││
│──│""")
# FLAT_TOP: flat (no) top border, normal bottom border.
FLAT_TOP = Box("""\
│──│
│ ││
╟─┼╢
│ ││
╟─┼╢
╟─┼╢
│ ││
╰─┴╯""")

# ROUNDED: full rounded border for the pending (running) tool box.
ROUNDED = Box("""\
╭─┬╮
│ ││
╟─┼╢
│ ││
╟─┼╢
╟─┼╢
│ ││
╰─┴╯""")


def _to_lines(segments):
    """Split an iterable of Segments into a list of lines.

    Each line is a list of Segments (text only, control segments dropped,
    no trailing newline). A trailing empty line (from a final newline) is
    dropped.
    """
    lines = [[]]
    for seg in segments:
        if seg.control or not seg.text:
            continue
        if "\n" not in seg.text:
            lines[-1].append(seg)
            continue
        for i, part in enumerate(seg.text.split("\n")):
            if i > 0:
                lines.append([])
            if part:
                lines[-1].append(Segment(part, seg.style, None))
    while lines and not lines[-1]:
        lines.pop()
    return lines or [[]]


class StackedToolBox:
    """Two stacked panels sharing one horizontal edge (the divider between
    the input box and the output box is a single line)."""

    def __init__(self, top, bottom):
        self.top = top
        self.bottom = bottom

    def __rich_console__(self, console, options):
        top_lines = _to_lines(console.render(self.top, options))
        bottom_lines = _to_lines(console.render(self.bottom, options))
        if len(top_lines) <= 1 or len(bottom_lines) <= 1:
            # Degenerate: just render both normally.
            yield from console.render(self.top, options)
            yield from console.render(self.bottom, options)
            return
        # Drop the bottom panel's flat top border; keep the top panel's flat
        # bottom border as the single shared edge.
        merged = top_lines + bottom_lines[1:]
        for i, line in enumerate(merged):
            for seg in line:
                yield seg
            if i < len(merged) - 1:
                yield Segment("\n")


# TODO(toolbox-io): render the tool box in three labeled sections - In (stdin) on top, Out (stdout) in the middle, Err (stderr) at the bottom as a pre-footer section that wraps the Output; execute_xonsh already captures stdout and stderr separately, so keep them distinct instead of merging into one output string
def build_tool_box(title, title_style, command, output, footer, is_error=False):
    """Build the two-box shared-edge renderable for a tool action.

    Args:
        title: Tool name (e.g. "Shell"), shown on the top border (left).
        title_style: Color name for the title (e.g. "yellow").
        command: The command / tool call (header).
        output: The tool output (result).
        footer: Meta footer (wall time, timeout, artifact); empty → no footer.
        is_error: True → red borders, False → green.

    Returns:
        A renderable (StackedToolBox) to print to the console.
    """
    border = "red" if is_error else "green"
    top = Panel(
        (
            Text(command, style="bold")
            if command
            else Text("(no command)", style="dim italic")
        ),
        title=Text(title, style=f"bold {title_style}"),
        title_align="left",
        box=FLAT_BOTTOM,
        border_style=border,
        padding=(0, 1),
    )
    bottom = Panel(
        (
            Text(output, style="dim")
            if output
            else Text("(no output)", style="dim italic")
        ),
        subtitle=Text(footer, style="dim") if footer else None,
        subtitle_align="left",
        box=FLAT_TOP,
        border_style=border,
        padding=(0, 1),
    )
    return StackedToolBox(top, bottom)


class PendingToolBox:
    """The tool box in its "running" state, shown while the command executes.

    Mirrors the header half of ``build_tool_box`` — title (tool name) on the
    top border, command as content — with a full rounded border and the live
    elapsed time in the footer (bottom border, left-aligned). The clock is
    recomputed at every Live refresh so a long command visibly ticks instead
    of looking frozen.
    """

    def __init__(self, title, title_style, command):
        self.title = title
        self.title_style = title_style
        self.command = command
        self._start = time.monotonic()

    @staticmethod
    def _format_elapsed(secs: int) -> str:
        secs = max(0, int(secs))
        h, rem = divmod(secs, 3600)
        m, s = divmod(rem, 60)
        parts = []
        if h:
            parts.append(f"{h}h")
        if m or h:
            parts.append(f"{m}m")
        parts.append(f"{s}s")
        return " ".join(parts) + " elapsed"

    def __rich_console__(self, console, options):
        secs = int(time.monotonic() - self._start)
        command = (self.command or "").strip()
        # Render 2 cols narrower than the console so the cursor never rests on the right edge after the last frame.
        # A full-width frame leaves the cursor at the right margin; an echoed Ctrl+C (^C) then wraps to the next line,
        # and Live's relative position_cursor() erase starts one line too low, stranding the top border above the final box.
        # The 2-col slack absorbs the ^C echo without wrapping, so the erase hits the right lines. See shell._join_live.
        yield Panel(
            (
                Text(command, style="bold")
                if command
                else Text("(no command)", style="dim italic")
            ),
            title=Text(self.title, style=f"bold {self.title_style}"),
            title_align="left",
            box=ROUNDED,
            border_style="dim",
            subtitle=Text(self._format_elapsed(secs), style="dim"),
            subtitle_align="left",
            padding=(0, 1),
            width=max(options.max_width - 2, 1),
        )
