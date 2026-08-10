"""Tests for the ``traces`` built-in command: list/show/regen and export."""

import json
from types import SimpleNamespace

import pytest


def _legacy_messages():
    """A cumulative run_messages snapshot shaped like the legacy files."""
    return [
        {"role": "system", "content": "You are Assistant, a sentient artificial..."},
        {"role": "user", "content": "Quelle heure est-il?"},
        {
            "role": "assistant",
            "content": "",
            "reasoning": "L'utilisateur demande l'heure.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "xonsh", "arguments": '{"code": "date"}'},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "name": "xonsh",
            "content": "18:23:18",
        },
        {"role": "assistant", "content": "Il est 18h23.", "reasoning": ""},
    ]


def _step(
    conv_id, idx, messages, response_meta=None, status="ok", tokens=None, edits=None
):
    from assistant.traces.schema import Step

    return Step(
        conversation_id=conv_id,
        step=idx,
        created_at="2026-01-01T00:00:00",
        model="glm-4.7-flash:latest",
        execution="tool" if idx % 2 else "nlp",
        status=status,
        user_msg={"role": "user", "content": "Quelle heure est-il?"},
        assistant={
            "content": "Il est 18h23." if idx % 2 else "Bonjour !",
            "reasoning": "",
            "tool_calls": [],
        },
        tool_results=[],
        tokens=tokens,
        messages=messages,
        tools=[{"type": "function", "function": {"name": "xonsh", "parameters": {}}}],
        response_meta=response_meta,
        edits=edits or [],
    )


