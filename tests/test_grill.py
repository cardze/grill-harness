import io
import json
import os
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import grill  # noqa: E402


def run(tmp_path, monkeypatch, *argv, stdin=None):
    state = str(tmp_path / "state.json")
    monkeypatch.setattr(sys, "stdin", io.StringIO("" if stdin is None else
                                                  (stdin if isinstance(stdin, str) else json.dumps(stdin))))
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = grill.main(["--state", state] + list(argv))
    return code, buf.getvalue()


def state(tmp_path):
    return json.load(open(tmp_path / "state.json", encoding="utf-8"))


TREE = {"topic": "internal tool", "nodes": [
    {"id": "goal", "question": "What is it for?", "deps": []},
    {"id": "db", "question": "Which DB?", "deps": ["goal"]},
    {"id": "auth", "question": "Auth?", "deps": ["goal", "db"]},
    {"id": "lang", "question": "Repo language?", "kind": "fact", "deps": []},
]}


def test_init_and_first_round(tmp_path, monkeypatch):
    code, o = run(tmp_path, monkeypatch, "init", stdin=TREE)
    assert code == 0 and "STATUS: OK" in o
    code, o = run(tmp_path, monkeypatch, "next")
    assert o.startswith("STATUS: ROUND")
    assert state(tmp_path)["round"] == ["goal", "lang"]  # goal unlocks 2, lang 0
    assert "LOOK THESE UP" in o and "[lang]" in o and "Q1 [goal]" in o
    assert "[db]" not in o


