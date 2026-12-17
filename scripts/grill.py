#!/usr/bin/env python3
"""grill.py - the harness behind the grill-harness skill.

The script owns the interview: which questions are asked, in what order,
whether an answer is well-formed, and when the interview is over.
The model only talks to the user and turns their replies into JSON.

Commands (all print plain text; the first line is always `STATUS: <word>`):

  init     start a new interview. JSON on stdin: {"topic": str, "nodes": [node, ...]}
  next     show the current round (or the confirm step, or DONE)
  answer   submit answers for the current round. JSON on stdin:
           {"answers": [{"id": str, "answer": str, "source": str?,
                         "new_nodes": [node, ...]?}, ...],
            "drop": [id, ...]?}
  confirm  end-of-interview check. `confirm yes`, or `confirm no` with
           JSON on stdin: {"new_nodes": [node, ...]}
  status   print the whole tree
  reset    delete the state file

node = {"id": str, "question": str, "kind": "decision"|"fact", "deps": [id, ...]}

JSON comes on stdin, or with `--file PATH` (UTF-8, BOM allowed) for
init / answer / confirm. Use --file on Windows PowerShell (no heredoc).

Exit codes: 0 ok (NO_INTERVIEW included), 1 wrong step, 2 rejected input (state NOT changed).
Only standard library. Python 3.8+.
"""

import argparse
import json
import os
import re
import sys

DEFAULT_STATE = os.path.join(".grill", "state.json")
DEFAULT_MAX_PER_ROUND = 4
MAX_FAILURES = 2  # after this many rejected submissions in a row, ask the user to rephrase
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,39}$")
KINDS = ("decision", "fact")


# ---------------------------------------------------------------- state io

def load(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, s):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def by_id(s):
    return {n["id"]: n for n in s["nodes"]}


# ---------------------------------------------------------------- graph

def settled_ids(s):
    return {n["id"] for n in s["nodes"] if n["status"] in ("answered", "dropped")}


def frontier(s):
    done = settled_ids(s)
    return [n for n in s["nodes"]
            if n["status"] == "open" and set(n["deps"]) <= done]


def unlock_score(s, node):
    """How many open nodes (transitively) wait on this node."""
    children = {}
    for m in s["nodes"]:
        for d in m["deps"]:
            children.setdefault(d, []).append(m["id"])
    seen, stack = set(), list(children.get(node["id"], []))
    while stack:
        x = stack.pop()
        if x in seen:
            continue
        seen.add(x)
        stack.extend(children.get(x, []))
    nodes = by_id(s)
    return sum(1 for x in seen if nodes[x]["status"] == "open")


def pick_round(s):
    f = frontier(s)
    order = {n["id"]: i for i, n in enumerate(s["nodes"])}
    f.sort(key=lambda n: (-unlock_score(s, n), order[n["id"]]))
    return [n["id"] for n in f[: s.get("max_per_round", DEFAULT_MAX_PER_ROUND)]]


def find_cycle(nodes):
    """nodes: dict id -> deps. Returns a list of ids forming a cycle, or None."""
    WHITE, GREY, BLACK = 0, 1, 2
    color = {k: WHITE for k in nodes}
    path = []

    def dfs(u):
        color[u] = GREY
        path.append(u)
        for v in nodes.get(u, []):
            if v not in color:
                continue
            if color[v] == GREY:
                return path[path.index(v):] + [v]
            if color[v] == WHITE:
                c = dfs(v)
                if c:
                    return c
        path.pop()
        color[u] = BLACK
        return None

    for k in list(nodes):
        if color[k] == WHITE:
            c = dfs(k)
            if c:
                return c
    return None


# ---------------------------------------------------------------- validation

def check_new_nodes(existing_ids, new_nodes, where):
    """Shape checks for a list of new nodes. Returns (errors, clean_nodes)."""
    errs, clean, seen = [], [], set()
    if not isinstance(new_nodes, list):
        return ["%s: `new_nodes` must be a list" % where], []
    for i, n in enumerate(new_nodes):
        tag = "%s new_nodes[%d]" % (where, i)
        if not isinstance(n, dict):
            errs.append("%s: must be an object like {\"id\":..,\"question\":..,\"kind\":..,\"deps\":[..]}" % tag)
            continue
        nid = n.get("id")
        if not isinstance(nid, str) or not ID_RE.match(nid):
            errs.append("%s: id %r is invalid. Use lowercase letters, digits, - or _, e.g. \"db-choice\"" % (tag, nid))
            continue
        tag = "new node '%s'" % nid
        if nid in existing_ids:
            errs.append("%s: id already exists. Pick a new id" % tag)
        if nid in seen:
            errs.append("%s: id used twice in this submission" % tag)
        seen.add(nid)
        q = n.get("question")
        if not isinstance(q, str) or not q.strip():
            errs.append("%s: needs a non-empty \"question\"" % tag)
        kind = n.get("kind", "decision")
        if kind not in KINDS:
            errs.append("%s: \"kind\" must be \"decision\" or \"fact\", got %r" % (tag, kind))
        deps = n.get("deps", [])
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            errs.append("%s: \"deps\" must be a list of ids" % tag)
            deps = []
        clean.append({"id": nid, "question": (q or "").strip(), "kind": kind,
                      "deps": list(dict.fromkeys(deps)), "status": "open"})
    return errs, clean


