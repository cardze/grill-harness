"""Doc size rules: SKILL.md stays <= 100 lines (move detail to reference/);
any reference/*.md over 100 lines must start with an index (links to its own #anchors)."""
import glob
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")
MAX_LINES = 100
INDEX_WITHIN = 20  # the index must start in the first lines of the file


def lines(path):
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def test_skill_md_is_short():
    n = len(lines(os.path.join(ROOT, "SKILL.md")))
    assert n <= MAX_LINES, "SKILL.md has %d lines (max %d): move detail into reference/ and link it" % (n, MAX_LINES)


def test_long_reference_files_have_an_index():
    for path in glob.glob(os.path.join(ROOT, "reference", "*.md")):
        ls = lines(path)
        if len(ls) > MAX_LINES:
            assert any("](#" in l for l in ls[:INDEX_WITHIN]), \
                "%s has %d lines: add an index of links to its sections at the top" % (os.path.basename(path), len(ls))
