#!/usr/bin/env python3
r"""
WO GALI AUTOMATION - AGENT 3: GOOGLE FLOW OFFICIAL "UPSCALED (1080p)" VIDEO DOWNLOADER
=====================================================================================
Run in PowerShell:
    cd "C:\AI KHAN\FINAL NEW BEST STORY\WO_GALI_AUTOMATION"
    py -3.13 -u .\agent_3_flow_1080p_upscaler_downloader.py "18-20"
    py -3.13 -u .\agent_3_flow_1080p_upscaler_downloader.py 7
    py -3.13 -u .\agent_3_flow_1080p_upscaler_downloader.py "11-20"
    py -3.13 -u .\agent_3_flow_1080p_upscaler_downloader.py ALL
    py -3.13 -u .\agent_3_flow_1080p_upscaler_downloader.py "STORY_10_Upar_wali_Berth.md"
    py -3.13 -u .\agent_3_flow_1080p_upscaler_downloader.py            # interactive

LOCKED FLOW
  1. Episodes -> Google Account [1-10, default 1] -> Grid Order [1] Newest First (default) / [2] Oldest First.
  2. Brave on http://127.0.0.1:9222 with .\brave_profiles\google_account_N (attached, or started detached).
     Agent 3 never closes Brave, and never closes a tab it did not open.
  3. TAB-1 opens Google Flow. Log in, open the episode project, press [ENTER]. TAB-2 then opens the same project.
  4. TAB-1 = ODD VID numbers, TAB-2 = EVEN VID numbers. Per video: More -> Download -> Upscaled (1080p) only.
  5. N = VID prompts in SECTION C. Output: ALL STORY VID\VID_01_<StorySlug>.mp4 .. VID_N_<StorySlug>.mp4
  6. Every file is checked: >= 200,000 bytes, valid MP4, real video samples, exactly 1080x1920 or 1920x1080.
  7. One processing round + two automatic retry rounds. Resume = valid 1080p MP4 files already on disk.

Optional config.json keys: "brave_executable_path", "remote_debugging_port" (must be 9222),
"upscale_1080p_timeout_sec" (default 600, allowed 30-3600).
"""
from __future__ import annotations

import array
import asyncio
import concurrent.futures
import contextlib
import ctypes
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

# =============================================================================
# Locked settings
# =============================================================================
BASE = Path(__file__).resolve().parent
LOCKED_OUTPUT_DIR = r"C:\AI KHAN\FINAL NEW BEST STORY\WO_GALI_AUTOMATION\ALL STORY VID"
CDP_HOST = "127.0.0.1"
CDP_PORT = 9222
CDP_URL = f"http://{CDP_HOST}:{CDP_PORT}"
FLOW_START_URL = "https://labs.google/fx/tools/flow"
FLOW_HOSTS = frozenset({"flow.google.com", "flow.google", "labs.google"})
MIN_VIDEO_BYTES = 200_000
TARGET_DIMENSIONS = frozenset({(1080, 1920), (1920, 1080)})
MIN_FREE_BYTES = 512 * 1024 * 1024
MAX_OUTPUT_PATH_CHARS = 250
RETRY_ROUNDS = 2
UPSCALE_TIMEOUT_DEFAULT = 600.0
UPSCALE_TIMEOUT_RANGE = (30.0, 3600.0)
SAVE_TIMEOUT_SEC = 300.0

# Timing (seconds)
GOTO_TIMEOUT_MS = 60_000
PAGE_READY_WAIT_SEC = 60.0
SCAN_DEADLINE_SEC = 150.0
MENU_WAIT_SEC = 8.0
CLICK_TIMEOUT_MS = 8_000
EXTRA_DOWNLOAD_SETTLE_SEC = 1.5
TOAST_POLL_SEC = 2.5
BRAVE_START_WAIT_SEC = 45.0
CDP_CONNECT_ATTEMPTS = 3
TAB2_SETUP_ATTEMPTS = 3
TAB_RENEWALS_PER_ROUND = 2
STALE_STAGING_AGE_SEC = 600

BRAVE_BACKGROUND_FLAGS = (
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
    "--no-first-run",
    "--no-default-browser-check",
)

# Display / topic registry only. The story slug always comes from the episode filename.
TOPICS: Dict[int, Tuple[str, str]] = {
    7: ("बाथरूम के नल की आवाज", "Raat_Teen_Baje_ka_Nal"),
    8: ("पड़ोसी की खिड़की", "Padosi_ki_Khidki"),
    9: ("अस्पताल का वार्ड नंबर नौ", "Ward_Number_9"),
    10: ("ट्रेन की ऊपर वाली बर्थ", "Upar_wali_Berth"),
    11: ("रसोई का बोलता स्पीकर", "Bolta_Speaker"),
    12: ("कल की तारीख वाला पार्सल", "Kal_ka_Parcel"),
    13: ("भूला हुआ कॉलेज दोस्त", "Bhoola_Hua_Dost"),
    14: ("सपने वाला पुराना बाजार", "Sapne_Wala_Bazaar"),
    15: ("शादी की तस्वीर का मेहमान", "Tasveer_ka_Mehmaan"),
    16: ("पत्थर की आखिरी सीमा", "Patthar_ki_Seema"),
    17: ("दुकान की बूढ़ी ग्राहक", "Boodhi_Grahak"),
    18: ("2 मिनट वाली बस", "2_Minute_Wali_Bus"),
    19: ("कोहरे में गायब ढाबा", "Kohre_ka_Dhaba"),
    20: ("बारिश का खाली मोड़", "Barish_ka_Mod"),
}


class FatalError(Exception):
    """Stops the whole run (browser/profile/output folder problems)."""


class ConfigError(FatalError):
    pass


class StoryError(ValueError):
    pass


# =============================================================================
# Logging / console
# =============================================================================
def setup_console() -> None:
    """Never crash on Devanagari or emoji when PowerShell output is redirected."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass


def log(msg: str = "") -> None:
    body = msg.lstrip("\n")
    lead = "\n" * (len(msg) - len(body))
    print(f"{lead}[{time.strftime('%H:%M:%S')}] {body}" if body else lead, flush=True)


def short_err(exc: BaseException, limit: int = 180) -> str:
    lines = (str(exc) or exc.__class__.__name__).strip().splitlines()
    text = lines[0] if lines else exc.__class__.__name__
    return text[:limit]


def fmt_secs(sec: float) -> str:
    sec = int(max(0, round(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {s:02d}s" if m else f"{s}s"


def ask_sync(prompt: str) -> str:
    """Plain input() for the questions asked before the event loop starts (Ctrl+C works natively)."""
    return input(prompt)


class _StdinFeeder:
    """One daemon thread per event loop that reads stdin lines.

    Used when stdin is not an interactive Windows console (POSIX terminals, pipes, redirected input).
    It is a daemon thread outside asyncio's default executor, so a cancelled prompt never blocks exit.
    """

    _by_loop: Dict[int, "_StdinFeeder"] = {}

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.queue: asyncio.Queue = asyncio.Queue()
        self.eof = False
        threading.Thread(target=self._run, name="agent3-stdin", daemon=True).start()

    @classmethod
    def get(cls, loop: asyncio.AbstractEventLoop) -> "_StdinFeeder":
        feeder = cls._by_loop.get(id(loop))
        if feeder is None or feeder.loop is not loop:
            feeder = cls._by_loop[id(loop)] = cls(loop)
        return feeder

    def _run(self) -> None:
        while True:
            try:
                line = sys.stdin.readline() if sys.stdin is not None else ""
            except Exception:
                line = ""
            try:
                self.loop.call_soon_threadsafe(self.queue.put_nowait, line)
            except RuntimeError:
                return
            if line == "":
                return


def _stdin_is_windows_console() -> bool:
    if os.name != "nt" or sys.stdin is None:
        return False
    try:
        return sys.stdin.isatty()
    except Exception:
        return False


async def _windows_console_line() -> str:
    """Interruptible line input for the Windows console: polls msvcrt, so Ctrl+C cancels it instantly."""
    import msvcrt  # Windows only

    while msvcrt.kbhit():  # keys typed before the prompt appeared must not answer it
        msvcrt.getwch()
    buf: List[str] = []
    while True:
        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\r", "\n"):
                msvcrt.putwch("\r")
                msvcrt.putwch("\n")
                return "".join(buf)
            if ch in ("\x00", "\xe0"):
                if msvcrt.kbhit():
                    msvcrt.getwch()
                continue
            if ch == "\x03":
                raise KeyboardInterrupt
            if ch == "\x08":
                if buf:
                    buf.pop()
                    for c in "\b \b":
                        msvcrt.putwch(c)
                continue
            if ch.isprintable():
                buf.append(ch)
                msvcrt.putwch(ch)
        await asyncio.sleep(0.05)


async def ask_async(prompt: str) -> str:
    """Prompt while Playwright is connected. Never blocks the event loop and never uses the default executor."""
    print(prompt, end="", flush=True)
    if _stdin_is_windows_console():
        return await _windows_console_line()
    feeder = _StdinFeeder.get(asyncio.get_running_loop())
    if feeder.eof:
        raise EOFError("console input is closed")
    line = await feeder.queue.get()
    if line == "":
        feeder.eof = True
        raise EOFError("console input is closed")
    return line.rstrip("\r\n")


# =============================================================================
# Windows helpers
# =============================================================================
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
_SLEEP_WARNED = False


def prevent_windows_sleep(enable: bool) -> bool:
    """Keeps Windows awake while downloads run (thread execution state only; power settings are not changed)."""
    global _SLEEP_WARNED
    if os.name != "nt":
        return True
    try:
        fn = ctypes.windll.kernel32.SetThreadExecutionState
        fn.argtypes = [ctypes.c_uint32]
        fn.restype = ctypes.c_uint32
        previous = fn(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if enable else 0))
        ok = previous != 0
    except Exception:
        ok = False
    if not ok and enable and not _SLEEP_WARNED:
        _SLEEP_WARNED = True
        log("⚠️ Windows did not accept the keep-awake request; keep the PC awake manually during long downloads.")
    return ok


# =============================================================================
# config.json (shared with other agents: unknown keys are ignored)
# =============================================================================
@dataclass(frozen=True)
class AgentConfig:
    brave_executable_path: str = ""
    upscale_timeout_sec: float = UPSCALE_TIMEOUT_DEFAULT
    source: str = "defaults"


def _config_number(data: Dict[str, Any], key: str, default: float) -> float:
    if key not in data:
        return default
    value = data[key]
    if isinstance(value, bool):
        raise ConfigError(f'config.json: "{key}" must be a number, not true/false')
    if isinstance(value, str) and re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", value):
        value = float(value)
    if not isinstance(value, (int, float)):
        raise ConfigError(f'config.json: "{key}" must be a number, found {type(value).__name__}')
    number = float(value)
    if not math.isfinite(number):
        raise ConfigError(f'config.json: "{key}" must be a finite number')
    return number


def load_config(path: Optional[Path] = None) -> AgentConfig:
    path = path or (BASE / "config.json")
    if not path.exists():
        return AgentConfig()
    if not path.is_file():
        raise ConfigError(f"{path} exists but is not a file")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ConfigError(f"{path.name} is not UTF-8 text") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path.name} is not valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must contain a JSON object {{...}}, found {type(data).__name__}")

    port = data.get("remote_debugging_port", CDP_PORT)
    if isinstance(port, str) and port.strip().isdigit():
        port = int(port.strip())
    if isinstance(port, bool) or not isinstance(port, int):
        raise ConfigError('config.json: "remote_debugging_port" must be the number 9222')
    if port != CDP_PORT:
        raise ConfigError(f'config.json: "remote_debugging_port" is {port}; Agent 3 is locked to {CDP_PORT}')

    brave = data.get("brave_executable_path", "")
    if brave is None:
        brave = ""
    if not isinstance(brave, str):
        raise ConfigError('config.json: "brave_executable_path" must be a text path')

    timeout = _config_number(data, "upscale_1080p_timeout_sec", UPSCALE_TIMEOUT_DEFAULT)
    lo, hi = UPSCALE_TIMEOUT_RANGE
    if not lo <= timeout <= hi:
        raise ConfigError(f'config.json: "upscale_1080p_timeout_sec" must be between {lo:.0f} and {hi:.0f} seconds')
    return AgentConfig(brave_executable_path=brave.strip(), upscale_timeout_sec=timeout, source=str(path))


# =============================================================================
# Episode Markdown: sections and SECTION C video prompts
# =============================================================================
NAME_RE = re.compile(r"^(?:STORY|EP(?:ISODE)?)[_ -]*0*(\d{1,4})[_ -]+(.+)$", re.I)
DUP_SUFFIX_RE = re.compile(r"\s*\(\d+\)$")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
ATX_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
SECTION_TEXT_RE = re.compile(r"^SECTION[ \t]+([A-Z]|\d{1,2})(?![A-Za-z0-9])", re.I)
_VID_TOKEN = r"(?:VID|VIDEO|CLIP)[-_ #\u2010\u2011\u2012\u2013]{0,3}0*(\d{1,3})(?![0-9A-Za-z])"
HEADING_VID_RE = re.compile(r"^" + _VID_TOKEN + r"(?P<after>.*)$", re.I)
BOLD_VID_RE = re.compile(
    r"^ {0,3}(?:(?:[-*+]|\d{1,3}[.)])[ \t]+)?\*\*[ \t]*" + _VID_TOKEN + r"(?P<inner>[^*\n]*)\*\*(?P<rest>.*)$", re.I
)
_SEPARATOR_START = re.compile(r"^\s*(?:$|[(\[:\u2014\u2013\u00b7|-])")
_LABEL_REST = re.compile(r"^\s*(?:$|[:`\u2014\u2013|-])")


@dataclass
class MarkdownDoc:
    name: str
    lines: List[str]
    in_fence: List[bool]
    sections: Dict[str, Tuple[int, int]]  # letter -> (first body line, end line exclusive)


def read_markdown(path: Path) -> MarkdownDoc:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise StoryError(f"{path.name}: cannot read file ({exc})") from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise StoryError(f"{path.name}: not UTF-8 text") from None
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_fence = [False] * len(lines)
    headings: List[Tuple[int, int, str]] = []  # (line, level, text)
    fence: Optional[str] = None
    for i, line in enumerate(lines):
        fm = FENCE_RE.match(line)
        if fence is not None:
            in_fence[i] = True
            if fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= len(fence) and not fm.group(2).strip():
                fence = None
            continue
        if fm and not (fm.group(1)[0] == "`" and "`" in fm.group(2)):
            fence = fm.group(1)
            in_fence[i] = True
            continue
        am = ATX_RE.match(line)
        if am:
            headings.append((i, len(am.group(1)), (am.group(2) or "").strip()))
    if fence is not None:
        raise StoryError(f"{path.name}: unclosed ``` fence")
    sections: Dict[str, Tuple[int, int]] = {}
    for n, (i, level, heading) in enumerate(headings):
        sm = SECTION_TEXT_RE.match(heading)
        if not sm:
            continue
        letter = sm.group(1).upper()
        if letter in sections:
            raise StoryError(f"{path.name}: duplicate SECTION {letter}")
        end = len(lines)
        for j, level2, heading2 in headings[n + 1:]:
            if SECTION_TEXT_RE.match(heading2) or (level2 <= level and not HEADING_VID_RE.match(heading2)):
                end = j
                break
        sections[letter] = (i + 1, end)
    return MarkdownDoc(path.name, lines, in_fence, sections)


def _clean_prompt(text: str) -> str:
    text = text.replace("`", " ").replace("**", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_section_c(doc: MarkdownDoc) -> List[Tuple[int, str]]:
    """Returns [(vid_number, prompt_text)] from the structural VID headers of SECTION C."""
    if "C" not in doc.sections:
        raise StoryError(f"{doc.name}: missing SECTION C")
    start, end = doc.sections["C"]
    headers: List[Tuple[int, int, str]] = []  # (line, vid, text after the label)
    for i in range(start, end):
        if doc.in_fence[i]:
            continue
        line = doc.lines[i]
        am = ATX_RE.match(line)
        if am:
            hm = HEADING_VID_RE.match((am.group(2) or "").strip())
            if hm and _SEPARATOR_START.match(hm.group("after")):
                headers.append((i, int(hm.group(1)), ""))
            continue
        bm = BOLD_VID_RE.match(line)
        if bm and _SEPARATOR_START.match(bm.group("inner")) and (
            bm.group("inner").rstrip().endswith(":") or _LABEL_REST.match(bm.group("rest"))
        ):
            headers.append((i, int(bm.group(1)), bm.group("rest")))
    nums = [n for _, n, _ in headers]
    if not nums:
        raise StoryError(f"{doc.name}: SECTION C has no VID prompt headers")
    if nums != list(range(1, len(nums) + 1)):
        shown = ", ".join(f"VID-{n:02d}" for n in nums[:30])
        raise StoryError(f"{doc.name}: SECTION C VID numbers must be unique and ordered 1..N; found {shown}")
    prompts: List[Tuple[int, str]] = []
    for k, (line_no, vid, first) in enumerate(headers):
        stop = headers[k + 1][0] if k + 1 < len(headers) else end
        body = [first] + [ln for ln in doc.lines[line_no + 1:stop] if not FENCE_RE.match(ln)]
        prompts.append((vid, _clean_prompt(" ".join(body))))
    return prompts


def story_topic(doc: MarkdownDoc, episode: int, slug: str) -> str:
    start, end = doc.sections.get("A", (0, 0))
    for line in doc.lines[start:end]:
        m = re.match(r"^\s*[-*]?\s*\*\*(?:Story Name|Top Yellow Banner Text):?\*\*\s*:?\s*(.+)$", line, re.I)
        if m:
            return m.group(1).strip()
    return TOPICS.get(episode, ("", slug))[0] or slug


# =============================================================================
# Story files: discovery, slug, selection
# =============================================================================
_WARNED_SLUGS: Set[Tuple[int, str]] = set()


def story_identity(path: Path) -> Tuple[int, str]:
    """(episode, slug) from STORY_NN_<Slug>.md. The filename slug is authoritative and never renamed."""
    m = NAME_RE.fullmatch(path.stem)
    if not m:
        raise StoryError(f"{path.name}: filename must look like STORY_NN_<StorySlug>.md")
    episode = int(m.group(1))
    slug = re.sub(r"[^\w]+", "_", DUP_SUFFIX_RE.sub("", m.group(2))).strip("_")
    if not slug or episode < 1:
        raise StoryError(f"{path.name}: missing episode number or story slug in the filename")
    registry = TOPICS.get(episode, ("", ""))[1]
    if registry and slug != registry and (episode, slug) not in _WARNED_SLUGS:
        _WARNED_SLUGS.add((episode, slug))
        log(f"⚠️ EP {episode:02d}: filename slug '{slug}' differs from the registry '{registry}'; using the filename.")
    return episode, slug


def story_dirs() -> List[Path]:
    """BASE first (where the agents run), then the repository's productions folders."""
    out: List[Path] = []
    for d in (BASE, BASE / "productions", BASE.parent / "productions"):
        try:
            r = d.resolve()
        except OSError:
            continue
        if r not in out and r.is_dir():
            out.append(r)
    return out


