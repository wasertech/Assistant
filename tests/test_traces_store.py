"""Tests for :mod:`assistant.traces.store`: the SQLite TraceStore."""
import re
import threading
class TestStore:
    def _store(self, tmp_path):
        from assistant.traces.store import TraceStore

        return TraceStore(db_path=str(tmp_path / "assistant.db"))

    def _step(self, conv_id, idx, model="qwen3.5:latest", execution="nlp", status="ok"):
        from assistant.traces.schema import Step

        return Step(
            conversation_id=conv_id,
            step=idx,
            created_at=f"2026-01-01T00:00:{idx:02d}",
            model=model,
            execution=execution,
            status=status,
            user_msg={"role": "user", "content": f"msg {idx}"},
            assistant={"content": f"answer {idx}", "reasoning": "", "tool_calls": []},
        )

    def test_init_conversation_id_format_and_roundtrip(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="first")

        assert re.fullmatch(r"conv_\d{8}_\d{6}_[a-z0-9]{6}", conv_id)
        conv = store.get_conversation(conv_id)
        assert conv is not None
        assert conv.status == "active"
        assert conv.subject == "first"
        assert conv.n_steps == 0

    def test_get_conversation_missing_returns_none(self, tmp_path):
        store = self._store(tmp_path)
        assert store.get_conversation("conv_does_not_exist") is None

    def test_record_step_increments_and_updates_model(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        rowid = store.record_step(self._step(conv_id, 1, model="qwen3.5:latest"))
        store.record_step(self._step(conv_id, 2, model="other:model"))

        assert isinstance(rowid, int) and rowid > 0
        conv = store.get_conversation(conv_id)
        assert conv.n_steps == 2
        # First model used is remembered.
        assert conv.model == "qwen3.5:latest"
        assert [s.step for s in store.list_steps(conv_id)] == [1, 2]

    def test_list_conversations_filters_status_and_model(self, tmp_path):
        store = self._store(tmp_path)
        c1 = store.init_conversation(subject="a")
        c2 = store.init_conversation(subject="b")
        store.record_step(self._step(c1, 1, model="m1"))
        store.record_step(self._step(c2, 1, model="m2"))
        store.set_status(c2, "closed")

        assert {c.id for c in store.list_conversations(limit=10)} == {c1, c2}
        assert [c.id for c in store.list_conversations(limit=10, status="closed")] == [
            c2
        ]
        assert [c.id for c in store.list_conversations(limit=10, model="m1")] == [c1]

    def test_get_step_and_list_steps(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        store.record_step(self._step(conv_id, 1))
        store.record_step(self._step(conv_id, 2))

        step = store.get_step(conv_id, 2)
        assert step is not None
        assert step.step == 2
        assert step.user_msg == {"role": "user", "content": "msg 2"}
        assert store.get_step(conv_id, 99) is None

    def test_update_step_edits(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        rowid = store.record_step(self._step(conv_id, 1))

        store.update_step_edits(rowid, [{"step": 0}])

        step = store.get_step(conv_id, 1)
        assert step.edits == [{"step": 0}]

    def test_wal_mode_and_thread_safe_writes(self, tmp_path):
        store = self._store(tmp_path)
        conv_id = store.init_conversation(subject="t")
        assert store._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

        errors = []

        def worker(idx):
            try:
                store.record_step(self._step(conv_id, idx + 1))
                store.list_steps(conv_id)
            except Exception as e:  # pragma: no cover - failure surfaces below
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        assert len(store.list_steps(conv_id)) == 8
