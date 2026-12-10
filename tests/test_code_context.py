"""Source windows built from traceback frames (pure logic, no network)."""

from src.services.code_context import (
    CodeContextLimits,
    build_code_context,
    build_window,
    map_path,
    parse_frames,
)
from src.services.policy_engine import PatchPolicyEngine

TRACE = """Traceback (most recent call last):
  File "/app/src/main.py", line 10, in <module>
    run()
  File "/usr/local/lib/python3.12/site-packages/flask/app.py", line 1, in wsgi
    x()
  File "<frozen runpy>", line 5, in _run
  File "/app/src/core/rate_limiter.py", line 23, in <module>
    _LLM = env_int("X", 10)
  File "/app/src/core/envparse.py", line 51, in env_int
    raise ConfigError("bad")
ConfigError: bad
"""
SOURCE = "\n".join(f"line {n}" for n in range(1, 101)) + "\n"
FILES = {
    "src/core/envparse.py": SOURCE,
    "src/core/rate_limiter.py": SOURCE,
    "src/main.py": SOURCE,
}


def _ctx(files, readable=lambda p: True, limits=None):
    return build_code_context(
        TRACE,
        prefixes=["/app/"],
        is_readable=readable,
        read_file=files.get,
        limits=limits,
    )


def test_parse_frames_innermost_first_and_skips_libraries():
    frames = parse_frames(TRACE)
    assert [(f.path, f.line) for f in frames] == [
        ("/app/src/core/envparse.py", 51),
        ("/app/src/core/rate_limiter.py", 23),
        ("/app/src/main.py", 10),
    ]


def test_parse_frames_drops_repeated_frames():
    trace = 'File "/app/a.py", line 3, in f\n' * 3
    assert len(parse_frames(trace)) == 1


def test_map_path_uses_configured_prefix():
    assert map_path("/opt/render/project/src/app.py", ["/opt/render/project/src"]) == "app.py"


def test_map_path_rejects_unsafe_remainder():
    assert map_path("/app/../x.py", ["/app"]) is None


def test_map_path_tail_match_needs_a_single_file():
    tree = ["src/core/utils.py", "src/web/utils.py", "src/core/envparse.py"]
    assert map_path("/app/src/core/envparse.py", [], lambda: tree) == "src/core/envparse.py"
    assert map_path("/app/src/core/utils.py", [], lambda: tree) == "src/core/utils.py"
    assert map_path("/app/utils.py", [], lambda: tree) is None


def test_map_path_without_prefix_or_file_list_is_none():
    assert map_path("/app/x.py", []) is None


def test_build_window_marks_failing_line_and_keeps_indentation():
    text = "def f():\n    if x:\n        raise E\n    return 1\n"
    built = build_window(text, 3, 1)
    assert built is not None
    body, first, last = built
    assert (first, last) == (2, 4)
    assert body.splitlines() == [
        " 2| " + " " * 4 + "if x:",
        ">3| " + " " * 8 + "raise E",
        " 4| " + " " * 4 + "return 1",
    ]


def test_build_window_does_not_invent_a_line_after_the_last():
    built = build_window("a\nb\n", 2, 5)
    assert built is not None
    assert built[2] == 2


def test_build_window_line_outside_file_is_none():
    assert build_window("a\nb\n", 3, 2) is None
    assert build_window("a\n", 0, 1) is None


def test_build_window_normalises_crlf():
    built = build_window("a\r\nb\r\n", 1, 0)
    assert built is not None
    assert "\r" not in built[0]


def test_context_has_windows_innermost_first():
    ctx = _ctx(FILES)
    assert ctx is not None
    assert [w.path for w in ctx.windows] == [
        "src/core/envparse.py",
        "src/core/rate_limiter.py",
        "src/main.py",
    ]
    assert ">51| line 51" in ctx.text


def test_context_respects_max_frames():
    ctx = _ctx(FILES, limits=CodeContextLimits(max_frames=1))
    assert ctx is not None
    assert len(ctx.windows) == 1


def test_context_skips_unreadable_and_missing_files():
    ctx = _ctx({"src/main.py": SOURCE}, readable=lambda p: p != "src/core/envparse.py")
    assert ctx is not None
    assert [w.path for w in ctx.windows] == ["src/main.py"]


def test_context_is_none_when_nothing_is_usable():
    assert _ctx({}) is None


def test_context_drops_outer_frames_when_over_budget():
    one = _ctx(FILES, limits=CodeContextLimits(max_frames=1))
    assert one is not None
    cap = one.windows[0].size_bytes + 10
    ctx = _ctx(FILES, limits=CodeContextLimits(max_bytes=cap))
    assert ctx is not None
    assert [w.path for w in ctx.windows] == ["src/core/envparse.py"]
    assert ctx.dropped_frames == 1


def test_context_never_cuts_a_window_to_fit():
    assert _ctx(FILES, limits=CodeContextLimits(max_bytes=10)) is None


def test_context_reads_each_file_once():
    calls: list[str] = []

    def reader(path: str) -> str:
        calls.append(path)
        return SOURCE

    trace = 'File "/app/src/a.py", line 5, in f\nFile "/app/src/a.py", line 9, in g\n'
    build_code_context(trace, prefixes=["/app/"], is_readable=lambda p: True, read_file=reader)
    assert calls == ["src/a.py"]


def test_policy_reads_only_what_it_could_patch():
    policy = PatchPolicyEngine(require_policy=True)
    assert policy.is_readable("src/core/envparse.py")
    assert policy.is_readable("tests/test_x.py")
    for bad in ["srcx/a.py", "README.md", ".env", "infra/x.py", "src/../.env", "/app/src/a.py", ""]:
        assert not policy.is_readable(bad), bad