def test_next_is_idempotent_for_resume(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    _, a = run(tmp_path, monkeypatch, "next")
    _, b = run(tmp_path, monkeypatch, "next")
    assert a == b


def test_max_per_round(tmp_path, monkeypatch):
    tree = {"topic": "t", "nodes": [{"id": "q%d" % i, "question": "?", "deps": []} for i in range(6)]}
    run(tmp_path, monkeypatch, "init", "--max-per-round", "3", stdin=tree)
    run(tmp_path, monkeypatch, "next")
    assert len(state(tmp_path)["round"]) == 3


def test_reject_not_in_round_and_state_unchanged(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    run(tmp_path, monkeypatch, "next")
    before = state(tmp_path)["nodes"]
    code, o = run(tmp_path, monkeypatch, "answer", stdin={"answers": [{"id": "db", "answer": "pg"}]})
    assert code == 2 and "not in the current round" in o
    assert state(tmp_path)["nodes"] == before


def test_fact_needs_source(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    run(tmp_path, monkeypatch, "next")
    code, o = run(tmp_path, monkeypatch, "answer", stdin={"answers": [{"id": "lang", "answer": "py"}]})
    assert code == 2 and "source" in o


def test_partial_then_complete_round(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    run(tmp_path, monkeypatch, "next")
    code, o = run(tmp_path, monkeypatch, "answer",
                  stdin={"answers": [{"id": "lang", "answer": "python", "source": "pyproject.toml"}]})
    assert code == 0 and "Still open in this round: goal" in o
    _, o = run(tmp_path, monkeypatch, "next")
    assert "Q1 [goal]" in o and "[lang]" not in o.split("ALREADY SETTLED")[1].split("STEP")[1]
    code, o = run(tmp_path, monkeypatch, "answer", stdin={"answers": [{"id": "goal", "answer": "internal"}]})
    assert "Round complete" in o
    run(tmp_path, monkeypatch, "next")
    assert state(tmp_path)["round"] == ["db"]


def test_new_nodes_validation(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    run(tmp_path, monkeypatch, "next")
    bad = {"answers": [{"id": "goal", "answer": "x", "new_nodes": [
        {"id": "db", "question": "dup", "deps": []},
        {"id": "cache", "question": "Cache?", "deps": ["nope"]},
    ]}]}
    code, o = run(tmp_path, monkeypatch, "answer", stdin=bad)
    assert code == 2 and "already exists" in o and "do not exist: nope" in o


def test_cycle_rejected(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    run(tmp_path, monkeypatch, "next")
    bad = {"answers": [{"id": "goal", "answer": "x", "new_nodes": [
        {"id": "a", "question": "A?", "deps": ["b"]},
        {"id": "b", "question": "B?", "deps": ["a"]},
    ]}]}
    code, o = run(tmp_path, monkeypatch, "answer", stdin=bad)
    assert code == 2 and "cycle" in o


def test_init_cycle_and_bad_json(tmp_path, monkeypatch):
    code, o = run(tmp_path, monkeypatch, "init", stdin={"topic": "t", "nodes": [
        {"id": "a", "question": "?", "deps": ["b"]}, {"id": "b", "question": "?", "deps": ["a"]}]})
    assert code == 2
    code, o = run(tmp_path, monkeypatch, "init", stdin="{not json")
    assert code == 2 and "not valid JSON" in o


def test_two_failures_ask_user(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    run(tmp_path, monkeypatch, "next")
    _, o1 = run(tmp_path, monkeypatch, "answer", stdin="oops")
    assert "ASK_USER_TO_REPHRASE" not in o1
    _, o2 = run(tmp_path, monkeypatch, "answer", stdin="oops")
    assert "ASK_USER_TO_REPHRASE" in o2
    _, o3 = run(tmp_path, monkeypatch, "answer", stdin="oops")
    assert "ASK_USER_TO_REPHRASE" not in o3  # counter reset


def test_full_run_confirm_no_then_yes(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin={"topic": "t", "nodes": [{"id": "a", "question": "A?", "deps": []}]})
    run(tmp_path, monkeypatch, "next")
    run(tmp_path, monkeypatch, "answer", stdin={"answers": [{"id": "a", "answer": "yes"}]})
    _, o = run(tmp_path, monkeypatch, "next")
    assert o.startswith("STATUS: CONFIRM")
    code, o = run(tmp_path, monkeypatch, "answer", stdin={"answers": [{"id": "a", "answer": "x"}]})
    assert code == 1
    code, o = run(tmp_path, monkeypatch, "confirm", "no", stdin={"new_nodes": [{"id": "b", "question": "B?", "deps": ["a"]}]})
    assert code == 0
    _, o = run(tmp_path, monkeypatch, "next")
    assert "Q1 [b]" in o
    run(tmp_path, monkeypatch, "answer", stdin={"answers": [{"id": "b", "answer": "ok"}]})
    run(tmp_path, monkeypatch, "next")
    code, o = run(tmp_path, monkeypatch, "confirm", "yes")
    assert o.startswith("STATUS: DONE")
    _, o = run(tmp_path, monkeypatch, "next")
    assert o.startswith("STATUS: DONE")


def test_drop(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    run(tmp_path, monkeypatch, "next")
    code, o = run(tmp_path, monkeypatch, "answer", stdin={"answers": [
        {"id": "lang", "answer": "py", "source": "ls"}], "drop": ["goal"]})
    assert code == 0
    run(tmp_path, monkeypatch, "next")
    assert state(tmp_path)["round"] == ["db"]  # dropped counts as settled


def test_init_refuses_overwrite(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, "init", stdin=TREE)
    code, o = run(tmp_path, monkeypatch, "init", stdin=TREE)
    assert code == 1 and "EXISTS" in o


def test_no_interview_exits_0(tmp_path, monkeypatch):
    code, o = run(tmp_path, monkeypatch, "next")
    assert code == 0 and o.startswith("STATUS: NO_INTERVIEW")


def test_file_with_bom_and_chinese(tmp_path, monkeypatch):
    f = tmp_path / "input.json"
    tree = {"topic": "繁中主題", "nodes": [{"id": "a", "question": "要用哪個資料庫？", "deps": []}]}
    f.write_bytes(b"\xef\xbb\xbf" + json.dumps(tree, ensure_ascii=False).encode("utf-8"))
    code, o = run(tmp_path, monkeypatch, "init", "--file", str(f))
    assert code == 0, o
    run(tmp_path, monkeypatch, "next")
    f.write_text(json.dumps({"answers": [{"id": "a", "answer": "PostgreSQL，因為團隊熟"}]}, ensure_ascii=False),
                 encoding="utf-8")
    code, o = run(tmp_path, monkeypatch, "answer", "--file", str(f))
    assert code == 0, o
    assert state(tmp_path)["topic"] == "繁中主題"
    assert state(tmp_path)["nodes"][0]["answer"] == "PostgreSQL，因為團隊熟"


def test_missing_file_is_rejected(tmp_path, monkeypatch):
    code, o = run(tmp_path, monkeypatch, "init", "--file", str(tmp_path / "nope.json"))
    assert code == 2 and "cannot read --file" in o