class TestTracesCmd:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _shell(self):
        captured = []
        from rich.markdown import Markdown

        class FakeShell:
            def log_response(self, md):
                # _log_md passes Markdown(content), so we capture the markup.
                # If it's already a string, just use it.
                if isinstance(md, Markdown):
                    captured.append(md.markup)
                else:
                    captured.append(str(md))

            def log_markdown(self, md):
                if isinstance(md, Markdown):
                    captured.append(md.markup)
                else:
                    captured.append(str(md))

        shell = FakeShell()
        return shell, captured

    def _install_xsh_shell(self, monkeypatch, shell):
        from xonsh.built_ins import XSH

        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=shell))

    def _seed(self, store):
        from assistant.traces.schema import Step

        conv_id = store.init_conversation(subject="list files")
        step = Step(
            conversation_id=conv_id,
            step=1,
            created_at="2026-01-01T10:00:00",
            model="qwen3.5:latest",
            execution="xonsh",
            status="ok",
            user_msg={"role": "user", "content": "list files"},
            assistant={
                "content": "Here is the listing.",
                "reasoning": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "xonsh", "arguments": '{"code": "ls"}'},
                    }
                ],
            },
            tool_results=[
                {
                    "role": "tool",
                    "tool_call_id": "call_1",
                    "name": "xonsh",
                    "content": "file1 file2",
                }
            ],
            messages=[
                {"role": "user", "content": "list files"},
                {
                    "role": "assistant",
                    "content": "Here is the listing.",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "xonsh",
                                "arguments": '{"code": "ls"}',
                            },
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": "call_1",
                    "name": "xonsh",
                    "content": "file1 file2",
                },
            ],
            tools=[
                {"type": "function", "function": {"name": "xonsh", "parameters": {}}}
            ],
        )
        store.record_step(step)
        return conv_id

    def test_list_renders_markdown_table(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["list"])

        assert rc == 0
        text = "\n".join(captured)
        assert "| id | date | model | status | steps | subject |" in text
        assert conv_id in text
        assert "list files" in text

    def test_list_filters(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["list", "--status", "active", "--model", "qwen3.5:latest"])

        assert rc == 0
        assert "No conversations recorded yet." not in "\n".join(captured)

    def test_show_displays_steps(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["show", conv_id])

        assert rc == 0
        text = "\n".join(captured)
        assert f"# Conversation {conv_id}" in text
        assert "## Step 1" in text
        assert "list files" in text
        assert "Here is the listing." in text
        assert "file1 file2" in text

    def test_show_step_filter(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        assert tcmd.traces_fn(["show", conv_id, "--step", "1"]) == 0
        assert "## Step 1" in "\n".join(captured)

        assert tcmd.traces_fn(["show", conv_id, "--step", "99"]) == 1

    def test_help_and_unknown(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))

        # Bare "traces" with no conversations -> curate shows "No non-validated"
        assert tcmd.traces_fn([]) == 0
        assert "No non-validated conversation" in "\n".join(captured)
        assert tcmd.traces_fn(["help"]) == 0
        assert "Usage: traces" in "\n".join(captured)
        assert tcmd.traces_fn(["bogus"]) == 1
        assert "Unknown subcommand" in "\n".join(captured)

    def test_curate_dispatches_to_wizard(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd
        import assistant.traces.curate as curate_mod

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        calls = []
        monkeypatch.setattr(
            curate_mod,
            "curate_conversation",
            lambda conv_id, steps, store, log=None: calls.append(
                (conv_id, steps, store)
            ),
        )
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate", conv_id]) == 0
        assert calls and calls[0][0] == conv_id
        assert calls[0][2] is store

    def test_curate_unknown_conversation_errors(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        store = self._store(tmp_path)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate", "conv_does_not_exist"]) == 1
        assert "not found" in "\n".join(captured).lower()

    def test_curate_without_id_picks_non_validated(self, tmp_path, monkeypatch, capsys):
        import builtins
        import assistant.traces.cmd as tcmd
        import assistant.traces.curate as curate_mod

        store = self._store(tmp_path)
        pending = self._seed(store)
        validated = self._seed(store)
        store.set_status(validated, "validated")
        monkeypatch.setattr(tcmd, "store", store)
        calls = []
        monkeypatch.setattr(
            curate_mod,
            "curate_conversation",
            lambda conv_id, steps, store, log=None: calls.append(conv_id),
        )

        # Fake input: "1" selects the first (and only non-validated) conversation
        monkeypatch.setattr(builtins, "input", lambda prompt="": "1")
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate"]) == 0
        # Picker prints to stdout, not shell.log_response
        stdout = capsys.readouterr().out
        assert pending in stdout
        assert validated not in stdout
        assert calls == [pending]

    def test_curate_picker_excludes_zero_step_by_default(
        self, tmp_path, monkeypatch, capsys
    ):
        import builtins
        from itertools import count

        import assistant.traces.cmd as tcmd
        import assistant.traces.curate as curate_mod
        import assistant.traces.store as store_mod

        clock = count()
        monkeypatch.setattr(
            store_mod, "_now_iso", lambda: f"2026-08-09T10:00:{next(clock):02d}"
        )
        store = self._store(tmp_path)
        with_steps = self._seed(store)
        empty = store.init_conversation(subject="empty")
        monkeypatch.setattr(tcmd, "store", store)
        calls = []
        monkeypatch.setattr(
            curate_mod,
            "curate_conversation",
            lambda conv_id, steps, store, log=None: calls.append(conv_id),
        )
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        monkeypatch.setattr(builtins, "input", lambda prompt="": "1")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate"]) == 0
        out = capsys.readouterr().out
        assert with_steps in out
        assert empty not in out  # 0-step conversations are not curatable
        assert calls == [with_steps]

    def test_curate_picker_all_includes_zero_step(self, tmp_path, monkeypatch, capsys):
        import builtins
        from itertools import count

        import assistant.traces.cmd as tcmd
        import assistant.traces.curate as curate_mod
        import assistant.traces.store as store_mod

        clock = count()
        monkeypatch.setattr(
            store_mod, "_now_iso", lambda: f"2026-08-09T10:00:{next(clock):02d}"
        )
        store = self._store(tmp_path)
        self._seed(store)
        empty = store.init_conversation(subject="empty")
        monkeypatch.setattr(tcmd, "store", store)
        calls = []
        monkeypatch.setattr(
            curate_mod,
            "curate_conversation",
            lambda conv_id, steps, store, log=None: calls.append(conv_id),
        )
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        # --all lists the 0-step conversation; picking it hits the step guard
        monkeypatch.setattr(builtins, "input", lambda prompt="": "1")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate", "--all"]) == 0
        out = capsys.readouterr().out
        assert empty in out
        assert "no recorded steps" in "\n".join(captured).lower()
        assert calls == []

    def test_curate_picker_search_filters(self, tmp_path, monkeypatch, capsys):
        import builtins
        import assistant.traces.cmd as tcmd
        import assistant.traces.curate as curate_mod

        store = self._store(tmp_path)
        alpha = self._seed(store)  # subject "list files"
        beta = store.init_conversation(subject="recherche beta")
        store.record_step(_step(beta, 1, _legacy_messages()))
        monkeypatch.setattr(tcmd, "store", store)
        calls = []
        monkeypatch.setattr(
            curate_mod,
            "curate_conversation",
            lambda conv_id, steps, store, log=None: calls.append(conv_id),
        )
        # Non-numeric input re-filters by search; "1" then selects the hit.
        answers = iter(["beta", "1"])
        monkeypatch.setattr(builtins, "input", lambda prompt="": next(answers))
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate"]) == 0
        out = capsys.readouterr().out
        assert "recherche « beta »" in out
        assert (
            alpha not in out.split("recherche « beta »")[-1]
        )  # filtered from last render
        assert calls == [beta]

    def test_curate_picker_pagination(self, tmp_path, monkeypatch, capsys):
        import builtins
        from itertools import count

        import assistant.traces.cmd as tcmd
        import assistant.traces.curate as curate_mod
        import assistant.traces.store as store_mod

        clock = count()
        monkeypatch.setattr(
            store_mod, "_now_iso", lambda: f"2026-08-09T10:00:{next(clock):02d}"
        )
        store = self._store(tmp_path)
        for _ in range(16):
            self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        calls = []
        monkeypatch.setattr(
            curate_mod,
            "curate_conversation",
            lambda conv_id, steps, store, log=None: calls.append(conv_id),
        )
        # Page 1: out-of-range global pick, then "n" -> page 2, then pick 16.
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        answers = iter(["16", "n", "16"])
        monkeypatch.setattr(builtins, "input", lambda prompt="": next(answers))
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate"]) == 0
        out = capsys.readouterr().out
        assert "page 1/2" in out
        assert "Choix invalide" in out
        ordered = [c.id for c in store.list_conversations(limit=20)]
        assert calls == [ordered[15]]

    def test_curate_picker_subject_fallback(self, tmp_path, monkeypatch, capsys):
        import builtins
        import assistant.traces.cmd as tcmd
        import assistant.traces.curate as curate_mod

        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject=None)
        store.record_step(_step(conv_id, 1, _legacy_messages()))
        monkeypatch.setattr(tcmd, "store", store)
        monkeypatch.setattr(
            curate_mod,
            "curate_conversation",
            lambda conv_id, steps, store, log=None: None,
        )
        # Pretend stdin is a TTY so the curate path doesn't bail early
        monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
        monkeypatch.setattr(builtins, "input", lambda prompt="": "q")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)
        assert tcmd.traces_fn(["curate"]) == 0
        out = capsys.readouterr().out
        assert "Quelle heure est-il?" in out  # first user message as subject

    def test_regen_creates_new_step_with_edits(self, tmp_path, monkeypatch):
        import assistant.nlp.providers as providers_mod
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)

        captured_calls = []

        class FakeUsage:
            prompt_tokens = 7
            completion_tokens = 3
            total_tokens = 10

        class FakeMessage:
            content = "regenerated answer"

        class FakeChoice:
            message = FakeMessage()
            finish_reason = "stop"

        class FakeResponse:
            choices = [FakeChoice()]
            usage = FakeUsage()
            id = "regen-1"
            model = "qwen3.5:latest"

        class FakeCompletions:
            def create(self, **kwargs):
                captured_calls.append(kwargs)
                return FakeResponse()

        class FakeChat:
            completions = FakeCompletions()

        class FakeClient:
            chat = FakeChat()

        class FakeProvider:
            def create_client(self, base_url, api_key):
                return FakeClient()

            def build_chat_kwargs(self, **kwargs):
                return dict(kwargs)

            def extract_thinking(self, response):
                return ""

        monkeypatch.setattr(providers_mod, "get_provider", lambda pid: FakeProvider())
        cfg = SimpleNamespace(
            temperature=0.1,
            traces_model=None,
            get_model_config=lambda mid: {
                "id": "qwen3.5:latest",
                "provider": "ollama",
                "think": False,
            },
            get_provider_config=lambda pid: {"endpoint": "http://x", "credential": "k"},
        )

        new_step = tcmd.regenerate_step(conv_id, 1, cfg=cfg)

        assert new_step.step == 2
        assert new_step.execution == "tool"
        assert new_step.assistant["content"] == "regenerated answer"
        assert new_step.edits == [store.get_step(conv_id, 1).to_dict()]
        # Non-streaming call.
        assert captured_calls[0]["stream"] is False
        assert [s.step for s in store.list_steps(conv_id)] == [1, 2]

    def test_regen_unknown_model_raises_clear_error(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        cfg = SimpleNamespace(
            traces_model=None,
            get_model_config=lambda mid: {"max_token": 4096},  # unknown: no "id"
        )

        with pytest.raises(ValueError, match="Unknown model: bogus"):
            tcmd.regenerate_step(conv_id, 1, model_id="bogus", cfg=cfg)

    def test_regen_command_unknown_model_renders_clean_error(
        self, tmp_path, monkeypatch
    ):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)
        # Restore the real config lookup so the unknown model check triggers
        # (regenerate_step imports get_config from assistant.config at call time).
        monkeypatch.setattr(
            "assistant.config.get_config",
            lambda: SimpleNamespace(
                temperature=0.1,
                traces_model=None,
                get_model_config=lambda mid: {"max_token": 4096},
                get_provider_config=lambda pid: {
                    "endpoint": "http://x",
                    "credential": "k",
                },
            ),
        )
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["regen", conv_id, "1", "--model", "bogus"])

        assert rc == 1
        text = "\n".join(captured)
        assert "Unknown model: bogus" in text
        # The original step is untouched.
        original = store.get_step(conv_id, 1)
        assert original is not None
        assert original.step == 1

    def test_regen_command_renders_old_and_new(self, tmp_path, monkeypatch):
        import assistant.nlp.providers as providers_mod
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store)
        monkeypatch.setattr(tcmd, "store", store)

        class FakeResponse:
            choices = []
            usage = None

        class FakeCompletions:
            def create(self, **kwargs):
                return FakeResponse()

        class FakeChat:
            completions = FakeCompletions()

        class FakeClient:
            chat = FakeChat()

        class FakeProvider:
            def create_client(self, base_url, api_key):
                return FakeClient()

            def build_chat_kwargs(self, **kwargs):
                return dict(kwargs)

            def extract_thinking(self, response):
                return ""

        monkeypatch.setattr(providers_mod, "get_provider", lambda pid: FakeProvider())
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["regen", conv_id, "1"])

        assert rc == 0
        text = "\n".join(captured)
        assert "Regenerated step" in text
        assert "## Previous" in text
        assert "## New" in text