def check_deps_and_cycles(old_nodes, new_nodes, prior_errors=False):
    errs = []
    all_ids = {n["id"] for n in old_nodes} | {n["id"] for n in new_nodes}
    for n in new_nodes:
        bad = [d for d in n["deps"] if d not in all_ids]
        if bad:
            errs.append("new node '%s' depends on ids that do not exist: %s. "
                        "Existing ids: %s" % (n["id"], ", ".join(bad), ", ".join(sorted(all_ids))))
        if n["id"] in n["deps"]:
            errs.append("new node '%s' depends on itself" % n["id"])
    if not errs and not prior_errors:
        graph = {n["id"]: n["deps"] for n in old_nodes + new_nodes}
        c = find_cycle(graph)
        if c:
            errs.append("dependency cycle: %s. Remove one of these deps" % " -> ".join(c))
    return errs


def validate_answer(s, r):
    """Returns (errors, plan). Nothing is written unless errors is empty."""
    errs = []
    if not isinstance(r, dict):
        return ["input must be a JSON object like {\"answers\": [...]}"], None
    answers = r.get("answers", [])
    drops = r.get("drop", [])
    if not isinstance(answers, list) or not isinstance(drops, list):
        return ["\"answers\" and \"drop\" must be lists"], None
    if not answers and not drops:
        return ["nothing submitted: \"answers\" is empty"], None

    nodes = by_id(s)
    rnd = s.get("round", [])
    existing = set(nodes)
    seen_ids, all_new = set(), []
    for i, a in enumerate(answers):
        if not isinstance(a, dict):
            errs.append("answers[%d] must be an object like {\"id\":..,\"answer\":..}" % i)
            continue
        aid = a.get("id")
        if aid not in nodes:
            errs.append("answers[%d]: unknown id %r. Current round ids: %s" % (i, aid, ", ".join(rnd) or "(none)"))
            continue
        if aid in seen_ids:
            errs.append("'%s' answered twice in one submission" % aid)
        seen_ids.add(aid)
        if aid not in rnd:
            errs.append("'%s' is not in the current round. Only answer: %s" % (aid, ", ".join(rnd) or "(none - run `next`)"))
        elif nodes[aid]["status"] != "open":
            errs.append("'%s' is already %s" % (aid, nodes[aid]["status"]))
        ans = a.get("answer")
        if not isinstance(ans, str) or not ans.strip():
            errs.append("'%s': \"answer\" must be a non-empty string" % aid)
        if nodes[aid]["kind"] == "fact" and not (isinstance(a.get("source"), str) and a["source"].strip()):
            errs.append("'%s' is a fact: add \"source\" saying where you looked it up (file path, command, URL)" % aid)
        e, clean = check_new_nodes(existing | {n["id"] for n in all_new}, a.get("new_nodes", []), "'%s'" % aid)
        errs += e
        all_new += clean
    for d in drops:
        if d not in rnd:
            errs.append("drop '%s': only ids in the current round can be dropped (%s)" % (d, ", ".join(rnd)))
        elif d in seen_ids:
            errs.append("'%s' is both answered and dropped" % d)
    errs += check_deps_and_cycles(s["nodes"], all_new, prior_errors=bool(errs))
    return errs, {"answers": answers, "drop": drops, "new": all_new}


# ---------------------------------------------------------------- output

def out(lines):
    print("\n".join(lines))


def reject(s, path, errs):
    s["failures"] = s.get("failures", 0) + 1
    save(path, s)
    lines = ["STATUS: REJECTED", "Nothing was saved. Fix these problems and run the same command again:"]
    lines += ["  - " + e for e in errs]
    if s["failures"] >= MAX_FAILURES:
        lines += ["", "STATUS: ASK_USER_TO_REPHRASE",
                  "You failed %d times in a row. Stop retrying. Tell the user you could not "
                  "record the answer and ask them to say it again in other words." % s["failures"]]
        s["failures"] = 0
        save(path, s)
    out(lines)
    return 2


