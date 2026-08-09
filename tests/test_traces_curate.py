"""Tests for the interactive curation wizard (assistant/traces/curate.py)."""

import pytest


def _store(tmp_path):
    from assistant.traces.store import TraceStore

    return TraceStore(db_path=str(tmp_path / "assistant.db"))


def _step(conv_id, idx, content="answer", status="ok"):
    from assistant.traces.schema import Step

    return Step(
        conversation_id=conv_id,
        step=idx,
        created_at=f"2026-01-01T00:00:0{idx}",
        model="m",
        execution="nlp",
        status=status,
        user_msg={"role": "user", "content": f"msg {idx}"},
        assistant={"content": content, "reasoning": "", "tool_calls": []},
    )


@pytest.fixture
def select_queue(monkeypatch):
    """questionary.select fake driven by a queue of choice labels.

    An exhausted queue returns ``None`` (like a Ctrl-C), which the wizard
    maps to ``quit`` / ``leave pending`` — so tests only queue the answers
    they care about and later prompts (e.g. the final status question) no-op.
    """

    queue = []

    class FakeSelect:
        def __init__(self, *args, **kwargs):
            pass

        def ask(self):
            return queue.pop(0) if queue else None

    monkeypatch.setattr("questionary.select", FakeSelect)
    return queue


class TestCurateSkeleton:
    def _conversation(self, tmp_path, n_steps=2):
        store = _store(tmp_path)
        conv_id = store.init_conversation(subject="s")
        for i in range(1, n_steps + 1):
            store.record_step(_step(conv_id, i))
        return store, conv_id

    def test_renders_header_and_navigates(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["suivant", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        rendered = "\n".join(logs)
        assert f"Conv `{conv_id}`" in rendered
        assert "step 1/2" in rendered
        assert "step 2/2" in rendered
        assert "msg 1" in rendered
        assert "msg 2" in rendered

    def test_prev_stays_on_first_step(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["précédent", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert logs[0] == logs[1]  # both renders show step 1

    def test_refuse_marks_step(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["marquer refusé", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert store.get_step(conv_id, 1).status == "refused"
        assert "refused" in logs[1]

    def test_delete_soft_removes_and_advances(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        logs = []
        select_queue.extend(["supprimer ce step", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert store.get_step(conv_id, 1) is None
        assert [s.step for s in store.list_steps(conv_id)] == [2]
        assert "step 1/1" in logs[1]
        assert "msg 2" in logs[1]

    def test_regen_appends_and_shows_new_step(
        self, tmp_path, select_queue, monkeypatch
    ):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)

        def fake_regen(conv_id, step_idx):
            new = _step(conv_id, 3, content="regenerated")
            store.record_step(new)  # real regenerate_step persists its result
            return new

        monkeypatch.setattr("assistant.traces.cmd.regenerate_step", fake_regen)
        logs = []
        select_queue.extend(["régénérer (LLM)", "quitter"])
        curate_conversation(conv_id, store.list_steps(conv_id), store, log=logs.append)
        assert [s.step for s in store.list_steps(conv_id)] == [1, 2, 3]
        assert "regenerated" in logs[1]
        assert "step 2/3" in logs[1]

    def test_quit_leaves_conversation_status_unchanged(self, tmp_path, select_queue):
        from assistant.traces.curate import curate_conversation

        store, conv_id = self._conversation(tmp_path)
        select_queue.append("quitter")
        curate_conversation(conv_id, store.list_steps(conv_id), store)
        assert store.get_conversation(conv_id).status == "active"

    def test_ask_action_unknown_choice_maps_to_quit(self, monkeypatch):
        class FakeSelect:
            def __init__(self, *args, **kwargs):
                pass

            def ask(self):
                return "choix inconnu"

        monkeypatch.setattr("questionary.select", FakeSelect)
        from assistant.traces.curate import _ask_action

        assert _ask_action(1, 3) == "quit"
