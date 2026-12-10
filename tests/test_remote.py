"""Fresh registry data without a release: download, save, fall back, never break."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import endofmodel
from endofmodel import Status, check, cli, remote
from endofmodel.registry import _bundled_docs

ROOT = Path(__file__).resolve().parent.parent

# A provider that only exists in the "published" data, so we can tell which data is in use.
NEWCO = {
    "provider": "newco",
    "snapshot_date": "2999-01-01",
    "source_url": "https://example.com/newco",
    "models": [
        {
            "ids": ["newco-old-model"],
            "deprecated_on": "1999-01-01",
            "retires_on": "2000-01-01",
            "replacement": "newco-new-model",
        }
    ],
}


class FakeServer:
    """Stands in for the URL the registry is published at."""

    def __init__(self, providers):
        self.calls = []
        self.fail = False
        self.publish(providers)

    def publish(self, providers):
        self.bundle, self.manifest = remote.build_bundle(providers)

    @property
    def version(self):
        return json.loads(self.manifest)["data_version"]

    def get(self, url, timeout):
        self.calls.append(url.rsplit("/", 1)[-1])
        if self.fail:
            raise OSError("network is unreachable")
        if url.endswith("/manifest.json"):
            return self.manifest
        if url.endswith("/registry.json"):
            return self.bundle
        raise OSError(f"404 {url}")


@pytest.fixture
def server(monkeypatch):
    srv = FakeServer([*_bundled_docs(), NEWCO])
    monkeypatch.setattr(remote, "_get", srv.get)
    monkeypatch.delenv("ENDOFMODEL_OFFLINE")
    return srv


@pytest.fixture
def cache_dir(tmp_path):
    return tmp_path / "cache"


def test_without_download_uses_bundled_data():
    assert check("newco-old-model").status is Status.ACTIVE
    assert endofmodel.data_info().source == "bundled"


def test_refresh_downloads_saves_and_uses_new_data(server, cache_dir):
    r = endofmodel.refresh()
    assert r.status == "updated" and r.data_version == server.version
    assert (cache_dir / "registry.json").is_file()
    assert (cache_dir / "state.json").is_file()
    assert check("newco-old-model").status is Status.RETIRED
    info = endofmodel.data_info()
    assert info.source == "remote" and info.data_version == server.version
    # bundled data still there too (the bundle is a superset)
    assert check("test-retired-model").status is Status.RETIRED


def test_second_refresh_within_a_day_makes_no_network_call(server):
    endofmodel.refresh()
    server.calls.clear()
    assert endofmodel.refresh().status == "skipped"
    assert server.calls == []


def test_after_the_interval_only_the_manifest_is_fetched(server, monkeypatch):
    endofmodel.refresh()
    server.calls.clear()
    monkeypatch.setenv("ENDOFMODEL_REFRESH_HOURS", "0")
    assert endofmodel.refresh().status == "current"
    assert server.calls == ["manifest.json"]


def test_new_published_data_is_picked_up(server, monkeypatch):
    endofmodel.refresh()
    newer = dict(NEWCO, models=[*NEWCO["models"], dict(NEWCO["models"][0], ids=["newco-2"])])
    server.publish([*_bundled_docs(), newer])
    monkeypatch.setenv("ENDOFMODEL_REFRESH_HOURS", "0")
    assert endofmodel.refresh().status == "updated"
    assert check("newco-2").status is Status.RETIRED


def test_saved_copy_survives_a_new_process(server):
    endofmodel.refresh()
    remote.clear_memory()
    endofmodel.reload()  # like a fresh start: reads the saved file
    assert check("newco-old-model").status is Status.RETIRED


def test_offline_with_saved_copy_uses_it(server):
    endofmodel.refresh()
    server.fail = True
    remote.clear_memory()
    r = endofmodel.refresh(force=True)
    assert r.status == "failed" and "unreachable" in r.error
    assert check("newco-old-model").status is Status.RETIRED  # old copy still used


def test_offline_without_saved_copy_uses_bundled(server):
    server.fail = True
    assert endofmodel.refresh().status == "failed"
    assert check("newco-old-model").status is Status.ACTIVE
    assert check("test-retired-model").status is Status.RETIRED


def test_checksum_mismatch_is_rejected(server, cache_dir):
    server.bundle = server.bundle.replace(b"newco-old-model", b"newco-bad-model")
    r = endofmodel.refresh()
    assert r.status == "failed" and "checksum" in r.error
    assert not (cache_dir / "registry.json").exists()


def test_broken_data_is_rejected(server):
    bad = dict(NEWCO, snapshot_date="not-a-date")
    server.publish([*_bundled_docs(), bad])
    assert endofmodel.refresh().status == "failed"
    assert endofmodel.data_info().source == "bundled"


def test_corrupt_saved_file_is_ignored(server, cache_dir):
    endofmodel.refresh()
    (cache_dir / "registry.json").write_text("{not json")
    remote.clear_memory()
    endofmodel.reload()
    assert endofmodel.data_info().source == "bundled"


def test_offline_env_blocks_all_downloads(server, monkeypatch):
    monkeypatch.setenv("ENDOFMODEL_OFFLINE", "1")
    assert endofmodel.refresh(force=True).status == "offline"
    assert server.calls == []


def test_no_writable_folder_keeps_download_in_memory(server, monkeypatch):
    monkeypatch.setattr(remote, "_writable_dir", lambda: None)
    monkeypatch.setattr(remote, "_readable_dir", lambda: None)
    r = endofmodel.refresh()
    assert r.status == "updated" and r.location == "memory"
    assert check("newco-old-model").status is Status.RETIRED
    server.calls.clear()
    assert endofmodel.refresh().status == "skipped"
    assert server.calls == []


def test_bundled_data_newer_than_download_wins(server):
    old = dict(NEWCO, snapshot_date="2000-01-01")
    server.publish([old])
    endofmodel.refresh()
    assert endofmodel.data_info().source == "bundled"


def test_unknown_format_is_ignored(server):
    server.manifest = json.dumps({"format": 2, "data_version": "x"}).encode()
    assert endofmodel.refresh().status == "failed"
    assert server.calls == ["manifest.json"]


def test_library_does_not_download_by_default(server):
    endofmodel.reload()
    assert server.calls == []


def test_library_auto_update_opt_in(server, monkeypatch):
    from endofmodel import registry

    monkeypatch.setenv("ENDOFMODEL_AUTO_UPDATE", "1")
    monkeypatch.setattr(registry, "_auto_checked", False)
    endofmodel.reload()
    assert server.calls == ["manifest.json", "registry.json"]
    assert check("newco-old-model").status is Status.RETIRED


def test_stale_info():
    info = remote.DataInfo("bundled", "v", remote.date(2000, 1, 1), None, None)
    assert info.is_stale and info.age_days > 30


# --------------------------------------------------------------------------- CLI


def test_cli_check_downloads_when_due(server, capsys):
    assert cli.main(["check", "newco-old-model"]) == 1
    assert "newco-old-model" in capsys.readouterr().out
    assert server.calls == ["manifest.json", "registry.json"]


def test_cli_offline_flag(server):
    assert cli.main(["check", "--offline", "newco-old-model"]) == 0
    assert server.calls == []


def test_cli_update(server, capsys):
    assert cli.main(["update"]) == 0
    assert f"Updated to registry {server.version}" in capsys.readouterr().out
    assert cli.main(["update"]) == 0
    assert "Already up to date" in capsys.readouterr().out


def test_cli_update_failure(server, capsys):
    server.fail = True
    assert cli.main(["update"]) == 1
    err = capsys.readouterr().err
    assert "Update failed" in err and "bundled with the package" in err


def test_cli_update_when_offline(capsys):
    assert cli.main(["update"]) == 1
    assert "Downloads are off" in capsys.readouterr().err


def test_cli_version_shows_data_version(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    out = capsys.readouterr().out
    assert out.startswith(f"endofmodel {endofmodel.__version__}, registry ")


def test_cli_warns_when_data_is_old(monkeypatch, capsys):
    old = remote.DataInfo("bundled", "v", remote.date(2000, 1, 1), None, None)
    monkeypatch.setattr(endofmodel.get_registry(), "info", old)
    cli.main(["check", "gpt-x"])
    assert "run `endofmodel update`" in capsys.readouterr().err


# --------------------------------------------------------------------------- published files


def test_published_registry_is_up_to_date():
    """registry/v1/ must match src/endofmodel/data/: run scripts/build_registry.py."""
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.build_registry", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_published_registry_matches_bundled_data():
    raw = (ROOT / "registry" / "v1" / "registry.json").read_bytes()
    manifest = json.loads((ROOT / "registry" / "v1" / "manifest.json").read_text())
    bundle = remote.validate_bundle(json.loads(raw))
    assert manifest["sha256"] == remote.hashlib.sha256(raw).hexdigest()
    assert manifest["data_version"] == bundle["data_version"]
    assert {d["provider"] for d in bundle["providers"]} == {d["provider"] for d in _bundled_docs()}