def render_round(s):
    nodes = by_id(s)
    rnd = [nodes[i] for i in s["round"] if nodes[i]["status"] == "open"]
    facts = [n for n in rnd if n["kind"] == "fact"]
    decisions = [n for n in rnd if n["kind"] == "decision"]
    lines = ["STATUS: ROUND", "TOPIC: %s" % s["topic"], ""]
    answered = [n for n in s["nodes"] if n["status"] == "answered"]
    if answered:
        lines.append("ALREADY SETTLED (do not ask again):")
        for n in answered:
            lines.append("  - %s: %s" % (n["id"], n["answer"]))
        lines.append("")
    if facts:
        lines.append("STEP A - LOOK THESE UP YOURSELF (never ask the user). "
                     "Read files / run commands / search, then submit them with `answer` incl. \"source\":")
        for n in facts:
            lines.append("  [%s] %s" % (n["id"], n["question"]))
        lines.append("")
    if decisions:
        lines.append("STEP %s - ASK THE USER THESE %d QUESTION(S) IN ONE MESSAGE, in this order, "
                     "numbered Q1..Q%d, each with your recommended answer:" % ("B" if facts else "A", len(decisions), len(decisions)))
        for i, n in enumerate(decisions, 1):
            lines.append("  Q%d [%s] %s" % (i, n["id"], n["question"]))
        lines.append("")
        lines.append("Then STOP and wait for the user's reply. Do not ask anything else.")
    return lines


def render_confirm(s):
    lines = ["STATUS: CONFIRM", "TOPIC: %s" % s["topic"],
             "Every branch is settled. Show the user this summary and ask: "
             "\"Do we have a shared understanding? Anything missing or wrong?\"", ""]
    for n in s["nodes"]:
        if n["status"] == "answered":
            lines.append("  - %s: %s" % (n["question"], n["answer"]))
        elif n["status"] == "dropped":
            lines.append("  - %s: (dropped)" % n["question"])
    lines += ["", "If the user agrees: run `confirm yes`.",
              "If not: run `confirm no` with {\"new_nodes\": [...]} for what is missing."]
    return lines


# ---------------------------------------------------------------- commands

def read_stdin_json(args):
    """JSON from --file (UTF-8, BOM allowed: PowerShell 5.1 writes one) or else stdin."""
    src = "stdin"
    if getattr(args, "file", None):
        src = args.file
        try:
            with open(args.file, encoding="utf-8-sig") as f:
                raw = f.read()
        except (OSError, UnicodeDecodeError) as e:
            return None, "cannot read --file %s: %s" % (args.file, e)
    else:
        raw = sys.stdin.read()
    if not raw.strip():
        return None, "no JSON in %s" % src
    try:
        return json.loads(raw), None
    except json.JSONDecodeError as e:
        return None, "%s is not valid JSON: %s (line %d col %d)" % (src, e.msg, e.lineno, e.colno)


def cmd_init(path, args):
    if load(path) is not None and not args.force:
        out(["STATUS: EXISTS", "An interview is already saved at %s. Run `next` to continue it, "
             "or `reset` first if the user wants to start over." % path])
        return 1
    r, err = read_stdin_json(args)
    if err:
        out(["STATUS: REJECTED", "  - " + err])
        return 2
    errs = []
    topic = r.get("topic") if isinstance(r, dict) else None
    if not isinstance(topic, str) or not topic.strip():
        errs.append("\"topic\" must be a non-empty string")
    e, clean = check_new_nodes(set(), (r or {}).get("nodes", []) if isinstance(r, dict) else [], "init")
    errs += e
    if not clean and not e:
        errs.append("\"nodes\" must contain at least one question")
    if not errs:
        errs += check_deps_and_cycles([], clean)
    if not errs and not [n for n in clean if not n["deps"]]:
        errs.append("at least one node must have no deps, otherwise nothing can be asked")
    if errs:
        out(["STATUS: REJECTED", "Nothing was saved. Fix and run `init` again:"] + ["  - " + x for x in errs])
        return 2
    s = {"version": 1, "topic": topic.strip(), "phase": "interview",
         "max_per_round": args.max_per_round, "round": [], "failures": 0, "nodes": clean}
    save(path, s)
    out(["STATUS: OK", "Interview started with %d question(s). Now run `next`." % len(clean)])
    return 0


def cmd_next(path, args):
    s = load(path)
    if s is None:
        out(["STATUS: NO_INTERVIEW", "No interview yet. Build the first questions and run `init`."])
        return 0
    if s["phase"] == "done":
        out(["STATUS: DONE", "The interview is finished and confirmed. You may now act on it."])
        return 0
    if s["phase"] == "confirm":
        out(render_confirm(s))
        return 0
    nodes = by_id(s)
    s["round"] = [i for i in s.get("round", []) if nodes[i]["status"] == "open"]
    if not s["round"]:
        s["round"] = pick_round(s)
    if not s["round"]:
        s["phase"] = "confirm"
        save(path, s)
        out(render_confirm(s))
        return 0
    save(path, s)
    out(render_round(s))
    return 0


