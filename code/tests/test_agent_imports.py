"""The model agent interprets the words itself: the rule-based reader is gone and nothing may bring it back."""
import ast

from tests.conftest import CODE_DIR

# Modules that sit between a typed message and the answer. None of them may match patterns against the words.
ON_THE_WAY = ("campaign_agent/application/service.py", "campaign_agent/application/agent_turn.py",
              "campaign_agent/agent/loop.py", "campaign_agent/agent/prompting.py", "campaign_agent/agent/state.py")


def imported(path) -> set:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {name.name for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            found |= {node.module or ""} | {name.name for name in node.names}
    return found


def test_the_rule_reader_is_gone():
    assert not (CODE_DIR / "campaign_agent" / "legacy_rules").exists()
    for source in (CODE_DIR / "campaign_agent").rglob("*.py"):
        assert not [name for name in imported(source) if "legacy_rules" in name], source


def test_nothing_between_a_message_and_its_answer_uses_patterns():
    for name in ON_THE_WAY:
        assert "re" not in imported(CODE_DIR / name), name
