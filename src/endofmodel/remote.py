"""Fresh registry data without a new release.

The registry also lives at a fixed URL (``registry/v1/`` in the GitHub repo), updated every
time a data change is merged. This module downloads it, keeps a copy on disk, and hands it
to :mod:`endofmodel.registry`, which prefers it to the data bundled in the package.

Order of preference when loading data:

1. files in ``ENDOFMODEL_REGISTRY_DIR`` (always applied on top),
2. the downloaded copy (fresh, or the last one saved),
3. the data bundled in the installed package.

Network rules:

* Only a GET of two public files. No user data is sent.
* At most one check per ``ENDOFMODEL_REFRESH_HOURS`` (default 24), and only when endofmodel
  is used: nothing runs in the background.
* Short timeout. Any failure (offline, firewall, bad file) falls back silently; nothing
  ever raises into the caller.
* ``ENDOFMODEL_OFFLINE=1`` turns all downloads off.

Where the copy is saved: ``ENDOFMODEL_CACHE_DIR``, else the user cache folder
(``~/.cache/endofmodel``, ``%LOCALAPPDATA%\\endofmodel`` on Windows), else the temp folder.
If no folder is writable the download is kept in memory for the life of the process.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

logger = logging.getLogger("endofmodel")

FORMAT = 1  # bump only for a breaking change, and publish it under a new /vN/ path
DEFAULT_URL = "https://raw.githubusercontent.com/Agentdrops/endofmodel/main/registry/v1"

ENV_URL = "ENDOFMODEL_REGISTRY_URL"
ENV_OFFLINE = "ENDOFMODEL_OFFLINE"
ENV_AUTO = "ENDOFMODEL_AUTO_UPDATE"
ENV_CACHE = "ENDOFMODEL_CACHE_DIR"
ENV_HOURS = "ENDOFMODEL_REFRESH_HOURS"

BUNDLE_FILE = "registry.json"
MANIFEST_FILE = "manifest.json"
STATE_FILE = "state.json"
TIMEOUT = 2.0
STALE_DAYS = 30

_lock = threading.Lock()
_memory: dict | None = None  # bundle kept in memory when no folder is writable
_memory_checked: float | None = None


# --------------------------------------------------------------------------- settings


def _truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def offline() -> bool:
    return _truthy(ENV_OFFLINE)


def auto_update_enabled() -> bool:
    """Library default: off (no surprise network calls inside apps)."""
    return _truthy(ENV_AUTO) and not offline()


def base_url() -> str:
    return os.environ.get(ENV_URL, DEFAULT_URL).rstrip("/")


def refresh_seconds() -> float:
    try:
        return max(0.0, float(os.environ.get(ENV_HOURS, "24"))) * 3600
    except ValueError:
        return 24 * 3600.0


def _candidate_dirs() -> list[Path]:
    if os.environ.get(ENV_CACHE):
        return [Path(os.environ[ENV_CACHE]).expanduser()]
    dirs = []
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        dirs.append(Path(os.environ["LOCALAPPDATA"]) / "endofmodel")
    elif os.environ.get("XDG_CACHE_HOME"):
        dirs.append(Path(os.environ["XDG_CACHE_HOME"]) / "endofmodel")
    else:
        dirs.append(Path.home() / ".cache" / "endofmodel")
    dirs.append(Path(tempfile.gettempdir()) / "endofmodel")
    return dirs


def _writable_dir() -> Path | None:
    for d in _candidate_dirs():
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / f".probe-{os.getpid()}"
            probe.write_text("")
            probe.unlink()
            return d
        except OSError:
            continue
    return None


def _readable_dir() -> Path | None:
    """First folder that already holds a saved bundle."""
    for d in _candidate_dirs():
        if (d / BUNDLE_FILE).is_file():
            return d
    return None


# --------------------------------------------------------------------------- bundle format


def data_version(providers: list[dict]) -> str:
    """``<newest snapshot date>.<8 hex of the content hash>``, e.g. ``2026-12-09.1a2b3c4d``."""
    newest = max((d["snapshot_date"] for d in providers), default="0000-00-00")
    canonical = json.dumps(providers, sort_keys=True, separators=(",", ":"))
    return f"{newest}.{hashlib.sha256(canonical.encode()).hexdigest()[:8]}"


def build_bundle(providers: list[dict]) -> tuple[bytes, bytes]:
    """Return ``(registry.json bytes, manifest.json bytes)`` for the given provider docs."""
    docs = [{k: v for k, v in d.items() if k != "$schema"} for d in providers]
    docs.sort(key=lambda d: d["provider"])
    version = data_version(docs)
    bundle = {
        "format": FORMAT,
        "data_version": version,
        "snapshot_date": version.split(".", 1)[0],
        "providers": docs,
    }
    raw = (json.dumps(bundle, indent=1, ensure_ascii=False) + "\n").encode()
    manifest = {
        "format": FORMAT,
        "data_version": version,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bundle": BUNDLE_FILE,
    }
    return raw, (json.dumps(manifest, indent=2) + "\n").encode()


def validate_bundle(bundle: object) -> dict:
    """Raise ``ValueError`` unless ``bundle`` is a usable registry bundle."""
    if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
        raise ValueError("unsupported registry format")
    providers = bundle.get("providers")
    if not isinstance(providers, list) or not providers:
        raise ValueError("registry has no providers")
    for d in providers:
        if not isinstance(d, dict):
            raise ValueError("provider entry is not an object")
        for key in ("provider", "snapshot_date", "source_url", "models"):
            if key not in d:
                raise ValueError(f"provider entry missing {key!r}")
        if not isinstance(d["models"], list):
            raise ValueError("models is not a list")
    if not isinstance(bundle.get("data_version"), str):
        raise ValueError("missing data_version")
    from .registry import Registry  # building the index catches bad dates / shapes

    Registry(providers)
    return bundle


# --------------------------------------------------------------------------- local copy


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _state() -> dict:
    d = _readable_dir() or _writable_dir()
    return (_read_json(d / STATE_FILE) if d else None) or {}


def _last_checked() -> float | None:
    if _memory_checked is not None:
        return _memory_checked
    checked = _state().get("checked_at")
    return float(checked) if isinstance(checked, (int, float)) else None


def cached_bundle() -> dict | None:
    """The downloaded bundle (from memory or disk), validated; ``None`` if there is none."""
    if _memory is not None:
        return _memory
    d = _readable_dir()
    if not d:
        return None
    bundle = _read_json(d / BUNDLE_FILE)
    if bundle is None:
        return None
    try:
        return validate_bundle(bundle)
    except Exception:  # corrupt or from a newer, incompatible format: ignore it
        logger.debug("endofmodel: ignoring saved registry", exc_info=True)
        return None


def _save(raw: bytes, bundle: dict, now: float) -> str:
    """Save the bundle to disk, or keep it in memory. Returns where it went."""
    global _memory, _memory_checked
    d = _writable_dir()
    if d:
        try:
            _atomic_write(d / BUNDLE_FILE, raw)
            _write_state(d, bundle["data_version"], now)
            _memory = None
            _memory_checked = None
            return str(d)
        except OSError:
            logger.debug("endofmodel: could not save registry", exc_info=True)
    _memory, _memory_checked = bundle, now
    return "memory"


def _write_state(d: Path, version: str, now: float) -> None:
    state = {"checked_at": now, "data_version": version}
    _atomic_write(d / STATE_FILE, (json.dumps(state) + "\n").encode())


def _touch(version: str, now: float) -> None:
    """Remember that the saved copy was confirmed current at ``now``."""
    global _memory_checked
    if _memory is not None:
        _memory_checked = now
        return
    d = _readable_dir()
    try:
        if d:
            _write_state(d, version, now)
    except OSError:
        _memory_checked = now


# --------------------------------------------------------------------------- network


def _get(url: str, timeout: float) -> bytes:
    from . import __version__

    req = urllib.request.Request(url, headers={"User-Agent": f"endofmodel/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (https URL)
        return resp.read(20_000_000)


@dataclass(frozen=True)
class RefreshResult:
    status: str  # "updated" | "current" | "skipped" | "offline" | "failed"
    data_version: str | None = None
    location: str | None = None  # folder the copy is saved in, or "memory"
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status in ("updated", "current", "skipped")


def refresh(*, force: bool = False, timeout: float = TIMEOUT) -> RefreshResult:
    """Download the latest registry if the saved copy is older than the refresh interval
    (or always, with ``force=True``). Never raises. Reloads the in-memory registry when
    new data arrives.
    """
    if offline():
        cached = cached_bundle()
        return RefreshResult("offline", cached["data_version"] if cached else None)
    with _lock:
        now = time.time()
        cached = cached_bundle()
        last = _last_checked()
        if not force and cached is not None and last is not None and now - last < refresh_seconds():
            return RefreshResult("skipped", cached["data_version"])
        try:
            manifest = json.loads(_get(f"{base_url()}/{MANIFEST_FILE}", timeout))
            if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
                raise ValueError("unsupported manifest format")
            version = manifest.get("data_version")
            if cached is not None and cached.get("data_version") == version:
                _touch(version, now)
                return RefreshResult("current", version, _location())
            raw = _get(f"{base_url()}/{manifest.get('bundle') or BUNDLE_FILE}", timeout)
            if hashlib.sha256(raw).hexdigest() != manifest.get("sha256"):
                raise ValueError("checksum mismatch")
            bundle = validate_bundle(json.loads(raw))
            where = _save(raw, bundle, now)
        except Exception as exc:
            logger.debug("endofmodel: registry refresh failed", exc_info=True)
            return RefreshResult(
                "failed", cached["data_version"] if cached else None, error=str(exc)
            )
    from .registry import reload

    reload()
    return RefreshResult("updated", bundle["data_version"], where)


def maybe_refresh() -> RefreshResult | None:
    """Refresh only if it's due. ``None`` when downloads are off (offline)."""
    if offline():
        return None
    return refresh()


