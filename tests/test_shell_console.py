"""Regression tests: AssistantShell consoles must not follow sys.stdout redirects.

execute_xonsh captures tool output by globally redirecting sys.stdout /
sys.stderr (contextlib.redirect_stdout). Rich resolves ``Console.file``
dynamically on every access (``self._file or sys.stdout``), so a console
created without an explicit file renders Live frames into the capture
buffer — the pending box becomes invisible on screen AND spinner frames
leak into captured tool output. The fix pins ``Console(file=sys.stdout)``
(and ``error_console`` to ``sys.stderr``) at creation time; these tests
guard that pinning.
"""

import contextlib
import io
import sys


class TestShellConsoleRedirectImmunity:
    """The shell console must keep writing to the real terminal, even while
    execute_xonsh holds a global redirect_stdout for capture."""

    def _make_shell(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

        return object.__new__(AssistantShell)

    def test_console_pins_stdout_at_creation(self):
        """The console's file must be the stdout that existed at creation —
        it must NOT track a redirect_stdout opened afterwards."""
        shell = self._make_shell()
        c = shell.console  # lazy property creates + pins the console
        original = sys.stdout

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert c._file is original, "console must not follow redirect_stdout"
            c.print("hi")

        assert "hi" not in buf.getvalue(), "console output leaked into the capture buffer"

    def test_console_output_visible_during_redirect(self, capsys):
        """Behavioral: text printed while stdout is redirected must land on the
        real stdout (captured by capsys), not in the redirect target."""
        shell = self._make_shell()
        c = shell.console

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            c.print("visible-on-screen")

        assert "visible-on-screen" not in buf.getvalue()
        assert "visible-on-screen" in capsys.readouterr().out

    def test_error_console_writes_to_stderr(self, capsys):
        """error_console must write to stderr — and stay there even while
        stdout is redirected."""
        shell = self._make_shell()
        c = shell.error_console
        original_err = sys.stderr

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert c._file is original_err, "error console must be pinned to stderr"
            c.print("err-line")

        err = capsys.readouterr().err
        assert "err-line" in err
        assert "err-line" not in buf.getvalue()


class TestToolFooterTimeout:
    """log_tool_output footer: 'Timeout:' is noise at the stock value and must
    only appear when the user customized the timeout for that tool."""

    def _make_shell(self):
        from assistant.shell.core.interface.user.prompt.toolkit.shell import AssistantShell

        return object.__new__(AssistantShell)

    @staticmethod
    def _fake_config(timeout):
        return type("FakeCfg", (), {"get_tool_timeout": staticmethod(lambda name: timeout)})()

    def test_default_timeout_hidden_in_footer(self, monkeypatch, capsys):
        import assistant.config as cfg_mod

        monkeypatch.setattr(cfg_mod, "get_config", lambda *a, **k: self._fake_config(180))

        shell = self._make_shell()
        shell.log_tool_output("ok", header={"tool_name": "execute", "command": "echo hi"}, wall=0.5)

        out = capsys.readouterr().out
        assert "Wall: 0.5s" in out
        assert "Timeout:" not in out, "stock default timeout must not be shown in the footer"

    def test_custom_timeout_shown_in_footer(self, monkeypatch, capsys):
        import assistant.config as cfg_mod

        monkeypatch.setattr(cfg_mod, "get_config", lambda *a, **k: self._fake_config(300))

        shell = self._make_shell()
        shell.log_tool_output("ok", header={"tool_name": "execute", "command": "echo hi"}, wall=0.5)

        out = capsys.readouterr().out
        assert "Timeout: 300s" in out, "user-customized timeout must be shown in the footer"
