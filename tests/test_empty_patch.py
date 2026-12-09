"""Empty proposed_patch is a valid answer when the model cannot see the real source."""

import json
from types import SimpleNamespace

from src.integrations.llm_client import _incident_prompt, _try_parse_json

DIFF = (
    "--- a/src/app.py\n"
    "+++ b/src/app.py\n"
    "@@ -1,2 +1,3 @@\n"
    " def f(x):\n"
    "+    x = x or 0\n"
    "     return x\n"
)


def _raw(**overrides):
    data = {
        "summary": "Division by zero in handler",
        "code_fix": "Guard the divisor before dividing.",
        "config_change": "None.",
        "confidence": 0.6,
        "risks": "Low.",
        "patch_file": "",
        "proposed_patch": "",
        "test_guidance": "1. Call the handler with divisor 0 and expect HTTP 400.",
    }
    data.update(overrides)
    return json.dumps(data)


def test_empty_patch_is_accepted_and_becomes_none():
    result = _try_parse_json(_raw(), source="provider")
    assert result is not None
    assert result.proposed_patch is None
    assert result.patch_file is None
    assert result.proposed_code_fix == "Guard the divisor before dividing."


def test_whitespace_only_patch_counts_as_empty():
    raw = _raw(proposed_patch="  \n", patch_file="src/app.py")
    result = _try_parse_json(raw, source="provider")
    assert result is not None
    assert result.proposed_patch is None
    assert result.patch_file is None


def test_real_diff_is_kept_unchanged():
    raw = _raw(proposed_patch=DIFF, patch_file="src/app.py")
    result = _try_parse_json(raw, source="provider")
    assert result is not None
    assert result.proposed_patch == DIFF
    assert result.patch_file == "src/app.py"


def test_patch_without_patch_file_is_rejected():
    raw = _raw(proposed_patch=DIFF, patch_file="")
    assert _try_parse_json(raw, source="provider") is None


def test_prompt_tells_model_not_to_guess(monkeypatch):
    target = "src.core.sanitizer.sanitize_incident_for_prompt"
    monkeypatch.setattr(target, lambda t, s, c: (t, s, c))
    incident = SimpleNamespace(
        incident_id="inc-1",
        severity="high",
        trigger_line="boom",
        stacktrace="Traceback (most recent call last): ...",
        context_before_error="ctx",
    )
    prompt = _incident_prompt(incident)
    assert "Never guess or invent source lines" in prompt
    assert "set proposed_patch and patch_file to empty" in prompt