@dataclass(frozen=True)
class StoryFile:
    path: Path
    episode: int
    slug: str


@dataclass
class Catalog:
    stories: Dict[int, StoryFile] = field(default_factory=dict)
    ambiguous: Dict[int, List[Path]] = field(default_factory=dict)
    collisions: Dict[int, List[int]] = field(default_factory=dict)
    dirs: List[Path] = field(default_factory=list)

    def numbers(self) -> List[int]:
        return sorted(set(self.stories) | set(self.ambiguous))


def _file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _list_story_files(directory: Path) -> List[Path]:
    found: List[Path] = []
    try:
        with os.scandir(directory) as it:
            for entry in it:
                try:
                    if entry.is_file() and entry.name.lower().endswith(".md") and NAME_RE.fullmatch(Path(entry.name).stem):
                        found.append(Path(entry.path))
                except OSError:
                    continue
    except OSError:
        return []
    return found


def build_catalog(dirs: Optional[List[Path]] = None) -> Catalog:
    cat = Catalog(dirs=dirs if dirs is not None else story_dirs())
    for directory in cat.dirs:  # earlier folders win; a later folder only adds missing episodes
        groups: Dict[int, List[Path]] = defaultdict(list)
        for p in _list_story_files(directory):
            try:
                ep, _slug = story_identity(p)
            except StoryError:
                continue
            groups[ep].append(p)
        for ep, paths in groups.items():
            if ep in cat.stories or ep in cat.ambiguous:
                continue
            if len(paths) > 1:
                slugs = {story_identity(p)[1] for p in paths}
                try:
                    digests = {_file_digest(p) for p in paths}
                except OSError:
                    digests = {"?", "!"}
                if len(slugs) == 1 and len(digests) == 1:  # byte-identical browser copies ("... (1).md")
                    paths = sorted(paths, key=lambda p: (bool(DUP_SUFFIX_RE.search(p.stem)), len(p.name), p.name))[:1]
                else:
                    cat.ambiguous[ep] = sorted(paths)
                    continue
            ep_, slug = story_identity(paths[0])
            cat.stories[ep] = StoryFile(paths[0].resolve(), ep_, slug)
    by_slug: Dict[str, List[int]] = defaultdict(list)
    for ep, sf in cat.stories.items():
        by_slug[sf.slug.casefold()].append(ep)
    for eps in by_slug.values():
        if len(eps) > 1:
            for ep in eps:
                cat.collisions[ep] = sorted(e for e in eps if e != ep)
    return cat


@dataclass
class Selection:
    stories: List[StoryFile] = field(default_factory=list)
    missing: List[int] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)


_RANGE_RE = re.compile(
    r"^(?:EP(?:ISODES?)?|STORY)?[_\-\s]*0*(\d+)\s*(?:-|–|—|to)\s*(?:EP(?:ISODES?)?|STORY)?[_\-\s]*0*(\d+)$", re.I
)
_SINGLE_RE = re.compile(r"^(?:EP(?:ISODE)?|STORY)?[_\-\s]*0*(\d+)$", re.I)


def _topic_key(s: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())


def _resolve_file_token(token: str, cat: Catalog) -> Optional[Path]:
    cand = Path(token)
    options = [cand] if cand.is_absolute() else [BASE / cand] + [d / cand.name for d in cat.dirs]
    for c in options:
        try:
            if c.is_file() and c.suffix.lower() == ".md":
                return c.resolve()
        except OSError:
            continue
    if not cand.is_absolute() and cand.suffix.lower() == ".md":  # case-insensitive match on case-sensitive disks
        want = cand.name.casefold()
        for d in cat.dirs:
            for p in _list_story_files(d):
                if p.name.casefold() == want:
                    return p.resolve()
    return None


def _match_token(token: str, cat: Catalog, sel: Selection, chosen: Dict[int, Set[Path]]) -> bool:
    token = token.strip().strip("\"'").strip()
    if not token:
        return True
    if token.upper() == "ALL":
        for ep in cat.numbers():
            chosen.setdefault(ep, set())
        return True
    m = _RANGE_RE.match(token)
    if m:
        lo, hi = sorted((int(m.group(1)), int(m.group(2))))
        for ep in range(lo, hi + 1):
            if ep in cat.stories or ep in cat.ambiguous:
                chosen.setdefault(ep, set())
            elif ep not in sel.missing:
                sel.missing.append(ep)
        return True
    m = _SINGLE_RE.match(token)
    if m:
        ep = int(m.group(1))
        if ep in cat.stories or ep in cat.ambiguous:
            chosen.setdefault(ep, set())
        elif ep not in sel.missing:
            sel.missing.append(ep)
        return True
    path = _resolve_file_token(token, cat)
    if path is not None:
        try:
            ep, _ = story_identity(path)
        except StoryError as exc:
            sel.problems.append(str(exc))
            return True
        chosen.setdefault(ep, set()).add(path)
        return True
    key = _topic_key(token)
    if len(key) >= 3:
        hits = []
        for ep, sf in cat.stories.items():
            names = {sf.slug, TOPICS.get(ep, ("", ""))[0], TOPICS.get(ep, ("", ""))[1]}
            try:
                doc = read_markdown(sf.path)
                names.add(story_topic(doc, ep, sf.slug))
            except StoryError:
                pass
            if key in {_topic_key(n) for n in names if n}:
                hits.append(ep)
        if len(hits) == 1:
            chosen.setdefault(hits[0], set())
            return True
        if len(hits) > 1:
            sel.problems.append(f"'{token}' matches several episodes ({', '.join(f'EP {e:02d}' for e in sorted(hits))}); use the number")
            return True
    return False


def select_stories(raw: str, cat: Catalog) -> Selection:
    sel = Selection()
    chosen: Dict[int, Set[Path]] = {}
    for part in [p for p in re.split(r"[,;]+", raw) if p.strip()]:
        if _match_token(part, cat, sel, chosen):
            continue
        subs = part.split()
        if len(subs) > 1 and all(_match_token(s, cat, Selection(), {}) for s in subs):
            for s in subs:
                _match_token(s, cat, sel, chosen)
            continue
        sel.problems.append(f"No episode Markdown file matches '{part.strip()}'")
    for ep in sorted(chosen):
        paths = chosen[ep]
        if len(paths) > 1:
            sel.problems.append(f"EP {ep:02d}: several different files were requested ({', '.join(p.name for p in sorted(paths))})")
            continue
        if paths:
            p = next(iter(paths))
            _, slug = story_identity(p)
            sf = StoryFile(p, ep, slug)
        elif ep in cat.ambiguous:
            names = ", ".join(str(p) for p in cat.ambiguous[ep])
            sel.problems.append(f"EP {ep:02d}: more than one different Markdown file ({names}); pass the exact filename")
            continue
        else:
            sf = cat.stories[ep]
        clash = [e for e, other in cat.stories.items() if e != ep and other.slug.casefold() == sf.slug.casefold()]
        if clash:
            sel.problems.append(
                f"EP {ep:02d}: story slug '{sf.slug}' is also used by {', '.join(f'EP {e:02d}' for e in clash)}; "
                "the VID_NN_<StorySlug>.mp4 names would collide"
            )
            continue
        sel.stories.append(sf)
    sel.missing.sort()
    return sel


@dataclass
class Episode:
    story: StoryFile
    prompts: List[str]
    topic: str

    @property
    def number(self) -> int:
        return self.story.episode

    @property
    def slug(self) -> str:
        return self.story.slug

    @property
    def n(self) -> int:
        return len(self.prompts)

    @property
    def tag(self) -> str:
        return f"EP{self.number:02d}"


def load_episode(story: StoryFile) -> Episode:
    doc = read_markdown(story.path)
    prompts = parse_section_c(doc)
    return Episode(story, [p for _, p in prompts], story_topic(doc, story.episode, story.slug))


# =============================================================================
# Strict read-only MP4 / 1080p verification (no decoding, no FFmpeg, bytes never modified)
# =============================================================================
class Mp4Error(ValueError):
    pass


_MAX_BOXES = 200_000
_MAX_SAMPLES = 2_000_000
_MAX_NALS_PER_SAMPLE = 20_000
_PROBE_SAMPLES = 8
_VIDEO_CODECS = {b"avc1": "h264", b"avc3": "h264", b"hvc1": "hevc", b"hev1": "hevc", b"av01": "av1"}
_H264_HIGH_PROFILES = {100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135}


@dataclass
class VideoInfo:
    codec: str
    width: int
    height: int
    coded_width: int
    coded_height: int
    rotation: int
    samples: int
    fragmented: bool

    def describe(self) -> str:
        return f"{self.width}x{self.height} {self.codec}"


class _Reader:
    def __init__(self, fh, size: int) -> None:
        self.fh = fh
        self.size = size

    def read(self, offset: int, n: int) -> bytes:
        if offset < 0 or n < 0 or offset + n > self.size:
            raise Mp4Error("structure points outside the file (truncated or corrupt)")
        self.fh.seek(offset)
        data = self.fh.read(n)
        if len(data) != n:
            raise Mp4Error("unexpected end of file")
        return data

    def u32(self, offset: int) -> int:
        return struct.unpack(">I", self.read(offset, 4))[0]

    def boxes(self, start: int, end: int) -> Iterator[Tuple[bytes, int, int, int]]:
        """Yields (type, box_start, payload_start, box_end); every size is bounds-checked."""
        pos, count = start, 0
        while pos < end:
            if end - pos < 8:
                raise Mp4Error("truncated box header")
            size, typ = struct.unpack(">I4s", self.read(pos, 8))
            header = 8
            if size == 1:
                if end - pos < 16:
                    raise Mp4Error("truncated large box header")
                size = struct.unpack(">Q", self.read(pos + 8, 8))[0]
                header = 16
            elif size == 0:
                size = end - pos
            if not all(32 <= c <= 126 for c in typ):
                raise Mp4Error("corrupt box structure")
            if size < header or pos + size > end:
                raise Mp4Error(f"invalid '{typ.decode('latin-1')}' box size (truncated or corrupt file)")
            yield typ, pos, pos + header, pos + size
            pos += size
            count += 1
            if count > _MAX_BOXES:
                raise Mp4Error("too many boxes")

    def children(self, start: int, end: int) -> Dict[bytes, List[Tuple[int, int, int]]]:
        kids: Dict[bytes, List[Tuple[int, int, int]]] = defaultdict(list)
        for typ, bs, ps, be in self.boxes(start, end):
            kids[typ].append((bs, ps, be))
        return kids


def _one(kids: Dict[bytes, List[Tuple[int, int, int]]], typ: bytes, where: str) -> Tuple[int, int]:
    found = kids.get(typ, [])
    if len(found) != 1:
        raise Mp4Error(f"{where}: expected one '{typ.decode()}' box, found {len(found)}")
    return found[0][1], found[0][2]


def _optional(kids, typ: bytes, where: str) -> Optional[Tuple[int, int]]:
    found = kids.get(typ, [])
    if len(found) > 1:
        raise Mp4Error(f"{where}: duplicate '{typ.decode()}' box")
    return (found[0][1], found[0][2]) if found else None


class _Bits:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.total = len(data) * 8

    def u(self, n: int) -> int:
        if n == 0:
            return 0
        if self.pos + n > self.total:
            raise Mp4Error("truncated codec header")
        value = 0
        for _ in range(n):
            byte = self.data[self.pos >> 3]
            value = (value << 1) | ((byte >> (7 - (self.pos & 7))) & 1)
            self.pos += 1
        return value

    def ue(self) -> int:
        zeros = 0
        while self.u(1) == 0:
            zeros += 1
            if zeros > 31:
                raise Mp4Error("corrupt codec header")
        return (1 << zeros) - 1 + self.u(zeros)

    def se(self) -> int:
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)

    def uvlc(self) -> int:
        zeros = 0
        while self.u(1) == 0:
            zeros += 1
            if zeros >= 32:
                return (1 << 32) - 1
        return self.u(zeros) + (1 << zeros) - 1


def _rbsp(payload: bytes) -> bytes:
    out = bytearray()
    zeros = 0
    for b in payload:
        if zeros >= 2 and b == 3:
            zeros = 0
            continue
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def _h264_sps(nal: bytes) -> Tuple[int, int, int, int]:
    """(coded_w, coded_h, cropped_w, cropped_h) from an H.264 SPS NAL unit."""
    if len(nal) < 4 or nal[0] & 0x80 or (nal[0] & 0x1F) != 7:
        raise Mp4Error("invalid H.264 sequence parameter set")
    b = _Bits(_rbsp(nal[1:]))
    profile = b.u(8)
    b.u(8)
    b.u(8)
    b.ue()
    chroma, separate = 1, 0
    if profile in _H264_HIGH_PROFILES:
        chroma = b.ue()
        if chroma > 3:
            raise Mp4Error("invalid H.264 chroma format")
        if chroma == 3:
            separate = b.u(1)
        b.ue()
        b.ue()
        b.u(1)
        if b.u(1):
            for i in range(12 if chroma == 3 else 8):
                if b.u(1):
                    last = nxt = 8
                    for _ in range(16 if i < 6 else 64):
                        if nxt != 0:
                            nxt = (last + b.se() + 256) % 256
                        last = nxt or last
    b.ue()
    poc_type = b.ue()
    if poc_type == 0:
        b.ue()
    elif poc_type == 1:
        b.u(1)
        b.se()
        b.se()
        cycle = b.ue()
        if cycle > 255:
            raise Mp4Error("invalid H.264 sequence parameter set")
        for _ in range(cycle):
            b.se()
    elif poc_type != 2:
        raise Mp4Error("invalid H.264 sequence parameter set")
    b.ue()
    b.u(1)
    width_mbs = b.ue() + 1
    height_units = b.ue() + 1
    frame_mbs_only = b.u(1)
    if not frame_mbs_only:
        b.u(1)
    b.u(1)
    crop = (b.ue(), b.ue(), b.ue(), b.ue()) if b.u(1) else (0, 0, 0, 0)
    coded_w = width_mbs * 16
    coded_h = (2 - frame_mbs_only) * height_units * 16
    if chroma == 0 or separate:
        unit_x, unit_y = 1, 2 - frame_mbs_only
    else:
        unit_x = 2 if chroma in (1, 2) else 1
        unit_y = (2 if chroma == 1 else 1) * (2 - frame_mbs_only)
    w = coded_w - unit_x * (crop[0] + crop[1])
    h = coded_h - unit_y * (crop[2] + crop[3])
    if w <= 0 or h <= 0 or coded_w > 16384 or coded_h > 16384:
        raise Mp4Error("invalid H.264 picture size")
    return coded_w, coded_h, w, h


def _hevc_sps(nal: bytes) -> Tuple[int, int, int, int]:
    if len(nal) < 4 or nal[0] & 0x80 or ((nal[0] >> 1) & 0x3F) != 33:
        raise Mp4Error("invalid HEVC sequence parameter set")
    b = _Bits(_rbsp(nal[2:]))
    b.u(4)
    max_sub = b.u(3)
    b.u(1)
    b.u(2), b.u(1), b.u(5), b.u(32), b.u(4), b.u(43), b.u(1), b.u(8)
    prof, lvl = [], []
    for _ in range(max_sub):
        prof.append(b.u(1))
        lvl.append(b.u(1))
    if max_sub > 0:
        for _ in range(max_sub, 8):
            b.u(2)
    for i in range(max_sub):
        if prof[i]:
            b.u(2), b.u(1), b.u(5), b.u(32), b.u(4), b.u(43), b.u(1)
        if lvl[i]:
            b.u(8)
    b.ue()
    chroma = b.ue()
    if chroma > 3:
        raise Mp4Error("invalid HEVC chroma format")
    separate = b.u(1) if chroma == 3 else 0
    coded_w, coded_h = b.ue(), b.ue()
    crop = (b.ue(), b.ue(), b.ue(), b.ue()) if b.u(1) else (0, 0, 0, 0)
    if chroma == 0 or separate:
        sub_w = sub_h = 1
    else:
        sub_w = 2 if chroma in (1, 2) else 1
        sub_h = 2 if chroma == 1 else 1
    w = coded_w - sub_w * (crop[0] + crop[1])
    h = coded_h - sub_h * (crop[2] + crop[3])
    if w <= 0 or h <= 0 or coded_w > 16384 or coded_h > 16384:
        raise Mp4Error("invalid HEVC picture size")
    return coded_w, coded_h, w, h


def _leb128(read: Callable[[int, int], bytes], pos: int, end: int) -> Tuple[int, int]:
    value = 0
    for i in range(8):
        if pos + i >= end:
            raise Mp4Error("truncated AV1 OBU size")
        byte = read(pos + i, 1)[0]
        value |= (byte & 0x7F) << (7 * i)
        if not byte & 0x80:
            return value, i + 1
    raise Mp4Error("invalid AV1 OBU size")


def _iter_obus(read: Callable[[int, int], bytes], start: int, end: int) -> Iterator[Tuple[int, int, int]]:
    """Yields (obu_type, payload_start, payload_end) and checks that the OBUs fill [start, end) exactly."""
    pos, count = start, 0
    while pos < end:
        header = read(pos, 1)[0]
        if header & 0x80 or header & 0x01:
            raise Mp4Error("corrupt AV1 data (invalid OBU header)")
        obu_type = (header >> 3) & 0x0F
        has_ext = (header >> 2) & 1
        has_size = (header >> 1) & 1
        pos += 1 + has_ext
        if has_size:
            size, used = _leb128(read, pos, end)
            pos += used
        else:
            size = end - pos
        if pos + size > end or obu_type in (0, 9, 10, 11, 12, 13, 14):
            raise Mp4Error("corrupt AV1 data (invalid OBU)")
        yield obu_type, pos, pos + size
        pos += size
        count += 1
        if count > _MAX_NALS_PER_SAMPLE:
            raise Mp4Error("corrupt AV1 data (too many OBUs)")


def _av1_sequence_dims(payload: bytes) -> Tuple[int, int]:
    b = _Bits(payload)
    b.u(3)
    b.u(1)
    if b.u(1):  # reduced_still_picture_header
        b.u(5)
    else:
        decoder_model = 0
        buffer_delay_len = 0
        if b.u(1):  # timing_info_present_flag
            b.u(32)
            b.u(32)
            if b.u(1):
                b.uvlc()
            decoder_model = b.u(1)
            if decoder_model:
                buffer_delay_len = b.u(5) + 1
                b.u(32)
                b.u(5)
                b.u(5)
        initial_display = b.u(1)
        for _ in range(b.u(5) + 1):
            b.u(12)
            if b.u(5) > 7:
                b.u(1)
            if decoder_model and b.u(1):
                b.u(buffer_delay_len)
                b.u(buffer_delay_len)
                b.u(1)
            if initial_display and b.u(1):
                b.u(4)
    w_bits, h_bits = b.u(4) + 1, b.u(4) + 1
    return b.u(w_bits) + 1, b.u(h_bits) + 1


