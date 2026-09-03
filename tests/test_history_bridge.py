"""Tests for the XSH.history bridge (canonical history struct, Phase 2).

``append_step`` mirrors a trace step into the xonsh JSON history; the fake
``history`` object below reproduces the ``JsonHistory.append`` contract
(``inp``/``rtn``/``ts`` + extra keys kept) so no real xonsh session is needed.
``steps_from_history`` reads the on-disk JSON format back.
"""

import datetime
import json

import pytest

from assistant.traces.schema import Step


def _step(conv_id="conv_1", idx=1, status="ok", created_at="2026-01-01T00:00:00"):
    return Step(
        conversation_id=conv_id,
        step=idx,
        created_at=created_at,
        model="glm-4.7-flash:latest",
        execution="nlp" if idx % 2 else "tool",
        status=status,
        user_msg={"role": "user", "content": "Quelle heure est-il?"},
        assistant={"content": "Il est 18h23.", "reasoning": "", "tool_calls": []},
        tool_results=[],
        tokens=None,
        messages=[{"role": "user", "content": "Quelle heure est-il?"}],
        tools=None,
        response_meta=None,
        edits=[],
    )


class FakeHistory:
    """Minimal stand-in for ``xonsh.history.json.JsonHistory``.

    ``append`` keeps every dict it receives (the real one stores the buffer
    entry as-is and flushes ``cmds`` to ``xonsh-{sessionid}.json``).
    """

    def __init__(self):
        self.entries = []

    def append(self, cmd):
        self.entries.append(dict(cmd))

    @property
    def inps(self):
        return [e["inp"] for e in self.entries]


class TestAppendStep:
    def test_appends_entry_with_contract_keys(self):
        from assistant.history import append_step

        hist = FakeHistory()
        ok = append_step(_step(), history=hist)

        assert ok is True
        assert len(hist.entries) == 1
        entry = hist.entries[0]
        # JsonHistory.append contract keys.
        assert "inp" in entry and "rtn" in entry and "ts" in entry
        assert entry["inp"] == "Quelle heure est-il?"
        assert entry["rtn"] == 0
        assert entry["ts"] == [datetime.datetime(2026, 1, 1).timestamp()] * 2
        # Extended keys: assistant text + step identity for reconstruction.
        assert entry["out"] == "Il est 18h23."
        assert entry["meta"]["conversation_id"] == "conv_1"
        assert entry["meta"]["step"] == 1
        assert entry["meta"]["model"] == "glm-4.7-flash:latest"
        assert entry["meta"]["execution"] == "nlp"
        assert entry["meta"]["status"] == "ok"

    def test_aborted_step_returns_nonzero(self):
        from assistant.history import append_step

        hist = FakeHistory()
        append_step(_step(status="aborted"), history=hist)
        assert hist.entries[0]["rtn"] == 1

    def test_returns_false_without_history(self, monkeypatch):
        from assistant import history as hist_mod

        # Simulate a context without xonsh (tests, non-interactive runs).
        monkeypatch.setattr(hist_mod, "XSH", None)
        assert hist_mod.append_step(_step(), history=None) is False

    def test_never_raises_on_broken_step(self):
        from assistant.history import append_step

        class Broken:
            @property
            def created_at(self):
                raise RuntimeError("boom")

        hist = FakeHistory()
        assert append_step(Broken(), history=hist) is False
        assert hist.entries == []


class TestStepsFromHistory:
    def _write_history_file(self, tmp_path, sessionid, entries):
        path = tmp_path / "history_json" / f"xonsh-{sessionid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"data": {"sessionid": sessionid, "cmds": entries, "ts": [0, 1, 0]}}
            ),
            encoding="utf-8",
        )
        return path

    def test_reconstructs_meta_entries(self, tmp_path, monkeypatch):
        from assistant import history as hist_mod

        sessionid = "abc-123"
        ts = [datetime.datetime(2026, 1, 1).timestamp()] * 2
        self._write_history_file(
            tmp_path,
            sessionid,
            [
                {"inp": "ls", "rtn": 0, "ts": ts},  # plain shell command: skipped
                {
                    "inp": "Quelle heure est-il?",
                    "out": "Il est 18h23.",
                    "rtn": 0,
                    "ts": ts,
                    "meta": {
                        "conversation_id": "conv_1",
                        "step": 1,
                        "model": "glm-4.7-flash:latest",
                        "execution": "nlp",
                        "status": "ok",
                    },
                },
            ],
        )
        monkeypatch.setattr(
            hist_mod, "xonsh_history_dir", lambda: tmp_path / "history_json"
        )

        records = hist_mod.steps_from_history(sessionid)

        assert len(records) == 1
        assert records[0]["conversation_id"] == "conv_1"
        assert records[0]["step"] == 1
        assert records[0]["user_msg"] == {
            "role": "user",
            "content": "Quelle heure est-il?",
        }
        assert records[0]["assistant"] == {
            "content": "Il est 18h23.",
            "reasoning": "",
            "tool_calls": [],
        }
        assert records[0]["created_at"] == "2026-01-01T00:00:00"

    def test_empty_when_no_history_dir(self, monkeypatch):
        from assistant import history as hist_mod

        monkeypatch.setattr(hist_mod, "xonsh_history_dir", lambda: None)
        assert hist_mod.steps_from_history() == []

    def test_skips_corrupt_files(self, tmp_path, monkeypatch):
        from assistant import history as hist_mod

        path = tmp_path / "history_json" / "xonsh-bad.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        monkeypatch.setattr(
            hist_mod, "xonsh_history_dir", lambda: tmp_path / "history_json"
        )

        assert hist_mod.steps_from_history("bad") == []
