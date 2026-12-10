import base64
from types import SimpleNamespace

import pytest

from src.integrations import github_client as gh_mod
from src.integrations.github_client import GitHubClient


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(gh_mod.settings, "github_token", "token")
    monkeypatch.setattr(gh_mod.settings, "github_repo", "owner/repo")
    return GitHubClient()


def _file(raw, size=None, kind="file"):
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    return SimpleNamespace(
        type=kind,
        size=len(data) if size is None else size,
        content=base64.b64encode(data).decode(),
    )


def _repo(**kwargs):
    return SimpleNamespace(default_branch="main", **kwargs)


def test_read_file_returns_text(client):
    client._repo = _repo(get_contents=lambda path, ref=None: _file("x = 1\n"))
    assert client.read_file("src/a.py") == "x = 1\n"


def test_read_file_uses_the_default_branch(client):
    seen = {}

    def get_contents(path, ref=None):
        seen["ref"] = ref
        return _file("x = 1\n")

    client._repo = _repo(get_contents=get_contents)
    client.read_file("src/a.py")
    assert seen["ref"] == "main"


def test_read_file_directory_is_none(client):
    client._repo = _repo(get_contents=lambda path, ref=None: [])
    assert client.read_file("src") is None


def test_read_file_too_big_is_none(client):
    client._repo = _repo(get_contents=lambda path, ref=None: _file("x", size=300_000))
    assert client.read_file("src/a.py") is None


def test_read_file_not_utf8_is_none(client):
    client._repo = _repo(get_contents=lambda path, ref=None: _file(b"\xff\xfe\x00"))
    assert client.read_file("src/a.py") is None


def test_read_file_api_error_is_none(client):
    def boom(path, ref=None):
        raise RuntimeError("boom")

    client._repo = _repo(get_contents=boom)
    assert client.read_file("src/a.py") is None


def _tree(entries, truncated=False):
    return lambda ref, recursive=False: SimpleNamespace(
        tree=[SimpleNamespace(path=p, type=t) for p, t in entries],
        raw_data={"truncated": truncated},
    )


def test_list_paths_returns_files_only(client):
    client._repo = _repo(get_git_tree=_tree([("src/a.py", "blob"), ("src", "tree")]))
    assert client.list_paths() == ["src/a.py"]


def test_list_paths_truncated_tree_is_none(client):
    client._repo = _repo(get_git_tree=_tree([("src/a.py", "blob")], truncated=True))
    assert client.list_paths() is None


def test_list_paths_api_error_is_none(client):
    def boom(ref, recursive=False):
        raise RuntimeError("boom")

    client._repo = _repo(get_git_tree=boom)
    assert client.list_paths() is None