class TestExportCmd:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _shell(self):
        captured = []
        from rich.markdown import Markdown

        class FakeShell:
            def log_response(self, md):
                if isinstance(md, Markdown):
                    captured.append(md.markup)
                else:
                    captured.append(str(md))

            def log_markdown(self, md):
                if isinstance(md, Markdown):
                    captured.append(md.markup)
                else:
                    captured.append(str(md))

        return FakeShell(), captured

    def _install_xsh_shell(self, monkeypatch, shell):
        from xonsh.built_ins import XSH

        monkeypatch.setattr(XSH, "shell", SimpleNamespace(shell=shell))

    def _seed(self, store, n_convs=2):
        conv_ids = []
        for i in range(n_convs):
            conv_id = store.init_conversation(subject=f"conv {i}")
            store.record_step(
                _step(
                    conv_id,
                    1,
                    _legacy_messages(),
                    response_meta={"finish_reason": "stop"},
                )
            )
            conv_ids.append(conv_id)
        return conv_ids

    def test_export_oneos_renders_path(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store, 1)[0]
        monkeypatch.setattr(tcmd, "store", store)
        monkeypatch.setattr(tcmd, "_default_export_dir", lambda: str(tmp_path))
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", conv_id, "--format", "oneos"])

        assert rc == 0
        text = "\n".join(captured)
        path = str(tmp_path / f"{conv_id}.jsonl")
        assert f"Exported to `{path}`" in text
        records = [json.loads(line) for line in open(path) if line.strip()]
        assert len(records) == 1
        assert records[0]["request_args"]["messages"] == _legacy_messages()

    def test_export_unknown_conversation_error(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", "conv_nope", "--format", "oneos"])

        assert rc == 1
        assert "traces export error: conversation conv_nope not found" in "\n".join(
            captured
        )

    def test_export_unknown_format_error(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        self._seed(store, 1)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", "x", "--format", "csv"])

        assert rc == 1
        assert "unknown format 'csv'" in "\n".join(captured)

    def test_export_all_oneos_writes_two_files(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_ids = self._seed(store, 2)
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "out")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "oneos", "--output-dir", out_dir]
        )

        assert rc == 0
        written = sorted(p for p in (tmp_path / "out").iterdir())
        assert {p.name for p in written} == {f"{c}.jsonl" for c in conv_ids}
        text = "\n".join(captured)
        assert "Exported:" in text

    def test_export_all_sft_matches_last_step(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_ids = self._seed(store, 2)
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "sft")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "sft", "--output-dir", out_dir]
        )

        assert rc == 0
        for conv_id in conv_ids:
            path = tmp_path / "sft" / f"{conv_id}_sft.jsonl"
            assert path.exists()
            sample = json.loads(path.read_text().splitlines()[0])
            assert sample["messages"] == _legacy_messages()
            # Dedicated completion target present.
            assert sample["completion"] == "Il est 18h23."

    def test_export_all_skips_empty_conversations(self, tmp_path, monkeypatch):
        """Empty sessions (n_steps=0 rows) never abort --all exports."""
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        # One empty conversation (init only, no steps) + one seeded.
        store.init_conversation(subject="empty")
        conv_ids = self._seed(store, 1)
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "out")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "oneos", "--output-dir", out_dir]
        )

        assert rc == 0
        written = {p.name for p in (tmp_path / "out").iterdir()}
        assert written == {f"{c}.jsonl" for c in conv_ids}
        assert "Exported:" in "\n".join(captured)

    def test_export_all_with_output_errors(self, tmp_path, monkeypatch):
        """--output is meaningless with --all: explicit error, not silent."""
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        self._seed(store, 1)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", "--all", "--format", "oneos", "--output", "x.jsonl"]
        )

        assert rc == 1
        text = "\n".join(captured)
        assert "--output cannot be used with --all" in text
        assert "(use --output-dir)" in text

    def test_export_all_no_steps_errors(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        store.init_conversation(subject="empty")
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(["export", "--all", "--format", "oneos"])

        assert rc == 1
        assert "no conversations with steps to export" in "\n".join(captured)

    def test_export_arrow_cmd_writes_parquet(self, tmp_path, monkeypatch):
        pytest.importorskip("pyarrow")
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        conv_id = self._seed(store, 1)[0]
        monkeypatch.setattr(tcmd, "store", store)
        out_dir = str(tmp_path / "arrow")
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        rc = tcmd.traces_fn(
            ["export", conv_id, "--format", "arrow", "--output-dir", out_dir]
        )

        assert rc == 0
        path = tmp_path / "arrow" / f"{conv_id}.parquet"
        assert path.exists()
        assert "Exported to" in "\n".join(captured)

    def test_export_help_lists_subcommand(self, tmp_path, monkeypatch):
        import assistant.traces.cmd as tcmd

        store = self._store(tmp_path)
        monkeypatch.setattr(tcmd, "store", store)
        shell, captured = self._shell()
        self._install_xsh_shell(monkeypatch, shell)

        assert tcmd.traces_fn(["export", "--help"]) == 0
        assert "export <id|--all>" in "\n".join(captured)


class TestResolveRegenModel:
    """Model cascade for ``traces regen`` (pure, no network)."""

    def _cfg(self, models=None, traces_model=None):
        """Stub config exposing get_model_config + traces_model."""
        from types import SimpleNamespace

        models = models or {}

        def get_model_config(model_id):
            return dict(models.get(model_id, {}))

        return SimpleNamespace(
            traces_model=traces_model, get_model_config=get_model_config
        )

    def _resolve(self, model_id, cfg, step_model="step-old"):
        import assistant.traces.cmd as tcmd

        return tcmd._resolve_regen_model(model_id, cfg, step_model)

    def test_explicit_model_wins(self):
        cfg = self._cfg(
            models={
                "explicit": {"id": "e", "provider": "openai"},
                "traces-role": {"id": "t", "provider": "ollama"},
            },
            traces_model="traces-role",
        )
        result = self._resolve("explicit", cfg)
        assert result["id"] == "e"
        assert result["provider"] == "openai"

    def test_traces_role_model_used_when_no_explicit(self):
        cfg = self._cfg(
            traces_model="traces-role",
            models={"traces-role": {"id": "t", "provider": "ollama"}},
        )
        result = self._resolve(None, cfg)
        assert result["id"] == "t"
        assert result["provider"] == "ollama"

    def test_traces_role_unknown_raises(self):
        cfg = self._cfg(traces_model="ghost", models={})
        with pytest.raises(ValueError, match="Unknown model"):
            self._resolve(None, cfg)

    def test_explicit_unknown_raises(self):
        cfg = self._cfg(models={})
        with pytest.raises(ValueError, match="Unknown model"):
            self._resolve("ghost", cfg)

    def test_falls_back_to_step_model(self):
        cfg = self._cfg(models={"step-old": {"id": "s", "provider": "ollama"}})
        result = self._resolve(None, cfg)
        assert result["id"] == "s"
        assert result["provider"] == "ollama"