def _rotation(matrix: Sequence[int]) -> int:
    a, b, u, c, d, v, _x, _y, w = matrix
    if u != 0 or v != 0 or w != 0x40000000:
        raise Mp4Error("unsupported display transform in track header")
    one = 0x10000
    rotation = {(one, 0, 0, one): 0, (0, one, -one, 0): 90, (-one, 0, 0, -one): 180, (0, -one, one, 0): 270}.get((a, b, c, d))
    if rotation is None:
        raise Mp4Error("track display matrix scales or skews the picture")
    return rotation


def _u32_array(data: bytes, wide: bool = False) -> array.array:
    arr = array.array("Q" if wide else "I")
    if arr.itemsize != (8 if wide else 4):
        arr = array.array("Q" if wide else "L")
    arr.frombytes(data)
    if sys.byteorder == "little":
        arr.byteswap()
    return arr


@dataclass
class _Track:
    track_id: int
    handler: bytes
    enabled: bool = True
    tk_size: Tuple[float, float] = (0.0, 0.0)
    rotation: int = 0
    stbl: Optional[Tuple[int, int]] = None
    entry_type: bytes = b""
    entry: Optional[Tuple[int, int]] = None  # visual sample entry payload range


def _parse_trak(r: _Reader, start: int, end: int) -> _Track:
    k = r.children(start, end)
    ts, te = _one(k, b"tkhd", "trak")
    version = r.read(ts, 1)[0]
    flags = int.from_bytes(r.read(ts + 1, 3), "big")
    if version not in (0, 1) or te - ts < (84 if version == 0 else 96):
        raise Mp4Error("invalid track header")
    track_id = r.u32(ts + (12 if version == 0 else 20))
    matrix = struct.unpack(">9i", r.read(ts + (40 if version == 0 else 52), 36))
    tw, th = struct.unpack(">II", r.read(ts + (76 if version == 0 else 88), 8))
    ms, me = _one(k, b"mdia", "trak")
    mk = r.children(ms, me)
    hs, he = _one(mk, b"hdlr", "mdia")
    if he - hs < 12:
        raise Mp4Error("invalid handler box")
    track = _Track(track_id, r.read(hs + 8, 4), bool(flags & 1), (tw / 65536.0, th / 65536.0), 0)
    if track.handler not in (b"vide", b"soun"):
        return track
    ds, de = _one(mk, b"mdhd", "mdia")
    mv = r.read(ds, 1)[0]
    if mv not in (0, 1) or de - ds < (24 if mv == 0 else 36) or r.u32(ds + (12 if mv == 0 else 20)) == 0:
        raise Mp4Error("invalid media header")
    ns, ne = _one(mk, b"minf", "mdia")
    track.stbl = _one(r.children(ns, ne), b"stbl", "minf")
    if track.handler == b"vide":
        track.rotation = _rotation(matrix)
        sk = r.children(*track.stbl)
        ss, se = _one(sk, b"stsd", "stbl")
        if se - ss < 8:
            raise Mp4Error("invalid sample description box")
        entries = list(r.boxes(ss + 8, se))
        if r.u32(ss + 4) != len(entries) or not entries:
            raise Mp4Error("sample description entry count does not match its entries")
        if len(entries) != 1:
            raise Mp4Error("video track has several sample descriptions")
        track.entry_type, _bs, ps, pe = entries[0]
        track.entry = (ps, pe)
    return track


@dataclass
class _Samples:
    count: int = 0
    probes: List[Tuple[int, int]] = field(default_factory=list)  # (offset, size) of samples to inspect
    first_sync_ok: bool = True


def _in_mdat(offset: int, size: int, mdats: List[Tuple[int, int]]) -> bool:
    return any(s <= offset and offset + size <= e for s, e in mdats)


def _probe_indices(count: int) -> Set[int]:
    if count <= 0:
        return set()
    if count <= _PROBE_SAMPLES:
        return set(range(count))
    step = (count - 1) / (_PROBE_SAMPLES - 1)
    return {round(i * step) for i in range(_PROBE_SAMPLES)}