def _location() -> str | None:
    if _memory is not None:
        return "memory"
    d = _readable_dir()
    return str(d) if d else None


def clear_memory() -> None:
    """Forget an in-memory download (tests)."""
    global _memory, _memory_checked
    _memory = None
    _memory_checked = None


# --------------------------------------------------------------------------- what's in use


@dataclass(frozen=True)
class DataInfo:
    source: str  # "remote" | "bundled"
    data_version: str
    snapshot_date: date
    checked_at: datetime | None  # last time the remote copy was confirmed current
    location: str | None

    @property
    def age_days(self) -> int:
        """Days since the data was last known to be current."""
        today = date.today()
        if self.checked_at is not None:
            return (today - self.checked_at.date()).days
        return (today - self.snapshot_date).days

    @property
    def is_stale(self) -> bool:
        return self.age_days > STALE_DAYS

    def describe(self) -> str:
        if self.source == "remote":
            when = f", checked {self.checked_at:%Y-%m-%d}" if self.checked_at else ""
            return f"registry {self.data_version} (downloaded{when})"
        return f"registry {self.data_version} (bundled with the package)"


def bundled_snapshot(bundled_docs: list[dict]) -> str:
    return max((d["snapshot_date"] for d in bundled_docs), default="0000-00-00")


def choose(bundled_docs: list[dict]) -> tuple[list[dict], DataInfo]:
    """Pick the downloaded data if it is at least as new as the bundled data."""
    bundled_date = bundled_snapshot(bundled_docs)
    cached = cached_bundle()
    if cached is not None and cached.get("snapshot_date", "") >= bundled_date:
        last = _last_checked()
        info = DataInfo(
            source="remote",
            data_version=cached["data_version"],
            snapshot_date=date.fromisoformat(cached["snapshot_date"]),
            checked_at=datetime.fromtimestamp(last, tz=timezone.utc) if last else None,
            location=_location(),
        )
        return cached["providers"], info
    docs = [{k: v for k, v in d.items() if k != "$schema"} for d in bundled_docs]
    info = DataInfo(
        source="bundled",
        data_version=data_version(sorted(docs, key=lambda d: d["provider"])),
        snapshot_date=date.fromisoformat(bundled_date),
        checked_at=None,
        location=None,
    )
    return bundled_docs, info