def cmd_answer(path, args):
    s = load(path)
    if s is None or s["phase"] != "interview":
        out(["STATUS: WRONG_STEP", "There is no open round. Run `next` to see what to do."])
        return 1
    if not s.get("round"):
        out(["STATUS: WRONG_STEP", "No round has been asked yet. Run `next` first."])
        return 1
    r, err = read_stdin_json(args)
    if err:
        return reject(s, path, [err])
    errs, plan = validate_answer(s, r)
    if errs:
        return reject(s, path, errs)
    nodes = by_id(s)
    for a in plan["answers"]:
        n = nodes[a["id"]]
        n["status"] = "answered"
        n["answer"] = a["answer"].strip()
        if a.get("source"):
            n["source"] = a["source"].strip()
    for d in plan["drop"]:
        nodes[d]["status"] = "dropped"
    s["nodes"] += plan["new"]
    s["failures"] = 0
    left = [i for i in s["round"] if nodes[i]["status"] == "open"]
    s["round"] = left
    save(path, s)
    msg = ["STATUS: OK", "Saved %d answer(s), %d dropped, %d new question(s) added."
           % (len(plan["answers"]), len(plan["drop"]), len(plan["new"]))]
    if left:
        msg.append("Still open in this round: %s. Get those answers (look up facts yourself, "
                   "ask the user only for decisions), then `answer` again." % ", ".join(left))
    else:
        msg.append("Round complete. Run `next` now.")
    out(msg)
    return 0


def cmd_confirm(path, args):
    s = load(path)
    if s is None or s["phase"] != "confirm":
        out(["STATUS: WRONG_STEP", "Not at the confirm step. Run `next`."])
        return 1
    if args.verdict == "yes":
        s["phase"] = "done"
        save(path, s)
        out(["STATUS: DONE", "Confirmed. The interview is over; you may now act on the plan."])
        return 0
    r, err = read_stdin_json(args)
    if err:
        return reject(s, path, [err + ". `confirm no` needs {\"new_nodes\": [...]} with what is missing"])
    e, clean = check_new_nodes(set(by_id(s)), (r or {}).get("new_nodes", []) if isinstance(r, dict) else [], "confirm")
    if not clean and not e:
        e.append("`confirm no` needs at least one new node in \"new_nodes\"")
    if not e:
        e += check_deps_and_cycles(s["nodes"], clean)
    if e:
        return reject(s, path, e)
    s["nodes"] += clean
    s["phase"] = "interview"
    s["round"] = []
    s["failures"] = 0
    save(path, s)
    out(["STATUS: OK", "Added %d question(s). Run `next`." % len(clean)])
    return 0


def cmd_status(path, args):
    s = load(path)
    if s is None:
        out(["STATUS: NO_INTERVIEW"])
        return 0
    f = {n["id"] for n in frontier(s)}
    lines = ["STATUS: %s" % s["phase"].upper(), "TOPIC: %s" % s["topic"]]
    for n in s["nodes"]:
        mark = {"answered": "x", "dropped": "-"}.get(n["status"], "*" if n["id"] in f else " ")
        lines.append("  [%s] %-20s %-8s deps=%s  %s%s" % (
            mark, n["id"], n["kind"], ",".join(n["deps"]) or "-", n["question"],
            ("  => " + n["answer"]) if n.get("answer") else ""))
    lines.append("legend: x answered, - dropped, * askable now, blank = waiting on deps")
    out(lines)
    return 0


def cmd_reset(path, args):
    if os.path.exists(path):
        os.remove(path)
    out(["STATUS: OK", "State removed."])
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Grilling interview harness")
    p.add_argument("--state", default=os.environ.get("GRILL_STATE", DEFAULT_STATE),
                   help="state file (default .grill/state.json in the current directory)")
    sub = p.add_subparsers(dest="cmd")
    fp = argparse.ArgumentParser(add_help=False)
    fp.add_argument("--file", help="read the JSON from this UTF-8 file instead of stdin")
    pi = sub.add_parser("init", parents=[fp])
    pi.add_argument("--max-per-round", type=int, default=DEFAULT_MAX_PER_ROUND)
    pi.add_argument("--force", action="store_true")
    sub.add_parser("next")
    sub.add_parser("answer", parents=[fp])
    pc = sub.add_parser("confirm", parents=[fp])
    pc.add_argument("verdict", choices=["yes", "no"])
    sub.add_parser("status")
    sub.add_parser("reset")
    a = p.parse_args(argv)
    cmds = {"init": cmd_init, "next": cmd_next, "answer": cmd_answer,
            "confirm": cmd_confirm, "status": cmd_status, "reset": cmd_reset}
    if a.cmd not in cmds:
        p.print_help()
        return 1
    return cmds[a.cmd](a.state, a)


if __name__ == "__main__":
    # a piped stdout on Windows uses the ANSI code page (e.g. cp1252) and crashes on Chinese
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