def _table_samples(r: _Reader, stbl: Tuple[int, int], mdats: List[Tuple[int, int]], want_probes: bool) -> _Samples:
    k = r.children(*stbl)
    sz = _optional(k, b"stsz", "stbl")
    z2 = _optional(k, b"stz2", "stbl")
    if (sz is None) == (z2 is None):
        raise Mp4Error("sample size table missing or duplicated")
    if sz:
        s, e = sz
        if e - s < 12:
            raise Mp4Error("invalid sample size table")
        fixed, count = struct.unpack(">II", r.read(s + 4, 8))
        if count > _MAX_SAMPLES:
            raise Mp4Error("sample count is implausibly large")
        if fixed == 0:
            if 12 + 4 * count > e - s:
                raise Mp4Error("sample size table is truncated")
            sizes = _u32_array(r.read(s + 12, 4 * count))
        else:
            sizes = None
    else:
        s, e = z2
        if e - s < 12:
            raise Mp4Error("invalid compact sample size table")
        field_size = r.read(s + 7, 1)[0]
        count = r.u32(s + 8)
        if field_size not in (4, 8, 16) or count > _MAX_SAMPLES or 12 + (count * field_size + 7) // 8 > e - s:
            raise Mp4Error("invalid compact sample size table")
        raw = r.read(s + 12, (count * field_size + 7) // 8)
        if field_size == 16:
            sizes = array.array("I", struct.unpack(f">{count}H", raw[: 2 * count]))
        elif field_size == 8:
            sizes = array.array("I", raw[:count])
        else:
            sizes = array.array("I", [(raw[i // 2] >> (4 if i % 2 == 0 else 0)) & 0xF for i in range(count)])
        fixed = 0
    size_of = (lambda i: fixed) if sizes is None else (lambda i: sizes[i])
    out = _Samples(count=count)
    if count == 0:
        return out
    if sizes is None and fixed == 0:
        raise Mp4Error("invalid sample size table")

    ts, te = _one(k, b"stts", "stbl")
    n = r.u32(ts + 4)
    if 8 + 8 * n > te - ts:
        raise Mp4Error("time-to-sample table is truncated")
    stts = _u32_array(r.read(ts + 8, 8 * n))
    if sum(stts[0::2]) != count:
        raise Mp4Error("time-to-sample table does not match the sample count")
    if sum(stts[i] * stts[i + 1] for i in range(0, len(stts), 2)) <= 0:
        raise Mp4Error("video track has zero duration")

    cs, ce = _one(k, b"stsc", "stbl")
    n = r.u32(cs + 4)
    if n == 0 or 8 + 12 * n > ce - cs:
        raise Mp4Error("sample-to-chunk table is empty or truncated")
    stsc = _u32_array(r.read(cs + 8, 12 * n))
    co = _optional(k, b"stco", "stbl")
    c64 = _optional(k, b"co64", "stbl")
    if (co is None) == (c64 is None):
        raise Mp4Error("chunk offset table missing or duplicated")
    os_, oe = co or c64
    chunks = r.u32(os_ + 4)
    width = 4 if co else 8
    if 8 + width * chunks > oe - os_ or chunks == 0:
        raise Mp4Error("chunk offset table is empty or truncated")
    offsets = _u32_array(r.read(os_ + 8, width * chunks), wide=bool(c64))

    runs = []
    for i in range(0, len(stsc), 3):
        first, per_chunk, desc = stsc[i], stsc[i + 1], stsc[i + 2]
        if per_chunk == 0 or desc != 1 or first < 1 or (runs and first <= runs[-1][0]) or (not runs and first != 1):
            raise Mp4Error("invalid sample-to-chunk table")
        runs.append((first, per_chunk))
    wanted = _probe_indices(count) if want_probes else set()
    sample = 0
    for idx, (first, per_chunk) in enumerate(runs):
        last_chunk = runs[idx + 1][0] - 1 if idx + 1 < len(runs) else chunks
        if last_chunk > chunks:
            raise Mp4Error("sample-to-chunk table refers to missing chunks")
        for chunk in range(first, last_chunk + 1):
            pos = offsets[chunk - 1]
            for _ in range(per_chunk):
                if sample >= count:
                    raise Mp4Error("sample-to-chunk table describes more samples than exist")
                size = size_of(sample)
                if size == 0 or not _in_mdat(pos, size, mdats):
                    raise Mp4Error("sample data lies outside the media data (wrong offsets or truncated file)")
                if sample in wanted:
                    out.probes.append((pos, size))
                pos += size
                sample += 1
    if sample != count:
        raise Mp4Error("sample-to-chunk table does not cover every sample")

    st = _optional(k, b"stss", "stbl")
    if st:
        n = r.u32(st[0] + 4)
        if 8 + 4 * n > st[1] - st[0]:
            raise Mp4Error("sync sample table is truncated")
        if n:
            sync = _u32_array(r.read(st[0] + 8, 4 * n))
            out.first_sync_ok = sync[0] == 1 and all(1 <= sync[i] <= count for i in range(len(sync)))
        else:
            out.first_sync_ok = False
    return out


def _fragment_samples(r: _Reader, top, track_id: int, trex_size: int, mdats: List[Tuple[int, int]]) -> _Samples:
    out = _Samples()
    spans: List[Tuple[int, int]] = []
    for typ, box_start, ps, pe in top:
        if typ != b"moof":
            continue
        for _bs, ts, te in r.children(ps, pe).get(b"traf", []):
            tk = r.children(ts, te)
            hs, he = _one(tk, b"tfhd", "traf")
            if he - hs < 8:
                raise Mp4Error("invalid track fragment header")
            flags = int.from_bytes(r.read(hs + 1, 3), "big")
            if r.u32(hs + 4) != track_id:
                continue
            pos = hs + 8
            base = box_start
            if flags & 0x01:
                base = struct.unpack(">Q", r.read(pos, 8))[0]
                pos += 8
            if flags & 0x02:
                pos += 4
            if flags & 0x08:
                pos += 4
            default_size = trex_size
            if flags & 0x10:
                default_size = r.u32(pos)
                pos += 4
            if pos > he:
                raise Mp4Error("invalid track fragment header")
            cursor: Optional[int] = None
            for _rb, rs, re_ in tk.get(b"trun", []):
                tflags = int.from_bytes(r.read(rs + 1, 3), "big")
                n = r.u32(rs + 4)
                p = rs + 8
                start = cursor if cursor is not None else base
                if tflags & 0x01:
                    start = base + struct.unpack(">i", r.read(p, 4))[0]
                    p += 4
                if tflags & 0x04:
                    p += 4
                per = 4 * sum(1 for bit in (0x100, 0x200, 0x400, 0x800) if tflags & bit)
                if n > _MAX_SAMPLES or p + per * n > re_:
                    raise Mp4Error("track run table is truncated")
                at = start
                for i in range(n):
                    q = p + per * i + (4 if tflags & 0x100 else 0)
                    size = r.u32(q) if tflags & 0x200 else default_size
                    if size == 0 or not _in_mdat(at, size, mdats):
                        raise Mp4Error("fragment sample data lies outside the media data")
                    spans.append((at, size))
                    at += size
                cursor = at
                out.count += n
                if out.count > _MAX_SAMPLES:
                    raise Mp4Error("sample count is implausibly large")
    for i in sorted(_probe_indices(len(spans))):
        out.probes.append(spans[i])
    return out


def _check_nal_sample(r: _Reader, offset: int, size: int, length_size: int, codec: str) -> Set[int]:
    pos, end, types, count = offset, offset + size, set(), 0
    header_len = 2 if codec == "hevc" else 1
    while pos < end:
        if end - pos < length_size:
            raise Mp4Error("corrupt video sample (truncated NAL length)")
        length = int.from_bytes(r.read(pos, length_size), "big")
        pos += length_size
        if length < header_len or pos + length > end:
            raise Mp4Error("corrupt video sample (invalid NAL unit length)")
        hdr = r.read(pos, header_len)
        if hdr[0] & 0x80:
            raise Mp4Error("corrupt video sample (invalid NAL unit header)")
        if codec == "h264":
            nal_type = hdr[0] & 0x1F
            if nal_type == 0 or nal_type >= 24:
                raise Mp4Error("corrupt video sample (invalid H.264 NAL unit type)")
        else:
            nal_type = (hdr[0] >> 1) & 0x3F
            if nal_type >= 48 or (hdr[1] & 0x07) == 0:
                raise Mp4Error("corrupt video sample (invalid HEVC NAL unit header)")
        types.add(nal_type)
        pos += length
        count += 1
        if count > _MAX_NALS_PER_SAMPLE:
            raise Mp4Error("corrupt video sample (too many NAL units)")
    vcl = set(range(1, 6)) if codec == "h264" else set(range(0, 10)) | set(range(16, 22))
    if not types & vcl:
        raise Mp4Error("video sample contains no picture data")
    return types


def _check_av1_sample(r: _Reader, offset: int, size: int) -> Set[int]:
    types = {t for t, _s, _e in _iter_obus(r.read, offset, offset + size)}
    if not types & {3, 4, 6}:
        raise Mp4Error("AV1 sample contains no frame data")
    return types


def inspect_mp4(path: Path) -> VideoInfo:
    """Raises Mp4Error unless the file is a structurally complete MP4 with one genuine 1080p video track."""
    size = path.stat().st_size
    if size < MIN_VIDEO_BYTES:
        raise Mp4Error(f"file is only {size:,} bytes (minimum {MIN_VIDEO_BYTES:,})")
    with path.open("rb") as fh:
        r = _Reader(fh, size)
        top = list(r.boxes(0, size))
        if not top or top[0][0] != b"ftyp" or top[0][3] - top[0][2] < 8:
            raise Mp4Error("not an MP4 file (no ftyp box at the start)")
        moovs = [(ps, pe) for t, _b, ps, pe in top if t == b"moov"]
        if len(moovs) != 1:
            raise Mp4Error("missing movie header (moov)" if not moovs else "several moov boxes")
        mdats = [(ps, pe) for t, _b, ps, pe in top if t == b"mdat" and pe > ps]
        if not mdats:
            raise Mp4Error("no media data (mdat is missing or empty)")
        mk = r.children(*moovs[0])
        _one(mk, b"mvhd", "moov")
        tracks = [_parse_trak(r, ps, pe) for _b, ps, pe in mk.get(b"trak", [])]
        videos = [t for t in tracks if t.handler == b"vide"]
        if not videos:
            raise Mp4Error("no video track")
        if len(videos) > 1:
            raise Mp4Error(f"{len(videos)} video tracks (expected exactly one)")
        v = videos[0]
        if not v.enabled:
            raise Mp4Error("video track is disabled")
        codec = _VIDEO_CODECS.get(v.entry_type)
        if codec is None:
            raise Mp4Error(f"unsupported video codec '{v.entry_type.decode('latin-1', 'replace')}'")
        es, ee = v.entry
        if ee - es < 78:
            raise Mp4Error("truncated video sample description")
        if struct.unpack(">H", r.read(es + 6, 2))[0] < 1:
            raise Mp4Error("invalid video sample description")
        entry_w, entry_h = struct.unpack(">HH", r.read(es + 24, 4))
        ext = r.children(es + 78, ee)

        length_size, sps_list = 4, []
        if codec == "h264":
            cs, ce = _one(ext, b"avcC", "avc1")
            data = r.read(cs, ce - cs)
            if len(data) < 7 or data[0] != 1:
                raise Mp4Error("invalid avcC configuration")
            length_size = (data[4] & 3) + 1
            pos = 6
            for _ in range(data[5] & 0x1F):
                if pos + 2 > len(data):
                    raise Mp4Error("truncated avcC configuration")
                ln = struct.unpack(">H", data[pos:pos + 2])[0]
                if pos + 2 + ln > len(data):
                    raise Mp4Error("truncated avcC configuration")
                sps_list.append(data[pos + 2:pos + 2 + ln])
                pos += 2 + ln
        elif codec == "hevc":
            cs, ce = _one(ext, b"hvcC", "hvc1")
            data = r.read(cs, ce - cs)
            if len(data) < 23 or data[0] != 1:
                raise Mp4Error("invalid hvcC configuration")
            length_size = (data[21] & 3) + 1
            pos = 23
            for _ in range(data[22]):
                if pos + 3 > len(data):
                    raise Mp4Error("truncated hvcC configuration")
                nal_type, count = data[pos] & 0x3F, struct.unpack(">H", data[pos + 1:pos + 3])[0]
                pos += 3
                for _ in range(count):
                    if pos + 2 > len(data):
                        raise Mp4Error("truncated hvcC configuration")
                    ln = struct.unpack(">H", data[pos:pos + 2])[0]
                    if pos + 2 + ln > len(data):
                        raise Mp4Error("truncated hvcC configuration")
                    if nal_type == 33:
                        sps_list.append(data[pos + 2:pos + 2 + ln])
                    pos += 2 + ln
        if length_size == 3:
            raise Mp4Error("invalid NAL length size")

        fragmented = bool(mk.get(b"mvex"))
        table = _table_samples(r, v.stbl, mdats, True)
        samples = _Samples(count=table.count, probes=list(table.probes), first_sync_ok=table.first_sync_ok)
        if fragmented:
            trex_size = 0
            for _b, xs, xe in r.children(*_one(mk, b"mvex", "moov")).get(b"trex", []):
                if xe - xs >= 24 and r.u32(xs + 4) == v.track_id:
                    trex_size = r.u32(xs + 16)
            frag = _fragment_samples(r, top, v.track_id, trex_size, mdats)
            if table.count == 0:
                samples.probes = frag.probes
            samples.count += frag.count
        if samples.count == 0:
            raise Mp4Error("video track has no samples")
        if not samples.first_sync_ok:
            raise Mp4Error("video does not start with a key frame")
        for t in tracks:  # integrity of the other tracks' tables (audio)
            if t is not v and t.stbl is not None:
                _table_samples(r, t.stbl, mdats, False)

        first_types: Optional[Set[int]] = None
        for off, sz in samples.probes:
            types = _check_av1_sample(r, off, sz) if codec == "av1" else _check_nal_sample(r, off, sz, length_size, codec)
            if first_types is None:
                first_types = types
            if codec == "h264" and not sps_list and 7 in types:  # avc3: parameter sets in-band
                sps_list = [_find_inband_nal(r, off, sz, length_size, 7)]
        if codec == "h264" and first_types is not None and 5 not in first_types:
            raise Mp4Error("first video sample is not an IDR key frame")
        if codec == "hevc" and first_types is not None and not first_types & set(range(16, 22)):
            raise Mp4Error("first video sample is not a key frame")

        if codec == "h264":
            if not sps_list:
                raise Mp4Error("H.264 stream has no sequence parameter set")
            dims = {_h264_sps(s) for s in sps_list}
            pad_limit = 32
        elif codec == "hevc":
            if not sps_list:
                raise Mp4Error("HEVC stream has no sequence parameter set")
            dims = {_hevc_sps(s) for s in sps_list}
            pad_limit = 64
        else:
            cs, ce = _one(ext, b"av1C", "av01")
            data = r.read(cs, ce - cs)
            if len(data) < 4 or data[0] != 0x81:
                raise Mp4Error("invalid av1C configuration")
            seq = [payload for typ, ps, pe in _iter_obus(lambda o, n: data[o:o + n], 4, len(data))
                   if typ == 1 for payload in [data[ps:pe]]]
            if not seq:
                raise Mp4Error("AV1 configuration has no sequence header")
            dims = {(w, h, w, h) for w, h in (_av1_sequence_dims(s) for s in seq)}
            pad_limit = 1
        if len(dims) != 1:
            raise Mp4Error("video has several different picture sizes")
        coded_w, coded_h, width, height = dims.pop()

        clap = _optional(ext, b"clap", "sample entry")
        if (width, height) not in TARGET_DIMENSIONS and clap and clap[1] - clap[0] >= 32:
            wn, wd, hn, hd = struct.unpack(">IIII", r.read(clap[0], 16))
            if wd and hd and wn % wd == 0 and hn % hd == 0:
                width, height = wn // wd, hn // hd
        if (width, height) not in TARGET_DIMENSIONS:
            if (coded_w, coded_h) != (width, height):
                raise Mp4Error(f"video is {width}x{height} (coded {coded_w}x{coded_h}), not 1080p")
            raise Mp4Error(f"video is {width}x{height}, not 1080p")
        if not (0 <= coded_w - width < pad_limit and 0 <= coded_h - height < pad_limit):
            raise Mp4Error(f"coded size {coded_w}x{coded_h} is not legitimate macroblock padding of {width}x{height}")
        pasp = _optional(ext, b"pasp", "sample entry")
        if pasp and pasp[1] - pasp[0] >= 8:
            h_spacing, v_spacing = struct.unpack(">II", r.read(pasp[0], 8))
            if h_spacing != v_spacing:
                raise Mp4Error("video uses non-square pixels")
        if (entry_w, entry_h) not in {(width, height), (coded_w, coded_h)}:
            raise Mp4Error(f"sample description says {entry_w}x{entry_h} but the stream is {width}x{height}")
        tw, th = v.tk_size
        if (tw, th) != (0.0, 0.0):
            allowed = {(width, height)} | ({(height, width)} if v.rotation in (90, 270) else set())
            if not any(abs(tw - a) < 0.5 and abs(th - b) < 0.5 for a, b in allowed):
                raise Mp4Error(f"track display size {tw:.0f}x{th:.0f} does not match the encoded {width}x{height}")
        return VideoInfo(codec, width, height, coded_w, coded_h, v.rotation, samples.count, fragmented)


def _find_inband_nal(r: _Reader, offset: int, size: int, length_size: int, nal_type: int) -> bytes:
    pos, end = offset, offset + size
    while pos + length_size <= end:
        length = int.from_bytes(r.read(pos, length_size), "big")
        pos += length_size
        if length and pos + length <= end and r.read(pos, 1)[0] & 0x1F == nal_type:
            return r.read(pos, length)
        pos += length
    raise Mp4Error("H.264 stream has no sequence parameter set")


def verify_1080p_mp4(path: Path) -> Tuple[bool, str]:
    try:
        info = inspect_mp4(path)
    except Mp4Error as exc:
        return False, str(exc)
    except (OSError, struct.error, IndexError, ValueError, OverflowError, MemoryError) as exc:
        return False, f"unreadable MP4 ({short_err(exc, 100)})"
    return True, info.describe()


_VERIFY_CACHE: Dict[str, Tuple[int, int, bool, str]] = {}
_SHA_CACHE: Dict[str, Tuple[int, int, str]] = {}


def _stat_key(path: Path) -> Optional[Tuple[int, int]]:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns) if path.is_file() else None


def verify_cached(path: Path) -> Tuple[bool, str]:
    """Cached by size + modification time; any change to the file re-runs the full check."""
    key = _stat_key(path)
    if key is None:
        return False, "missing"
    cached = _VERIFY_CACHE.get(str(path))
    if cached and cached[:2] == key:
        return cached[2], cached[3]
    ok, reason = verify_1080p_mp4(path)
    if _stat_key(path) == key:
        _VERIFY_CACHE[str(path)] = (key[0], key[1], ok, reason)
    return ok, reason


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_cached(path: Path) -> str:
    key = _stat_key(path)
    cached = _SHA_CACHE.get(str(path))
    if key and cached and cached[:2] == key:
        return cached[2]
    digest = file_sha256(path)
    if key and _stat_key(path) == key:
        _SHA_CACHE[str(path)] = (key[0], key[1], digest)
    return digest


FILE_POOL = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="agent3-file")


async def in_pool(fn: Callable, *args):
    """Bounded background file work (2 threads) so validation and hashing never stall the browser tabs."""
    return await asyncio.get_running_loop().run_in_executor(FILE_POOL, fn, *args)


# =============================================================================
# Output folder: locked location, single instance, staging, duplicate index, atomic publish
# =============================================================================
VID_FILE_RE = re.compile(r"^VID_(\d{2,})_(.+)\.mp4$", re.I)
_SHARING_WINERRORS = {5, 32, 33}  # access denied, sharing violation, lock violation (antivirus / indexer)


def locked_output_dir() -> Path:
    if os.name != "nt":
        raise FatalError(f"Agent 3 saves only to the locked Windows folder {LOCKED_OUTPUT_DIR}")
    return Path(LOCKED_OUTPUT_DIR)


def output_name(vid: int, slug: str) -> str:
    return f"VID_{vid:02d}_{slug}.mp4"


def _is_disk_full(exc: BaseException) -> bool:
    text = str(exc).lower()
    return getattr(exc, "errno", None) == 28 or getattr(exc, "winerror", None) in (39, 112) or "enospc" in text or "no space left" in text or "disk is full" in text


def _is_sharing_violation(exc: BaseException) -> bool:
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in _SHARING_WINERRORS


def prepare_output_dir(folder: Path) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FatalError(f"Cannot create the output folder {folder}: {exc}") from None
    if not folder.is_dir():
        raise FatalError(f"Output path {folder} is not a folder")
    probe = folder / f".agent3-write-test-{os.getpid()}-{secrets.token_hex(4)}.tmp"
    try:
        with probe.open("xb") as fh:
            fh.write(b"ok")
        probe.unlink()
    except OSError as exc:
        raise FatalError(f"Output folder {folder} is not writable ({exc}); check read-only/permission settings") from None
    check_free_space(folder)


def check_free_space(folder: Path, need: int = MIN_FREE_BYTES) -> None:
    try:
        free = shutil.disk_usage(folder).free
    except OSError as exc:
        raise FatalError(f"Cannot read free disk space for {folder}: {exc}") from None
    if free < need:
        raise FatalError(f"Only {free / 1e6:.0f} MB free on the output drive; at least {need / 1e6:.0f} MB is required")


class InstanceLock:
    """OS file lock (released automatically if the process dies) so two Agent 3 runs never publish together."""

    def __init__(self, folder: Path) -> None:
        digest = hashlib.sha256(os.path.normcase(str(folder)).encode("utf-8")).hexdigest()[:16]
        self.path = Path(tempfile.gettempdir()) / f"wogali-agent3-{digest}.lock"
        self.fh = None

    def acquire(self) -> None:
        try:
            fh = open(self.path, "a+b")
        except OSError as exc:
            raise FatalError(f"Cannot create the Agent 3 lock file {self.path}: {exc}") from None
        try:
            fh.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            raise FatalError("Another Agent 3 is already running for the same output folder; let it finish first") from None
        try:
            fh.truncate(0)
            fh.write(f"{os.getpid()}\n".encode())
            fh.flush()
        except OSError:
            pass
        self.fh = fh

    def release(self) -> None:
        fh, self.fh = self.fh, None
        if fh is None:
            return
        try:
            fh.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            fh.close()


_STAGING_RE = re.compile(r"^\.agent3-(?:staging-\d+-\d+|[a-z0-9_]{8})$")


def clean_stale_staging(folder: Path, max_age: float = STALE_STAGING_AGE_SEC) -> None:
    """Removes staging residue from crashed earlier runs only (the instance lock guarantees no live run owns it)."""
    now = time.time()
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        try:
            if not (_STAGING_RE.match(entry.name) and entry.is_dir(follow_symlinks=False)):
                continue
            if now - entry.stat(follow_symlinks=False).st_mtime < max_age:
                continue
            for child in os.scandir(entry.path):
                if child.is_file(follow_symlinks=False) and (child.name.endswith(".part") or child.name.lower().endswith(".mp4")):
                    os.unlink(child.path)
            os.rmdir(entry.path)
        except OSError:
            continue


class StagingDir:
    def __init__(self, folder: Path) -> None:
        self.path = folder / f".agent3-staging-{os.getpid()}-{int(time.time())}"

    def create(self) -> Path:
        self.path.mkdir(exist_ok=True)
        return self.path

    def new_file(self, final_name: str) -> Path:
        self.path.mkdir(exist_ok=True)
        return self.path / f"{Path(final_name).stem}.{secrets.token_hex(6)}.part"

    def cleanup(self) -> None:
        if not self.path.exists():
            return
        for attempt in range(5):
            leftovers = False
            try:
                for child in os.scandir(self.path):
                    if child.is_file(follow_symlinks=False) and child.name.endswith(".part"):
                        try:
                            os.unlink(child.path)
                        except OSError:
                            leftovers = True
                    else:
                        leftovers = True
                if not leftovers:
                    os.rmdir(self.path)
                    return
            except OSError:
                pass
            time.sleep(0.3 * (attempt + 1))
        log(f"⚠️ Staging folder {self.path.name} could not be fully removed (a file is still locked); it is cleaned on the next run.")


def discard_file(path: Optional[Path]) -> None:
    if path is None:
        return
    for attempt in range(6):
        try:
            path.unlink(missing_ok=True)
            return
        except OSError:
            time.sleep(0.25 * (attempt + 1))


def replace_with_retry(src: Path, dst: Path) -> None:
    """os.replace with bounded retries for Windows sharing violations (antivirus, indexer, media players)."""
    delay = 0.25
    for attempt in range(10):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if not _is_sharing_violation(exc) or attempt == 9:
                raise
            time.sleep(delay)
            delay = min(delay * 1.6, 2.0)


class OutputIndex:
    """All VID_*.mp4 files in the output folder, indexed by size so duplicate checks hash only same-size files."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.sizes: Dict[int, Set[Path]] = defaultdict(set)

    def refresh(self) -> None:
        self.sizes.clear()
        try:
            entries = list(os.scandir(self.folder))
        except OSError:
            return
        for entry in entries:
            try:
                if VID_FILE_RE.match(entry.name) and entry.is_file(follow_symlinks=False):
                    self.sizes[entry.stat().st_size].add(Path(entry.path))
            except OSError:
                continue

    def add(self, path: Path) -> None:
        for paths in self.sizes.values():
            paths.discard(path)
        try:
            self.sizes[path.stat().st_size].add(path)
        except OSError:
            pass

    def same_size(self, size: int, exclude: Sequence[Path] = ()) -> List[Path]:
        skip = {os.path.normcase(str(p)) for p in exclude}
        return sorted(p for p in self.sizes.get(size, ()) if os.path.normcase(str(p)) not in skip and p.exists())

    def duplicates_of(self, sha: str, size: int, exclude: Sequence[Path] = ()) -> List[Path]:
        hits = []
        for other in self.same_size(size, exclude):
            try:
                if sha256_cached(other) == sha:
                    hits.append(other)
            except OSError:
                continue
        return hits


@dataclass
class PublishResult:
    status: str  # "saved" | "identical" | "kept-existing" | "duplicate"
    detail: str = ""


def publish_file(staging: Path, final: Path, sha: str, index: OutputIndex) -> PublishResult:
    """Runs in the file pool under the publish lock. Never overwrites a valid 1080p file."""
    size = staging.stat().st_size
    if final.exists():
        ok, _why = verify_1080p_mp4(final)
        if ok:
            existing = file_sha256(final)
            discard_file(staging)
            if existing == sha:
                return PublishResult("identical")
            return PublishResult("kept-existing", "a valid 1080p file appeared at the destination during the download")
    dups = index.duplicates_of(sha, size, exclude=[final])
    if dups:
        discard_file(staging)
        return PublishResult("duplicate", f"identical bytes to {dups[0].name}")
    replace_with_retry(staging, final)
    if file_sha256(final) != sha:
        raise OSError(f"{final.name}: published bytes differ from the downloaded bytes")
    _VERIFY_CACHE.pop(str(final), None)
    index.add(final)
    return PublishResult("saved")


@dataclass
class ExistingState:
    valid: Dict[int, str] = field(default_factory=dict)       # vid -> description
    invalid: Dict[int, str] = field(default_factory=dict)     # vid -> reason (file will be replaced)
    conflicts: Dict[int, str] = field(default_factory=dict)   # vid -> duplicate explanation


def inspect_existing(files: Dict[int, Path], index: OutputIndex) -> ExistingState:
    """Resume purely from the MP4 files on disk (no checkpoint files)."""
    state = ExistingState()
    for vid, path in files.items():
        if not path.exists():
            continue
        ok, why = verify_cached(path)
        if ok:
            state.valid[vid] = why
        else:
            state.invalid[vid] = why
    for vid in list(state.valid):
        path = files[vid]
        try:
            size = path.stat().st_size
            sha = sha256_cached(path)
        except OSError as exc:
            state.valid.pop(vid)
            state.invalid[vid] = f"unreadable ({short_err(exc, 80)})"
            continue
        dups = index.duplicates_of(sha, size, exclude=[path])
        if dups:
            state.conflicts[vid] = "byte-identical to " + ", ".join(d.name for d in dups)
    return state


# =============================================================================
# Google Flow project URLs
# =============================================================================
_UUID = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
_COLLECTION = r"[A-Za-z0-9_-]{1,128}"
_FLOW_PATH_RE = re.compile(rf"^/project/(?P<pid>{_UUID})(?:/collection/(?P<cid>{_COLLECTION}))?/?$")
_LABS_PATH_RE = re.compile(
    rf"^/fx(?:/[A-Za-z]{{2,3}}(?:[-_][A-Za-z0-9]{{2,8}})*)?/tools/flow/project/(?P<pid>{_UUID})(?:/collection/(?P<cid>{_COLLECTION}))?/?$"
)


@dataclass(frozen=True)
class FlowProject:
    project_id: str
    collection_id: str
    url: str

    @property
    def identity(self) -> Tuple[str, str]:
        return self.project_id.lower(), self.collection_id

    def describe(self) -> str:
        return f"project {self.project_id}" + (f" / collection {self.collection_id}" if self.collection_id else "")


def parse_flow_project(url: str) -> Optional[FlowProject]:
    """Only a specific Flow project media grid (optionally one of its collections) is accepted."""
    try:
        u = urlsplit(url or "")
        host, port = u.hostname, u.port
    except ValueError:
        return None
    if u.scheme != "https" or host not in FLOW_HOSTS or port not in (None, 443) or u.username or u.password:
        return None
    m = (_LABS_PATH_RE if host == "labs.google" else _FLOW_PATH_RE).match(u.path)
    if not m:
        return None
    return FlowProject(m.group("pid"), m.group("cid") or "", url)


def flow_url_hint(url: str) -> str:
    try:
        u = urlsplit(url or "")
        host = u.hostname or ""
    except ValueError:
        return "TAB-1 is not on a web page"
    if host == "accounts.google.com":
        return "Google login is not finished in TAB-1"
    if host.endswith("google.com") and u.path.startswith("/sorry"):
        return "Google is showing a verification page in TAB-1"
    if host in FLOW_HOSTS:
        if re.search(r"/project/[^/]+/(?:scene|edit|chat|character|trash)\b", u.path):
            return "TAB-1 shows a scene/editor/chat/trash view; go back to the project's media grid"
        if "/project/" in u.path:
            return "TAB-1 is not on a valid Flow project link"
        return "TAB-1 is on the Flow home page; open the episode project"
    return f"TAB-1 is not on Google Flow ({host or url})"


# =============================================================================
# Brave over CDP: probe, detached launch, attach, profile check, re-attach
# =============================================================================
@dataclass
class CdpProbe:
    state: str  # "absent" | "ready" | "foreign" | "unresponsive"
    info: Dict[str, Any] = field(default_factory=dict)
    detail: str = ""


async def probe_cdp(timeout: float = 3.0) -> CdpProbe:
    """Distinguishes 'nothing listens on 9222' from a busy port, a non-DevTools program or a frozen browser."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(CDP_HOST, CDP_PORT), timeout)
    except ConnectionRefusedError:
        return CdpProbe("absent")
    except (asyncio.TimeoutError, TimeoutError):
        return CdpProbe("unresponsive", detail="connection timed out")
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1225 or getattr(exc, "errno", None) in (61, 111, 10061):
            return CdpProbe("absent")
        return CdpProbe("unresponsive", detail=short_err(exc))
    try:
        writer.write(f"GET /json/version HTTP/1.1\r\nHost: {CDP_HOST}:{CDP_PORT}\r\nConnection: close\r\n\r\n".encode())
        await writer.drain()
        data = b""
        while len(data) < 65536:
            chunk = await asyncio.wait_for(reader.read(4096), timeout)
            if not chunk:
                break
            data += chunk
            head, sep, body = data.partition(b"\r\n\r\n")
            m = re.search(rb"(?im)^content-length:\s*(\d+)\s*$", head) if sep else None
            if m and len(body) >= int(m.group(1)):
                break  # Chromium keeps the socket open; stop once the declared body has arrived
    except (asyncio.TimeoutError, TimeoutError):
        return CdpProbe("unresponsive", detail="no answer from /json/version")
    except OSError as exc:
        return CdpProbe("unresponsive", detail=short_err(exc))
    finally:
        try:
            writer.close()
        except Exception:
            pass
    head, _, body = data.partition(b"\r\n\r\n")
    if not head.startswith(b"HTTP/1.1 200") and not head.startswith(b"HTTP/1.0 200"):
        return CdpProbe("foreign", detail=head.split(b"\r\n", 1)[0].decode("latin-1", "replace")[:80] or "no HTTP answer")
    try:
        info = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        return CdpProbe("foreign", detail="answer is not DevTools JSON")
    ws = str(info.get("webSocketDebuggerUrl", "")) if isinstance(info, dict) else ""
    if not isinstance(info, dict) or not info.get("Browser") or not re.match(
        rf"^ws://(?:127\.0\.0\.1|localhost|\[::1\]):{CDP_PORT}/devtools/browser/", ws
    ):
        return CdpProbe("foreign", detail="not a Chromium DevTools endpoint")
    return CdpProbe("ready", info)


def resolve_brave_executable(configured: str) -> Tuple[Optional[Path], List[str]]:
    notes: List[str] = []
    candidates: List[Path] = []
    if configured:
        p = Path(os.path.expandvars(os.path.expanduser(configured.strip().strip('"'))))
        if not p.is_absolute():
            p = BASE / p
        candidates.append(p)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe")
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432"):
        root = os.environ.get(env)
        if root:
            candidates.append(Path(root) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe")
    candidates += [
        Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
        Path(r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe"),
    ]
    for i, c in enumerate(candidates):
        try:
            if c.is_file():
                return c.resolve(), notes
        except OSError:
            pass
        if i == 0 and configured:
            notes.append(f'config.json "brave_executable_path" not found: {c} (trying the standard Brave locations)')
    return None, notes


def launch_brave_detached(exe: Path, profile_dir: Path) -> None:
    args = [str(exe), f"--remote-debugging-port={CDP_PORT}", f"--user-data-dir={profile_dir}", *BRAVE_BACKGROUND_FLAGS, "about:blank"]
    kwargs: Dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
        breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
        try:  # outside the console's job object too, when Windows allows it
            subprocess.Popen(args, creationflags=flags | breakaway, **kwargs)
            return
        except OSError:
            pass
        subprocess.Popen(args, creationflags=flags, **kwargs)
    else:
        subprocess.Popen(args, start_new_session=True, **kwargs)


def _norm_path(p: str) -> str:
    q = os.path.normpath(p.strip())
    try:
        if os.path.exists(q):
            q = os.path.realpath(q)
    except OSError:
        pass
    return os.path.normcase(q)


def same_profile(actual: str, requested: Path) -> bool:
    want = _norm_path(str(requested))
    have = _norm_path(actual)
    return have == want or _norm_path(os.path.dirname(actual.strip().rstrip("\\/"))) == want


async def read_browser_profile(page) -> Tuple[str, str]:
    """(profile path, executable path) from the browser's own version page."""
    for url in ("brave://version", "chrome://version"):
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=15_000)
            data = await asyncio.wait_for(
                page.evaluate("() => [document.querySelector('#profile_path')?.textContent || '', "
                              "document.querySelector('#executable_path')?.textContent || '']"),
                10,
            )
            if data and data[0].strip():
                return data[0].strip(), data[1].strip()
        except Exception:
            continue
    return "", ""


class BrowserSession:
    """The attached Brave. Agent-owned tabs are tracked by CDP target id; nothing else is ever closed."""

    def __init__(self, pw, cfg: AgentConfig, profile_dir: Path) -> None:
        self.pw = pw
        self.cfg = cfg
        self.profile_dir = profile_dir
        self.browser = None
        self.context = None
        self.disconnected = False
        self.owned_targets: Set[str] = set()
        self.launched_by_agent = False
        self.flags_note = ""

    @property
    def alive(self) -> bool:
        return self.browser is not None and not self.disconnected

    async def _wait_ready(self, seconds: float) -> CdpProbe:
        deadline = time.monotonic() + seconds
        probe = await probe_cdp()
        while probe.state in ("absent", "unresponsive") and time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            probe = await probe_cdp()
        return probe

    async def start(self) -> None:
        probe = await probe_cdp()
        if probe.state == "unresponsive":
            log("⏳ Port 9222 is open but not answering yet; waiting for the browser...")
            probe = await self._wait_ready(20)
        if probe.state == "foreign":
            raise FatalError(f"Port {CDP_PORT} is used by a program that is not a Chromium DevTools endpoint ({probe.detail}). "
                             "Close it and run again; Agent 3 never stops other programs.")
        if probe.state == "unresponsive":
            raise FatalError(f"Port {CDP_PORT} is busy but does not answer ({probe.detail}). Close that program or browser and run again.")
        if probe.state == "absent":
            exe, notes = resolve_brave_executable(self.cfg.brave_executable_path)
            for note in notes:
                log(f"⚠️ {note}")
            if exe is None:
                raise FatalError('Brave was not found. Install Brave or set "brave_executable_path" in config.json.')
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            log(f"🚀 Starting Brave (detached) with profile {self.profile_dir.name} on port {CDP_PORT}...")
            try:
                launch_brave_detached(exe, self.profile_dir)
            except OSError as exc:
                raise FatalError(f"Could not start Brave: {exc}") from None
            self.launched_by_agent = True
            probe = await self._wait_ready(BRAVE_START_WAIT_SEC)
            if probe.state != "ready":
                raise FatalError(f"Brave started but port {CDP_PORT} did not open. If Brave is already open with this profile "
                                 f"WITHOUT --remote-debugging-port={CDP_PORT}, close those Brave windows and run again.")
        else:
            self.flags_note = ("Brave was already running: its background-throttling flags cannot be changed now "
                               "(TAB-2 may be a little slower while hidden).")
        await self.connect()

    async def connect(self) -> None:
        # Download capture: connect_over_cdp() (default options) makes the browser hand every download of this
        # profile to Playwright, which raises a page-scoped 'download' event and keeps the file in its own temp
        # folder until save_as()/delete(). Brave's saved Downloads setting is not modified, and Chromium returns to
        # its normal download handling when Agent 3 disconnects. no_defaults=True is NOT used: it disables these
        # download events. Limitation: while Agent 3 is attached, downloads started by hand in other tabs of this
        # profile also go to Playwright's temp folder and are not kept.
        last: Optional[BaseException] = None
        for attempt in range(1, CDP_CONNECT_ATTEMPTS + 1):
            try:
                browser = await self.pw.chromium.connect_over_cdp(CDP_URL, timeout=30_000)
                break
            except Exception as exc:
                last = exc
                await asyncio.sleep(1.5 * attempt)
        else:
            raise FatalError(f"Could not attach to Brave on {CDP_URL}: {short_err(last or Exception('?'))}")
        if not browser.contexts:
            raise FatalError("The browser on port 9222 exposes no default profile context")
        self.browser = browser
        self.context = browser.contexts[0]
        self.disconnected = False
        browser.on("disconnected", lambda *_: setattr(self, "disconnected", True))

    async def new_page(self):
        if not self.alive:
            raise ConnectionError("Brave is disconnected")
        page = await asyncio.wait_for(self.context.new_page(), 30)
        try:
            cdp = await asyncio.wait_for(self.context.new_cdp_session(page), 10)
            info = await asyncio.wait_for(cdp.send("Target.getTargetInfo"), 10)
            self.owned_targets.add(info["targetInfo"]["targetId"])
            await asyncio.wait_for(cdp.detach(), 10)
        except Exception:
            pass
        return page

    async def close_page(self, page) -> None:
        """Closes an agent-owned tab; the very last tab of the profile is blanked instead so Brave stays open."""
        if page is None:
            return
        try:
            if page.is_closed():
                return
            open_pages = [p for p in self.context.pages if not p.is_closed()] if self.alive else [page]
            if len(open_pages) <= 1:
                await asyncio.wait_for(page.goto("about:blank"), 10)
            else:
                await asyncio.wait_for(page.close(), 10)
        except Exception:
            pass

    async def verify_profile(self, page) -> bool:
        """True when the attached browser is Brave on the requested profile; otherwise the caller asks the user."""
        actual, exe = await read_browser_profile(page)
        problems = []
        if not actual:
            problems.append("the active Brave profile could not be read")
        elif not same_profile(actual, self.profile_dir):
            problems.append(f"the open browser uses profile {actual}")
        if exe and "brave" not in exe.lower():
            problems.append(f"the browser on port {CDP_PORT} is not Brave ({exe})")
        if not problems:
            return True
        log(f"⚠️ Requested profile: {self.profile_dir}")
        for p in problems:
            log(f"⚠️ {p[0].upper() + p[1:]}.")
        return False

    async def close_orphans(self) -> None:
        """After a re-attach, closes tabs this run opened earlier (they may hold an unfinished request)."""
        if not self.alive or not self.owned_targets:
            return
        try:
            cdp = await asyncio.wait_for(self.browser.new_browser_cdp_session(), 10)
            targets = (await asyncio.wait_for(cdp.send("Target.getTargets"), 10)).get("targetInfos", [])
            pages = [t for t in targets if t.get("type") == "page"]
            mine = [t for t in pages if t.get("targetId") in self.owned_targets]
            self.owned_targets = {t["targetId"] for t in mine}
            if mine and len(pages) > len(mine):
                for t in mine:
                    try:
                        await asyncio.wait_for(cdp.send("Target.closeTarget", {"targetId": t["targetId"]}), 10)
                        self.owned_targets.discard(t["targetId"])
                    except Exception:
                        pass
            await asyncio.wait_for(cdp.detach(), 10)
        except Exception:
            pass

    async def reattach(self) -> bool:
        """Bounded re-attach when the CDP connection dropped but Brave is still running."""
        for attempt in range(1, CDP_CONNECT_ATTEMPTS + 1):
            probe = await probe_cdp()
            if probe.state == "absent":
                return False
            if probe.state == "ready":
                try:
                    await self.connect()
                    await self.close_orphans()
                    return True
                except FatalError:
                    pass
            await asyncio.sleep(2.0 * attempt)
        return False


# =============================================================================
# Google Flow page scripts (read-only DOM inspection + temporary data-wogali-* markers)
# =============================================================================
_JS_HELPERS = r"""
const VOLATILE = /^(authuser|x-goog-[a-z0-9-]+|expires|signature|key-pair-id|policy|sig|se|sp|sv|st|sr|skoid|sktid|skt|ske|sks|skv|token|access_token)$/i;
const VIDEO_MARK = 'flow-video-tile, video[aria-label="Generated video"], img[alt="Generated video thumbnail"], [data-media-type="video" i], [data-asset-type="video" i], [data-type="video" i]';
const IMAGE_MARK = 'flow-image-tile, img[data-media-id]';
const shown = (e) => {
  if (!e || !e.isConnected) return false;
  const r = e.getBoundingClientRect();
  if (r.width < 1 || r.height < 1) return false;
  const s = getComputedStyle(e);
  return s.visibility !== 'hidden' && s.display !== 'none';
};
const mediaKey = (src) => {
  if (!src) return '';
  let u;
  try { u = new URL(src, location.href); } catch (e) { return ''; }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') return '';
  const path = u.pathname.replace(/=[^\/]*$/, '');
  const q = [...u.searchParams].filter(([k]) => !VOLATILE.test(k)).sort((a, b) => (a[0] + '=' + a[1]) < (b[0] + '=' + b[1]) ? -1 : 1);
  return path + (q.length ? '?' + q.map(([k, v]) => k + '=' + v).join('&') : '');
};
const findGrid = () => {
  const vps = [...document.querySelectorAll('cdk-virtual-scroll-viewport')]
    .filter(v => !v.closest('.cdk-overlay-container') && v.querySelector('flow-grid-tile-container'));
  if (vps.length) {
    vps.sort((a, b) => (b.clientWidth * b.clientHeight) - (a.clientWidth * a.clientHeight));
    return {vp: vps[0], layout: 'flow', tiles: [...vps[0].querySelectorAll('flow-grid-tile-container')]};
  }
  const groups = [...document.querySelectorAll('[role="group"]')]
    .filter(g => !g.closest('.cdk-overlay-container, [role="dialog"], [role="menu"]') && g.querySelector('video, img'));
  const top = groups.filter(g => !groups.some(o => o !== g && o.contains(g)));
  if (!top.length) return {vp: null, layout: 'none', tiles: []};
  let sc = top[0].parentElement;
  while (sc && sc !== document.body && sc !== document.documentElement) {
    const s = getComputedStyle(sc);
    if (/(auto|scroll)/.test(s.overflowY) && sc.scrollHeight > sc.clientHeight + 4) break;
    sc = sc.parentElement;
  }
  if (!sc || sc === document.body || sc === document.documentElement) sc = document.scrollingElement || document.documentElement;
  return {vp: sc, layout: 'generic', tiles: top.filter(t => sc.contains(t))};
};
const vpBase = (vp) => {
  if (vp === document.scrollingElement || vp === document.documentElement) return {top: 0, left: 0};
  const r = vp.getBoundingClientRect();
  return {top: r.top, left: r.left};
};
const tileKey = (t, layout) => {
  const host = t.querySelector('flow-video-tile') || t;
  const thumb = host.querySelector('img.thumbnail, img[alt="Generated video thumbnail"]') || (layout === 'generic' ? host.querySelector('img') : null);
  const vid = host.querySelector('video');
  return mediaKey(thumb && (thumb.currentSrc || thumb.getAttribute('src'))) ||
         mediaKey(vid && vid.getAttribute('poster')) ||
         mediaKey(vid && (vid.currentSrc || vid.getAttribute('src')));
};
const tileInfo = (t, g) => {
  const r = t.getBoundingClientRect();
  const base = vpBase(g.vp);
  const video = t.matches(VIDEO_MARK) || !!t.querySelector(VIDEO_MARK) || (g.layout === 'generic' && !!t.querySelector('video'));
  const image = !!t.querySelector(IMAGE_MARK);
  const kind = video && image ? 'ambiguous' : video ? 'video' : (image || t.querySelector('img')) ? 'image' : 'other';
  let key = '', state = 'ready';
  if (kind === 'video') {
    key = tileKey(t, g.layout);
    if (!key) state = (t.querySelector('flow-error-tile') ? 'error' : 'pending');
  }
  return {kind, key, state, label: (t.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim(),
          top: r.top - base.top + g.vp.scrollTop, left: r.left - base.left + g.vp.scrollLeft, w: r.width, h: r.height};
};
const cleanText = (el) => {
  const c = el.cloneNode(true);
  c.querySelectorAll('mat-icon, .mat-icon, [aria-hidden="true"], .material-icons, .material-symbols-outlined, .material-symbols-rounded, .google-symbols, svg').forEach(n => n.remove());
  return (c.textContent || '').replace(/\s+/g, ' ').trim();
};
const challenge = () => {
  const frames = [...document.querySelectorAll('iframe')].filter(f => shown(f) && f.getBoundingClientRect().width > 100 && f.getBoundingClientRect().height > 100);
  if (frames.some(f => /recaptcha\/(api2|enterprise)\/bframe|challenges\.cloudflare\.com|hcaptcha\.com/.test(f.src || '') || /challenge/i.test(f.title || ''))) return 'verification';
  if (document.querySelector('#challenge-form, [name="cf-turnstile-response"]')) return 'verification';
  if (/unusual traffic|are you a robot|verify (it.s )?you|security check/i.test(document.title || '')) return 'verification';
  return '';
};
"""


def _js(body: str) -> str:
    return "(arg) => {\n" + _JS_HELPERS + "\n" + body + "\n}"


JS_SNAPSHOT = _js(r"""
const g = findGrid();
if (!g.vp) return {found: false, challenge: challenge(), url: location.href};
document.querySelectorAll('[data-wogali-grid]').forEach(e => { if (e !== g.vp) e.removeAttribute('data-wogali-grid'); });
g.vp.setAttribute('data-wogali-grid', g.layout);
const tiles = g.tiles.map(t => tileInfo(t, g)).filter(x => x.w > 0 && x.h > 0);
const spin = [...g.vp.querySelectorAll('mat-spinner, mat-progress-spinner, [role="progressbar"]')]
  .some(s => !s.closest('flow-grid-tile-container, [role="group"]') && shown(s));
return {found: true, layout: g.layout, scrollTop: g.vp.scrollTop, scrollHeight: g.vp.scrollHeight,
        clientHeight: g.vp.clientHeight, tiles, loadingMore: spin, challenge: challenge(), url: location.href};
""")

JS_SCROLL = _js(r"""
const g = findGrid();
if (!g.vp) return -1;
g.vp.scrollTop = Math.max(0, arg);
return g.vp.scrollTop;
""")

JS_SETTLE = r"""() => new Promise(resolve => {
  let done = false;
  const fin = () => { if (!done) { done = true; resolve(true); } };
  try { requestAnimationFrame(() => requestAnimationFrame(fin)); } catch (e) {}
  setTimeout(fin, 350);
})"""

JS_MARK_TILE = _js(r"""
const g = findGrid();
document.querySelectorAll('[data-wogali-target]').forEach(e => e.removeAttribute('data-wogali-target'));
if (!g.vp) return {count: 0};
const hits = g.tiles.filter(t => tileInfo(t, g).kind === 'video' && tileKey(t, g.layout) === arg.key);
if (hits.length === 1) hits[0].setAttribute('data-wogali-target', arg.nonce);
return {count: hits.length, info: hits.length === 1 ? tileInfo(hits[0], g) : null};
""")

JS_CHECK_TILE = _js(r"""
const t = document.querySelector('[data-wogali-target="' + arg.nonce + '"]');
if (!t || !t.isConnected) return 'the video card was re-rendered';
const g = findGrid();
if (tileKey(t, g.layout) !== arg.key) return 'the video card now shows a different asset';
return '';
""")

JS_FIND_MORE = _js(r"""
const t = document.querySelector('[data-wogali-target="' + arg.nonce + '"]');
if (!t) return {count: 0, why: 'card gone'};
document.querySelectorAll('[data-wogali-more]').forEach(e => e.removeAttribute('data-wogali-more'));
const cands = [...t.querySelectorAll('button, [role="button"]')].filter(shown);
const iconText = (b) => [...b.querySelectorAll('mat-icon, i, .material-icons, .material-symbols-outlined, .google-symbols')].map(i => (i.textContent || '').trim()).join(' ');
const tiers = [
  b => /^more( options)?$/i.test((b.getAttribute('aria-label') || '').trim()),
  b => /\bmore_(vert|horiz)\b/.test(iconText(b)) && b.getAttribute('aria-haspopup') === 'menu',
  b => /\bmore_(vert|horiz)\b/.test(iconText(b)),
];
for (const test of tiers) {
  const hits = cands.filter(test);
  if (hits.length === 1) { hits[0].setAttribute('data-wogali-more', arg.nonce); return {count: 1}; }
  if (hits.length > 1) return {count: hits.length, why: 'several More buttons on one card'};
}
return {count: 0, why: 'no More button on the card'};
""")

JS_MENU_PANELS = _js(r"""
// mode 'seen': remember the visible menus; mode 'find': return the menu opened by trigger arg.trigger
const panels = [...document.querySelectorAll('[role="menu"], .mat-mdc-menu-panel')].filter(shown)
  .filter((p, i, arr) => !arr.some(o => o !== p && o.contains(p)));
if (arg.mode === 'seen') { panels.forEach(p => p.setAttribute('data-wogali-seen', arg.seen)); return panels.length; }
const trig = document.querySelector('[' + arg.trigger + '="' + arg.tvalue + '"]');
let panel = null;
const ctl = trig && trig.getAttribute('aria-controls');
if (ctl) { const p = document.getElementById(ctl); if (p && shown(p)) panel = p; }
if (!panel) {
  const fresh = panels.filter(p => p.getAttribute('data-wogali-seen') !== arg.seen && !p.hasAttribute('data-wogali-menu') && !p.hasAttribute('data-wogali-sub'));
  if (fresh.length === 1) panel = fresh[0];
  else if (fresh.length > 1) return {ok: false, why: 'several new menus opened'};
}
if (!panel) return {ok: false, why: 'menu did not open'};
panel.setAttribute(arg.mark, arg.nonce);
return {ok: true, expanded: trig ? trig.getAttribute('aria-expanded') : null};
""")

JS_MENU_ITEMS = _js(r"""
const panel = document.querySelector('[' + arg.mark + '="' + arg.nonce + '"]');
if (!panel || !shown(panel)) return null;
const all = [...panel.querySelectorAll('[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"], button.mat-mdc-menu-item')];
const items = all.filter(e => !all.some(o => o !== e && o.contains(e)));
return items.map((el, i) => {
  el.setAttribute('data-wogali-item', arg.prefix + '-' + i);
  const lab = el.querySelector('.label'), cap = el.querySelector('.caption');
  const r = el.getBoundingClientRect();
  const fp = [lab ? lab.textContent : '', cap ? cap.textContent : '', cleanText(el), el.getAttribute('aria-label') || ''].join('|').replace(/\s+/g, ' ').trim();
  return {i, fp, label: lab ? lab.textContent.replace(/\s+/g, ' ').trim() : '', caption: cap ? cap.textContent.replace(/\s+/g, ' ').trim() : '',
          text: cleanText(el), aria: (el.getAttribute('aria-label') || '').trim(), visible: shown(el),
          disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true' || el.classList.contains('mat-mdc-menu-item-disabled')),
          submenu: el.getAttribute('aria-haspopup') === 'menu' || el.classList.contains('mat-mdc-menu-item-submenu-trigger'),
          x: r.left + r.width / 2, y: r.top + r.height / 2};
});
""")

JS_FINAL_CHECK = _js(r"""
const t = document.querySelector('[data-wogali-target="' + arg.nonce + '"]');
if (!t || !t.isConnected) return 'the video card was re-rendered';
const g = findGrid();
if (tileKey(t, g.layout) !== arg.key) return 'the video card changed';
const menu = document.querySelector('[data-wogali-menu="' + arg.nonce + '"]');
if (!menu || !shown(menu)) return 'the More menu closed';
const sub = document.querySelector('[data-wogali-sub="' + arg.nonce + '"]');
if (!sub || !shown(sub)) return 'the Download submenu closed';
const item = sub.querySelector('[data-wogali-item="' + arg.item + '"]');
if (!item || !shown(item)) return 'the 1080p item disappeared';
if (item.disabled || item.getAttribute('aria-disabled') === 'true') return 'the 1080p item is disabled';
const lab = item.querySelector('.label'), cap = item.querySelector('.caption');
const now = [lab ? lab.textContent : '', cap ? cap.textContent : '', cleanText(item), item.getAttribute('aria-label') || ''].join('|').replace(/\s+/g, ' ').trim();
if (now !== arg.text) return 'the 1080p item text changed';
item.setAttribute('data-wogali-pick', arg.nonce);
return '';
""")

JS_TOASTS = r"""() => [...document.querySelectorAll('mat-snack-bar-container, flow-snackbar, [role="alert"], [role="status"], [aria-live="assertive"], [aria-live="polite"]')]
  .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
  .map(e => (e.textContent || '').replace(/\s+/g, ' ').trim()).filter(Boolean).slice(0, 12)"""

JS_CLEAR_MARKS = r"""() => { for (const a of ['data-wogali-target','data-wogali-more','data-wogali-seen','data-wogali-menu','data-wogali-sub','data-wogali-item','data-wogali-pick'])
  document.querySelectorAll('[' + a + ']').forEach(e => e.removeAttribute(a)); return true; }"""

UPSCALE_FAILED_RE = re.compile(r"upscaling failed|failed to download (?:media|video)|failed to upsample", re.I)
_RES_TOKEN_RE = re.compile(r"(?<![0-9])(?:2160|1440|1080|720|540|480|360|270|240|144)\s*p(?![a-z0-9])|(?<![0-9a-z])[248]\s*k(?![a-z0-9])", re.I)


def classify_resolution_item(text: str) -> Tuple[bool, str]:
    """True only for an explicit official upscaled 1080p option ("Upscaled (1080p)", "1080p Upscaled", ...)."""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"\s+", " ", t).strip()
    tokens = {re.sub(r"\s+", "", m.group(0)) for m in _RES_TOKEN_RE.finditer(t)}
    upscaled = bool(re.search(r"upscal|अपस्केल", t))
    if "1080p" not in tokens:
        return False, "no 1080p"
    if tokens - {"1080p"}:
        return False, "mentions another resolution"
    if re.search(r"\bgif\b|animated|original|मूल", t):
        return False, "original/GIF option"
    if not upscaled:
        return False, "1080p option is not an upscale"
    if re.search(r"\bupgrade\b|subscribe|get more credits", t):
        return False, "1080p upscale needs a plan upgrade or credits"
    return True, ""


def item_text(item: Dict[str, Any]) -> str:
    joined = " ".join(x for x in (item.get("label"), item.get("caption")) if x)
    return joined or item.get("text") or item.get("aria") or ""


def is_download_item(item: Dict[str, Any]) -> bool:
    for cand in (item.get("label"), item.get("text"), item.get("aria")):
        if cand and re.fullmatch(r"(?:download|डाउनलोड)", unicodedata.normalize("NFKC", cand).strip(), re.I):
            return True
    return False


# =============================================================================
# Flow tabs, virtualized grid discovery, immutable VID mapping
# =============================================================================
@dataclass(frozen=True)
class VideoTile:
    key: str
    label: str
    top: float
    left: float


@dataclass
class GridScan:
    ok: bool
    reason: str = ""
    videos: List[VideoTile] = field(default_factory=list)
    pending: int = 0
    errors: int = 0
    images: int = 0
    duplicate_keys: int = 0
    ambiguous: int = 0
    layout: str = ""
    challenge: str = ""


@dataclass
class PendingRequest:
    vid: int
    nonce: str
    started: float
    downloads: List[Any] = field(default_factory=list)
    event: asyncio.Event = field(default_factory=asyncio.Event)


class FlowTab:
    """One agent-owned Flow tab with at most one unresolved download request.

    state: ready -> menu (safe to retry) -> committed (1080p clicked, waiting) -> ready | uncertain (must be retired).
    """

    def __init__(self, name: str, session: BrowserSession, page) -> None:
        self.name = name
        self.session = session
        self.page = page
        self.crashed = False
        self.state = "ready"
        self.request: Optional[PendingRequest] = None
        self.popups: List[Any] = []
        self._tasks: Set[asyncio.Task] = set()
        page.on("crash", lambda *_: setattr(self, "crashed", True))
        page.on("download", self._on_download)
        page.on("popup", self._on_popup)

    def alive(self) -> bool:
        try:
            return self.session.alive and not self.crashed and self.page is not None and not self.page.is_closed()
        except Exception:
            return False

    def usable(self) -> bool:
        return self.alive() and self.state == "ready" and self.request is None

    def _spawn(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _on_download(self, download) -> None:
        req = self.request
        if req is not None and self.state == "committed":
            req.downloads.append(download)
            req.event.set()
            return
        log(f"  [{self.name}] ⚠️ Ignored an unexpected download ({download.suggested_filename}); it is not mapped to any VID.")
        self._spawn(discard_download(download))

    def _on_popup(self, popup) -> None:
        if self.request is not None and self.state == "committed":
            popup.on("download", self._on_download)
            self.popups.append(popup)

    def arm(self, vid: int) -> PendingRequest:
        if self.request is not None or self.state != "menu":
            raise RuntimeError(f"{self.name} still has an unresolved request")
        self.request = PendingRequest(vid, secrets.token_hex(6), time.monotonic())
        self.state = "committed"
        return self.request

    def resolve(self, state: str = "ready") -> None:
        self.request = None
        self.state = state
        popups, self.popups = self.popups, []
        for p in popups:
            self._spawn(self.session.close_page(p))

    async def front(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.page.bring_to_front(), 10)

    async def js(self, script: str, arg: Any = None, timeout: float = 20.0) -> Any:
        return await asyncio.wait_for(self.page.evaluate(script, arg), timeout)

    async def toasts(self) -> List[str]:
        try:
            return await self.js(JS_TOASTS, timeout=10) or []
        except Exception:
            return []

    async def neutral_mouse(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.page.mouse.move(2, 2), 5)
        with contextlib.suppress(Exception):
            await self.js(JS_CLEAR_MARKS, timeout=5)


async def discard_download(download) -> None:
    with contextlib.suppress(Exception):
        await asyncio.wait_for(download.cancel(), 10)
    with contextlib.suppress(Exception):
        await asyncio.wait_for(download.delete(), 15)


async def _settled_snapshot(tab: FlowTab, max_wait: float = 6.0) -> Dict[str, Any]:
    end = time.monotonic() + max_wait
    while True:
        with contextlib.suppress(Exception):
            await tab.js(JS_SETTLE, timeout=5)
        snap = await tab.js(JS_SNAPSHOT)
        if not snap.get("found"):
            return snap
        if not any(t["kind"] == "video" and t["state"] == "pending" for t in snap["tiles"]) or time.monotonic() > end:
            return snap
        await asyncio.sleep(0.5)


async def scan_grid(tab: FlowTab, deadline_sec: float = SCAN_DEADLINE_SEC) -> GridScan:
    """Scrolls the virtualized media grid from top to bottom and merges video cards by identity."""
    await tab.front()
    end = time.monotonic() + deadline_sec
    for _restart in range(3):
        result = await _scan_once(tab, end)
        if result.reason != "layout-shift":
            return result
    return GridScan(False, "the grid keeps changing while it is read (new generations?); wait and press ENTER again")


async def _scan_once(tab: FlowTab, end: float) -> GridScan:
    snap = await tab.js(JS_SNAPSHOT)
    if not snap.get("found"):
        return GridScan(False, "no Flow media grid is visible", challenge=snap.get("challenge", ""))
    await tab.js(JS_SCROLL, 0)
    seen: Dict[str, Tuple[float, float, str]] = {}
    slots: List[Tuple[float, float, str]] = []
    no_key: Dict[Tuple[int, int], str] = {}
    images: Set[Tuple[int, int]] = set()
    dup: Set[str] = set()
    ambiguous: Set[Tuple[int, int]] = set()
    stagnant = 0
    prev_top: Optional[float] = None
    layout = snap.get("layout", "")
    for _step in range(1000):
        if time.monotonic() > end:
            return GridScan(False, "the grid did not finish loading in time")
        snap = await _settled_snapshot(tab)
        if not snap.get("found"):
            return GridScan(False, "the Flow media grid disappeared while it was read", challenge=snap.get("challenge", ""))
        counts: Dict[str, int] = defaultdict(int)
        for t in snap["tiles"]:
            pos = (int(round(t["top"] / 4)), int(round(t["left"] / 4)))
            if t["kind"] == "ambiguous":
                ambiguous.add(pos)
            elif t["kind"] == "image":
                images.add(pos)
            elif t["kind"] == "video" and not t["key"]:
                no_key[pos] = t["state"]
            elif t["kind"] == "video":
                counts[t["key"]] += 1
                no_key.pop(pos, None)
                prev = seen.get(t["key"])
                if prev is None:
                    for top, left, other in slots:
                        if other != t["key"] and abs(top - t["top"]) < 6 and abs(left - t["left"]) < 6:
                            return GridScan(False, "layout-shift")
                    seen[t["key"]] = (t["top"], t["left"], t["label"])
                    slots.append((t["top"], t["left"], t["key"]))
                elif abs(prev[0] - t["top"]) > 6 or abs(prev[1] - t["left"]) > 6:
                    if counts[t["key"]] > 1:
                        dup.add(t["key"])
                    else:
                        return GridScan(False, "layout-shift")
        dup.update(k for k, c in counts.items() if c > 1)
        top, height, client = snap["scrollTop"], snap["scrollHeight"], snap["clientHeight"]
        at_bottom = top + client >= height - 2
        # Progress is judged on the settled position: virtual lists may clamp a programmatic scroll afterwards.
        stagnant = stagnant + 1 if (prev_top is not None and top <= prev_top + 1 and not at_bottom) else 0
        prev_top = top
        if at_bottom or stagnant >= 2:
            if snap.get("loadingMore"):
                await asyncio.sleep(1.0)
                continue
            grew = False
            for _ in range(4):
                await asyncio.sleep(0.4)
                again = await tab.js(JS_SNAPSHOT)
                if again.get("found") and (again["scrollHeight"] > height + 2 or again.get("loadingMore")):
                    grew = True
                    break
            if not grew:
                break
            stagnant = 0
            continue
        await tab.js(JS_SCROLL, min(top + max(200, client * 0.75), height - client))
    with contextlib.suppress(Exception):
        await tab.js(JS_SCROLL, 0)
    rows: List[List[VideoTile]] = []
    for tile in sorted((VideoTile(k, v[2], v[0], v[1]) for k, v in seen.items() if k not in dup), key=lambda x: (x.top, x.left)):
        if rows and abs(tile.top - rows[-1][0].top) < 8:
            rows[-1].append(tile)
        else:
            rows.append([tile])
    ordered = [t for row in rows for t in sorted(row, key=lambda x: x.left)]
    return GridScan(True, "", ordered, pending=sum(1 for s in no_key.values() if s == "pending"),
                    errors=sum(1 for s in no_key.values() if s == "error"), images=len(images),
                    duplicate_keys=len(dup), ambiguous=len(ambiguous), layout=layout)


@dataclass(frozen=True)
class Mapping:
    project: FlowProject
    newest_first: bool
    order: Tuple[str, ...]
    tiles: Dict[str, VideoTile]
    by_vid: Dict[int, str]

    def vid_of(self, key: str) -> int:
        for vid, k in self.by_vid.items():
            if k == key:
                return vid
        return 0


def build_mapping(scan: GridScan, n: int, newest_first: bool, project: FlowProject) -> Tuple[Optional[Mapping], str]:
    if not scan.ok:
        return None, scan.reason
    if scan.ambiguous:
        return None, f"{scan.ambiguous} card(s) look like both an image and a video; Agent 3 will not guess"
    if scan.duplicate_keys:
        return None, f"{scan.duplicate_keys} video card(s) share the same media; Agent 3 cannot tell them apart"
    if scan.pending:
        return None, f"{scan.pending} video(s) are still generating or loading; wait until they finish, then press ENTER"
    count = len(scan.videos)
    if count != n:
        extra = f" (+{scan.errors} failed generation tile(s) ignored)" if scan.errors else ""
        return None, (f"this grid has {count} finished video(s){extra} but SECTION C has {n} prompt(s). "
                      "Open the exact episode project (remove/move extra or missing generations yourself) and press ENTER")
    keys = tuple(v.key for v in scan.videos)
    by_vid = {(n - i if newest_first else i + 1): keys[i] for i in range(n)}
    tiles = {v.key: v for v in scan.videos}
    return Mapping(project, newest_first, keys, types.MappingProxyType(tiles), types.MappingProxyType(dict(sorted(by_vid.items())))), ""


def _shingles(text: str, size: int = 4) -> Set[Tuple[str, ...]]:
    words = re.findall(r"[0-9a-z]+", unicodedata.normalize("NFKC", text or "").lower())[:3000]
    if len(words) < size:
        return {tuple(words)} if words else set()
    return {tuple(words[i:i + size]) for i in range(len(words) - size + 1)}


def prompt_consistency(labels_by_vid: Dict[int, str], prompts: List[str]) -> Tuple[str, str]:
    """Checks the VID mapping against the SECTION C prompt texts shown as card labels.

    Returns ('confirmed' | 'contradiction' | 'no-evidence', detail). A contradiction blocks the mapping.
    """
    n = len(prompts)
    ps = [_shingles(p) for p in prompts]

    def jaccard(a: Set, b: Set) -> float:
        return len(a & b) / len(a | b) if a and b else 0.0

    def evaluate(mapping: Dict[int, str]) -> Tuple[int, List[Tuple[int, int]]]:
        confirmed, bad = 0, []
        for vid in range(1, n + 1):
            ls = _shingles(mapping.get(vid, ""))
            if len(ls) < 5:
                continue
            scores = [jaccard(ls, p) for p in ps]
            best = max(range(n), key=lambda j: scores[j])
            if scores[best] < 0.9:
                continue
            if best == vid - 1:
                confirmed += 1
            elif scores[best] - scores[vid - 1] >= 0.05:
                bad.append((vid, best + 1))
        return confirmed, bad

    confirmed, bad = evaluate(labels_by_vid)
    if bad:
        reversed_ok, reversed_bad = evaluate({n + 1 - v: lab for v, lab in labels_by_vid.items()})
        hint = " The grid order looks reversed: restart and choose the other Grid Order." if reversed_ok and not reversed_bad else ""
        shown = ", ".join(f"VID_{v:02d} card shows the SECTION C VID-{p:02d} prompt" for v, p in bad[:4])
        return "contradiction", shown + "." + hint
    if confirmed == n:
        return "confirmed", f"all {n} card labels match their SECTION C prompts"
    long_labels = [lab for lab in labels_by_vid.values() if len(re.findall(r"\w+", lab or "")) >= 20]
    if n and len(long_labels) >= max(1, (4 * n + 4) // 5):
        best = [max((jaccard(_shingles(lab), p) for p in ps), default=0.0) for lab in long_labels]
        if all(b < 0.5 for b in best):
            return "foreign", "the cards' prompts do not match this episode's SECTION C prompts"
    return "no-evidence", f"{confirmed}/{n} card labels matched SECTION C prompts"


def matches_episode(labels: Sequence[str], prompts: Sequence[str]) -> bool:
    """True when most long card labels are near-exact copies of these SECTION C prompts (another episode's project)."""
    ps = [_shingles(p) for p in prompts]
    hits = 0
    longs = [lab for lab in labels if len(re.findall(r"\w+", lab or "")) >= 20]
    for lab in longs:
        ls = _shingles(lab)
        if any(len(ls & p) / len(ls | p) >= 0.9 for p in ps if ls and p):
            hits += 1
    return bool(longs) and hits >= max(1, (4 * len(longs) + 4) // 5)


# =============================================================================
# One clip: official menu -> one 1080p request -> page-scoped download -> verify -> atomic publish
# =============================================================================
class MenuError(Exception):
    """A failure BEFORE the 1080p click: nothing was requested from Flow, so the tab stays usable."""


@dataclass
class Attempt:
    vid: int
    ok: bool
    phase: str = ""
    reason: str = ""
    tab_state: str = "ready"  # ready | uncertain (retire the tab) | broken (replace the tab)
    fatal: str = ""


@dataclass
class EpisodeRun:
    episode: Episode
    session: BrowserSession
    cfg: AgentConfig
    folder: Path
    files: Dict[int, Path]
    staging: StagingDir
    index: OutputIndex
    mapping: Optional[Mapping] = None
    ui_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    publish_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    saved: Dict[int, str] = field(default_factory=dict)
    failures: Dict[int, str] = field(default_factory=dict)
    attempts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    id8: Dict[str, int] = field(default_factory=dict)
    fatal: str = ""


async def _wait_js(tab: FlowTab, script: str, arg: Any, accept: Callable[[Any], bool], seconds: float) -> Any:
    end = time.monotonic() + seconds
    result = None
    while True:
        try:
            result = await tab.js(script, arg, timeout=10)
        except Exception as exc:
            if not tab.alive():
                raise
            result = {"ok": False, "why": short_err(exc)}
        if accept(result) or time.monotonic() >= end:
            return result
        await asyncio.sleep(0.25)


async def _close_menus(tab: FlowTab) -> None:
    for _ in range(2):
        with contextlib.suppress(Exception):
            await asyncio.wait_for(tab.page.keyboard.press("Escape"), 5)
        await asyncio.sleep(0.15)


async def _locate_card(tab: FlowTab, run: EpisodeRun, key: str, nonce: str) -> None:
    tile = run.mapping.tiles[key]
    for _ in range(2):
        snap = await tab.js(JS_SNAPSHOT)
        if not snap.get("found"):
            raise MenuError("the Flow media grid is not visible")
        await tab.js(JS_SCROLL, max(0.0, tile.top - snap["clientHeight"] * 0.35))
        await _settled_snapshot(tab, 4.0)
        found = await tab.js(JS_MARK_TILE, {"key": key, "nonce": nonce})
        if found.get("count") == 1:
            return
        if (found.get("count") or 0) > 1:
            raise MenuError("two cards show this video's media")
    scan = await scan_grid(tab, 90)  # the card moved (e.g. a new generation appeared above it): find it by identity
    for v in scan.videos if scan.ok else []:
        if v.key == key:
            snap = await tab.js(JS_SNAPSHOT)
            await tab.js(JS_SCROLL, max(0.0, v.top - (snap.get("clientHeight") or 0) * 0.35))
            await _settled_snapshot(tab, 4.0)
            if (await tab.js(JS_MARK_TILE, {"key": key, "nonce": nonce})).get("count") == 1:
                return
    raise MenuError("the mapped video card is no longer in this project grid")


async def open_upscale_1080p(tab: FlowTab, run: EpisodeRun, key: str) -> Tuple[Any, str]:
    """Opens More -> Download on the exact card and returns a click target for 'Upscaled (1080p)' only."""
    page = tab.page
    nonce = secrets.token_hex(5)
    await _locate_card(tab, run, key, nonce)
    card = page.locator(f'[data-wogali-target="{nonce}"]')
    await card.scroll_into_view_if_needed(timeout=5_000)
    await card.hover(timeout=CLICK_TIMEOUT_MS)
    why = await tab.js(JS_CHECK_TILE, {"nonce": nonce, "key": key})
    if why:
        raise MenuError(why)
    more = await _wait_js(tab, JS_FIND_MORE, {"nonce": nonce}, lambda r: bool(r) and r.get("count") == 1, MENU_WAIT_SEC)
    if not more or more.get("count") != 1:
        raise MenuError((more or {}).get("why") or "no More button on the card")
    await tab.js(JS_MENU_PANELS, {"mode": "seen", "seen": nonce + "a"})
    await page.locator(f'[data-wogali-more="{nonce}"]').click(timeout=CLICK_TIMEOUT_MS)
    opened = await _wait_js(tab, JS_MENU_PANELS, {"mode": "find", "seen": nonce + "a", "trigger": "data-wogali-more",
                                                  "tvalue": nonce, "mark": "data-wogali-menu", "nonce": nonce},
                            lambda r: bool(r) and r.get("ok"), MENU_WAIT_SEC)
    if not opened or not opened.get("ok"):
        raise MenuError(f"the More menu did not open ({(opened or {}).get('why', '?')})")
    items = await _wait_js(tab, JS_MENU_ITEMS, {"mark": "data-wogali-menu", "nonce": nonce, "prefix": nonce + "m"},
                           lambda r: bool(r) and any(is_download_item(i) for i in r), MENU_WAIT_SEC)
    downloads = [i for i in (items or []) if is_download_item(i) and i["visible"]]
    if len(downloads) != 1:
        raise MenuError("the More menu has no Download item" if not downloads else "the More menu has several Download items")
    dl = downloads[0]
    if dl["disabled"]:
        raise MenuError("Download is disabled for this video")
    if not dl["submenu"]:
        raise MenuError("Download opens no resolution submenu here (Flow would save its default file); nothing was clicked")
    trigger = page.locator(f'[data-wogali-item="{nonce}m-{dl["i"]}"]')
    await tab.js(JS_MENU_PANELS, {"mode": "seen", "seen": nonce + "b"})
    find_sub = {"mode": "find", "seen": nonce + "b", "trigger": "data-wogali-item", "tvalue": f"{nonce}m-{dl['i']}",
                "mark": "data-wogali-sub", "nonce": nonce}
    await trigger.hover(timeout=CLICK_TIMEOUT_MS)
    sub = await _wait_js(tab, JS_MENU_PANELS, find_sub, lambda r: bool(r) and r.get("ok"), 2.0)
    if not sub or not sub.get("ok"):
        await trigger.click(timeout=CLICK_TIMEOUT_MS)  # verified submenu trigger: a click only opens the submenu
        sub = await _wait_js(tab, JS_MENU_PANELS, find_sub, lambda r: bool(r) and r.get("ok"), MENU_WAIT_SEC)
    if not sub or not sub.get("ok"):
        raise MenuError(f"the Download submenu did not open ({(sub or {}).get('why', '?')})")
    for pick_try in range(3):  # the item may be re-rendered (Angular change detection) while the mouse moves to it
        options = await _wait_js(tab, JS_MENU_ITEMS, {"mark": "data-wogali-sub", "nonce": nonce, "prefix": f"{nonce}s{pick_try}"},
                                 lambda r: bool(r) and len(r) > 0, MENU_WAIT_SEC)
        visible = [i for i in (options or []) if i["visible"]]
        good = [i for i in visible if classify_resolution_item(item_text(i))[0]]
        if not good:
            listed = "; ".join(item_text(i) for i in visible) or "none"
            near = [i for i in visible if "1080" in item_text(i)]
            detail = classify_resolution_item(item_text(near[0]))[1] if near else "no 'Upscaled (1080p)' option"
            raise MenuError(f"{detail} (menu shows: {listed})")
        if len(good) > 1:
            raise MenuError("several 1080p upscale options are shown; Agent 3 will not guess")
        pick = good[0]
        if pick["disabled"]:
            raise MenuError("the 'Upscaled (1080p)' option is disabled (check credits, plan or clip length in Flow)")
        # Stay inside the submenu: move sideways along the Download row first, then down to the 1080p item.
        with contextlib.suppress(Exception):
            await page.mouse.move(pick["x"], dl["y"], steps=6)
            await page.mouse.move(pick["x"], pick["y"], steps=6)
        await asyncio.sleep(0.25)  # let hover effects re-render before the last check
        why = await tab.js(JS_FINAL_CHECK, {"nonce": nonce, "key": key, "item": f"{nonce}s{pick_try}-{pick['i']}", "text": pick["fp"]})
        if not why:
            target = page.locator(f'[data-wogali-sub="{nonce}"] [data-wogali-pick="{nonce}"]:not([disabled]):not([aria-disabled="true"])')
            return target.filter(has_text=re.compile(r"1080\s*p", re.I)), item_text(pick)
        if why not in ("the 1080p item disappeared", "the 1080p item text changed"):
            raise MenuError(why)
        await asyncio.sleep(0.3)
    raise MenuError("the 1080p item kept changing; nothing was clicked")


def _alnum(s: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s or "").casefold())


def check_download_name(name: str, label: str, run: EpisodeRun, vid: int) -> Tuple[Optional[str], str]:
    """Asset/resolution evidence from Flow's own file name. Returns (rejection reason or None, media-id fragment)."""
    stem, ext = os.path.splitext(name or "")
    if ext and ext.lower() not in (".mp4", ".m4v"):
        return f"Flow delivered '{name}', not an MP4 video", ""
    tokens = [t for t in re.split(r"[_\s]+", stem.lower()) if t]
    # Flow names a file "<first 5 prompt words>_<media id>_[<trim>_]<resolution>" or
    # "<first 5 prompt words>_<resolution>_<YYYYMMDDHHMMSS>". Only that resolution slot is read, so prompt
    # words such as "4K" or "720p" never cause a rejection.
    res_rx = r"\d{3,4}p|[248]k|gif"
    res = ""
    if tokens and re.fullmatch(res_rx, tokens[-1]):
        res = tokens[-1]
    elif len(tokens) >= 2 and re.fullmatch(r"\d{14}", tokens[-1]) and re.fullmatch(res_rx, tokens[-2]):
        res = tokens[-2]
    if res and res != "1080p":
        return f"the downloaded file name says {res}, not 1080p", ""
    if label:
        want = _alnum(" ".join(label.split()[:5]))
        if len(want) >= 6 and not _alnum(stem).startswith(want):
            return "the downloaded file name belongs to a different card", ""
    frag = ""
    if tokens and tokens[-1] == "1080p":
        i = len(tokens) - 2
        if i >= 0 and re.fullmatch(r"t[\d.]+-[\d.]+", tokens[i]):
            i -= 1
        if i >= 0 and re.fullmatch(r"[0-9a-z]{8}", tokens[i]):
            frag = tokens[i]
            owner = run.id8.get(frag)
            if owner and owner != vid:
                return f"the download carries the media id of VID_{owner:02d}", ""
    return None, frag


async def save_download(download, path: Path) -> None:
    try:
        await asyncio.wait_for(download.save_as(str(path)), SAVE_TIMEOUT_SEC)
    except BaseException:
        await discard_download(download)
        raise
    with contextlib.suppress(Exception):
        await asyncio.wait_for(download.delete(), 15)


def _count_failures(texts: Sequence[str]) -> int:
    return sum(1 for t in texts if UPSCALE_FAILED_RE.search(t))


async def wait_for_download(tab: FlowTab, req: PendingRequest, timeout: float, failures_before: int) -> Tuple[Any, str, str]:
    """(download or None, reason, next tab state). Only this tab's single armed request can receive a download."""
    deadline = time.monotonic() + timeout
    next_toast = time.monotonic() + TOAST_POLL_SEC
    while True:
        if req.downloads:
            await asyncio.sleep(EXTRA_DOWNLOAD_SETTLE_SEC)
            if len(req.downloads) > 1:
                for d in list(req.downloads):
                    await discard_download(d)
                return None, f"{len(req.downloads)} downloads arrived for one request; all were rejected", "uncertain"
            return req.downloads[0], "", "ready"
        if not tab.alive():
            if not tab.session.alive:
                return None, "Brave disconnected while waiting for the upscale", "broken"
            return None, "the tab was closed or crashed while waiting for the upscale", "broken"
        now = time.monotonic()
        if now >= deadline:
            return None, f"no 1080p download within {fmt_secs(timeout)} (upscale timeout)", "uncertain"
        if now >= next_toast:
            next_toast = now + TOAST_POLL_SEC
            texts = await tab.toasts()
            if _count_failures(texts) > failures_before:
                msg = next((t for t in texts if UPSCALE_FAILED_RE.search(t)), "upscaling failed")
                return None, f"Flow reported: {msg[:120]}", "ready"
        with contextlib.suppress(asyncio.TimeoutError, TimeoutError):
            await asyncio.wait_for(req.event.wait(), min(1.0, max(0.05, deadline - now)))


async def attempt_clip(run: EpisodeRun, tab: FlowTab, vid: int) -> Attempt:
    final = run.files[vid]
    ok, _why = await in_pool(verify_cached, final)
    if ok:
        return Attempt(vid, True, reason="already saved")
    try:
        await in_pool(check_free_space, run.folder)
    except FatalError as exc:
        return Attempt(vid, False, "disk", str(exc), fatal=str(exc))
    key = run.mapping.by_vid[vid]
    label = run.mapping.tiles[key].label
    staging: Optional[Path] = None
    phase = "menu"
    try:
        async with run.ui_lock:
            if not tab.alive():
                return Attempt(vid, False, "tab", "the tab is closed", tab_state="broken")
            current = parse_flow_project(tab.page.url)
            if current is None or current.identity != run.mapping.project.identity:
                return Attempt(vid, False, "tab", "the tab left the confirmed project", tab_state="broken")
            tab.state = "menu"
            await tab.front()
            last = ""
            target = None
            for _try in range(2):
                try:
                    await _close_menus(tab)
                    target, _text = await open_upscale_1080p(tab, run, key)
                    break
                except MenuError as exc:
                    last = str(exc)
                    await _close_menus(tab)
                    await tab.neutral_mouse()
                except Exception as exc:
                    if not tab.alive():
                        tab.state = "ready"
                        return Attempt(vid, False, "menu", "the tab closed during the menu step", tab_state="broken")
                    last = short_err(exc)
                    await _close_menus(tab)
                    await tab.neutral_mouse()
            if target is None:
                tab.state = "ready"
                return Attempt(vid, False, "menu", last)
            failures_before = _count_failures(await tab.toasts())
            req = tab.arm(vid)
            phase = "click"
            try:
                await target.click(timeout=3_000)
            except Exception as exc:
                tab.resolve("uncertain")
                return Attempt(vid, False, "click", f"the 1080p click could not be confirmed ({short_err(exc, 90)})", tab_state="uncertain")
            log(f"  [{tab.name}] ⬆️ {final.name}: Upscaled (1080p) requested")
            await tab.neutral_mouse()
        phase = "upscale"
        download, why, state = await wait_for_download(tab, req, run.cfg.upscale_timeout_sec, failures_before)
        if download is None:
            tab.resolve(state)
            return Attempt(vid, False, phase, why, tab_state=state)
        phase = "download"
        reason, frag = check_download_name(download.suggested_filename, label, run, vid)
        if reason:
            await discard_download(download)
            tab.resolve("uncertain")
            return Attempt(vid, False, phase, reason, tab_state="uncertain")
        staging = run.staging.new_file(final.name)
        try:
            await save_download(download, staging)
        except Exception as exc:
            tab.resolve("ready" if tab.alive() else "broken")
            if _is_disk_full(exc):
                return Attempt(vid, False, phase, "the disk is full", fatal="the output disk is full")
            return Attempt(vid, False, phase, f"saving the download failed ({short_err(exc, 100)})", tab_state=tab.state)
        tab.resolve("ready")
        phase = "verify"
        ok, info = await in_pool(verify_1080p_mp4, staging)
        if not ok:
            return Attempt(vid, False, phase, f"downloaded file rejected: {info}")
        sha = await in_pool(file_sha256, staging)
        phase = "publish"
        async with run.publish_lock:
            result = await in_pool(publish_file, staging, final, sha, run.index)
        staging = None
        if result.status == "duplicate":
            return Attempt(vid, False, phase, f"download rejected: {result.detail} (wrong asset?)", tab_state="uncertain")
        if frag:
            run.id8[frag] = vid
        size_mb = final.stat().st_size / 1e6
        note = {"identical": " (identical file already present)", "kept-existing": f" — {result.detail}; kept it"}.get(result.status, "")
        log(f"  [{tab.name}] ✅ SAVED {final.name} ({size_mb:.2f} MB, {info}){note}")
        return Attempt(vid, True)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        state = "uncertain" if tab.request is not None else ("ready" if tab.alive() else "broken")
        if tab.request is not None or tab.state != "ready":
            tab.resolve(state)
        if _is_disk_full(exc):
            return Attempt(vid, False, phase, "the disk is full", fatal="the output disk is full")
        return Attempt(vid, False, phase, short_err(exc), tab_state=state)
    finally:
        if staging is not None:
            await in_pool(discard_file, staging)


# =============================================================================
# Episodes: ENTER gate, TAB-2, dual-tab rounds with two automatic retries
# =============================================================================
@dataclass
class EpisodeResult:
    tag: str
    slug: str
    n: int
    saved: int = 0
    missing: Dict[int, str] = field(default_factory=dict)
    conflicts: Dict[int, str] = field(default_factory=dict)
    note: str = ""

    @property
    def complete(self) -> bool:
        return self.n > 0 and self.saved == self.n and not self.missing and not self.conflicts and not self.note


async def safe_goto(page, url: str) -> bool:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=GOTO_TIMEOUT_MS)
        return True
    except Exception as exc:
        log(f"  ⚠️ Navigation to {url} did not finish ({short_err(exc, 90)}); you can open it manually in that tab.")
        return False


class Agent:
    def __init__(self, session: BrowserSession, cfg: AgentConfig, folder: Path, newest_first: bool,
                 known_prompts: Optional[Dict[int, List[str]]] = None) -> None:
        self.session = session
        self.known_prompts = known_prompts or {}
        self.cfg = cfg
        self.folder = folder
        self.newest_first = newest_first
        self.index = OutputIndex(folder)
        self.tabs: Dict[str, Optional[FlowTab]] = {"TAB-1": None, "TAB-2": None}
        self.fatal = ""

    @staticmethod
    def on_project(tab: Optional[FlowTab], run: EpisodeRun) -> bool:
        if tab is None or not tab.usable():
            return False
        current = parse_flow_project(tab.page.url)
        return current is not None and current.identity == run.mapping.project.identity

    # ---------------------------------------------------------------- tabs
    async def ensure_connected(self) -> None:
        if self.session.alive:
            return
        log("♻️ The Brave connection dropped; re-attaching (Brave itself is never restarted)...")
        self.tabs = {"TAB-1": None, "TAB-2": None}
        if not await self.session.reattach():
            raise FatalError("Brave was closed or cannot be re-attached; run the same command again to resume")
        page = await self.session.new_page()
        if not await self.session.verify_profile(page):
            await self.session.close_page(page)
            raise FatalError("after re-attaching, port 9222 no longer belongs to the selected Brave profile")
        self.tabs["TAB-1"] = FlowTab("TAB-1", self.session, page)
        log("   ✅ Re-attached to Brave.")

    async def tab1_for_gate(self) -> FlowTab:
        await self.ensure_connected()
        tab = self.tabs.get("TAB-1")
        if tab is not None and tab.alive() and tab.state in ("ready", "menu") and tab.request is None:
            tab.state = "ready"
            return tab
        if tab is not None:
            await self.session.close_page(tab.page)
        page = await self.session.new_page()
        tab = self.tabs["TAB-1"] = FlowTab("TAB-1", self.session, page)
        await safe_goto(page, FLOW_START_URL)
        return tab

    async def retire(self, name: str) -> None:
        tab = self.tabs.get(name)
        self.tabs[name] = None
        if tab is not None:
            await self.session.close_page(tab.page)

    async def close_all(self) -> None:
        for name in ("TAB-2", "TAB-1"):
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.retire(name), 15)

    async def wait_project_grid(self, tab: FlowTab, expected: Optional[FlowProject]) -> Tuple[Optional[FlowProject], str]:
        end = time.monotonic() + PAGE_READY_WAIT_SEC
        while True:
            if not tab.alive():
                return None, f"{tab.name} was closed"
            project = parse_flow_project(tab.page.url)
            if project is not None and expected is not None and project.identity != expected.identity:
                return None, f"{tab.name} shows a different project ({project.describe()})"
            try:
                snap = await tab.js(JS_SNAPSHOT)
            except Exception as exc:
                snap = {"found": False, "challenge": "", "why": short_err(exc)}
            if snap.get("challenge"):
                return None, f"complete the browser verification in {tab.name}, then press ENTER"
            if project is not None and snap.get("found"):
                return project, ""
            if time.monotonic() > end:
                if project is None:
                    return None, flow_url_hint(tab.page.url)
                return None, f"the project grid did not appear in {tab.name} (still loading, or the project is empty)"
            await asyncio.sleep(1.0)

    async def verify_tab(self, run: EpisodeRun, tab: FlowTab) -> Tuple[bool, str]:
        project, why = await self.wait_project_grid(tab, run.mapping.project)
        if project is None:
            return False, why
        async with run.ui_lock:
            scan = await scan_grid(tab)
        if not scan.ok:
            return False, scan.reason
        if scan.pending:
            return False, f"{scan.pending} video(s) still loading"
        if tuple(v.key for v in scan.videos) != run.mapping.order:
            return False, "it shows a different set or order of videos than the confirmed TAB-1 grid"
        return True, ""

    async def renew_tab(self, run: EpisodeRun, name: str) -> Optional[FlowTab]:
        """Replaces a closed/crashed/uncertain agent tab with a fresh one on the same confirmed project."""
        try:
            await self.ensure_connected()
        except FatalError as exc:
            run.fatal = str(exc)
            return None
        await self.retire(name)
        page = None
        try:
            page = await self.session.new_page()
            tab = FlowTab(name, self.session, page)
            await safe_goto(page, run.mapping.project.url)
            ok, why = await self.verify_tab(run, tab)
            if ok:
                self.tabs[name] = tab
                log(f"  [{name}] ♻️ Fresh tab ready on the same project.")
                return tab
            log(f"  [{name}] ⚠️ Replacement tab rejected: {why}")
        except Exception as exc:
            log(f"  [{name}] ⚠️ Replacement tab failed: {short_err(exc)}")
        await self.session.close_page(page)
        return None

    # ---------------------------------------------------------------- gate
    async def read_project(self, tab: FlowTab, ep: Episode) -> Tuple[Optional[Mapping], str]:
        project, why = await self.wait_project_grid(tab, None)
        if project is None:
            return None, why
        first = await scan_grid(tab)
        mapping, why = build_mapping(first, ep.n, self.newest_first, project)
        if mapping is None:
            return None, why
        second = await scan_grid(tab)
        if not second.ok or tuple(v.key for v in second.videos) != mapping.order:
            return None, "the grid changed between two reads; wait until Flow settles and press ENTER again"
        now = parse_flow_project(tab.page.url)
        if now is None or now.identity != project.identity:
            return None, "TAB-1 switched to another page while it was read"
        mapping = Mapping(now, mapping.newest_first, mapping.order, mapping.tiles, mapping.by_vid)
        labels = {vid: mapping.tiles[key].label for vid, key in mapping.by_vid.items()}
        verdict, detail = await in_pool(prompt_consistency, labels, ep.prompts)
        if verdict == "contradiction":
            return None, f"the VID numbering does not match SECTION C: {detail}"
        if verdict == "foreign":
            other = [e for e, prompts in sorted(self.known_prompts.items())
                     if e != ep.number and matches_episode(list(labels.values()), prompts)]
            if other:
                return None, f"this grid shows the videos of EP{other[0]:02d}, not {ep.tag}; open the {ep.tag} project"
            log(f"   ⚠️ {detail} (wrong project, or prompts edited in Flow?).")
            answer = (await ask_async("   Type YES + [ENTER] to use this project anyway, or open the right project and press [ENTER]: ")).strip().lower()
            if answer != "yes":
                return None, "project not confirmed; open the right project"
        if verdict == "confirmed":
            log(f"   ✅ Mapping cross-check: {detail}.")
        return mapping, ""

    async def confirm_project(self, run: EpisodeRun) -> Optional[Mapping]:
        ep = run.episode
        log(f"\n👉 TAB-1: open the Google Flow project for {ep.tag} {ep.slug} ({ep.n} videos), then press [ENTER] here.")
        prompt = "   [ENTER] = project is open   |   type SKIP + [ENTER] to skip this episode: "
        while True:
            tab = await self.tab1_for_gate()
            await tab.front()
            answer = (await ask_async(prompt)).strip().lower()
            if answer in ("skip", "s"):
                return None
            if not tab.alive():
                log("   ⚠️ TAB-1 was closed; a new TAB-1 is opened. Open the project there and press ENTER.")
                self.tabs["TAB-1"] = None
                continue
            mapping, why = await self.read_project(tab, ep)
            if mapping is not None:
                order = "Newest First" if self.newest_first else "Oldest First"
                log(f"   🔒 {mapping.project.describe()}: {ep.n} video(s) locked ({order}: grid card 1 = VID_{mapping.vid_of(mapping.order[0]):02d}).")
                return mapping
            log(f"   ⚠️ {why}")

    # ---------------------------------------------------------------- rounds
    async def worker(self, run: EpisodeRun, name: str, vids: List[int]) -> None:
        renewals = 0
        for vid in vids:
            if run.fatal or vid in run.saved:
                continue
            tab = self.tabs.get(name)
            if not self.on_project(tab, run):
                if tab is not None and tab.state in ("uncertain", "broken"):
                    log(f"  [{name}] ♻️ Retiring this tab (an unfinished request must never reach another VID).")
                if renewals >= TAB_RENEWALS_PER_ROUND:
                    run.failures[vid] = f"[tab] {name} unavailable"
                    continue
                renewals += 1
                tab = await self.renew_tab(run, name)
                if tab is None:
                    run.failures[vid] = f"[tab] {name} could not be restored"
                    continue
            run.attempts[vid] += 1
            res = await attempt_clip(run, tab, vid)
            if res.ok:
                run.saved[vid] = res.reason or "saved"
                run.failures.pop(vid, None)
            else:
                run.failures[vid] = f"[{res.phase}] {res.reason}"
                log(f"  [{name}] ⚠️ {run.episode.tag} VID_{vid:02d} [{res.phase}] attempt {run.attempts[vid]}/{RETRY_ROUNDS + 1}: {res.reason}")
                if res.tab_state in ("uncertain", "broken"):
                    tab.state = res.tab_state
            if res.fatal:
                run.fatal = res.fatal
                return

    async def run_rounds(self, run: EpisodeRun, pending: List[int]) -> None:
        ep = run.episode
        tab2_needed = any(v % 2 == 0 for v in pending)
        if tab2_needed:
            for attempt in range(1, TAB2_SETUP_ATTEMPTS + 1):
                tab2 = await self.renew_tab(run, "TAB-2")
                if tab2 is not None or run.fatal:
                    break
                log(f"  [TAB-2] ⚠️ Setup attempt {attempt}/{TAB2_SETUP_ATTEMPTS} failed.")
            else:
                log("  [TAB-2] ⚠️ TAB-2 could not be opened on the same project; TAB-1 will also process the EVEN clips.")
        for rnd in range(RETRY_ROUNDS + 1):
            todo = [v for v in pending if v not in run.saved]
            if not todo or run.fatal:
                break
            if rnd:
                log(f"\n🔄 AUTO-RETRY ROUND {rnd}/{RETRY_ROUNDS}: {ep.tag} {', '.join(f'VID_{v:02d}' for v in todo)}")
                try:
                    await self.ensure_connected()
                except FatalError as exc:
                    run.fatal = str(exc)
                    break
                if not self.on_project(self.tabs.get("TAB-1"), run):
                    await self.renew_tab(run, "TAB-1")
                t2 = self.tabs.get("TAB-2")
                if any(v % 2 == 0 for v in todo) and not self.on_project(t2, run):
                    if await self.renew_tab(run, "TAB-2") is None:
                        log("  [TAB-2] ⚠️ TAB-2 is still unavailable; TAB-1 processes the EVEN clips in this round.")
            odd = [v for v in todo if v % 2 == 1]
            even = [v for v in todo if v % 2 == 0]
            if even and not self.on_project(self.tabs.get("TAB-2"), run):
                odd, even = odd + even, []
            tried = dict(run.attempts)
            async with asyncio.TaskGroup() as group:
                if odd:
                    group.create_task(self.worker(run, "TAB-1", odd))
                if even:
                    group.create_task(self.worker(run, "TAB-2", even))
            # TAB-2 used up its recovery attempts during this round: TAB-1 finishes the EVEN clips TAB-2 never
            # reached, so no clip is left missing (still at most one attempt per clip per round).
            left = [v for v in even if v not in run.saved and run.attempts[v] == tried.get(v, 0)]
            if left and not run.fatal:
                log(f"  [TAB-2] ⚠️ TAB-2 could not be restored; TAB-1 finishes {', '.join(f'VID_{v:02d}' for v in left)}.")
                await self.worker(run, "TAB-1", left)

    async def process_episode(self, ep: Episode) -> EpisodeResult:
        result = EpisodeResult(ep.tag, ep.slug, ep.n)
        files = {v: self.folder / output_name(v, ep.slug) for v in range(1, ep.n + 1)}
        too_long = [p for p in files.values() if len(str(p)) > MAX_OUTPUT_PATH_CHARS]
        if too_long:
            result.note = f"output path too long for Windows ({len(str(too_long[0]))} characters)"
            log(f"❌ {ep.tag}: {result.note}")
            return result
        self.index.refresh()
        existing = await in_pool(inspect_existing, files, self.index)
        log("\n" + "=" * 100)
        log(f"🎬 {ep.tag} {ep.slug} — {ep.topic}")
        log(f"   {ep.n} video prompt(s) in SECTION C  |  {len(existing.valid)} already saved  |  files: "
            f"{files[1].name} .. {files[ep.n].name}")
        log("=" * 100)
        for vid, why in sorted(existing.invalid.items()):
            log(f"   ⚠️ {files[vid].name} exists but is not a valid 1080p MP4 ({why}); the official 1080p download will replace it.")
        for vid, why in sorted(existing.conflicts.items()):
            log(f"   ❌ {files[vid].name} is {why}. Delete the wrong copy yourself; Agent 3 never overwrites a valid file.")
        result.conflicts = dict(existing.conflicts)
        pending = [v for v in range(1, ep.n + 1) if v not in existing.valid]
        if not pending:
            result.saved = ep.n
            log(f"✅ {ep.tag}: all {ep.n} 1080p files are already saved.")
            return result
        run = EpisodeRun(ep, self.session, self.cfg, self.folder, files, StagingDir(self.folder), self.index)
        run.saved = {v: "already saved" for v in existing.valid}
        mapping = await self.confirm_project(run)
        if mapping is None:
            result.saved = len(run.saved)
            result.missing = {v: "episode skipped by user" for v in pending}
            log(f"⏭️ {ep.tag} skipped.")
            return result
        run.mapping = mapping
        try:
            run.staging.create()
            log(f"   [TAB-1 ODD ] {', '.join(f'VID_{v:02d}' for v in pending if v % 2) or '-'}")
            log(f"   [TAB-2 EVEN] {', '.join(f'VID_{v:02d}' for v in pending if not v % 2) or '-'}")
            await self.run_rounds(run, pending)
        finally:
            await self.retire("TAB-2")
            t1 = self.tabs.get("TAB-1")
            if t1 is not None and not t1.usable():
                await self.retire("TAB-1")
            await in_pool(run.staging.cleanup)
        result.saved = len(run.saved)
        result.missing = {v: run.failures.get(v, "not processed") for v in pending if v not in run.saved}
        if run.fatal:
            result.note = run.fatal
            self.fatal = run.fatal
        return result


# =============================================================================
# Main
# =============================================================================
def _ask_choice(prompt: str, valid: Sequence[str], default: str) -> str:
    for _ in range(3):
        answer = ask_sync(prompt).strip() or default
        if answer in valid:
            return answer
        print(f"   Please type one of: {', '.join(valid)}")
    raise ValueError("no valid answer")


def choose_episodes(argv: Sequence[str], cat: Catalog) -> Selection:
    raw = " ".join(a.strip() for a in argv if a.strip())
    if not raw:
        log(f"📂 Episode Markdown files ({', '.join(str(d) for d in cat.dirs)}):")
        for ep in cat.numbers():
            sf = cat.stories.get(ep)
            log(f"   EP {ep:02d}  {sf.path.name if sf else 'several different files - pass the exact filename'}")
        for _ in range(3):
            raw = ask_sync("Episode [number / range / filename / ALL]: ").strip()
            if raw:
                break
            print("   Type an episode number (7), a range (10-15), ALL, or the exact .md filename.")
        if not raw:
            raise ValueError("no episode selected")
    return select_stories(raw, cat)


def known_prompts(cat: Catalog) -> Dict[int, List[str]]:
    """SECTION C prompts of every discovered episode, used to recognise another episode's project at the gate."""
    out: Dict[int, List[str]] = {}
    for ep, sf in cat.stories.items():
        try:
            out[ep] = [p for _, p in parse_section_c(read_markdown(sf.path))]
        except StoryError:
            continue
    return out


def preflight(stories: Sequence[StoryFile]) -> Tuple[List[Episode], List[Tuple[str, str]]]:
    episodes, bad = [], []
    for sf in stories:
        try:
            episodes.append(load_episode(sf))
        except StoryError as exc:
            bad.append((f"EP{sf.episode:02d}", str(exc)))
    return episodes, bad


def print_summary(results: Sequence[EpisodeResult], unavailable: Sequence[Tuple[str, str]], started: float) -> None:
    log("\n" + "=" * 100)
    log(f"🏁 AGENT 3 FINISHED ({fmt_secs(time.monotonic() - started)})")
    for r in results:
        mark = "✅" if r.complete else "⚠️"
        log(f"   {mark} {r.tag} {r.slug:<28} {r.saved:>3}/{r.n:<3}" + (f"  {r.note}" if r.note else ""))
        for vid, why in sorted(r.missing.items()):
            log(f"        VID_{vid:02d}: {why}")
        for vid, why in sorted(r.conflicts.items()):
            log(f"        VID_{vid:02d}: CONFLICT - {why}")
    for tag, why in unavailable:
        log(f"   ❌ {tag}: {why}")
    if any(not r.complete for r in results) or unavailable:
        log("   Run the same command again to resume; finished 1080p files are skipped.")
    log("=" * 100)


async def run_agent_3(cfg: AgentConfig, episodes: List[Episode], account: str, newest_first: bool,
                      folder: Path, unavailable: List[Tuple[str, str]], known_prompts: Optional[Dict[int, List[str]]] = None) -> int:
    started = time.monotonic()
    profile = (BASE / "brave_profiles" / f"google_account_{account}").resolve()
    results: List[EpisodeResult] = []
    log("\n" + "=" * 100)
    log("AGENT 3 — GOOGLE FLOW OFFICIAL 'UPSCALED (1080p)' DOWNLOADER")
    log(f"   Episodes   : {', '.join(f'{e.tag} ({e.n})' for e in episodes)}")
    log(f"   Profile    : {profile}")
    log(f"   Grid order : {'Newest First' if newest_first else 'Oldest First'}")
    log(f"   Save folder: {folder}")
    log("=" * 100)
    async with async_playwright() as pw:
        session = BrowserSession(pw, cfg, profile)
        agent = Agent(session, cfg, folder, newest_first, known_prompts)
        try:
            await session.start()
            if session.flags_note:
                log(f"ℹ️ {session.flags_note}")
            page = await session.new_page()
            agent.tabs["TAB-1"] = FlowTab("TAB-1", session, page)
            if not await session.verify_profile(page):
                await ask_async("   Press [ENTER] to use the open Brave window, or Ctrl+C to stop and switch profiles: ")
            await safe_goto(page, FLOW_START_URL)
            for ep in episodes:
                if agent.fatal:
                    unavailable.append((ep.tag, f"not processed ({agent.fatal})"))
                    continue
                try:
                    results.append(await agent.process_episode(ep))
                except FatalError as exc:
                    agent.fatal = str(exc)
                    results.append(EpisodeResult(ep.tag, ep.slug, ep.n, note=str(exc)))
                except EOFError:
                    agent.fatal = "console input closed"
                    results.append(EpisodeResult(ep.tag, ep.slug, ep.n, note="console input closed (the ENTER gate needs a console)"))
                except Exception as exc:
                    log(f"❌ {ep.tag}: unexpected error ({short_err(exc)}); continuing with the next episode.")
                    results.append(EpisodeResult(ep.tag, ep.slug, ep.n, note=f"error: {short_err(exc)}"))
        except FatalError as exc:
            log(f"❌ {exc}")
            agent.fatal = agent.fatal or str(exc)
        finally:
            await agent.close_all()
    print_summary(results, unavailable, started)
    ok = bool(results) and all(r.complete for r in results) and not unavailable and not agent.fatal
    return 0 if ok else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    setup_console()
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        cfg = load_config()
    except ConfigError as exc:
        log(f"❌ {exc}")
        return 1
    unavailable: List[Tuple[str, str]] = []
    try:
        catalog = build_catalog()
        selection = choose_episodes(argv, catalog)
        for ep in selection.missing:
            unavailable.append((f"EP{ep:02d}", "Markdown file not found"))
        if selection.missing:
            log("⚠️ Missing episode Markdown files: " + ", ".join(f"EP {e:02d}" for e in selection.missing)
                + (" — processing the available episodes." if selection.stories else ""))
        for problem in selection.problems:
            log(f"⚠️ {problem}")
            unavailable.append(("input", problem))
        episodes, bad = preflight(selection.stories)
        for _tag, why in bad:
            log(f"❌ {why}")
        unavailable += bad
        if not episodes:
            log("❌ No valid episode to process.")
            return 1
        account = _ask_choice("Google Account [1-10, default 1]: ", [str(i) for i in range(1, 11)], "1")
        print("Grid Order:\n  [1] Newest First — DEFAULT\n  [2] Oldest First")
        newest_first = _ask_choice("Select [1/2, default 1]: ", ["1", "2"], "1") == "1"
    except KeyboardInterrupt:
        log("\n[STOPPED BY USER]")
        return 130
    except (EOFError, ValueError) as exc:
        log(f"❌ {short_err(exc) if not isinstance(exc, EOFError) else 'No console input available.'}")
        return 1
    try:
        folder = locked_output_dir()
        prepare_output_dir(folder)
        lock = InstanceLock(folder)
        lock.acquire()
    except FatalError as exc:
        log(f"❌ {exc}")
        return 1
    clean_stale_staging(folder)
    prevent_windows_sleep(True)
    try:
        return asyncio.run(run_agent_3(cfg, episodes, account, newest_first, folder, unavailable, known_prompts(catalog)))
    except KeyboardInterrupt:
        log("\n[STOPPED BY USER] Ctrl+C. Brave stays open; run the same command again to resume.")
        return 130
    except FatalError as exc:
        log(f"❌ {exc}")
        return 1
    finally:
        prevent_windows_sleep(False)
        lock.release()
        FILE_POOL.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    sys.exit(main())
