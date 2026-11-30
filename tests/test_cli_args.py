"""Tests for xonsh 0.25 CLI parity in assistant.main (args, NL rc, prompt)."""

import os

import pytest


def _parser():
    from assistant.main import _build_parser

    return _build_parser()


class TestParserDefaults:
    def test_new_arg_defaults(self):
        args = _parser().parse_args([])
        assert args.no_execute is False
        assert args.login is False
        assert args.rc is None
        assert args.norc is False
        assert args.inherit_env is True
        assert args.scriptcache is True
        assert args.cacheall is False
        assert args.defines is None
        assert args.shell_type is None
        assert args.save_origin_env is False
        assert args.load_origin_env is False

    def test_n_short_is_no_intro_not_no_execute(self):
        # Assistant's -n/--no-intro must keep working and must NOT be xonsh's no-execute.
        args = _parser().parse_args(["-n"])
        assert args.no_intro is True
        assert args.no_execute is False

    def test_no_execute_long_only(self):
        args = _parser().parse_args(["--no-execute"])
        assert args.no_execute is True
        assert args.no_intro is False

    def test_shell_type_choices(self):
        p = _parser()
        for st in ("ptk", "readline", "dumb"):
            assert p.parse_args(["-st", st]).shell_type == st
        with pytest.raises(SystemExit):
            p.parse_args(["-st", "bogus"])

    def test_defines_append(self):
        args = _parser().parse_args(["-D", "A=1", "-D", "B=2"])
        assert args.defines == ["A=1", "B=2"]

    def test_rc_multiple_paths(self):
        args = _parser().parse_args(["--rc", "/tmp", "--no-rc"])
        assert args.rc == ["/tmp"]
        assert args.norc is True


class TestPathArgument:
    def test_accepts_directory(self, tmp_path):
        from assistant.main import path_argument

        assert path_argument(str(tmp_path)) == os.path.abspath(str(tmp_path))

    def test_accepts_existing_file(self, tmp_path):
        from assistant.main import path_argument

        f = tmp_path / "x.nl"
        f.write_text("hi")
        assert path_argument(str(f)) == os.path.abspath(str(f))

    def test_rejects_missing_path(self, tmp_path):
        from assistant.main import path_argument

        with pytest.raises(Exception):
            path_argument(str(tmp_path / "does-not-exist"))


class TestCollectNlRc:
    def _write(self, d, name, text):
        p = d / name
        p.write_text(text)
        return str(p)

    def test_norc_returns_empty(self):
        from assistant.main import _collect_nl_rc

        assert _collect_nl_rc({"norc": True}) == ""

    def test_explicit_rc_file(self, tmp_path):
        from assistant.main import _collect_nl_rc

        f = self._write(tmp_path, "ctx.nl", "prefer terse answers")
        out = _collect_nl_rc({"rc": [f]})
        assert "prefer terse answers" in out
        assert "ctx.nl" in out

    def test_explicit_rc_ignores_non_nl(self, tmp_path):
        from assistant.main import _collect_nl_rc

        f = self._write(tmp_path, "notes.txt", "not an nl rc")
        assert _collect_nl_rc({"rc": [f]}) == ""

    def test_rc_directory_collects_nl_and_nlp_sorted(self, tmp_path):
        from assistant.main import _collect_nl_rc

        self._write(tmp_path, "b.nlp", "second block")
        self._write(tmp_path, "a.nl", "first block")
        self._write(tmp_path, "ignore.txt", "noise")
        out = _collect_nl_rc({"rc": [str(tmp_path)]})
        assert "first block" in out and "second block" in out
        assert "noise" not in out
        assert out.index("first block") < out.index("second block")

    def test_default_dir_from_config_path(self, tmp_path, monkeypatch):
        import assistant
        from assistant.main import _collect_nl_rc

        monkeypatch.setattr(
            assistant, "DEFAULT_CONFIG_PATH", str(tmp_path / "config.toml")
        )
        self._write(tmp_path, "standing.nl", "always be kind")
        out = _collect_nl_rc({})
        assert "always be kind" in out


class TestApplyAssistantDefaultPrompt:
    def _env(self, prompt):
        return {"PROMPT": prompt, "PROMPT_FIELDS": {"prompt_end": "@"}}

    def test_stock_prompt_gets_question_mark(self, monkeypatch):
        from xonsh.built_ins import XSH
        from xonsh.prompt.base import default_prompt

        from assistant.main import _apply_assistant_default_prompt

        env = self._env(default_prompt())
        monkeypatch.setattr(XSH, "env", env, raising=False)
        _apply_assistant_default_prompt()
        assert env["PROMPT_FIELDS"]["prompt_end"] == "?"
        # user@hostname separator inside the PROMPT template is untouched
        assert "{user}@{hostname}" in env["PROMPT"]

    def test_custom_prompt_untouched(self, monkeypatch):
        from xonsh.built_ins import XSH

        from assistant.main import _apply_assistant_default_prompt

        custom = "{starship_left} {starship_right}"
        env = self._env(custom)
        monkeypatch.setattr(XSH, "env", env, raising=False)
        _apply_assistant_default_prompt()
        assert env["PROMPT_FIELDS"]["prompt_end"] == "@"
        assert env["PROMPT"] == custom

    def test_non_stock_prompt_end_untouched(self, monkeypatch):
        from xonsh.built_ins import XSH
        from xonsh.prompt.base import default_prompt

        from assistant.main import _apply_assistant_default_prompt

        env = self._env(default_prompt())
        env["PROMPT_FIELDS"]["prompt_end"] = ">"
        monkeypatch.setattr(XSH, "env", env, raising=False)
        _apply_assistant_default_prompt()
        assert env["PROMPT_FIELDS"]["prompt_end"] == ">"

    def test_no_env_is_safe(self, monkeypatch):
        from xonsh.built_ins import XSH

        from assistant.main import _apply_assistant_default_prompt

        monkeypatch.setattr(XSH, "env", None, raising=False)
        _apply_assistant_default_prompt()  # must not raise


class TestNlRcContext:
    def test_empty_returns_empty_string(self, monkeypatch):
        from xonsh.built_ins import XSH

        from assistant.agent import _nl_rc_context

        monkeypatch.setattr(XSH, "nl_rc", "", raising=False)
        assert _nl_rc_context() == ""

    def test_wraps_nl_rc_block(self, monkeypatch):
        from xonsh.built_ins import XSH

        from assistant.agent import _nl_rc_context

        monkeypatch.setattr(XSH, "nl_rc", "prefer terse answers", raising=False)
        out = _nl_rc_context()
        assert out.startswith("\n\nStanding user context")
        assert "prefer terse answers" in out

    def test_absent_attribute_is_safe(self, monkeypatch):
        from xonsh.built_ins import XSH

        from assistant.agent import _nl_rc_context

        if hasattr(XSH, "nl_rc"):
            monkeypatch.delattr(XSH, "nl_rc", raising=False)
        assert _nl_rc_context() == ""
