"""WO GALI Agent 2 V11.18 | Python 3.13 | Brave CDP.
Run in the automation directory. Dry run uses the standard library only.
Live dependencies: Pillow and playwright. Existing Brave windows stay open.
V11.18: per-image multi-reference plans that combine the current episode's validated images with the
permanent library in "The Nun/MASTER PROUMPT AND EXTREME_DARK_HORROR", verified multi-file upload,
dependency-aware dual-tab scheduling and reference dry-run diagnostics.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import ctypes
import hashlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit


VERSION = "V11.18"
STATE_FILE = "_active_story_state.json"
MIN_IMAGE_SIDE = 512
COOLDOWN_MIN_SEC = 90
COOLDOWN_MARGIN_SEC = 15
COOLDOWN_DEFAULT_SEC = 300
COOLDOWN_MAX_SEC = 24 * 3600
MAX_RATE_LIMIT_WAITS_PER_ITEM = 8
ATTACH_TIMEOUT_BASE_SEC = 60
ATTACH_TIMEOUT_PER_FILE_SEC = 15
DHASH_DUP_MAX_BITS = 10
RATE_LIMIT_RE = re.compile(
    r"rate.limit|too many requests|(?:image|generation|upload|usage|message)s?\s+limit|"
    r"limit\s+(?:for|on|reached)|you.ve (?:hit|reached)[^\n]{0,80}limit|hit the [a-z ]{0,24}limit|"
    r"try again (?:in|after)|cooldown|(?:generating|creating) images too quickly|limit resets|"
    r"create more images when",
    re.I,
)
# Dialog text (e.g. "What's new: higher image limits") is only treated as a rate limit with these phrases.
RATE_LIMIT_DIALOG_RE = re.compile(
    r"you.ve (?:hit|reached)[^\n]{0,80}limit|limit resets|try again (?:in|after)|too many requests|"
    r"(?:generating|creating) images too quickly",
    re.I,
)
ERROR_RE = re.compile(
    r"something went wrong|an error occurred|error (?:occurred|generating|while generating)|experienced an error|"
    r"network error|there was an error|unable to load|failed to (?:generate|load|create)|hmm\.{2,3}\s*something",
    re.I,
)
REFUSAL_RE = re.compile(
    r"content polic|violat\w* (?:our|the|content|usage)|guardrails|"
    r"(?:can.t|cannot|can not|unable to|not able to|won.t be able to)\s+(?:help with|create|generate|make|produce|draw)",
    re.I,
)
# Attachment-count rejections only. Quota wording ("you've hit the image limit") stays a rate limit.
UPLOAD_LIMIT_PATTERN = (
    r"too many (?:files|attachments|uploads)|maximum number of (?:files|attachments|uploads)|"
    r"(?:can only|only|up to|maximum of|limit of)\s+(?:upload|attach|add)\s+(?:up to\s+|a maximum of\s+)?"
    r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:files|images|attachments|photos)|"
    r"(?:up to|maximum of|limit of)\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:files|attachments)\b|"
    r"(?:file|attachment)s? limit (?:reached|exceeded)"
)
UPLOAD_LIMIT_RE = re.compile(UPLOAD_LIMIT_PATTERN, re.I)
TOO_LONG_RE = re.compile(
    r"maximum (?:conversation )?length|conversation (?:is )?too long|reached the (?:maximum|max) (?:length|context)",
    re.I,
)
BUSY_TEXT_RE = re.compile(
    r"\b(?:creating|generating|making|rendering|drawing|editing|preparing)\b[^.\n]{0,40}\bimage\b|"
    r"\bimage creation in progress\b|\bthinking\b|\bworking on (?:it|your)|\bgetting started\b|\balmost (?:done|there)\b",
    re.I,
)
EPISODE_TOPIC_REGISTRY: Dict[int, Tuple[str, str]] = {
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


def setup_console() -> None:
    """Never crash on emoji/Devanagari when PowerShell output is redirected to a file."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def log(msg: str = "") -> None:
    body = msg.lstrip("\n")
    lead = "\n" * (len(msg) - len(body))
    print(f"{lead}[{time.strftime('%H:%M:%S')}] {body}" if body else lead, flush=True)


def short_err(exc: BaseException, limit: int = 160) -> str:
    text = (str(exc) or exc.__class__.__name__).strip().splitlines()
    return (text[0] if text else exc.__class__.__name__)[:limit]


def fmt_secs(sec: float) -> str:
    sec = int(max(0, round(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def prevent_windows_sleep(enable: bool = True) -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000043 if enable else 0x80000000)
    except Exception:
        pass


def dhash_bits(source) -> Optional[int]:
    """256-bit difference hash. Re-encoded or resized copies of one image stay within a few bits."""
    from PIL import Image
    try:
        src = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
        with Image.open(src) as im:
            data = im.convert("L").resize((17, 16), Image.Resampling.BILINEAR).tobytes()
        bits = 0
        for y in range(16):
            row = data[y * 17:(y + 1) * 17]
            for x in range(16):
                bits = (bits << 1) | (1 if row[x] < row[x + 1] else 0)
        return bits
    except Exception:
        return None


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def extract_episode_number(md_stem: str) -> Optional[int]:
    m = re.match(r"^(?:STORY|EP(?:ISODE)?)[_\-\s]*0*(\d+)(?=[_\-\s]|$)", md_stem, re.IGNORECASE)
    return int(m.group(1)) if m else None


def build_ep_slug(md_stem: str) -> str:
    """Keep the entire episode slug, including non-Latin letters and marks."""
    import unicodedata
    match = re.fullmatch(r"STORY_([0-9]+)_(.+)", md_stem, re.I)
    if not match:
        raise ValueError(f"Invalid story name: {md_stem}")
    name = "".join(c if unicodedata.category(c)[0] in "LMN" else "_" for c in match[2])
    name = re.sub("_+", "_", name).strip("_")
    if not name:
        raise ValueError(f"Empty story slug: {md_stem}")
    return f"EP_{int(match[1]):02d}_{name}"


def extract_story_topic_name(md_path: Path) -> str:
    try:
        txt = md_path.read_text(encoding="utf-8-sig", errors="strict")
        m_name = re.search(r"\*\*Story\s+Name:?\*\*\s*:?\s*(.+)", txt, re.IGNORECASE)
        if m_name:
            return m_name.group(1).strip()
        m_banner = re.search(r"\*\*Top\s+Yellow\s+Banner\s+Text:?\*\*\s*:?\s*(.+)", txt, re.IGNORECASE)
        if m_banner:
            return m_banner.group(1).strip()
    except Exception:
        pass
    ep_num = extract_episode_number(md_path.stem)
    if ep_num and ep_num in EPISODE_TOPIC_REGISTRY:
        return f"{EPISODE_TOPIC_REGISTRY[ep_num][0]} ({EPISODE_TOPIC_REGISTRY[ep_num][1]})"
    return md_path.stem


def load_config(config_path: str = "config.json") -> Dict:
    default_cfg = {
        "brave_executable_path": "C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe",
        "brave_chatgpt_profile_dir": "./brave_profiles/chatgpt_profile",
        "chatgpt_url": "https://chatgpt.com/",
        "remote_debugging_port": 9222,
        "generation_timeout_sec": 300,
        "composer_wait_sec": 900,
    }
    if os.path.exists(config_path):
        try:
            data = json.loads(Path(config_path).read_text(encoding="utf-8-sig", errors="strict"))
            return {**default_cfg, **data}
        except Exception as exc:
            raise ValueError(f"Invalid config.json: {exc}") from exc
    return default_cfg


def resolve_brave_executable(configured_path: str) -> Optional[str]:
    candidates = [
        configured_path,
        os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return str(Path(c).resolve())
    return None


_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b", re.I)
_CLOCK_RE = re.compile(r"\b(?:at|after|until|by)\s+(\d{1,2}):(\d{2})\s*([ap]\.?\s?m\.?)?", re.I)


def parse_wait_seconds(text: str) -> int:
    """'resets in 1 hour 5 minutes' -> 3900, 'try again after 4:30 PM' -> seconds until then, else 0."""
    best = 0.0
    for line in (text or "").splitlines() or [""]:
        total = 0.0
        for n, unit in _DURATION_RE.findall(line):
            u = unit.lower()
            total += float(n) * (3600 if u.startswith("h") else 60 if u.startswith("m") else 1)
        if not total and re.search(r"\b(?:an|one) hour\b", line, re.I):
            total = 3600
        if not total and re.search(r"\b(?:a|one) minute\b", line, re.I):
            total = 60
        m = _CLOCK_RE.search(line)
        if m:
            hh, mm, ampm = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower().replace(".", "").replace(" ", "")
            if ampm == "pm" and hh < 12:
                hh += 12
            if ampm == "am" and hh == 12:
                hh = 0
            if hh < 24 and mm < 60:
                now = datetime.now()
                target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if target <= now:
                    target += timedelta(days=1)
                total = max(total, (target - now).total_seconds())
        best = max(best, total)
    return int(best)


class Cooldown:
    """One cooldown shared by both tabs. A rate limit seen on either tab pauses new prompts on both."""

    def __init__(self) -> None:
        self.until = 0.0
        self.resumed = asyncio.Event()
        self.resumed.set()

    def remaining(self) -> float:
        return max(0.0, self.until - time.monotonic())

    def mark(self, text: str, who: str) -> float:
        secs = parse_wait_seconds(text)
        delay = min(COOLDOWN_MAX_SEC, max(COOLDOWN_MIN_SEC, secs + COOLDOWN_MARGIN_SEC)) if secs else COOLDOWN_DEFAULT_SEC
        new_until = time.monotonic() + delay
        if new_until > self.until + 5:
            self.until = new_until
            line = next((ln for ln in (text or "").splitlines() if RATE_LIMIT_RE.search(ln)), text or "")
            resume = (datetime.now() + timedelta(seconds=delay)).strftime("%H:%M:%S")
            log(f"  ⏳ [{who}] Rate limit: \"{snippet(line)}\" — shared cooldown {fmt_secs(delay)} (both tabs resume ≈ {resume})")
        return delay

    async def wait(self, who: str) -> None:
        await self.resumed.wait()
        if self.remaining() <= 0:
            return
        log(f"  ⏳ [{who}] Waiting for shared cooldown ({fmt_secs(self.remaining())} left)")
        last_note = time.monotonic()
        while self.remaining() > 0:
            await self.resumed.wait()
            await asyncio.sleep(min(1.0, self.remaining()))
            if self.remaining() > 0 and time.monotonic() - last_note >= 300:
                log(f"  ⏳ [{who}] Still cooling down — {fmt_secs(self.remaining())} left")
                last_note = time.monotonic()


_UI_WORDS_RE = re.compile(r"^(?:(?:edit message|edit|copy|share|you said:?|chatgpt said:?)\s*)+", re.I)


def snippet(text: str, limit: int = 160) -> str:
    """Last part of a reply for the log, without leading button labels such as 'Edit'/'Copy'."""
    s = _UI_WORDS_RE.sub("", (text or "").strip())
    return s if len(s) <= limit else "…" + s[-limit:]


def endpoint_id(port):
    """Only accept a real browser debugger on this exact loopback port."""
    if not 1 <= port <= 65535:
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as resp:
            url = urlsplit(json.load(resp)["webSocketDebuggerUrl"])
        if (url.scheme == "ws" and url.hostname in ("127.0.0.1", "localhost", "::1")
                and url.port == port and url.path.startswith("/devtools/browser/")):
            return url.path
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return None


def port_available(port):
    try:
        with socket.socket() as sock:
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def launch_brave_detached(brave_exe: str, port: int, profile_dir: Path, url: str) -> None:
    args = [
        brave_exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--disable-backgrounding-occluded-windows",
        "--no-first-run",
        "--no-default-browser-check",
        url,
    ]
    kwargs: Dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        # Detached: Ctrl+C in PowerShell can never reach (and close) Brave.
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(args, **kwargs)


HOME = "https://chatgpt.com/"
RULE = "STRICT OUTPUT RULE: Generate ONLY ONE single 9:16 vertical image (1 image total, no second variation, no split-panel or collage)."
SECTION = re.compile(r"^[ \t]*#{1,6}[ \t]*SECTION[ \t]+([A-Z])\b.*$", re.I | re.M)
ROW = re.compile(r"^[ \t]*[-*][ \t]+\*\*(IMG-([0-9]+)\b[^*\n]*|REUSE\b[^*\n]*)\*\*", re.M | re.I)
REUSE = re.compile(r"\bREUSE\b[ \t·:—→-]*IMG-[0-9]+\b", re.I)
REUSE_TARGET = re.compile(r"\bREUSE\b[ \t·:—→-]*IMG-([0-9]+)\b", re.I)


def discover(base, selector):
    wanted = set()
    for part in selector.split(","):
        m = re.fullmatch(r"\s*([0-9]+)(?:\s*-\s*([0-9]+))?\s*", part)
        if not m:
            raise ValueError("Use 43, 41-45 or 41,43,45")
        a, b = int(m[1]), int(m[2] or m[1])
        if not 1 <= a <= b:
            raise ValueError(f"Invalid range {part}")
        wanted.update(range(a, b + 1))
    matches = {n: [] for n in sorted(wanted)}
    for folder in (base, base / "productions"):
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            m = re.fullmatch(r"STORY_([0-9]+)_.+\.md", f.name, re.I)
            if m and int(m[1]) in matches and f.is_file():
                matches[int(m[1])].append(f)
    errors = []
    for n, files in matches.items():
        if len(files) != 1:
            errors.append(f"EP {n}: " + ("DUPLICATES " + " | ".join(map(str, sorted(files))) if files else "missing"))
    if errors:
        raise ValueError("Batch stopped before browser startup. Keep one file per episode.\n" + "\n".join(errors))
    return [files[0] for files in matches.values()]


def parse(path, *, dry_run=False, details=None):
    # Universal newline reading represents Windows CRLF as a single editor newline.
    # details (optional dict) receives the raw rows for reference planning; parsing rules are unchanged.
    text = path.read_text(encoding="utf-8-sig")
    found = [] if details is None else details.setdefault("rows", [])
    if details is not None:
        details["text"] = text
    heads = list(SECTION.finditer(text))
    names = [h[1].upper() for h in heads]
    if names.count("B") != 1 or names.count("C") != 1 or names.index("C") != names.index("B") + 1:
        raise ValueError(f"{path.name}: expected unique consecutive SECTION B and SECTION C")
    body = text[heads[names.index("B")].end():heads[names.index("C")].start()]
    rows = list(ROW.finditer(body))
    starts = re.findall(r"^[ \t]*(?:[-*+][ \t]*)?\*{0,2}(?:IMG-[0-9]|REUSE\b)", body, re.M | re.I)
    if len(starts) != len(rows):
        raise ValueError(f"{path.name}: malformed Section B image heading")
    items = {}
    last = 0
    for i, m in enumerate(rows):
        block = body[m.end():rows[i + 1].start() if i + 1 < len(rows) else len(body)]
        header = m[1] + " " + block.partition("`")[0].split("\n")[0]
        if not m[2]:
            if not REUSE.search(header) or ("`" in block and not REUSE.fullmatch(block.strip().strip("`").strip())):
                raise ValueError(f"{path.name}: malformed reuse header {header}")
            if dry_run:
                print("  SKIP", m[1])
            continue
        n = int(m[2])
        if n <= last:
            raise ValueError(f"{path.name}: duplicate or out-of-order IMG-{n:02}")
        last = n
        if REUSE.search(m[1]) or REUSE.fullmatch(block.partition("`")[0].strip(" :\t\n")):
            target = REUSE_TARGET.search(m[1]) or REUSE_TARGET.search(block.partition("`")[0])
            found.append(dict(n=n, header=m[1], reuse=int(target[1]) if target else None))
            if dry_run:
                print(f"  IMG-{n:02} SKIP REUSE")
            continue
        before, opening, rest = block.partition("`")
        prompt, closing, tail = rest.partition("`")
        if not opening or not closing or "`" in tail or tail.partition("\n")[0].strip() or not prompt.strip() or re.search(r"(?m)^\s*[-*]\s+\*\*", before):
            raise ValueError(f"{path.name}: IMG-{n:02} needs exactly one complete backtick prompt")
        if REUSE.fullmatch(prompt.strip()):
            found.append(dict(n=n, header=m[1], reuse=int(REUSE_TARGET.search(prompt)[1])))
            if dry_run:
                print(f"  IMG-{n:02} SKIP REUSE")
            continue
        items[n] = prompt
        found.append(dict(n=n, header=m[1], before=before, prompt=prompt, tail=tail))
        if dry_run:
            print(f"  IMG-{n:02} chars={len(prompt)} first60={prompt[:60]!r} last60={prompt[-60:]!r}")
    if 1 not in items:
        raise ValueError(f"{path.name}: missing IMG-01 master anchor")
    return items


# ── V11.18 permanent reference library ────────────────────────────────
REFERENCE_ASSETS = {
    "ghost_silent": "WO_GALI_GHOST_01_SILENT_WATCHER.png",
    "ghost_furious": "WO_GALI_GHOST_02_FURIOUS_ATTACK.png",
    "ghost_full_body": "WO_GALI_GHOST_03_FULL_BODY.png",
    "poster_98": "GPT RATING 9.8The Nun.jpeg",
    "poster_95": "GPT RATING 9.5 download.jpeg",
    "poster_download_1": "download (1).jpeg",
}
GHOST_ASSETS = ("ghost_silent", "ghost_furious", "ghost_full_body")
POSTER_ASSETS = ("poster_98", "poster_95", "poster_download_1")
ASSET_ROLE = {
    "ghost_silent": "SILENT GHOST FACE",
    "ghost_furious": "FURIOUS GHOST FACE",
    "ghost_full_body": "GHOST FULL BODY",
    "poster_98": "THUMBNAIL COMPOSITION (9.8 POSTER)",
    "poster_95": "THUMBNAIL COMPOSITION (9.5 POSTER)",
    "poster_download_1": "THUMBNAIL COMPOSITION (DOWNLOAD (1) POSTER)",
}
ASSET_USE = {
    "ghost_silent": "the approved WO GALI ghost's exact facial identity (face, eyes, forehead details, veins, "
                    "cheek marks, mouth, hair and supernatural features) in its silent, resting watching state",
    "ghost_furious": "the approved WO GALI ghost's exact facial identity in its approved furious attack expression",
    "ghost_full_body": "the approved WO GALI ghost's full-body proportions, garment, hair length, posture and silhouette",
    "poster_98": "thumbnail composition, framing, scale contrast and lighting only",
    "poster_95": "thumbnail composition, framing, scale contrast and lighting only",
    "poster_download_1": "thumbnail composition, framing, scale contrast and lighting only",
}
REFERENCE_MIN_SIDE = 64
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_TRAILER = b"\0\0\0\0IEND\xae\x42\x60\x82"


def reference_dir(base):
    reference_dir = (
        base
        / "The Nun"
        / "MASTER PROUMPT AND EXTREME_DARK_HORROR"
    )
    return reference_dir


def image_header(data):
    """Standard-library format and size check: ('PNG'|'JPEG', width, height) or a reason string."""
    if data.startswith(PNG_SIGNATURE):
        if len(data) < 33 or data[12:16] != b"IHDR":
            return "PNG header is damaged"
        if not data.endswith(PNG_TRAILER):
            return "PNG is incomplete (no IEND trailer)"
        return "PNG", int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data.startswith(b"\xff\xd8\xff"):
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                return "JPEG marker structure is damaged"
            marker = data[i + 1]
            if marker == 0xFF:
                i += 1
                continue
            if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            if marker in (0xD9, 0xDA):
                break
            length = int.from_bytes(data[i + 2:i + 4], "big")
            if length < 2:
                return "JPEG segment is damaged"
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                # Entropy-coded data byte-stuffs 0xFF, so FFD9 near the end can only be the end marker.
                if b"\xff\xd9" not in data[-1024:]:
                    return "JPEG is incomplete (no end marker)"
                return "JPEG", int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
            i += 2 + length
        return "JPEG has no frame header"
    return "not a PNG or JPEG file"


class AssetStatus:
    """Availability of one registered permanent reference image."""

    def __init__(self, key, name, path, ok, reason="", fmt="", width=0, height=0, size=0, stamp=None):
        self.key, self.name, self.path, self.ok, self.reason = key, name, path, ok, reason
        self.fmt, self.width, self.height, self.size, self.stamp = fmt, width, height, size, stamp

    def describe(self):
        if not self.ok:
            return self.reason
        return f"READY ({self.fmt} {self.width}x{self.height}, {self.size / 1024:.0f} KiB)"


class ReferenceLibrary:
    """Read-only access to the six registered permanent images. Never creates, renames or writes."""

    def __init__(self, base):
        self.base = Path(base)
        self.root = reference_dir(self.base)
        self.verified: Dict[str, AssetStatus] = {}
        self.dhashes: Dict[str, int] = {}

    def directory_problem(self):
        root = self.root
        if root.is_symlink() or root.is_junction():
            return f"Refusing redirected reference directory {root}"
        if root.is_dir():
            return ""
        parent = root.parent
        if parent.is_dir():
            nearby = sorted(p.name for p in parent.iterdir() if p.is_dir())
            where = f"Directories inside {parent}: " + (" | ".join(nearby) if nearby else "(none)")
        else:
            nearby = sorted(p.name for p in self.base.iterdir()
                            if p.is_dir() and re.search(r"nun|proum|prompt|horror", p.name, re.I))
            where = f"Missing {parent}. Similar directories in {self.base}: " + (" | ".join(nearby) if nearby else "(none)")
        return f"Permanent reference directory not found: {root}. {where}"

    def check(self, key, *, deep=False):
        name = REFERENCE_ASSETS[key]
        path = self.root / name
        problem = self.directory_problem()
        if problem:
            return AssetStatus(key, name, path, False, "MISSING DIRECTORY")
        try:
            entries = os.listdir(self.root)
        except OSError as exc:
            return AssetStatus(key, name, path, False, f"UNREADABLE DIRECTORY ({short_err(exc)})")
        if name not in entries:
            folded = [e for e in entries if e.casefold() == name.casefold()]
            stem = re.sub(r"[^a-z0-9]+", "", name.casefold().rsplit(".", 1)[0])
            similar = [e for e in entries if e not in folded and stem and
                       re.sub(r"[^a-z0-9]+", "", e.casefold().rsplit(".", 1)[0]) == stem]
            hint = (f" Found different capitalization: {folded[0]!r}." if folded else
                    f" Similar names: {' | '.join(map(repr, similar))}." if similar else "")
            return AssetStatus(key, name, path, False, "MISSING FILE." + hint)
        if path.is_symlink() or path.is_junction() or not path.is_file():
            return AssetStatus(key, name, path, False, "NOT A REGULAR FILE")
        try:
            stamp = fingerprint(path)
            data = path.read_bytes()
        except OSError as exc:
            return AssetStatus(key, name, path, False, f"UNREADABLE ({short_err(exc)})")
        head = image_header(data)
        if isinstance(head, str):
            return AssetStatus(key, name, path, False, f"INVALID IMAGE: {head}")
        fmt, width, height = head
        expected = "PNG" if name.lower().endswith(".png") else "JPEG"
        if fmt != expected:
            return AssetStatus(key, name, path, False, f"INVALID IMAGE: {fmt} data in a .{name.rsplit('.', 1)[1]} file")
        if min(width, height) < REFERENCE_MIN_SIDE:
            return AssetStatus(key, name, path, False, f"INVALID IMAGE: {width}x{height} is too small")
        if deep:
            from PIL import Image
            try:
                with Image.open(io.BytesIO(data)) as im:
                    if im.format != fmt:
                        raise ValueError(f"decoder reports {im.format}")
                    im.verify()
                with Image.open(io.BytesIO(data)) as im:
                    im.load()
                    if im.size != (width, height):
                        raise ValueError(f"decoded size {im.size} differs from header")
            except (ValueError, OSError, SyntaxError, EOFError, Image.DecompressionBombError) as exc:
                return AssetStatus(key, name, path, False, f"INVALID IMAGE: {short_err(exc)}")
            if fingerprint(path) != stamp:
                return AssetStatus(key, name, path, False, "CHANGED WHILE BEING VERIFIED")
        return AssetStatus(key, name, path, True, "", fmt, width, height, len(data), stamp)

    def verify(self, keys):
        """Deep-check the assets a run needs. Returns problems; caches verified assets and dHashes."""
        problems = []
        for key in keys:
            status = self.check(key, deep=True)
            if not status.ok:
                problems.append(f"{status.name}: {status.reason}")
                continue
            dh = dhash_bits(status.path)
            if dh is None:
                problems.append(f"{status.name}: cannot be hashed")
                continue
            self.verified[key], self.dhashes[key] = status, dh
        hashes = {}
        for key, status in self.verified.items():
            digest = hashlib.sha256(status.path.read_bytes()).hexdigest()
            if digest in hashes:
                problems.append(f"{status.name} is byte-identical to {REFERENCE_ASSETS[hashes[digest]]}")
            hashes[digest] = key
        return problems


# ── V11.18 deterministic reference planner ────────────────────────────
STORY_ROLE_ORDER = ("MAIN CHARACTER", "SUPPORTING CHARACTER", "CHARACTER", "EPISODE GHOST", "SILENT GHOST FACE",
                    "FURIOUS GHOST FACE", "GHOST FULL BODY", "ENVIRONMENT", "CONTINUITY", "EXPLICIT")
THUMB_ROLE_ORDER = ("THUMBNAIL COMPOSITION", "SILENT GHOST FACE", "FURIOUS GHOST FACE", "MAIN CHARACTER",
                    "SUPPORTING CHARACTER", "CHARACTER", "EPISODE GHOST", "ENVIRONMENT", "GHOST FULL BODY",
                    "CONTINUITY", "EXPLICIT")
TOKEN_ALIASES = {
    "ghost_silent": ("GHOST_SILENT", "SILENT_GHOST", "GHOST_01", "GHOST_1", "WO_GALI_GHOST_01", "SILENT_WATCHER",
                     "GHOST_01_SILENT_WATCHER", "GHOST_REFERENCE_01", "WO_GALI_GHOST_01_SILENT_WATCHER"),
    "ghost_furious": ("GHOST_FURIOUS", "FURIOUS_GHOST", "GHOST_02", "GHOST_2", "WO_GALI_GHOST_02", "FURIOUS_ATTACK",
                      "GHOST_02_FURIOUS_ATTACK", "GHOST_REFERENCE_02", "WO_GALI_GHOST_02_FURIOUS_ATTACK"),
    "ghost_full_body": ("GHOST_FULL_BODY", "FULL_BODY_GHOST", "GHOST_BODY", "GHOST_03", "GHOST_3", "WO_GALI_GHOST_03",
                        "FULL_BODY", "GHOST_03_FULL_BODY", "GHOST_REFERENCE_03", "WO_GALI_GHOST_03_FULL_BODY"),
    "poster_98": ("POSTER_98", "POSTER_9.8", "9.8_POSTER", "RATING_9.8", "GPT_RATING_9.8", "THUMBNAIL_REFERENCE_01",
                  "THUMBNAIL_01", "POSTER_01", "POSTER_1"),
    "poster_95": ("POSTER_95", "POSTER_9.5", "9.5_POSTER", "RATING_9.5", "GPT_RATING_9.5", "THUMBNAIL_REFERENCE_02",
                  "THUMBNAIL_02", "POSTER_02", "POSTER_2"),
    "poster_download_1": ("POSTER_DOWNLOAD_1", "DOWNLOAD_1", "DOWNLOAD_(1)", "POSTER_DOWNLOAD", "THIRD_POSTER",
                          "THUMBNAIL_REFERENCE_03", "THUMBNAIL_03", "POSTER_03", "POSTER_3"),
}
TOKEN_INDEX = {alias: key for key, aliases in TOKEN_ALIASES.items() for alias in aliases + (key.upper(),)}
IMG_TOKEN_RE = re.compile(r"IMG[\s_-]*0*([0-9]{1,3})", re.I)
REF_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?[ \t]*(?:REFS?|REFERENCES?|REFERENCE[ \t]+(?:PLAN|IMAGES|SET))[ \t]*(?:\*\*)?"
    r"[ \t]*[:=][ \t]*(?:\*\*)?(?P<body>.*?)[ \t]*(?:\*\*)?[ \t]*$", re.I)
REF_SEGMENT_RE = re.compile(r"^\s*(?:REFS?|REFERENCES?|REFERENCE\s+(?:PLAN|IMAGES|SET))\s*[:=]\s*(?P<body>.+?)\s*:?\s*$", re.I)
ANCHOR_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?[ \t]*(?:CHARACTER[ \t]+)?ANCHOR[ \t]*(?:\*\*)?[ \t]*[:=][ \t]*(?:\*\*)?[ \t]*"
    r"(?P<handle>[^=\n]+?)[ \t]*(?:=|->|→)[ \t]*IMG[ \t_-]*0*(?P<n>[0-9]{1,3})\b[ \t]*(?:\((?P<role>[^)\n]*)\))?[ \t.]*(?:\*\*)?[ \t]*$",
    re.I | re.M)
DESIGN_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?[ \t]*(?:THUMBNAIL[ \t]+)?DESIGN[ \t]+(?P<d>[A-Z])\b[ \t]*(?:\*\*)?[ \t]*"
    r"(?:=|:|->|→)[ \t]*(?:\*\*)?[ \t]*(?P<target>[^\n]+?)[ \t]*(?:\*\*)?[ \t]*$", re.M)
GHOST_ALIAS_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?[ \t]*WO[ \t_-]*GALI[ \t]+GHOST[ \t]+ALIAS(?:ES)?[ \t]*(?:\*\*)?[ \t]*[:=]"
    r"[ \t]*(?:\*\*)?(?P<aliases>[^\n]+?)[ \t]*(?:\*\*)?[ \t]*$", re.I | re.M)
REFERENCE_LABEL_RE = re.compile(r"\bREFERENCE[ \t]+IMAGE[ \t]+([0-9]{1,2})[ \t]*[:\-–—]")
DEFAULT_GHOST_RE = re.compile(
    r"\bWO[\s_-]*GALI(?:['’]s)?[\s_-]+(?:ghost|nun|spirit|entity|watcher|bhoot|chudail|demon|apparition)\b", re.I)
PERSON_CUE_RE = re.compile(
    r"\b(?:[0-9]{1,3}[- ]year[- ]old|years? old|aged [0-9]{1,3}|in (?:his|her|their) (?:early |mid |mid-|late )?"
    r"(?:teens|twenties|thirties|forties|fifties|sixties|seventies|eighties|nineties)|"
    r"(?:about|around) [0-9]{1,3}(?![0-9.]|\s*(?:%|percent|per cent|to\s+[0-9]|px|pixels|degrees|seconds|secs?|minutes|"
    r"mins?|meters?|metres?|feet|foot|cm|mm|km|inches|frames?|fps))\b|"
    r"man|men|woman|women|boy|girl|child|children|kid|baby|toddler|teen|teenager|lady|gentleman|person|humanoid|"
    r"ghost|spirit|entity|demon|creature|witch|nun|priest|monk|bride|groom|soldier|commander|guard|mother|father|"
    r"son|daughter|wife|husband|brother|sister|grandmother|grandfather|forefather|ancestor|corpse|chudail|churel|"
    r"bhoot|daayan|apparition|phantom|spectre|specter)\b", re.I)
GHOST_CUE_RE = re.compile(
    r"\b(?:ghost|ghostly|spirit|entity|demon|creature|witch|chudail|churel|bhoot|daayan|apparition|phantom|"
    r"spectre|specter|humanoid|corpse|undead|inhuman)\b", re.I)
INTRO_RE = re.compile(
    r"(?P<pre>\b[\w'’-]+[ \t]+)?(?P<handle>\b[Tt]he[ \t]+(?:[a-z][a-z'’-]*[ \t]+){0,2}[a-z][a-z'’-]*|"
    r"(?<![\w'’-])[A-Z][a-z]{1,19}(?:[ \t][A-Z][a-z]{1,19})?)[ \t]*,[ \t]+(?=(?P<desc>(?:an?|the same)[ \t]+[^.;:!?]{3,400}))")
ROLE_STOP = set("""frame camera shot light lamp lamps bulb window windows door doors wall walls floor ceiling seat seats
left right top bottom foreground background middle center centre edge side end corner sky road room scene image
picture glass mirror screen phone car bus train rail rails platform street lane house building stairs stair stairwell
landing gap crack pane strap straps ring pole poles water pond river tree trees field fields table bed chair night
moon mist fog smoke shadow shadows reflection body face hand hands head eyes eye arm arms leg legs foot feet back
banner title text poster thumbnail palette style color colour viewer audience lens flat apartment home hallway
corridor kitchen bathroom balcony roof terrace courtyard garden temple station carriage cabin ward hospital school shop
market village forest jungle bridge well stepwell tank lake ventilator transom hasp padlock key torch fire stone
counter ticket photograph photo bars bar trunk windshield bedroom kitchen cell lantern lalten speaker parcel selfie
mirror wheel tyre tire sedan van truck rickshaw boat mandap canopy altar stage""".split())
NAME_STOP = set("""Inside Outside Behind Beside Below Above Beyond Nearby Here There Then Now Suddenly Meanwhile Later
Foreground Background Left Right Camera Setting Scene Ghost Main Light Palette Style Far Close Next Across Downstairs
Upstairs Overhead Underneath Opposite Middle Front Back Top Bottom Center Centre Tonight Today Again Still Only Even
Just Over Under Through Beneath Around Before After During Within Without Along Against Toward Towards Into Onto Upon
Near Up Down Off Out Instead Finally First Second Third Last Hindi English Extreme Medium Wide Low High Static Tight
Sudden Exterior Interior Night Morning Evening Hook Final Baked Premium Lettering Warning Text Title Banner Local
Single Deep Soft Dark Bright Faint Faintly Slowly Quickly Silently Closer Moments Seconds Hours Beat Clip Frame Shot
Line Thumbnail Poster Reference Image Story Episode Overall Mood Tone Action Pose""".split())
GENERIC_PERSON = {"man", "woman", "boy", "girl", "child", "person", "lady", "figure", "ghost", "spirit", "creature",
                  "humanoid", "gentleman", "kid", "baby"}
DISTANCE_RE = re.compile(
    r"\b(?:far away|far off|in the distance|distant|background|silhouettes?|silhouetted|tiny|reflected|reflection|"
    r"faint(?:ly)?|blurred|out of focus|soft[- ]focus|through the (?:window|windows|glass|gap|crack|pane))\b", re.I)
PART_OF_RE = re.compile(
    r"\b(?:hand|hands|fingers|finger|fist|feet|foot|eye|eyes|cheek|lips|mouth|ear|ears|arm|arms|sleeve|shoulder|"
    r"shoulders|back|knuckle|knuckles|shadow|reflection|silhouette|palm|wrist|nails?)\s+of\s*$", re.I)
DISTANCE_LEAD_RE = re.compile(
    r"^\W*(?:far away|far off|in the (?:far |deep |soft-focus |blurred )?(?:distance|background)|(?:far |deep )?background\b|"
    r"through the (?:window|windows|glass|gap|crack|pane)|faintly|reflected|silhouetted|out of focus|in soft focus)", re.I)
OWNER_OF_RE = re.compile(
    r"\b(?:wife|husband|mother|father|son|daughter|brother|sister|friend|family|home|house|flat|room|bedroom|seat|bed|"
    r"car|grave|photo|photograph|portrait|voice|name|call|message|memory|dream|door|shop|office|desk)\s+of\s+$", re.I)
BODY_PART_DESC_RE = re.compile(
    r"\b(?:ghost|woman|man|girl|boy|child|spirit|entity|creature|corpse)(?:['’]s)?\s+(?:face|hand|hands|fingers|eye|eyes|"
    r"arm|arms|leg|legs|foot|feet|head|skull|mouth|lips|hair|body|torso|shadow|silhouette|reflection)\b", re.I)
RELATION_RE = re.compile(
    r"^\s*(?:wife|husband|mother|father|son|daughter|brother|sister|friend|family|home|house|room|bedroom|seat|bed|"
    r"car|grave|photo|photograph|portrait|voice|name|call|message|text|memory|dream)\b", re.I)
NEGATION_BEFORE_RE = re.compile(
    r"\b(?:no|not|never|without|instead of|except|absence of|no sign of|no trace of|remember\w*|recall\w*|"
    r"memory of|memories of|thinks? of|thinking of|dream\w* (?:of|about)|imagin\w*)\s+"
    # The negation must govern the mention itself: it never crosses a clause word or a perception verb
    # ("Riya does not breathe as the ghost leans closer", "No one sees the ghost" keep the ghost).
    r"(?:(?!(?:as|while|when|but|and|that|which|who|because|how|sees?|seen|saw|seeing|notic\w*|hears?|heard|"
    r"realiz\w*|feels?|felt|knows?|knew|spots?|spotted|watch\w*|looks?|breath\w*)\b)[\w'’-]+\s+){0,4}$", re.I)
NEGATION_AFTER_RE = re.compile(
    r"^\W{0,3}(?:[\w'’-]+\s+){0,2}?(?:is|stays|remains|has|have|was)?\s*(?:absent|gone|missing|vanished|disappeared|"
    r"nowhere|not (?:visible|there|present|shown|in (?:the )?(?:frame|scene|shot|image|room))|"
    r"(?:does not|doesn't|never|did not|didn't) (?:appear|enter)|stays out of (?:the )?frame)\b", re.I)
CUE_NEGATION_RE = re.compile(r"\b(?:no|not|never|without|nor|stops?|stopped)\s+(?:[\w'’-]+\s+){0,1}$", re.I)
PREPOSITIONS = set("""behind beside near with to from at of for above below under over past toward towards around like
by into onto upon across beyond inside outside within through against between among""".split())
FULL_BODY_RE = re.compile(
    r"\b(?:full[- ]body|full[- ]length|full figure|head[- ]to[- ](?:toe|foot)|entire body|whole body|full height|"
    r"long shot|wide shot|extreme wide|establishing shot|silhouette\w*|stand(?:s|ing)|walk(?:s|ing)|float(?:s|ing)|"
    r"glid(?:es|ing)|crawl(?:s|ing)|approach(?:es|ing)|step(?:s|ping)|hover(?:s|ing)|levitat\w+)\b", re.I)
FACE_ONLY_RE = re.compile(
    r"\b(?:close-?up|closeup|extreme close|face fills|fills the frame|eyes fill|only (?:her|his|its|the) (?:face|eyes)|macro)\b",
    re.I)
FACE_HIDDEN_RE = re.compile(
    r"\b(?:(?:seen|viewed|shown|drawn) from behind|(?:her|his|its) back (?:is )?(?:turned )?to(?:ward)? (?:the )?camera|"
    r"back to (?:the )?camera|faceless|face (?:is )?(?:hidden|covered|obscured)|"
    r"hair (?:hiding|covering|hides|covers) (?:her|his|its) face|silhouette\w*|"
    r"(?:does not|doesn't|never) show (?:her|his|its) face)\b", re.I)
CAMERA_RE = re.compile(r"^(?:Camera|Shot|Framing)\s*:|\b(?:shot|close-?up|pov|wide angle|framing)\b", re.I)
SETTING_LABEL_RE = re.compile(r"^(?:Setting|Scene|Location|Local anchors|Locale|Place)\s*:", re.I)
LABEL_RE = re.compile(r"^[A-Z][A-Za-z0-9 .'’\-]{1,40}:\s")
BOILER_RE = re.compile(
    r"^(?:STRICT OUTPUT RULE|Style\b|Palette\b|Keep (?:every|both|all|the)\b|Single light source|Light(?:ing)?\s*:|"
    r"No\b|V6\.1|Top banner|Banner|Warning\s*:|All lettering|Lettering|Text baked|Colou?r|Mood\s*:|Deep shadows|"
    r"All human characters|Flat 2D|(?:Locked )?palette|Number plates|Any sign)", re.I)
LOCK_SENTENCE_RE = re.compile(
    r"^(?:(?:Setting|Scene|Location|Local anchors)\s*:|(?:The|Her|His|Its|Their)\s+[\w'’ -]{1,40}?\s+(?:is|are)\s+(?:an?|the)\b|"
    r"[A-Z][a-z]+,\s+an?\b)")
INTRO_COPULA_RE = re.compile(
    r"(?P<pre>)(?P<handle>\b[Tt]he[ \t]+(?:[a-z][a-z'’-]*[ \t]+){0,2}[a-z][a-z'’-]*)[ \t]+is[ \t]+"
    r"(?=(?P<desc>an?[ \t]+[^.;:!?]{3,400}))")
WORD_RE = re.compile(r"[a-z0-9#]+(?:['’-][a-z0-9]+)*", re.I)
SAME_RE = re.compile(r"\bthe same\s+((?:[a-z][a-z'’-]*\s+){2,5}[a-z][a-z'’-]*)", re.I)
SAME_SKIP_RE = re.compile(
    r"\b(?:framing|frame|angle|composition|camera|shot|pose|position|spot|place|time|moment|way|direction|height|"
    r"distance|lighting|light|colou?r|palette|style|side|size|speed|rhythm|line)\b", re.I)
STOPWORDS = set("a an the of in on at to with and or but as by from his her its their this that same".split())
SHINGLE = 8
PERSON_PASSAGE_MIN = 9
SETTING_PASSAGE_MIN = 12


class PlanRef:
    """One planned attachment: an episode image number or a permanent registry key."""

    def __init__(self, image=None, asset="", explicit=False):
        self.image, self.asset, self.explicit = image, asset, explicit
        self.roles: List[str] = []
        self.uses: List[str] = []
        self.pairs: List[Tuple[str, str]] = []
        self.evidence: List[str] = []

    @property
    def key(self):
        return f"IMG-{self.image:02d}" if self.image is not None else self.asset

    @property
    def source(self):
        if self.image is not None:
            return "CURRENT EPISODE"
        return "PERMANENT GHOST LIBRARY" if self.asset in GHOST_ASSETS else "PERMANENT THUMBNAIL LIBRARY"

    def add(self, role, use, evidence=""):
        if role not in self.roles:
            self.roles.append(role)
            self.pairs.append((role, use))
        if use and use not in self.uses:
            self.uses.append(use)
        if evidence and evidence not in self.evidence:
            self.evidence.append(evidence)
        return self

    def order(self, rank):
        """Most important role first, so the instruction for this attachment reads in priority order."""
        pairs = sorted(self.pairs, key=lambda pair: rank(pair[0]))
        self.roles = [r for r, _ in pairs]
        self.uses = list(dict.fromkeys(u for _, u in pairs if u))


class RefPlan:
    def __init__(self, n, thumbnail):
        self.n, self.thumbnail = n, thumbnail
        self.refs: List[PlanRef] = []
        self.origin = "AUTO"
        self.blocked: List[str] = []
        self.notes: List[str] = []
        self.numbered = False
        self.label_targets = None
        self.cycle: List[int] = []

    @property
    def deps(self):
        return sorted({r.image for r in self.refs if r.image is not None})

    @property
    def assets(self):
        return [r.asset for r in self.refs if r.asset]

    def find(self, image=None, asset=""):
        return next((r for r in self.refs if r.image == image and r.asset == asset), None)

    def add(self, image=None, asset="", *, role, use, evidence="", explicit=False):
        ref = self.find(image, asset)
        if ref is None:
            ref = PlanRef(image, asset, explicit)
            self.refs.append(ref)
        return ref.add(role, use, evidence)


def _norm_token(text):
    return re.sub(r"[\s_-]+", "_", text.strip().strip("*`'\"“”.").strip().upper())


def resolve_token(token):
    """('image', n) | ('asset', key) | ('none', None) | ('error', reason) for one directive token."""
    raw = token.strip().strip("*`'\"“”").strip()
    if not raw:
        return "error", "empty reference token"
    for key, name in REFERENCE_ASSETS.items():
        if raw.casefold() == name.casefold():
            return "asset", key
    m = IMG_TOKEN_RE.fullmatch(raw)
    if m:
        return "image", int(m[1])
    norm = _norm_token(raw)
    if norm in ("NONE", "NO_REFERENCES", "NO_REFERENCE", "ZERO"):
        return "none", None
    if norm in TOKEN_INDEX:
        return "asset", TOKEN_INDEX[norm]
    return "error", f"unknown reference token {raw!r}"


def split_tokens(body):
    """Split a REF directive. Registered filenames may contain spaces and parentheses."""
    found = []
    text = body
    for key, name in REFERENCE_ASSETS.items():
        pattern = re.compile(re.escape(name), re.I)
        if pattern.search(text):
            found.append((text.lower().find(name.lower()), key))
            text = pattern.sub(f" @{key}@ ", text)
    tokens = []
    for part in re.split(r"[,;+|]|\s+and\s+", text):
        part = part.strip()
        if not part:
            continue
        role = ""
        # Optional role: "IMG-04 (nurse)", "IMG-04 = nurse", "IMG-04: nurse" or "IMG-04 - nurse".
        m = re.fullmatch(r"(?P<id>.+?)\s*(?:\((?P<a>[^)]*)\)|\s*[=:–—]\s*(?P<b>.+)|\s+-\s+(?P<c>.+))\s*", part)
        if m and not re.fullmatch(r"@\w+@", part):
            part, role = m["id"].strip(), (m["a"] or m["b"] or m["c"] or "").strip()
        asset = re.fullmatch(r"@(\w+)@", part.strip())
        tokens.append((REFERENCE_ASSETS[asset[1]] if asset else part, role))
    return tokens


def _sentences(text):
    spans, start = [], 0
    for m in re.finditer(r"(?<=[.;!?])\s+(?=[A-Z0-9\"'(“])", text):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    return [(a, b, text[a:b]) for a, b in spans if text[a:b].strip()]


def _negated(text, start, end):
    return bool(NEGATION_BEFORE_RE.search(text[max(0, start - 40):start]) or NEGATION_AFTER_RE.search(text[end:end + 50]))


def _cue(rx, text):
    """True when rx matches outside an immediate negation such as 'not attacking'."""
    return any(not CUE_NEGATION_RE.search(text[max(0, m.start() - 25):m.start()]) for m in rx.finditer(text))


def _phrase_re(phrase):
    words = [re.escape(w) for w in phrase.split()]
    return re.compile(r"(?<![\w'’-])" + r"\s+".join(words) + r"(?![\w'’-])", re.I)


class Character:
    def __init__(self, key, kind):
        self.key, self.kind = key, kind      # kind: 'name' or 'role'
        self.intros: List[Tuple[int, bool, str]] = []
        self.pattern = None
        self.ghost = False
        self.main = False
        self.seen = False
        self.override: Optional[Tuple[int, str]] = None

    @property
    def label(self):
        return self.key if self.kind == "name" else "the " + self.key

    def anchor(self, n, usable):
        if self.override and self.override[0] < n:
            return self.override[0], "configured ANCHOR line"
        earlier = [(m, strong, s) for m, strong, s in self.intros if m < n and m in usable]
        for m, strong, s in earlier:
            if strong:
                return m, f"first prominent description in IMG-{m:02d}"
        if earlier:
            m = earlier[0][0]
            return m, f"first description in IMG-{m:02d} (distant, partial or reflected)"
        return None, ""


class EpisodeText:
    """Deterministic text facts about one Section B. No visual understanding is claimed."""

    def __init__(self, items, rows, text, cfg):
        self.items = items
        self.rows = {r["n"]: r for r in rows if r.get("n") is not None and r.get("prompt") is not None}
        self.reuse = {r["n"]: r["reuse"] for r in rows if r.get("n") is not None and r.get("reuse")}
        self.text = text
        self.thumbs = {n for n in items if self.is_thumbnail(n)}
        self.story = [n for n in sorted(items) if n not in self.thumbs]
        outside = re.sub(r"`[^`]*`", " ", text)
        self.anchor_lines = [(m["handle"].strip(), int(m["n"]), (m["role"] or "").strip()) for m in ANCHOR_LINE_RE.finditer(outside)]
        self.design_lines = [(m["d"], m["target"].strip()) for m in DESIGN_LINE_RE.finditer(outside)]
        aliases = [a.strip(" .\"'“”") for m in GHOST_ALIAS_LINE_RE.finditer(outside) for a in m["aliases"].split(",")]
        aliases += [str(a) for a in cfg.get("wo_gali_ghost_aliases", [])]
        self.ghost_res = [DEFAULT_GHOST_RE] + [_phrase_re(a) for a in aliases if a.strip()]
        self.design_map = {str(k).strip().upper(): str(v) for k, v in cfg.get("thumbnail_design_map", {}).items()}
        for letter, target in self.design_lines:
            self.design_map[letter.upper()] = target
        self.sentences = {n: _sentences(items[n]) for n in items}
        self.characters = self._learn_characters()
        self._index_shingles()

    def header(self, n):
        return self.rows.get(n, {}).get("header", "")

    def is_thumbnail(self, n):
        # The bold header decides; a prompt counts only when it opens as a thumbnail poster.
        opening = self.items[n].replace(RULE, "")[:400]
        return bool(re.search(r"\bthumbnail\b", self.header(n), re.I) or
                    re.search(r"\bthumbnail\s+(?:poster|archetype)\b|\bposter\s+thumbnail\b", opening, re.I))

    # ── characters ──────────────────────────────────────────────────
    def _learn_characters(self):
        chars: Dict[str, Character] = {}
        for n in sorted(self.items):
            for a, b, sentence in self.sentences[n]:
                for m in list(INTRO_RE.finditer(sentence)) + list(INTRO_COPULA_RE.finditer(sentence)):
                    handle, desc, pre = m["handle"], m["desc"], (m["pre"] or "")
                    # The person word must head the description, before any clause or prepositional phrase.
                    head = re.split(r"\b(?:with|where|that|which|who|whose|on|at|of|from|under|behind|beside|near|"
                                    r"inside|outside|holding|wearing)\b", " ".join(desc.split()[:9]), maxsplit=1)[0]
                    if not PERSON_CUE_RE.search(head) or BODY_PART_DESC_RE.search(" ".join(desc.split()[:8])):
                        continue
                    # A fronted phrase ("Behind Riya, a ghostly woman rises ...") describes someone else;
                    # mid-sentence ("... behind the son, a Nepali man about 30 ...") it is an appositive.
                    lead = sentence[:m.start("pre")].strip() if pre else ""
                    if pre.strip().lower() in PREPOSITIONS - {"of"} and (not lead or lead.endswith(":")):
                        continue
                    if handle[:4].lower() == "the ":
                        key, kind = re.sub(r"^same\s+", "", " ".join(handle[4:].split()).lower()), "role"
                        if not key or key.split()[-1] in ROLE_STOP:
                            continue
                    else:
                        key, kind = handle, "name"
                        if pre.strip().lower() in ("of", "the", "a", "an") or any(w in NAME_STOP for w in key.split()):
                            continue
                    char = chars.setdefault(key, Character(key, kind))
                    before = sentence[:m.start("handle")]
                    chunk = before.rsplit(",", 1)[-1]
                    strong = not (DISTANCE_LEAD_RE.search(sentence) or DISTANCE_RE.search(chunk) or PART_OF_RE.search(before))
                    if not char.intros and not char.seen and GHOST_CUE_RE.search(head):
                        char.ghost = True       # only the first description decides
                    char.seen = True
                    if n not in self.thumbs and n not in [i[0] for i in char.intros]:
                        char.intros.append((n, strong, " ".join(desc.split()[:9])))
        lasts = collections.Counter(c.key.split()[-1] for c in chars.values() if c.kind == "role")
        for char in chars.values():
            if char.kind == "name":
                char.pattern = re.compile(r"(?<![\w'’-])" + re.escape(char.key) + r"(?:['’]s)?(?![\w'’-])")
            else:
                words = char.key.split()
                if lasts[words[-1]] > 1 or (len(words) > 1 and words[-1] in GENERIC_PERSON):
                    # "the commander" must not also match "the drowned commander".
                    body = r"\s+".join(map(re.escape, words))
                else:
                    body = r"(?:(?!(?:the|and|or|of|a|an|with|to|in|on|at)\b)[a-z'’-]+\s+){0,3}?" + re.escape(words[-1])
                char.pattern = re.compile(r"\b[Tt]he\s+" + body + r"(?:['’]s)?(?![\w'’-])")
        for handle, n, role in self.anchor_lines:
            key = handle[4:].strip().lower() if handle.lower().startswith("the ") else handle
            char = chars.get(key) or chars.setdefault(key, Character(key, "name" if key[:1].isupper() else "role"))
            if char.pattern is None:
                char.pattern = re.compile(r"(?<![\w'’-])" + r"\s+".join(map(re.escape, handle.split())) + r"(?:['’]s)?(?![\w'’-])", re.I)
            char.override = (n, role)
            if re.search(r"\bmain\b", role, re.I):
                char.main = True
            if re.search(r"\bghost\b", role, re.I):
                char.ghost = True
        recurring = {k: c for k, c in chars.items()
                     if c.override or sum(1 for n in self.items if c.pattern.search(self.items[n])) >= 2}
        def heads(label_re):
            # Only a handle that opens the segment ("Ghost: the stranger, ...") names its subject.
            for n in sorted(self.thumbs):
                for label, segment in self.labeled(n):
                    if re.fullmatch(label_re, label, re.I):
                        for c in recurring.values():
                            if c.pattern.match(segment.lstrip()):
                                yield c
        for char in heads(r"main character"):
            if not char.ghost:
                char.main = True
        if not any(c.main for c in recurring.values()):
            humans = [c for c in recurring.values() if not c.ghost]
            if humans:
                max(humans, key=lambda c: (sum(1 for n in self.items if c.pattern.search(self.items[n])),
                                           -min([i[0] for i in c.intros] or [999]))).main = True
        for char in heads(r"ghost"):
            if not char.main:
                char.ghost = True
        return recurring

    def labeled(self, n):
        """(label, text) segments such as 'Main character: ...' and 'Ghost: ...'."""
        prompt = self.items[n]
        marks = [(m.start(), m.end(), m[1]) for m in re.finditer(
            r"(?:^|(?<=[.;]\s))([A-Z][A-Za-z0-9 .'’\-]{1,40}):\s", prompt)]
        return [(label.strip(), prompt[end:marks[i + 1][0] if i + 1 < len(marks) else len(prompt)])
                for i, (start, end, label) in enumerate(marks)]

    def mentions(self, n, char):
        """Visible presence: not negated, not only the owner of a place or relative ('the wife of Ken')."""
        prompt = self.items[n]
        setting = self.setting_spans(n, for_mentions=True)
        for m in char.pattern.finditer(prompt):
            if any(a <= m.start() < b for a, b in setting) or _negated(prompt, m.start(), m.end()):
                continue
            if OWNER_OF_RE.search(prompt[max(0, m.start() - 40):m.start()]):
                continue
            if m[0][-2:] in ("'s", "’s") and RELATION_RE.match(prompt[m.end():m.end() + 20]):
                continue
            return True
        return False

    def setting_spans(self, n, for_mentions=False):
        """Place descriptions: a Setting/Scene/Location label and the unlabelled sentences after it.
        For character presence a "Scene: close-up profile of the son ..." sentence is a shot of the son,
        so it is not hidden there, while its place words still vote for the environment."""
        spans, inside = [], False
        for a, b, s in self.sentences[n]:
            names_character = any(c.pattern.search(s) for c in self.characters.values())
            if SETTING_LABEL_RE.match(s):
                inside = not (for_mentions and s.lstrip().lower().startswith("scene") and names_character)
            elif LABEL_RE.match(s) or names_character or CAMERA_RE.search(s):
                inside = False
            if inside:
                spans.append((a, b))
        return spans

    # ── verbatim descriptor overlap ────────────────────────────────
    def _tokens(self, n):
        out = []
        for idx, (a, b, s) in enumerate(self.sentences[n]):
            norm = " ".join(s.split())
            # Format and policy lines repeat in nearly every prompt; descriptive locks are kept as evidence.
            if BOILER_RE.match(norm) or (self.sentence_df[norm] >= 0.75 * len(self.items) and
                                         not LOCK_SENTENCE_RE.match(norm)):
                continue
            for m in WORD_RE.finditer(s):
                out.append((m[0].lower(), idx, a + m.start()))
        return out

    def _index_shingles(self):
        self.sentence_df = collections.Counter()
        for n in self.items:
            self.sentence_df.update({" ".join(s.split()) for _, _, s in self.sentences[n]})
        self.tokens = {n: self._tokens(n) for n in self.items}
        self.shingles: Dict[int, List[Tuple[int, tuple]]] = {}
        df = collections.Counter()
        holders: Dict[tuple, List[int]] = collections.defaultdict(list)
        for n in sorted(self.items):
            toks, seen, rows = self.tokens[n], set(), []
            for i in range(len(toks) - SHINGLE + 1):
                window = toks[i:i + SHINGLE]
                if window[0][1] != window[-1][1]:
                    continue
                sh = tuple(t[0] for t in window)
                rows.append((i, sh))
                if sh not in seen:
                    seen.add(sh)
                    df[sh] += 1
                    if n not in self.thumbs:
                        holders[sh].append(n)
            self.shingles[n] = rows
        # Boilerplate sentences are excluded above; a character lock repeated in every prompt is still evidence.
        self.holders = dict(holders)

    def passages(self, n):
        """Shared verbatim passages: (source image, first token, last token, words, sentence index)."""
        out, current = [], None
        for i, sh in self.shingles[n]:
            source = next((m for m in self.holders.get(sh, []) if m < n), None)
            if current and source == current[0] and i <= current[2] + 1 and \
                    self.tokens[n][i][1] == self.tokens[n][current[1]][1]:
                current[2] = i
                continue
            if current:
                out.append(current)
            current = [source, i, i] if source is not None else None
        if current:
            out.append(current)
        return [(m, a, b + SHINGLE - 1, b - a + SHINGLE, self.tokens[n][a][1]) for m, a, b in out]

    def holders_of(self, n, a, b):
        sh = tuple(t[0] for t in self.tokens[n][a:a + SHINGLE])
        return [m for m in self.holders.get(sh, []) if m < n]

    def sentence_strength(self, m, words):
        prompt = self.items[m]
        low = " ".join(t[0] for t in self.tokens[m])
        idx = low.find(" ".join(words[:SHINGLE]))
        if idx < 0:
            return True
        pos = len(low[:idx].split())
        if pos >= len(self.tokens[m]):
            return True
        tok = self.tokens[m][pos]
        a, b, s = self.sentences[m][tok[1]]
        return not DISTANCE_RE.search(prompt[a:tok[2]])

    def ghost_mentions(self, n):
        prompt, found = self.items[n], []
        for rx in self.ghost_res:
            for m in rx.finditer(prompt):
                if not _negated(prompt, m.start(), m.end()):
                    found.append((m.start(), m[0]))
        return sorted(found)


CHARACTER_USE = {
    "MAIN CHARACTER": "the exact established facial identity, hairstyle, clothing, accessories, body proportions and "
                      "footwear of the main character ({who})",
    "SUPPORTING CHARACTER": "the established facial identity, hairstyle and costume of the supporting character ({who})",
    "CHARACTER": "the established facial identity and costume of {who}",
    "EPISODE GHOST": "the established face, body and costume of this episode's ghost ({who})",
}
ENVIRONMENT_USE = "the established environment and spatial continuity: architecture, doors, windows, furniture and vehicles"
POSTER_PHRASES = (
    ("poster_98", re.compile(r"\b9\.8\b(?:[^.\n]{0,40}\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b)|"
                             r"\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b[^.\n]{0,40}\b9\.8\b", re.I)),
    ("poster_95", re.compile(r"\b9\.5\b(?:[^.\n]{0,40}\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b)|"
                             r"\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b[^.\n]{0,40}\b9\.5\b", re.I)),
    ("poster_download_1", re.compile(r"\bdownload\s*\(1\)|\bthird\s+(?:approved\s+)?(?:poster|thumbnail reference|"
                                     r"composition reference|reference poster)\b", re.I)),
)


def _role_order(plan):
    order = THUMB_ROLE_ORDER if plan.thumbnail else STORY_ROLE_ORDER

    def rank(role):
        return next((i for i, r in enumerate(order) if role.startswith(r)), len(order))
    return rank


def _poster_requests(text):
    keys = []
    for key, name in REFERENCE_ASSETS.items():
        if key in POSTER_ASSETS and name.casefold() in text.casefold():
            keys.append(key)
    for key, rx in POSTER_PHRASES:
        if key not in keys and rx.search(text):
            keys.append(key)
    return keys


def _directive(ep, n):
    """Explicit per-item REF directive from the bold header or the lines right after the prompt."""
    row = ep.rows.get(n, {})
    bodies = []
    header = (row.get("header", "") + " " + row.get("before", "").split("\n")[0])
    for segment in re.split(r"[|·]", header):
        m = REF_SEGMENT_RE.match(segment.strip().rstrip("*").strip())
        if m:
            bodies.append(m["body"])
    for line in row.get("tail", "").split("\n")[1:]:
        if not line.strip():
            break
        m = REF_LINE_RE.match(line)
        if m:
            bodies.append(m["body"])
    return bodies


def _numbered_labels(prompt):
    marks = list(REFERENCE_LABEL_RE.finditer(prompt))
    return [(int(m[1]), prompt[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(prompt)])
            for i, m in enumerate(marks)]


def _label_target(text):
    found = []
    head = re.split(r"(?<=[.;])\s", text.strip(), maxsplit=1)[0]
    for key, name in REFERENCE_ASSETS.items():
        if name.casefold() in head.casefold():
            found.append(("asset", key))
    for m in IMG_TOKEN_RE.finditer(head):
        found.append(("image", int(m[1])))
    for m in re.finditer(r"\b[A-Z][A-Z0-9_.()-]{4,}\b", head):
        kind, value = resolve_token(m[0])
        if kind == "asset":
            found.append((kind, value))
    if not found:
        if re.search(r"\bsilent\b|\bwatcher\b|\bresting\b", head, re.I) and re.search(r"\bghost\b", head, re.I):
            found.append(("asset", "ghost_silent"))
        if re.search(r"\bfurious\b|\battack", head, re.I) and re.search(r"\bghost\b", head, re.I):
            found.append(("asset", "ghost_furious"))
        if re.search(r"\bfull[- ]body\b", head, re.I) and re.search(r"\bghost\b", head, re.I):
            found.append(("asset", "ghost_full_body"))
        found += [("asset", k) for k in _poster_requests(head)]
    unique = list(dict.fromkeys(found))
    return unique[0] if len(unique) == 1 else None


MAJOR_SPLIT_RE = re.compile(r";|\b(?:while|whereas|but|as|when|until|before|after|because)\b", re.I)
PRONOUN_HEAD_RE = re.compile(r"^\W*(?:(?:then|and|also|again|suddenly|slowly|now|finally)\s+)*"
                             r"(?:she|her|hers|it|its|the ghost|the nun)\b", re.I)
GHOST_PART_RE = re.compile(
    r"\b(?:hand|hands|fingers|finger|fist|feet|foot|arm|arms|nails?|palm|wrist|shadow|reflection|silhouette|"
    r"sleeve|hem|hair)\s+of\s+(?:the\s+)?$", re.I)
# The face reference follows the face: expression words decide first, actions only when the face is not described.
FURIOUS_FACE_RE = re.compile(
    r"\b(?:furious\w*|fury|rage|raging|enraged|angry|anger|snarl\w*|shriek\w*|scream\w*|roar\w*|hiss\w*|"
    r"bared teeth|teeth bared|(?:jaws?|mouth) (?:gaping|wide open|open wide|opens? wide)|gaping mouth|ferocious\w*)\b", re.I)
CALM_FACE_RE = re.compile(
    r"\b(?:expressionless|emotionless|impassive|serene\w*|blank (?:face|stare|expression|eyes)|"
    r"(?:calm|neutral|still) (?:face|expression|stare|gaze))\b", re.I)
ATTACK_RE = re.compile(
    r"\b(?:attack\w*|lung(?:e|es|ing)|pounc\w+|charg(?:es|ing)(?: at| toward)?|grab(?:s|bing)|strik(?:es|ing)|"
    r"clawing|claws out|aggressive\w*|violent\w*|rush(?:es|ing) at)\b", re.I)


def _ghost_clauses(ep, text):
    """Text about the WO GALI ghost: its clause from the mention on, comma parts not headed by another character,
    and later clauses or sentences only when they start with a pronoun for the ghost."""
    out, taking = [], False
    for a, b, sentence in _sentences(text):
        taking = taking and bool(PRONOUN_HEAD_RE.match(sentence))
        for major in MAJOR_SPLIT_RE.split(sentence):
            if not major.strip():
                continue
            hit = next((m for rx in ep.ghost_res for m in rx.finditer(major)
                        if not _negated(major, m.start(), m.end())), None)
            if hit:
                taking, major = True, major[hit.start():]
            elif taking and not PRONOUN_HEAD_RE.match(major):
                taking = False
            if not taking:
                continue
            for part in re.split(r",", major):
                head = " ".join(part.split()[:4])
                if any(c.pattern.match(head) for c in ep.characters.values()):
                    continue          # "..., Riya screaming in terror" describes Riya, not the ghost
                out.append(part)
    return " ".join(out)


def _ghost_choice(ep, n):
    """([keys], evidence, problem) for the permanent WO GALI ghost; ([], '', '') when it is not in the scene."""
    mentions = ep.ghost_mentions(n)
    if not mentions:
        return [], "", ""
    prompt = ep.items[n]
    sents = ep.sentences[n]
    chunks, camera_text = [], []
    for i, (a, b, s) in enumerate(sents):
        if any(a <= pos < b for pos, _ in mentions):
            follow = sents[i + 1][2] if i + 1 < len(sents) and PRONOUN_HEAD_RE.match(sents[i + 1][2]) else ""
            chunks.append(s + (" " + follow if follow else ""))
        if CAMERA_RE.search(s):
            camera_text.append(s)
    for label, segment in ep.labeled(n):
        if re.fullmatch(r"ghost", label, re.I) and any(rx.search(segment) for rx in ep.ghost_res):
            chunks.append(segment)
    gtext = " ".join(_ghost_clauses(ep, chunk) for chunk in chunks)
    ctext = " ".join(camera_text)
    furious_face, calm_face = _cue(FURIOUS_FACE_RE, gtext), _cue(CALM_FACE_RE, gtext)
    # A hand or foot of the ghost shows no face; the full-body reference keeps skin and garment consistent.
    parts_only = all(GHOST_PART_RE.search(prompt[max(0, pos - 30):pos]) for pos, _ in mentions)
    hidden = parts_only or _cue(FACE_HIDDEN_RE, gtext)
    face_only = _cue(FACE_ONLY_RE, gtext) or (_cue(FACE_ONLY_RE, ctext) and not _cue(FULL_BODY_RE, gtext))
    body = (_cue(FULL_BODY_RE, gtext) or _cue(FULL_BODY_RE, ctext)) and not face_only
    if furious_face and calm_face and not hidden:
        return [], "", ("WO GALI ghost face is described both as furious and as calm; add REF: GHOST_SILENT "
                        "or REF: GHOST_FURIOUS to this item")
    if furious_face or calm_face:
        furious, basis = furious_face, "face described as furious" if furious_face else "face described as calm"
    else:
        furious = _cue(ATTACK_RE, gtext)
        basis = "attack action" if furious else "no attack or fury cue"
    keys = []
    if not hidden:
        keys.append("ghost_furious" if furious else "ghost_silent")
    if body or hidden:
        keys.append("ghost_full_body")
    why = (f"WO GALI ghost named ({mentions[0][1]!r}); expression={'furious' if furious else 'silent'} ({basis})"
           f"{'; face not visible' if hidden else ''}; body={'full' if body or hidden else 'not required'}")
    return keys, why, ""


def _add_asset(plan, key, evidence, explicit=False, role=""):
    plan.add(asset=key, role=role or ASSET_ROLE[key], use=ASSET_USE[key], evidence=evidence, explicit=explicit)


def _explicit(plan, ep, tokens, origin):
    plan.origin = origin
    plan.refs.clear()
    seen = set()
    for token, role in tokens:
        kind, value = resolve_token(token)
        if kind == "none":
            if len(tokens) > 1:
                plan.blocked.append("REF directive mixes NONE with other references")
            continue
        if kind == "error":
            plan.blocked.append(f"{value} in REF directive (use IMG-NN, a registry key such as GHOST_SILENT, or an exact filename)")
            continue
        ident = (kind, value)
        if ident in seen:
            plan.notes.append(f"duplicate reference {token!r} merged")
            continue
        seen.add(ident)
        if kind == "asset":
            _add_asset(plan, value, f"explicit {origin}", True, role.upper() if role else "")
            if role:
                plan.find(asset=value).uses[:] = [f"{role} ({ASSET_USE[value]})"]
        else:
            where = f"IMG-{value:02d} of this episode"
            if not role:
                use = f"continuity with {where}, as named by the blueprint"
            elif re.search(r"environment|location|setting|room|corridor|street|interior|exterior|place|background", role, re.I):
                use = f"the established {role} and its spatial continuity ({where})"
            else:
                use = f"the exact established appearance of {role} ({where})"
            ref = plan.add(image=value, role=role.upper() if role else "EXPLICIT CONTINUITY", use=use,
                           evidence=f"explicit {origin}", explicit=True)
            ref.explicit = True


def plan_item(ep, n):
    plan = RefPlan(n, n in ep.thumbs)
    prompt = ep.items[n]
    directives = _directive(ep, n)
    labels = _numbered_labels(prompt)
    if directives:
        tokens = [t for body in directives for t in split_tokens(body)]
        _explicit(plan, ep, tokens, "REF directive")
        if len(directives) > 1:
            plan.notes.append(f"{len(directives)} REF directives combined in order")
        if labels:
            # Both exist: the prompt's own numbering must describe the same attachments in the same order.
            plan.label_targets = [_label_target(text) for _, text in labels]
    elif labels:
        numbers = [k for k, _ in labels]
        if numbers != list(range(1, len(numbers) + 1)):
            plan.blocked.append(f"prompt REFERENCE IMAGE numbering {numbers} is not 1..{len(numbers)}")
        tokens = []
        for k, text in labels:
            target = _label_target(text)
            if target is None:
                plan.blocked.append(f"REFERENCE IMAGE {k} in the prompt does not name exactly one asset "
                                    "(add IMG-NN, a registry key or an exact filename)")
                continue
            tokens.append((f"IMG-{target[1]:02d}" if target[0] == "image" else target[1], ""))
        _explicit(plan, ep, tokens, "prompt REFERENCE IMAGE labels")
        plan.numbered = True
        plan.label_targets = [_label_target(text) for _, text in labels]
    else:
        _auto(plan, ep, n)
    _validate(plan, ep)
    if labels and [k for k, _ in labels] != list(range(1, len(labels) + 1)) and plan.origin == "REF directive":
        plan.blocked.append(f"prompt REFERENCE IMAGE numbering {[k for k, _ in labels]} is not 1..{len(labels)}")
    if labels and plan.label_targets is not None:
        # After REUSE folding and duplicate merges, label k must still be attachment k.
        resolved = [(kind, ep.reuse.get(v, v) if kind == "image" and v not in ep.items else v)
                    for kind, v in (t or ("?", None) for t in plan.label_targets)]
        listed = [("image", r.image) if r.image is not None else ("asset", r.asset) for r in plan.refs]
        if resolved == listed:
            plan.numbered = True
        else:
            plan.numbered = False
            plan.blocked.append("the prompt's REFERENCE IMAGE labels do not match the attachments one to one "
                                "(a label repeats a picture, names a REUSE alias of another label, or the REF "
                                "directive order differs); give every label one distinct image")
    order = _role_order(plan)
    for ref in plan.refs:
        if not ref.explicit:
            ref.order(order)
    if plan.origin == "AUTO":
        plan.refs.sort(key=lambda r: (min(order(x) for x in r.roles), r.image if r.image is not None else 99,
                                      list(REFERENCE_ASSETS).index(r.asset) if r.asset else 0))
    return plan


def _auto(plan, ep, n):
    prompt = ep.items[n]
    usable = set(ep.story)
    named_assets = [k for k, name in REFERENCE_ASSETS.items() if name.casefold() in prompt.casefold()]
    # Characters with a learned handle, each with a separate identity anchor.
    present = []
    for char in ep.characters.values():
        if not ep.mentions(n, char):
            continue
        m, why = char.anchor(n, usable)
        if m is None:
            continue
        role = "EPISODE GHOST" if char.ghost else "MAIN CHARACTER" if char.main else "SUPPORTING CHARACTER"
        if char.override and char.override[1]:
            role = char.override[1].upper() if not re.search(r"main|support|ghost", char.override[1], re.I) else role
        present.append(char)
        plan.add(image=m, role=f"{role} ({char.label})", use=CHARACTER_USE.get(role, "{who}").format(who=char.label),
                 evidence=f"{char.label}: {why}")
    if plan.thumbnail:
        # A thumbnail may describe the main character or the episode ghost without the usual handle.
        segments = {label.lower(): text for label, text in ep.labeled(n)}
        wanted = [("main character", [c for c in ep.characters.values() if c.main]),
                  ("ghost", [c for c in ep.characters.values() if c.ghost])]
        for label, chars in wanted:
            text = segments.get(label)
            if text is None or len(chars) != 1 or chars[0] in present or any(rx.search(text) for rx in ep.ghost_res):
                continue
            char = chars[0]
            m, why = char.anchor(n, usable)
            if m is not None and PERSON_CUE_RE.search(text):
                role = "EPISODE GHOST" if char.ghost else "MAIN CHARACTER"
                present.append(char)
                plan.add(image=m, role=f"{role} ({char.label})", use=CHARACTER_USE[role].format(who=char.label),
                         evidence=f"thumbnail '{label.title()}:' segment describes {char.label}; {why}")
    # Unnamed recurring people and environments through verbatim descriptions.
    env_votes, env_cover = collections.Counter(), collections.Counter()
    people: Dict[int, List[Tuple[int, int, str]]] = collections.defaultdict(list)
    for m, a, b, words, sidx in ep.passages(n):
        s_start, s_end, sentence = ep.sentences[n][sidx]
        phrase = [t[0] for t in ep.tokens[n][a:b + 1]]
        snippet_text = " ".join(phrase[:9])
        in_setting = any(x <= ep.tokens[n][a][2] < y for x, y in ep.setting_spans(n))
        names_char = any(c.pattern.search(sentence) for c in ep.characters.values())
        start_char = ep.tokens[n][a][2]
        near = sentence[:max(0, start_char - s_start)].split()[-12:] + phrase[:6]
        if not in_setting and PERSON_CUE_RE.search(" ".join(near)) and not names_char and words >= PERSON_PASSAGE_MIN:
            if any(rx.search(sentence) for rx in ep.ghost_res):
                continue
            holders = ep.holders_of(n, a, b)
            anchor = next((h for h in holders if ep.sentence_strength(h, phrase)), holders[0] if holders else m)
            people[sidx].append((anchor, words, snippet_text, " ".join(near)))
        elif in_setting and words >= SETTING_PASSAGE_MIN:
            holders = ep.holders_of(n, a, b)
            env_votes[m] += words
            for h in holders:
                env_cover[h] += words
    for sidx, found in sorted(people.items()):
        # Several shared fragments of one sentence describe one person: keep its earliest source.
        anchor = min(a for a, _, _, _ in found)
        near_text = found[0][3]
        cue = PERSON_CUE_RE.search(near_text)
        lead = near_text[:cue.start()].split()[-5:] if cue else []
        who = " ".join(lead + ([cue[0]] if cue else [])).strip(" ,") or found[0][2]
        segment = next((label for label, text in ep.labeled(n) if sentence.strip()[:60] in text), "") if plan.thumbnail else ""
        role = "MAIN CHARACTER" if re.fullmatch(r"main character", segment, re.I) else \
            "EPISODE GHOST" if re.fullmatch(r"ghost", segment, re.I) else "CHARACTER"
        words = sum(w for _, w, _, _ in found)
        plan.add(image=anchor, role=f"{role} ({who})", use=CHARACTER_USE[role].format(
            who=who if role != "CHARACTER" else f"the person described as '{who}'"),
            evidence=f"{words} words of verbatim description first seen in IMG-{anchor:02d}")
    if env_votes:
        # One environment anchor: an image already attached that shows the setting, else the best source.
        held = [r.image for r in plan.refs if r.image is not None and env_cover[r.image]]
        if held:
            anchor = max(held, key=lambda h: (env_cover[h], -h))
        else:
            anchor = max(env_votes, key=lambda h: (env_votes[h], -h))
        plan.add(image=anchor, role="ENVIRONMENT", use=ENVIRONMENT_USE,
                 evidence=f"setting description shared with IMG-{anchor:02d} ({max(env_cover[anchor], env_votes[anchor])} words)")
    # "the same <description>" names an earlier visual element explicitly.
    for match in SAME_RE.finditer(prompt):
        words = match[1].split()
        lead = prompt[max(0, match.start() - 40):match.start()]
        if SAME_SKIP_RE.search(match[1]) or any(c.pattern.search("the " + match[1]) for c in ep.characters.values()) or \
                (PERSON_CUE_RE.search(match[1]) and any(c.pattern.search(lead) for c in ep.characters.values())):
            continue
        for size in range(len(words), 2, -1):
            phrase = " ".join(words[:size])
            if sum(w.lower() not in STOPWORDS for w in words[:size]) < 2:
                continue
            rx = _phrase_re(phrase)
            source = next((m for m in ep.story if m < n and rx.search(ep.items[m])), None)
            if source is not None:
                plan.add(image=source, role=f"CONTINUITY (the same {phrase})",
                         use=f"continuity of the same {phrase}", evidence=f"'the same {phrase}' first appears in IMG-{source:02d}")
                break
    # Permanent WO GALI ghost.
    ghost_named = [k for k in named_assets if k in GHOST_ASSETS]
    if ghost_named:
        for key in ghost_named:
            _add_asset(plan, key, "registered filename named in the prompt", True)
    else:
        keys, why, problem = _ghost_choice(ep, n)
        if problem:
            plan.blocked.append(problem)
        for key in keys:
            _add_asset(plan, key, why)
    # Thumbnail composition posters only on explicit request.
    if plan.thumbnail:
        text = ep.header(n) + " " + prompt
        wanted = _poster_requests(text)
        for d in dict.fromkeys(re.findall(r"\b(?:Design|DESIGN)\s+([A-Z])\b", text)):
            target = ep.design_map.get(d.upper())
            if target is None:
                plan.blocked.append(f"Design {d.upper()} is requested but no Design {d.upper()} poster mapping is "
                                    "established (add 'DESIGN " + d.upper() + " = POSTER_98' or thumbnail_design_map)")
                continue
            kind, value = resolve_token(target)
            if kind != "asset" or value not in POSTER_ASSETS:
                plan.blocked.append(f"Design {d.upper()} maps to {target!r}, which is not a registered poster")
                continue
            if value not in wanted:
                wanted.append(value)
        for key in wanted:
            _add_asset(plan, key, "poster explicitly requested by the blueprint")
        if not wanted:
            plan.notes.append("no thumbnail poster requested; none attached")
    elif _poster_requests(ep.header(n) + " " + prompt):
        plan.notes.append("poster wording ignored: posters are only attached to thumbnail items")
    for m in IMG_TOKEN_RE.finditer(prompt):
        k = int(m[1])
        if k != n:
            plan.add(image=k, role="EXPLICIT CONTINUITY", use=f"continuity with IMG-{k:02d} of this episode, as named in the prompt",
                     evidence=f"prompt names {m[0]}", explicit=True)
    if not plan.refs:
        plan.notes.append("no recurring character, ghost or setting detected; generated without references")


def _validate(plan, ep):
    for ref in list(plan.refs):
        if ref.image is None:
            if ref.asset in POSTER_ASSETS and not plan.thumbnail:
                plan.blocked.append(f"{REFERENCE_ASSETS[ref.asset]} is a thumbnail poster; it may not guide story image IMG-{plan.n:02d}")
            continue
        m = ref.image
        if m == plan.n:
            plan.blocked.append(f"IMG-{m:02d} cannot reference itself")
        elif m not in ep.items and m in ep.reuse and ep.reuse[m] in ep.items and ep.reuse[m] != plan.n:
            target = ep.reuse[m]
            plan.notes.append(f"IMG-{m:02d} is REUSE IMG-{target:02d}; using IMG-{target:02d}")
            existing = plan.find(image=target)
            if existing:
                for role, use in zip(ref.roles, ref.uses):
                    existing.add(role, use)
                plan.refs.remove(ref)
            else:
                ref.image = target
        elif m not in ep.items:
            plan.blocked.append(f"IMG-{m:02d} is not generated in this episode")
        elif m in ep.thumbs and not plan.thumbnail:
            plan.blocked.append(f"IMG-{m:02d} is a thumbnail; its typography may not guide story image IMG-{plan.n:02d}")


def plan_episode(items, details, cfg):
    ep = EpisodeText(items, details.get("rows", []), details.get("text", ""), cfg)
    plans = {n: plan_item(ep, n) for n in sorted(items)}
    # Explicit references may point forward. Reject cycles and propagate blocked dependencies.
    state: Dict[int, int] = {}

    def visit(n, stack):
        state[n] = 1
        for d in plans[n].deps:
            if d not in plans:
                continue
            if state.get(d) == 1:
                cycle = stack[stack.index(d):] + [d]
                for k in cycle[:-1]:
                    if not plans[k].cycle:
                        plans[k].cycle = cycle
            elif not state.get(d):
                visit(d, stack + [d])
        state[n] = 2
    for n in plans:
        if not state.get(n):
            visit(n, [n])
    return plans, ep


def effective_blocks(plans, done):
    """Reasons each image still to generate cannot run. A saved image satisfies dependencies and breaks cycles."""
    blocks = {n: list(p.blocked) for n, p in plans.items() if n not in done}
    for n in blocks:
        cycle = plans[n].cycle
        if cycle and not any(c in done for c in cycle):
            blocks[n].append("circular reference dependency " + " -> ".join(f"IMG-{c:02d}" for c in cycle))
    changed = True
    while changed:
        changed = False
        for n in blocks:
            for d in plans[n].deps:
                note = f"dependency IMG-{d:02d} is blocked"
                if d in blocks and blocks[d] and note not in blocks[n]:
                    blocks[n].append(note)
                    changed = True
    return {n: why for n, why in blocks.items() if why}


def reference_prefix(plan, prompt):
    refs, k = plan.refs, len(plan.refs)
    parts = [f"STRICT REFERENCE PRIORITY: {k} reference image{'s are' if k > 1 else ' is'} attached in this exact order."]
    if plan.numbered:
        parts.append(f"They are numbered exactly as REFERENCE IMAGE 1 to {k} in the original prompt below."
                     if k > 1 else "It is REFERENCE IMAGE 1 in the original prompt below.")
    else:
        for i, ref in enumerate(refs, 1):
            uses = ref.uses or [f"continuity with {ref.key}"]
            text = uses[0] if len(uses) == 1 else "; ".join(uses[:-1]) + "; and " + uses[-1]
            parts.append(f"REFERENCE IMAGE {i}: use exclusively for {text}.")
    roles = " ".join(r for ref in refs for r in ref.roles)
    if "IDENTITY LOCK" not in prompt and re.search(r"CHARACTER|GHOST|CONTINUITY|EXPLICIT", roles):
        parts.append("IDENTITY LOCK: Preserve the exact established identity of every required character. "
                     "Never exchange facial characteristics between characters.")
    if any(ref.asset in GHOST_ASSETS for ref in refs):
        parts.append("GHOST LOCK: The WO GALI ghost must match its permanent ghost reference images exactly.")
    if any(ref.asset in POSTER_ASSETS for ref in refs):
        parts.append("POSTER ISOLATION: Take only composition, framing, scale contrast and lighting from the poster "
                     "reference. Never copy its faces, characters, title, text, logos or watermarks. All lettering, "
                     "banner, colors and placement come only from the prompt below.")
    if "CURRENT SCENE PRIORITY" not in prompt:
        parts.append("CURRENT SCENE PRIORITY: Draw the exact new verbatim scene with its requested action, expression, "
                     "camera angle, framing and lighting. Do not copy old poses, old camera compositions or unrelated "
                     "background elements, and do not add characters or objects the scene does not describe.")
    parts.append("ORIGINAL VERBATIM IMAGE PROMPT:")
    return " ".join(parts) + " "


def message(n, prompt, plan=None):
    if plan is None or not plan.refs:
        return prompt + " " + RULE
    k = len(plan.refs)
    guide = "The attached reference image is" if k == 1 else f"The {k} attached reference images are"
    rule = (f"STRICT OUTPUT RULE: Generate ONLY ONE single finished vertical 9:16 image (1 image total). {guide} "
            "visual guidance for this single output. No second variation, no comparison, no split-panel and no collage.")
    return reference_prefix(plan, prompt) + prompt + " " + rule


def fingerprint(path):
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"Refusing redirected destination {path}")
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def atomic(path, data, *, expected=...):
    """Write in the target directory. Keep any invalid or duplicate original until verified replacement."""
    tmp = backup = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".part") as stream:
            tmp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if tmp.read_bytes() != data:
            raise OSError(f"Short or altered staging write: {path}")
        if expected is not ... and expected is not None:
            if fingerprint(path) != expected:
                raise RuntimeError(f"Destination changed during generation: {path}")
            backup = path.with_name(path.name + "." + uuid.uuid4().hex[:10] + ".bak")
            with backup.open("xb") as stream:
                old = path.read_bytes()
                stream.write(old)
                stream.flush()
                os.fsync(stream.fileno())
            if backup.read_bytes() != old:
                raise OSError(f"Cannot verify backup: {backup}")
            log(f"Preserved previous file as {backup.name}")
        for i in range(8):
            try:
                if expected is not ... and fingerprint(path) != expected:
                    raise RuntimeError(f"Destination changed during generation: {path}")
                if expected is None and os.name == "nt":
                    os.rename(tmp, path)  # Windows refuses to clobber a racing writer
                else:
                    os.replace(tmp, path)
                break
            except PermissionError:
                if i == 7:
                    raise
                time.sleep(0.2 * (i + 1))
        if path.read_bytes() != data:
            raise OSError(f"Final file verification failed: {path}")
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def inventory(folder, items, *, report=False):
    """Return hashes of unique, valid PNGs and exact targets that still need work."""
    seen, pending = {}, {}
    for n in sorted(items):
        dst = output(folder, n)
        stamp = fingerprint(dst)
        if stamp is None or not valid(dst):
            pending[n] = stamp
            if report and stamp is not None:
                log(f"Invalid PNG: {dst.name}. Will preserve before replacement.")
            if report and stamp is None:
                for alternate in folder.glob(f"IMG_{n:02}*.png"):
                    if re.match(fr"IMG_{n:02}(?!\d)", alternate.name, re.I):
                        log(f"Ignoring noncanonical file {alternate.name}. Expected {dst.name}")
            continue
        dh = dhash_bits(dst)
        if dh is None or fingerprint(dst) != stamp:
            raise OSError(f"PNG changed or could not be hashed: {dst}")
        other = next((i for i, prior in seen.items() if hamming(dh, prior) <= DHASH_DUP_MAX_BITS), None)
        if other is not None:
            pending[n] = stamp
            if report:
                log(f"Duplicate match IMG-{n:02} vs IMG-{other:02}. Keeping earlier number and backing up "
                    f"{dst.name} before replacement.")
        else:
            seen[n] = dh
    if report and seen:
        log(f"{folder.name}: verified, skipping " + ", ".join(f"IMG-{n:02}" for n in seen))
    return seen, pending


def decode(data):
    """Validate only. Never transform or re-save the downloaded file."""
    from PIL import Image
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Download has no original PNG signature ({len(data)} bytes)")
    with Image.open(io.BytesIO(data)) as im:
        if im.format != "PNG":
            raise ValueError(f"Official download returned {im.format}, expected original PNG. No conversion performed.")
        if getattr(im, "n_frames", 1) != 1:
            raise ValueError("Multiple frames")
        if not data.endswith(b"\0\0\0\0IEND\xae\x42\x60\x82"):
            raise ValueError("Incomplete PNG")
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        w, h = im.size
        if min(w, h) < MIN_IMAGE_SIDE or h <= w:
            raise ValueError(f"Expected portrait, minimum side 512, got {w}x{h}")
    if len(data) <= 50 * 1024:
        raise ValueError("PNG must exceed 50 KiB")
    return data, w, h


def valid(path):
    from PIL import Image
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return False
    try:
        decode(data)
        return True
    except (ValueError, OSError, SyntaxError, EOFError, Image.DecompressionBombError):
        return False


def output(folder, n):
    story_slug = folder.name.removesuffix("_IMAGES")
    return folder / f"IMG_{n:02d}_{story_slug}.png"


def prepare(base, path, items):
    slug = build_ep_slug(path.stem)
    legacy = re.sub(r"[^A-Za-z0-9]+", "_", path.stem).strip("_")[:32]
    folder = base / (slug + "_IMAGES")
    if folder.is_symlink() or folder.is_junction() or folder.resolve().parent != base.resolve():
        raise ValueError(f"Refusing redirected episode directory {folder}")
    folder.mkdir(exist_ok=True)
    state = dict(story_md_path=str(path.resolve()), story_md_name=path.name,
                 story_topic=extract_story_topic_name(path), story_slug=slug, legacy_slug=legacy,
                 images_folder=str(folder.resolve()), videos_folder=str(base / "ALL STORY VID"))
    atomic(base / STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2).encode())
    return folder


# Recheck the bound result and official action inside the capture phase of each click.
DOM = r"""function inspectComposer(a) {
 const all=(s,r=document)=>Array.from(r.querySelectorAll(s));
 const shown=e=>{
   if(!e||!e.isConnected||e.closest('[hidden],[aria-hidden=true],[inert]'))return false;
   const b=e.getBoundingClientRect(),style=getComputedStyle(e);
   return b.width>1&&b.height>1&&style.visibility==='visible'&&style.display!=='none';
 };
 const visible=(s,r)=>all(s,r).filter(shown);
 const onScreen=e=>{
   if(!shown(e))return false;
   const box=e.getBoundingClientRect();
   if(box.bottom<=0||box.right<=0||box.top>=innerHeight||box.left>=innerWidth)return false;
   for(let p=e;p;p=p.parentElement){
     const css=getComputedStyle(p);
     if(+css.opacity===0||css.contentVisibility==='hidden')return false;
   }
   return true;
 };
 const compact=s=>String(s||'').replace(/\s+/gu,' ').trim();
 const label=e=>['aria-label','title','data-testid','data-test-id'].map(k=>e.getAttribute(k)||'')
     .concat(e.innerText||'').join(' ').trim().toLowerCase();
 const buttons='button,[role=button],a[download]';
 const controls=buttons+',a[aria-label],a[title]';
 const enabled=e=>!!e&&!e.matches(':disabled')&&!e.closest('[aria-disabled=true],[inert]');
 const clean=e=>!e.closest('aside,nav,[role=navigation],[role=dialog],[data-testid*=sidebar]');
 const main=document.querySelector('main')||document;
 const userSelector='[data-turn=user],[data-message-author-role=user],[data-user-message-bubble=true],[data-content-search-unit-key$=":user"],[data-chatgpt-search-unit-key$=":user"]';
 const answerSelector='[data-turn=assistant],[data-turn=tool],[data-message-author-role=assistant],[data-message-author-role=tool],[data-markdown-text-style="assistant-message"],[data-content-search-unit-key$=":assistant"],[data-chatgpt-search-unit-key$=":assistant"]';
 const progress='[aria-busy=true],[role=progressbar],progress,[data-state=uploading],[data-state=loading],[data-is-streaming=true],[data-testid*=loading i],[aria-label*=uploading i],[class*=animate-spin],[class*=animate-pulse],[class*=shimmer]';
 const modalSelector='[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true]';
 const dialogs=visible(modalSelector).filter(onScreen);
 const dialogText=dialogs.map(e=>e.innerText).join('\n');
 const alerts=visible('[role=alert],[data-sonner-toast],[data-testid*=toast]')
    .filter(e=>!e.closest(modalSelector)&&!e.querySelector(modalSelector))
    .map(e=>e.innerText).join('\n');
 const waiting={notice:alerts,dialogText};
 const fail=error=>({error});
 const urlFail=reason=>fail(reason+' at '+location.pathname+' (expected cid='+a.id+')');
 if(location.origin!=='https://chatgpt.com')return urlFail('Unexpected origin');
 const cid=location.pathname.match(/^\/c\/([a-z0-9-]+)\/?$/i)?.[1]||'';
 const refText=(b,k)=>(b.getAttribute(k)||'').split(/\s+/).filter(Boolean)
   .map(id=>b.getRootNode().getElementById?.(id)?.textContent||'').join(' ');
 const nameOf=b=>compact(b.getAttribute('aria-label')||refText(b,'aria-labelledby')||
   b.getAttribute('title')||b.innerText||b.getAttribute('data-tooltip')||
   b.getAttribute('data-tooltip-content')||b.querySelector('svg title')?.textContent||
   b.querySelector('svg[aria-label]')?.getAttribute('aria-label')||
   b.getAttribute('data-testid')||b.getAttribute('data-action')||b.id);
 const labelsIn=bs=>Array.from(new Set(bs.map(b=>nameOf(b).slice(0,48)||'?'))).join(' | ');
 // An href or a blob alone does not authorize a download.
 const isDownload=b=>{
   const name=nameOf(b).replace(/[-_]+/g,' ');
   return /^(?:(?:image |viewer )?download(?: (?:this |generated |original )?(?:image|photo|file)(?: \d+)?| original| png)?(?: button| btn)?|डाउनलोड)(?:\s*\([^)]*\))?$/i.test(name)&&
     !/\b(?:all|app|preview|thumbnail|low.res|share|copy)\b/i.test(name);
 };
 const isClose=b=>/^(?:close[ _-](?:image[ _-])?viewer|(?:image[ _-])?viewer[ _-]close)(?:[ _-](?:button|btn))?(?:\s*\([^)]*\))?$/i.test(nameOf(b));
 const center=e=>{
   const b=e.getBoundingClientRect();
   return {x:b.left+b.width/2,y:b.top+b.height/2};
 };
 const hit=e=>{
   const {x,y}=center(e),top=document.elementFromPoint(x,y);
   return !!top&&(e===top||e.contains(top));
 };
 const activeControls=all(controls).filter(onScreen);
 const closeControls=activeControls.filter(isClose);
 const closes=closeControls.length>1?closeControls.filter(hit):closeControls;
 const viewerSelector='[data-testid*=lightbox i],[data-testid*=image-viewer i],[class*=lightbox i],[class*=image-viewer i]';
 const viewerOpen=closeControls.length>0||visible(viewerSelector).some(e=>onScreen(e)&&
    e.getBoundingClientRect().height>innerHeight*.4&&
    (getComputedStyle(e).position==='fixed'||e.matches(modalSelector)||!!e.closest('[data-radix-portal]')));
 const ready=im=>im.complete&&Math.min(im.naturalWidth,im.naturalHeight)>=256;
 const clearImage=im=>{
   // backdrop-filter blurs what is behind a layer. Only filter affects this image.
   for(let e=im;e;e=e.parentElement){
     const css=getComputedStyle(e);
     if(+css.opacity<.12||css.visibility!=='visible'||css.contentVisibility==='hidden')return false;
     for(const m of css.filter.matchAll(/blur\(([\d.]+)/gi))if(+m[1]>.3)return false;
   }
   return true;
 };
 const src=im=>im.currentSrc||im.src||'';
 const asset=im=>{
   const url=src(im);
   let id=im.getAttribute('data-file-id')||'';
   if(!id&&/^https?:/i.test(url)){
     const u=new URL(url);
     id=u.searchParams.get('id')||u.searchParams.get('file_id')||
         u.pathname.match(/(?:^|\/)(file[-_][a-z0-9_-]+)/i)?.[1]||'';
   }
   return {url,id,ratio:im.naturalWidth/im.naturalHeight};
 };
 const sameAsset=(x,y)=>!!(x.id&&y.id?x.id===y.id:x.url&&x.url===y.url);
 const session=window.__wgViewer;
 const viewerBound=session&&session.cid===cid&&session.key===a.key&&session.turn===a.turn&&session.count===a.count;
 // The element is tagged for Playwright. A React update between validation and
 // the actual click must not permit a different image or control to receive it.
 const mark=(el,kind)=>{
   if(a.guardTarget)return {allow:a.guardTarget===el&&kind===a.kind};
   window.__wgDisarm?.();
   const token=crypto.randomUUID(), attr='data-wg-'+kind;
   el.setAttribute(attr,token);
   const disarm=()=>{
     window.removeEventListener('click',guard,true);
     el.removeAttribute(attr);
     delete window.__wgDisarm;
   };
   const guard=event=>{
     const intended=event.composedPath().includes(el);
     let ok=false;
     try{ok=intended&&inspectComposer({...a,guardTarget:el,kind}).allow===true}catch{}
     disarm();
     if(ok){
       window.__wgClicked=token;
       if(kind==='open')window.__wgViewer.opened=true;
     }else{
       event.preventDefault();
       event.stopImmediatePropagation();
     }
   };
   window.__wgDisarm=disarm;
   window.addEventListener('click',guard,true);
   return {token,button:kind==='download',viewer:kind==='open'};
 };
 // Inspect the active viewer before counting conversation nodes. When the chat
 // is inert or virtualized the original message and card may both be detached.
 const chatPart=userSelector+','+answerSelector+',[data-testid^=conversation-turn-]';
 const overlayHost=im=>{
   for(let p=im.parentElement;p&&p!==document.body;p=p.parentElement){
     if(p.matches(modalSelector+','+viewerSelector+',[data-radix-portal],[popover]'))return p;
     const box=p.getBoundingClientRect();
     if(getComputedStyle(p).position==='fixed'&&box.width>=innerWidth*.45&&box.height>=innerHeight*.45)return p;
   }
   return null;
 };
 const largeBox=im=>{
   const b=im.getBoundingClientRect(),c=center(im);
   return b.width>=Math.min(155,innerWidth*.19,innerHeight*.17)&&
     b.height>=Math.min(240,innerHeight*.29)&&
     Math.abs(c.x-innerWidth/2)<=innerWidth*.26&&c.y>innerHeight*.15&&c.y<innerHeight*.84;
 };
 const viewerGroup=b=>b.closest('[role=toolbar],header,'+modalSelector+','+viewerSelector);
 const toolbarMatches=(b,close)=>{
   if(b.closest('[role=menu],[role=menuitem],[contenteditable=true]'))return false;
   const g=viewerGroup(close);
   if(g&&g===viewerGroup(b))return true;
   if(b.closest(chatPart))return false;
   const c=center(close),p=center(b);
   return c.y<=Math.max(115,innerHeight*.22)&&Math.abs(c.y-p.y)<=Math.max(42,innerHeight*.055)&&
       p.x>=innerWidth*.40;
 };
 const viewerStatus=()=>{
   const close=closes.length===1?closes[0]:null;
   const buttonsHere=activeControls.filter(b=>isDownload(b)&&enabled(b)&&hit(b)&&close&&toolbarMatches(b,close));
   // Some portals make the foreground decorative for screen readers and put
   // its accessible name on the selected thumbnail instead.
   const big=all('img').filter(im=>!im.closest('[hidden],[inert]')&&largeBox(im)&&ready(im)&&clearImage(im));
   const candidates=[];
   let hosts=0, conflicts=0, covered=0;
   for(const im of big){
     const host=overlayHost(im), top=document.elementFromPoint(center(im).x,center(im).y);
     const inChat=im.closest(chatPart);
     const over=top&&(im===top||im.contains(top)||(top.contains(im)&&!inChat)||
       (host&&host.contains(top)&&!top.matches('img')&&!top.closest(chatPart)&&!inChat));
     if(!over){covered++;continue}
     // A portal can be a sibling of main, or wrap it. The full-screen Close
     // control plus a foreground layer is sufficient for a non-semantic host.
     const reparented=im===session?.source&&(!session.parent?.contains(im)||!!host);
     if(!host&&(!close||(!reparented&&im.closest(chatPart))))continue;
     if(!host&&im.closest('aside,nav,[role=navigation]'))continue;
     hosts++;
     const x=asset(im),y=session?.asset;
     const same=y&&sameAsset(x,y);
     const differentFile=!same&&x.url&&y?.url&&/^https?:/i.test(x.url)&&/^https?:/i.test(y.url)&&
       new URL(x.url).origin===new URL(y.url).origin&&new URL(x.url).pathname!==new URL(y.url).pathname&&
       /\.(png|jpe?g|webp)$/i.test(new URL(y.url).pathname);
     if(!y||(!same&&((x.id&&y.id)||differentFile||session.oldAssets.some(o=>sameAsset(x,o))||
        Math.abs(x.ratio/y.ratio-1)>.06))){conflicts++;continue}
     candidates.push({im,host,same});
   }
   const exact=candidates.filter(c=>c.same);
   const choices=exact.length?exact:candidates;
   const info={
     bigCount:big.length,hostFound:hosts>0,downloadsFound:buttonsHere.length,
     filteredByPreviousControls:0,reusedControls:buttonsHere.filter(b=>session?.controls.has(b)).length,
     closeCount:closes.length,foregroundCount:choices.length,covered,conflicts,
     viewerLabels:labelsIn(activeControls.filter(b=>!b.closest(chatPart)||isClose(b)||isDownload(b)))
   };
   return {info,choice:choices.length===1?choices[0]:null,button:buttonsHere[0]};
 };
 if(a.op==='dismiss'){
   if(cid!==a.id)return urlFail('Conversation changed during viewer cleanup');
   const close=closes.length===1?closes[0]:null;
   for(const b of all('[data-wg-close]'))b.removeAttribute('data-wg-close');
   if(close&&enabled(close)&&hit(close))close.setAttribute('data-wg-close','yes');
   const foreground=session?.foreground;
   const overlayRemains=!!(session?.opened&&(
       (foreground&&onScreen(foreground)&&largeBox(foreground)&&
          !(foreground===session.source&&session.parent?.contains(foreground)&&!viewerOpen)&&
          (overlayHost(foreground)||(!foreground.closest(chatPart)&&foreground!==session.source)))||
       (session.toolbar&&onScreen(session.toolbar)&&hit(session.toolbar)&&!session.toolbar.closest(chatPart))||
       dialogs.some(d=>visible('img',d).some(largeBox))));
   const chatBack=visible('#prompt-textarea,textarea,[contenteditable=true],'+userSelector)
       .some(e=>clean(e)&&!e.closest('[inert],'+viewerSelector)&&
          (e.matches(userSelector)?main.contains(e):!e.closest('[data-turn],[data-message-author-role]')));
   return {open:viewerOpen||overlayRemains,close:!!close?.hasAttribute('data-wg-close'),chatBack,cid};
 }
 if(a.op==='viewer'){
   const {info,choice,button}=viewerStatus();
   if(!viewerBound||!session.opened||!cid||cid!==a.id)return {...info,error:'Viewer lost its bound turn or conversation'};
   if(choice)session.foreground=choice.im;
   if(!choice||info.closeCount!==1||info.downloadsFound!==1){
     session.stable=null;
     return info;
   }
   const {im}=choice,box=im.getBoundingClientRect();
   session.toolbar=button;
   const signature=[src(im),...[box.x,box.y,box.width,box.height].map(Math.round)].join('|');
   const prev=session.stable;
   if(!prev||prev.signature!==signature||prev.button!==button||prev.im!==im){
     session.stable={signature,button,im,since:performance.now()};
     return {...info,transition:true};
   }
   if(performance.now()-prev.since<600)return {...info,transition:true};
   return {...info,...mark(button,'download')};
 }
 const units=s=>{
   const nodes=all(s,main).filter(e=>clean(e)&&shown(e));
   return nodes.filter(e=>!nodes.some(p=>p!==e&&p.contains(e)));
 };
 const users=units(userSelector),user=users.at(-1);
 const answers=units(answerSelector);
 const stop=activeControls.some(b=>clean(b)&&/stop-button|stop generating|stop streaming|stop response|^stop$|रोकें/.test(label(b)));
 if(a.op==='sync')return {cid,users:users.length,href:location.href,viewer:viewerOpen};
 if(a.after){
   if(!cid||(a.id&&cid!==a.id))return {...waiting,waiting:true,users:users.length,chat:cid,href:location.href};
 }else{
   if(a.id?cid!==a.id:location.pathname!=='/')return urlFail('Unexpected conversation URL');
   if(!a.id&&(users.length||answers.length||visible('[data-testid^=conversation-turn-]',main).length))
     return fail('Stale chat history on new chat page');
   if(a.id&&!users.length)return waiting;
 }
 const userId=e=>{
   const node=e?.closest('[data-message-id]')||e?.querySelector('[data-message-id]');
   return node?.getAttribute('data-message-id')||e?.closest('[data-turn-id]')?.getAttribute('data-turn-id')||
      e?.getAttribute('data-content-search-unit-key')||e?.getAttribute('data-chatgpt-search-unit-key')||'';
 };
 const userText=e=>{
   const copy=e.cloneNode(true);
   for(const n of all('button,[role=button],svg,script,style,[aria-hidden=true],[data-testid^=attachment]',copy))n.remove();
   for(const br of all('br',copy))br.replaceWith(' ');
   for(const p of all('p,div,li',copy))p.append(' ');
   const bubbles=[e,...all('[data-user-message-bubble],.whitespace-pre-wrap',e)];
   return [copy.textContent,...bubbles.flatMap(b=>[b.innerText,b.textContent])].map(compact);
 };
 const expected=compact(a.text);
 const matches=e=>userText(e).some(s=>s===expected||s.includes(expected));
 const excludedResult=userSelector+',button[aria-label*=avatar i],aside,nav,[role=navigation],'+
    '[data-testid*=sidebar i],form,[role=form],[contenteditable=true],#prompt-textarea,'+
    '#composer,[data-testid*=composer i],[id^=composer-],[class~="composer"]';
 const resultLike=im=>!im.closest(excludedResult)&&clean(im)&&shown(im)&&
    (ready(im)||/generated image/i.test(im.alt))&&
    im.getBoundingClientRect().width>=100&&im.getBoundingClientRect().height>=100;
 const captureTurn=()=>{
   window.__wgTurn={
     token:a.pasteId,last:user,ids:new Set(users.map(userId).filter(Boolean)),
     users:new Map(users.map(e=>[e,userText(e)[0]])),repeat:users.some(matches),
     assets:all('img',main).filter(resultLike).map(asset)
   };
 };
 if(a.after){
   const replies=user?answers.filter(e=>!user.contains(e)&&!!(user.compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING)):[];
   const afterUser=e=>user&&!user.contains(e)&&(user.compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING)
      &&clean(e)&&!e.closest(excludedResult);
   const images=user&&main!==document?all('img',main).filter(im=>afterUser(im)&&resultLike(im)&&clearImage(im)):[];
   const status={users:users.length,replies:replies.length,images:images.length,stop,chat:cid,
                 matched:false,notice:alerts,dialogText,cid};
   if(!user||viewerOpen||!a.turn)return status;
   const snap=window.__wgTurn?.token===a.turn?window.__wgTurn:null;
   const id=userId(user);
   if(a.userId&&a.userId!==id)return status;
   const confirmed=!!(a.userId&&id===a.userId);
   if(!confirmed){
     if(snap){
       const appended=snap.last?.isConnected&&snap.last!==user&&
          !!(snap.last.compareDocumentPosition(user)&Node.DOCUMENT_POSITION_FOLLOWING);
       if((id&&snap.ids.has(id))||(!id&&(snap.users.get(user)===userText(user)[0]||
           (snap.repeat&&!appended&&!snap.users.has(user)))))return status;
     }else if(!(a.bound&&a.id)&&!(a.count===1&&!a.id&&users.length===1))return status;
     if(!matches(user)){
       // Never authorize from the shared reference prefix or single-image lock.
       const now=Date.now(),last=Number(user.dataset?.wgExpandAt||0);
       if(a.op==='state'&&now-last>=3000){
         const more=visible(buttons,user).find(b=>enabled(b)&&/^show more\b/i.test(nameOf(b)));
         if(more){user.dataset.wgExpandAt=String(now);more.click()}
       }
       return status;
     }
   }
   status.matched=true;
   status.userId=id;
   status.notice=alerts+'\n'+replies.map(e=>e.innerText).join('\n');
   const multi='[data-testid*=multigen i],[data-testid*=paragen i]';
   if(stop||dialogs.length||replies.some(e=>e.matches(progress)||visible(progress,e).length||
      /creating image|generating image|image creation in progress/i.test(e.innerText)))return status;
   if(replies.some(e=>e.matches(multi)||visible(multi,e).length)||images.some(im=>im.closest(multi)))
      return fail('Multiple variations offered');
   if(images.length>1)return fail('Multiple result images');
   if(!images.length)return status;
   const im=images[0];
   if(!ready(im)||!src(im)||visible(progress,main).some(afterUser))return status;
   if(snap?.assets.some(o=>sameAsset(o,asset(im))))return status;
   // Track the logical result across re-renders, but restart stabilization on a
   // source, dimensions or load change even if the underlying node is reused.
   const binding=window.__wgResult;
   if(!binding||binding.turn!==a.turn||binding.url!==src(im)||binding.w!==im.naturalWidth||binding.h!==im.naturalHeight){
     window.__wgResult={key:crypto.randomUUID(),turn:a.turn,url:src(im),w:im.naturalWidth,h:im.naturalHeight};
   }
   const result=window.__wgResult;
   if(result.im!==im){
     result.im=im;
     im.addEventListener('load',()=>{if(result.im===im)result.key=crypto.randomUUID()},{once:true});
   }
   const key=result.key;
   const wrapper=im.closest('button,[role=button]');
   const opener=wrapper&&/^(?:open )?(?:generated )?image(?: \d+)?$/i.test(nameOf(wrapper))?wrapper:im;
   if(a.op==='download'||a.op==='openViewer'){
     if(key!==a.key||!a.id||cid!==a.id)return fail('Result changed before Download');
     let owner=im.parentElement;
     for(let n=owner;n&&n!==main&&main.contains(n);n=n.parentElement){
       if(n.contains(user)||visible('img',n).filter(resultLike).length>1)break;
       owner=n;
       if(n.matches('article,[data-testid^=conversation-turn-],'+answerSelector))break;
     }
     const local=owner&&owner!==main&&!owner.contains(user)?activeControls.filter(b=>owner.contains(b)&&afterUser(b)):[];
     const dl=local.filter(b=>enabled(b)&&isDownload(b)&&hit(b));
     if(dl.length>1)return fail('Ambiguous result Download buttons');
     if(dl.length===1)return mark(dl[0],'download');
     const ownerLabels=labelsIn(local);
     if(a.op==='download')return {button:false,ownerLabels};
     if(a.guardTarget)return {allow:a.kind==='open'&&opener===a.guardTarget&&viewerBound&&session.source===im};
     window.__wgViewer={cid,key,count:a.count,turn:a.turn,asset:asset(im),source:im,parent:im.parentElement,
       controls:new Set(all(controls)),oldAssets:all('img',main).filter(e=>e!==im&&resultLike(e)).map(asset)};
     return {ownerLabels,...mark(opener,'open')};
   }
   for(const el of all('[data-wg-result]'))if(el!==opener)el.removeAttribute('data-wg-result');
   opener.setAttribute('data-wg-result',key);
   return {...status,key,w:result.w,h:result.h};
 }
 if(viewerOpen || dialogs.length || visible('[data-testid=login-button],#challenge-form').length || stop) return waiting;
 if(a.pasteId&&window.__wgPasteId!==a.pasteId)return fail('Composer document changed after paste');
 if(document.visibilityState==='hidden')return {background:true};
 // Traverse open shadow trees, including a nested editor in a web component.
 const parentOf=e=>e.assignedSlot||e.parentElement||e.getRootNode?.().host||null;
 const within=(outer,e)=>{
   for(let n=e;n;n=parentOf(n))if(n===outer)return true;
   return !!e&&outer.contains(e);
 };
 const rootsOf=base=>{
   const roots=[base];
   for(const r of roots){
     if(r.shadowRoot)roots.push(r.shadowRoot);
     for(const host of all('*',r))if(host.shadowRoot)roots.push(host.shadowRoot);
   }
   return roots;
 };
 const deep=(selector,r=document)=>rootsOf(r).flatMap(t=>all(selector,t));
 const active=()=>{
   let e=document.activeElement;
   while(e&&e.shadowRoot&&e.shadowRoot.activeElement)e=e.shadowRoot.activeElement;
   return e;
 };
 const focus=active();
 const rendered=e=>{
   if(!shown(e))return false;
   for(let n=e;n&&n!==document.body;n=parentOf(n)){
     const css=getComputedStyle(n);
     if(n.matches('[hidden],[inert],[aria-hidden=true]')||css.display==='none'||
        css.visibility==='hidden'||Number(css.opacity)===0||css.contentVisibility==='hidden'||
        css.clipPath==='inset(50%)')return false;
   }
   return true;
 };
 const interactive=e=>{
   if(!rendered(e)||!clean(e)||!enabled(e)||e.readOnly||
       e.closest('[aria-readonly=true],[data-turn],[data-message-author-role],[role=search]'))return false;
   if(e.tagName!=='TEXTAREA'&&!e.isContentEditable)return false;
   const box=e.getBoundingClientRect();
   if(box.height<3||box.width<8||box.right<=0||box.bottom<=0||
       box.left>=innerWidth||box.top>=innerHeight)return false;
   if(getComputedStyle(e).pointerEvents==='none')return false;
   return true;
 };
 const edits='[contenteditable="true"],[contenteditable="plaintext-only"]';
 const holders=edits+',textarea,.ProseMirror,[role="textbox"]';
 const candidates=deep([
   '#prompt-textarea[contenteditable="true"]','.ProseMirror[contenteditable="true"]',
   '#prompt-textarea','[data-testid=prompt-textarea]','[data-testid=composer-text-input]',
   'form [contenteditable=true]','form textarea','[role=textbox][contenteditable=true]',
   'main textarea','main [contenteditable=true]','main [contenteditable=plaintext-only]',
   'textarea[placeholder*="Ask ChatGPT" i]',holders
 ].join(',')).filter(interactive);
 if(focus&&interactive(focus)&&!candidates.includes(focus))candidates.push(focus);
 const rank=e=>{
   const rich=e.tagName!=='TEXTAREA';
   const known=e.id==='prompt-textarea'||e.matches('.ProseMirror,[data-testid=prompt-textarea],[data-testid=composer-text-input]');
   const focused=e===focus;
   return (rich?8:0)+(known?5:0)+(focused?4:0)+(e.id==='prompt-textarea'?1:0)+
     (e.matches('[data-lexical-editor=true]')?2:0);
 };
 candidates.sort((x,y)=>rank(y)-rank(x));
 if(!candidates.length)return waiting;
 let ed=candidates[0];
 if(candidates.length>1&&rank(ed)===rank(candidates[1]))return fail('Ambiguous visible composer');
 // Keep the original roots when usable. Never treat a page landmark as a pill.
 const rect=e=>e.getBoundingClientRect();
 const uploadPopup='[role=menu],[role=menuitem],[role=listbox],[role=option],'+
     '[data-radix-popper-content-wrapper],[data-radix-menu-content],[data-floating-ui-portal],'+
     '[data-popper-placement],[popover],[data-testid*=dropdown i],[data-testid*=menu-content i]';
 const inUploadPopup=b=>{
   for(let el=b;el;el=parentOf(el))if(el.matches?.(uploadPopup))return true;
   return false;
 };
 const actions=r=>deep(buttons,r).filter(b=>rendered(b)&&clean(b)&&!within(ed,b)&&!within(b,ed)&&
     !b.closest('[role=menu],[role=listbox],[data-turn],[data-message-author-role]')&&
     (a.op!=='input'||!inUploadPopup(b)));
 const boundary=r=>!r||r===document.body||r===document.documentElement||r.matches('main,[role=main]');
 const describe=b=>[label(b),b.id||'',b.getAttribute('data-icon')||'',
     all('svg title,svg[aria-label],svg[data-icon],use',b).map(x=>
       [x.textContent,x.getAttribute('aria-label'),x.getAttribute('data-icon'),x.getAttribute('href')].join(' ')).join(' ')
     ].join(' ').trim().toLowerCase();
 const plusAction=b=>/attach|add (?:files|photos|images|media|tools)|upload|composer[-_ ]plus|\bplus\b|^\+|फाइल जोड/.test(describe(b));
 const excluded=b=>/resend|feedback|voice|audio|microphone|\bmic\b|record|speech|dictat|waveform|stop|cancel|remove|delete|discard|model|reasoning|settings|menu|tools|expand|collapse|maximize|minimize|fullscreen|full screen|रोकें/.test(describe(b))
     ||plusAction(b)||b.matches('[aria-haspopup]:not([aria-haspopup=false]),[role=menuitem],a');
 const explicit=b=>!excluded(b)&&(b.id==='composer-submit-button'||
     b.matches('button[type=submit],[data-testid*="send" i],[data-test-id*="send" i],[aria-label*="send" i]')||
     /\bsend\b|\bsubmit\b|भेजें/.test(describe(b)));
 const icon=b=>!!b.querySelector('svg,img,[data-icon]')||/^[+↑➜➤]$/.test((b.innerText||'').trim());
 const edge=(b,r,left)=>{
   const gap=left ? rect(b).left-rect(r).left : rect(r).right-rect(b).right;
   return gap>=-2&&gap<80;
 };
 const hasAction=r=>{
   const controls=actions(r);
   if(controls.some(b=>plusAction(b)||explicit(b)||/voice|dictat|microphone/.test(describe(b))))return true;
   // A lone, unlabeled expand icon inside the scroll area is not the action row.
   return controls.some(b=>icon(b)&&!excluded(b)&&(edge(b,r,true)||edge(b,r,false))&&
     (controls.length>1||rect(r).bottom-rect(b).bottom<72));
 };
 let root=ed.closest('form')||ed.closest('[data-testid=composer],#composer-background,[data-testid=composer-container],#thread-bottom-container')||
     parentOf(ed)?.closest('[data-testid*=composer i]');
 if(boundary(root)||root===ed||!hasAction(root)){
   root=null;
   let r=parentOf(ed);
   for(let depth=1;depth<=8&&!boundary(r);depth++,r=parentOf(r)){
     const h=rect(r).height;
     if(h>0&&h<450&&within(r,ed)&&hasAction(r)){root=r;break}
   }
 }
 // Controls can mount one render later than the editable element.
 if(!root)return {scopePending:true,notice:alerts,dialogText};
 const bs=actions(root);
 const scoped=selector=>deep(selector,root).filter(e=>rendered(e)&&!within(ed,e)&&!inUploadPopup(e));
 // The expanded pill can have an additional icon in the top right corner.
 const bottomRow=bs.filter(b=>edge(b,root,false)&&rect(root).bottom-rect(b).bottom<72);
 const rightmost=(bottomRow.length?bottomRow:bs).slice().sort((x,y)=>rect(y).right-rect(x).right)[0];
 const signature=b=>b ? describe(b)+'|'+all('svg',b).map(x=>x.outerHTML).join('') : '';
 const primary=b=>{
   if(!b||excluded(b)||!edge(b,root,false)||!icon(b)||rect(root).bottom-rect(b).bottom>=72)return false;
   const desc=describe(b);
   if(/arrow[-_ ]?up|up[-_ ]?arrow|↑|➜|➤/.test(desc))return true;
   if((b.innerText||'').trim())return false;
   const style=getComputedStyle(b);
   const rgb=(style.backgroundColor||'').match(/[\d.]+/g);
   const blue=rgb&&Number(rgb[2])>Number(rgb[0])+35&&Number(rgb[2])>Number(rgb[1])+20;
   const filled=!['transparent','rgba(0, 0, 0, 0)'].includes(style.backgroundColor);
   if(!(blue||(a.before&&signature(b)!==a.before&&filled&&rect(b).width<=72)))return false;
   // A restored draft can start with an anonymous blue arrow already present.
   // Require a centered tip, broad shoulders and a narrow vertical stem.
   const paths=all('svg path,svg polyline,svg line',b).filter(p=>typeof p.getTotalLength==='function');
   const points=[];
   for(const path of paths){
     const length=path.getTotalLength();
     if(!length)continue;
     for(let i=0;i<=40;i++)points.push(path.getPointAtLength(length*i/40));
   }
   if(!points.length)return false;
   const xs=points.map(p=>p.x),ys=points.map(p=>p.y);
   const left=Math.min.apply(null,xs),top=Math.min.apply(null,ys);
   const w=Math.max.apply(null,xs)-left,h=Math.max.apply(null,ys)-top;
   if(w<1||h<1||w/h<0.45||w/h>1.4)return false;
   const stem=p=>Math.abs((p.x-left)/w-0.5)<0.19;
   return points.filter(p=>p.y>top+h*0.72||p.y<top+h*0.09).every(stem)&&
     points.some(p=>p.x<left+w*0.1&&p.y<top+h*0.68)&&
     points.some(p=>p.x>left+w*0.9&&p.y<top+h*0.68);

 };
 const chipSelector='[data-testid="attachment"],[data-testid^="attachment-preview"],[data-testid="file-preview"],[data-file-id]';
 const chips=scoped(chipSelector).filter(e=>!e.matches(buttons)&&!e.parentElement?.closest(chipSelector));
 const thumbs=scoped('img').filter(i=>i.width>=24&&i.height>=24&&!i.closest('[role=menu],button[aria-label*=model i]'));
 const remove=actions(root).filter(b=>/^(?:remove|discard|delete (?:attachment|file)|हटाएं)(?:\s|$)/i.test(nameOf(b))
   &&!/background|\bbg\b|tool|mode|draft/i.test(nameOf(b))&&enabled(b));
 const busy=!!(root.matches(progress)||scoped(progress).length);
 const empty=!remove.length&&!thumbs.length&&!chips.length;
 // One attachment may render as a chip, its thumbnail and a second image with the same source.
 // Count each attachment once, in document order.
 const inChip=t=>chips.some(c=>within(c,t));
 const chipSources=new Set(thumbs.filter(inChip).map(src).filter(Boolean));
 const loose=thumbs.filter(t=>!inChip(t)&&!chipSources.has(src(t)));
 const chipUnits=chips.map(c=>({el:c,imgs:thumbs.filter(t=>within(c,t))}));
 // A label-only chip whose preview image is a sibling in its own wrapper is still one attachment.
 for(const u of chipUnits){
   if(u.imgs.length)continue;
   for(const host of [u.el.parentElement,u.el.parentElement?.parentElement]){
     if(!host||host===root||!within(root,host))continue;
     const near=loose.filter(t=>within(host,t));
     if(near.length===1&&!chips.some(c=>c!==u.el&&within(host,c))){u.imgs=near;loose.splice(loose.indexOf(near[0]),1);break}
   }
 }
 const bySource=new Map();
 for(const t of loose){const k=src(t)||t;if(!bySource.has(k))bySource.set(k,[]);bySource.get(k).push(t)}
 const attachments=chipUnits
   .concat(Array.from(bySource.values(),imgs=>({el:imgs[0],imgs})))
   .sort((x,y)=>x.el===y.el?0:(x.el.compareDocumentPosition(y.el)&Node.DOCUMENT_POSITION_FOLLOWING?-1:1));
 const loaded=attachments.every(u=>u.imgs.every(i=>i.complete&&i.naturalWidth>0)&&
   !(u.el.matches(progress)||deep(progress,u.el).length));
 const expectedNames=Array.isArray(a.refNames)?a.refNames:[];
 const expectedSizes=Array.isArray(a.refSizes)?a.refSizes:[];
 const fields=chips.map(e=>e.textContent||'').concat(
    deep('[title],[aria-label],[data-filename],[data-file-name],img',root)
     .filter(e=>!within(ed,e)&&!inUploadPopup(e)&&rendered(e))
     .map(e=>['title','aria-label','data-filename','data-file-name','alt'].map(k=>e.getAttribute(k)||'').join(' ')));
 // A visible episode image name (IMG_NN_...png) or registered library name that is not in the plan
 // proves a stale or foreign attachment. Other names, or names ChatGPT shortens, prove nothing.
 const norm=t=>String(t).toLowerCase().replace(/[\s_]+/g,'_');
 const planned=expectedNames.map(norm);
 const managed=fields.join(' ').match(/IMG_(?:[0-9]{2,})_[\p{L}\p{N}\p{M}_]+\.png\b|IMG[-_]\d+\.png\b/giu)||[];
 const shownLibrary=(Array.isArray(a.libraryNames)?a.libraryNames:[]).filter(n=>fields.some(t=>norm(t).includes(norm(n))));
 const foreign=managed.concat(shownLibrary).filter(f=>!planned.includes(norm(f)));
 const upload=window.__wgUpload;
 const picked=a.uploadId&&upload?.token===a.uploadId&&upload.stages?
   Object.keys(upload.stages).map(Number).sort((x,y)=>x-y).flatMap(k=>upload.stages[k]):null;
 const pickedOk=(f,i)=>f.name===expectedNames[i]&&(expectedSizes[i]==null||f.size===expectedSizes[i]);
 const identity=!!(picked&&picked.length===expectedNames.length&&picked.every(pickedOk)&&!foreign.length);
 // Remove buttons may render only on hover; more buttons than attachments means an unrecognized attachment.
 const removeOk=remove.length<=attachments.length;
 const preview=attachments.length===expectedNames.length&&loaded&&removeOk;
 const attached=a.ref?preview&&!busy&&identity:empty;
 // Attachment-count wording only; image generation quotas stay rate limits.
 const limitRe=new RegExp(a.limitPattern||'(?!)','i');
 // The draft itself is excluded: a prompt may legitimately mention files or limits.
 const rootText=(root.innerText||'').replace(ed.innerText||'\u0000','');
 const limitText=(alerts+'\n'+dialogText+'\n'+rootText).match(limitRe)?.[0];
 if(a.uploadId&&a.op!=='cleanup'&&limitText)
   return {error:'ChatGPT rejected the reference attachment count: '+limitText,uploadLimit:true};
 if(a.uploadId&&a.op!=='cleanup'&&/upload failed|failed to upload|could not upload|error uploading/i.test(alerts+' '+rootText))
   return fail('Reference upload failed');
 if(a.op!=='cleanup'&&a.uploadId&&a.ref&&picked&&
     (picked.length>expectedNames.length||!picked.every(pickedOk)))
   return fail('Reference upload identity mismatch');
 // A surplus or foreign attachment fails only after it stays for 1.5 s with no upload in progress,
 // so a transient placeholder cannot stop a correct upload.
 const surplus=!!(a.op!=='cleanup'&&a.uploadId&&a.ref&&picked&&(attachments.length>expectedNames.length||foreign.length));
 if(surplus&&!busy){
   const sig=attachments.length+'|'+foreign.join('|'),prior=window.__wgSurplus;
   if(!prior||prior.token!==a.uploadId||prior.sig!==sig)window.__wgSurplus={token:a.uploadId,sig,since:Date.now()};
   else if(Date.now()-prior.since>=1500){
     const shape=attachments.map(u=>u.el.tagName.toLowerCase()+(u.el.getAttribute('data-testid')?
       '['+u.el.getAttribute('data-testid')+']':'')+'/img'+u.imgs.length).join(',');
     return fail('Unexpected or stale attachment in composer ('+attachments.length+' shown, '+expectedNames.length+
       ' planned'+(foreign.length?', foreign: '+foreign[0].slice(0,60):'')+'; shape '+shape.slice(0,160)+')');
   }
 }else if(!surplus&&window.__wgSurplus?.token===a.uploadId)delete window.__wgSurplus;
 const read=node=>{
   if(node.nodeType===3)return node.data;
   if(node.nodeName==='BR')return node.classList.contains('ProseMirror-trailingBreak')||node.parentNode.childNodes.length===1?'':'\n';
   if(node.matches?.('[aria-hidden=true],.placeholder,[hidden],script,style'))return '';
   let s='',prev=false;
   for(const child of node.childNodes){
     const block=/^(P|DIV|LI)$/.test(child.nodeName);
     if(child.previousSibling&&(block||prev))s+='\n';
     s+=read(child);prev=block;
   }
   return s;
 };
 const tag=e=>e.tagName+'#'+(e.id||'(no id)');
 const area=ed.tagName==='TEXTAREA';
 const editable=ed;
 // Only the live editor can verify a draft. Wrapper text, hidden mirrors and
 // trimmed/normalized Unicode must not turn a partial paste into a valid send.
 const value=String(area?ed.value:ed.editContext?.text??read(ed)).replace(/\r\n?/g,'\n');
 const exact=value===a.text;
 const hasDraft=!!value;
 const source=tag(ed)+(area?'/value':ed.editContext?'/editContext':'/tree');
 const sends=bs.filter(explicit);
 const send=sends.length===1?sends[0]:
     (!sends.length&&exact&&value.trim()&&primary(rightmost)?rightmost:null);
 const canSend=!!(enabled(send)&&attached&&!busy&&onScreen(send)&&hit(send));
 if(a.op==='refslots'){
   // Tag each verified attachment in document order. A tag from an earlier stage found at another
   // position proves the composer reordered attachments.
   const prefix=a.uploadId+':';
   const tagOf=u=>u.el.getAttribute('data-wg-ref-slot')||u.imgs[0]?.getAttribute('data-wg-ref-slot')||'';
   const moved=!!a.uploadId&&attachments.some((u,i)=>tagOf(u).startsWith(prefix)&&tagOf(u)!==prefix+i);
   for(const el of deep('[data-wg-ref-slot]'))el.removeAttribute('data-wg-ref-slot');
   if(!a.uploadId||!a.ref||!attached)return {slots:null,count:attachments.length,moved};
   attachments.forEach((u,i)=>{u.el.setAttribute('data-wg-ref-slot',prefix+i);
     if(u.imgs[0])u.imgs[0].setAttribute('data-wg-ref-slot',prefix+i)});
   return {count:attachments.length,moved,slots:attachments.map((u,i)=>({i,img:!!u.imgs[0],w:u.imgs[0]?.naturalWidth||0,
     h:u.imgs[0]?.naturalHeight||0,scheme:(u.imgs[0]?src(u.imgs[0]):'').split(':')[0]}))};
 }
 if(a.op==='input'){
   // Stage 0 starts from an empty composer. A later stage adds files to the same unsent
   // composer only after the earlier attachments have been verified.
   const stage=Number(a.stage||0);
   if(busy)return fail('Composer busy before upload');
   if(stage===0&&!empty)return fail('Composer not clear before upload');
   if(stage>0&&!(upload?.token===a.uploadId&&attached&&attachments.length===stage))
     return fail('Earlier reference attachments are not verified; refusing to add more');
   for(const el of deep('[data-wg-file],[data-wg-plus]')){
      el.removeAttribute('data-wg-file');el.removeAttribute('data-wg-plus');
   }
   const types=Array.isArray(a.types)&&a.types.length?a.types:[['image/png','.png']];
   const accepts=e=>{
     if(!e.accept)return true;
     const list=e.accept.split(',').map(x=>x.trim().toLowerCase()).filter(Boolean);
     return types.every(([mime,ext])=>list.some(t=>t==='*/*'||t==='image/*'||t===mime||t===ext||
       (ext==='.jpeg'&&t==='.jpg')||(ext==='.jpg'&&t==='.jpeg')||(mime==='image/jpeg'&&t==='image/jpg')));
   };
   const request=stage===0?{token:a.uploadId,stages:{}}:upload;
   window.__wgUpload=request;
   window.__wgWatchInput=(field,id,at)=>{
     if(!id||id!==request.token||window.__wgUpload!==request||!field.matches('input[type=file]')||
         !enabled(field)||field.hasAttribute('capture')||!accepts(field))return false;
     const slot=Number(at??stage);
     const remember=()=>{
       if(window.__wgUpload===request&&!request.stages[slot])
         request.stages[slot]=Array.from(field.files||[],f=>({name:f.name,size:f.size,type:f.type}));
     };
     field.addEventListener('input',remember,{capture:true,once:true});
     field.addEventListener('change',remember,{capture:true,once:true});
     return true;
   };
   const inputs=deep('input[type=file]').filter(e=>enabled(e)&&clean(e)&&!e.hasAttribute('capture')&&accepts(e));
   const local=inputs.filter(e=>within(root,e));
   const marked=local.filter(e=>/upload|attach|composer|photos/i.test(e.id+' '+label(e)));
   const target=local.length===1?local[0]:marked.length===1?marked[0]:null;
   const useInput=e=>{
     if(!window.__wgWatchInput(e,a.uploadId,stage))return fail('Invalid scoped file input');
     e.setAttribute('data-wg-file','yes');
     return {input:true,multiple:!!e.multiple};
   };
   if(target)return useInput(target);
   // Only the composer action row can supply the attach button.
   const pill=rect(root);
   const plus=bs.filter(b=>{
     const box=rect(b), gap=pill.bottom-box.bottom;
     if(!within(root,b)||!enabled(b)||!edge(b,root,true)||gap < -2||gap>=72||
        box.right>pill.right+2||box.top<pill.top-2||explicit(b))return false;
     if(/voice|dictat|model|microphone|stop|remove|discard|delete|settings|expand|collapse/.test(describe(b)))return false;
     return plusAction(b)||(icon(b)&&!(b.innerText||'').trim()&&
       (b!==rightmost||box.right<=rect(ed).left+8));
   }).sort((x,y)=>Math.abs(rect(x).left-pill.left)-Math.abs(rect(y).left-pill.left)||
       rect(y).bottom-rect(x).bottom||Number(plusAction(y))-Number(plusAction(x)));
   if(!plus.length&&!local.length){
     const portal=inputs.filter(e=>!e.closest('form')&&(/upload|file|attach|photo|composer/i.test(e.id+' '+label(e))||/image/i.test(e.accept)));
     if(portal.length===1)return useInput(portal[0]);
   }
   if(!plus.length)return {shortcut:true};
   plus[0].setAttribute('data-wg-plus','yes');return {plus:true};
 }
 if(a.op==='uploadFocus'){
   editable.focus({preventScroll:true});
   const live=active();
   if(!document.hasFocus()||live!==ed||!interactive(live))return {focused:false};
   // Prevent an unhandled Ctrl+U from opening a view-source tab in Brave.
   const preventSource=e=>{if(e.ctrlKey&&e.key.toLowerCase()==='u')e.preventDefault()};
   window.addEventListener('keydown',preventSource);
   setTimeout(()=>window.removeEventListener('keydown',preventSource),1500);
   return {focused:true};
 }
 if(a.op==='native'){
   for(const node of deep('[data-wg-edit]'))node.removeAttribute('data-wg-edit');
   const pasteId=crypto.randomUUID();
   window.__wgPasteId=pasteId;
   editable.setAttribute('data-wg-edit',pasteId);
   return {pasted:true,pasteId,before:signature(rightmost),editorTag:editable.tagName,editorId:editable.id||'(no id)'};
 }
 if(a.op==='focused'){
   const live=active();
   const good=document.hasFocus()&&live===ed&&interactive(live)&&
       (!a.pasteId||live.getAttribute('data-wg-edit')===a.pasteId);
   return {focused:!!good,source:good?tag(live):'none'};
 }
 if(a.op==='clearDraft'){
   ed.focus({preventScroll:true});
   if(!document.hasFocus()||active()!==ed)return {cleared:false};
   if(area){
     const set=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set;
     set.call(ed,'');
     ed.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'deleteContentBackward'}));
   }else{
     const range=document.createRange(),selection=getSelection();
     range.selectNodeContents(ed);
     selection.removeAllRanges();
     selection.addRange(range);
     document.execCommand('delete',false);
   }
   return {cleared:true};
 }
 if(a.op==='cleanup'&&!busy&&remove.length){
   // Removing one attachment can remount the entire composer.
   remove[0].click();
   return {removed:true};
 }
 if(a.op==='cleanup'&&!busy&&!empty){
   for(const el of deep('[data-wg-preview]'))el.removeAttribute('data-wg-preview');
   const target=thumbs[0]||chips[0];
   if(target){
     target.setAttribute('data-wg-preview','yes');
     return {preview:true};
   }
 }
 const safe=canSend&&exact&&!alerts.match(/too many requests|rate limit/i);
 if(a.op==='guard')return {allow:!!safe&&send===a.target,capture:captureTurn};
 if(a.op==='send'&&safe){
   if(!a.pasteId||a.pasteId!==window.__wgPasteId)return fail('Missing or stale paste identity');
   if(sends.length===1){
     captureTurn();
     delete window.__wgPasteId;
     send.click();
     return {clicked:true};
   }
   send.setAttribute('data-wg-submit',a.pasteId);
   window.__wgClickResult=null;
   const guard=event=>{
     let allow=false;
     try{
       const current=inspectComposer({...a,op:'guard',target:send});
       allow=event.composedPath().includes(send)&&window.__wgPasteId===a.pasteId&&current.allow===true;
       if(allow)current.capture();
     }catch{allow=false}
     if(!allow){event.preventDefault();event.stopImmediatePropagation()}
     window.__wgClickResult=allow?a.pasteId:'blocked';
     delete window.__wgPasteId;
     window.__wgCancelSubmit();
   };
   window.__wgCancelSubmit=()=>{
     window.removeEventListener('click',guard,true);
     send.removeAttribute('data-wg-submit');
     delete window.__wgCancelSubmit;
   };
   window.addEventListener('click',guard,true);
   return {locatorSend:true};
 }
 return {editor:true,editorTag:ed.tagName,editorId:ed.id,empty,ready:canSend,exact,attached,busy,hasDraft,
         notice:alerts,dialogText,length:value.length,source,draftSource:source,draftPreview:value.slice(0,40),
         units:attachments.length,picked:picked?picked.length:0,loaded,removeOk,foreign:foreign.length};
}"""


class ConversationTooLong(RuntimeError):
    """ChatGPT explicitly reported a conversation length limit."""


class Limited(Exception):
    """Explicit rate-limit response."""


class SameChat(RuntimeError):
    """This tab landed on the conversation the other tab owns."""


class AccountSwitched(RuntimeError):
    """The user switched ChatGPT ID while this tab was working."""


class ResultChanged(RuntimeError):
    """The target was remounted before hover."""


class UncertainSend(RuntimeError):
    """A click may have arrived. Do not submit the same prompt again."""


class ViewerStuck(RuntimeError):
    """The tab must not be used until the bound chat is restored."""


class Paused(RuntimeError):
    """A shared cooldown interrupted composition before Send."""


class ComposerError(RuntimeError):
    """The page script refused an operation before any click. Nothing was sent."""


class ReferenceRejected(RuntimeError):
    """ChatGPT refused the planned attachment count. Nothing was sent and no reference is dropped."""


class ReferenceMismatch(RuntimeError):
    """The composer shows different, reordered or duplicated reference previews. Nothing was sent."""


class OrderUnproven(ReferenceMismatch):
    """One multi-file selection was reordered or its order cannot be proven; one-file stages fix the order."""


# Hash only local previews (blob:/data:). This never requests anything from the network.
PREVIEW_HASH_JS = r"""async (id) => {
  const hex = b => Array.from(new Uint8Array(b), x => x.toString(16).padStart(2, '0')).join('');
  const out = [];
  for (const im of document.querySelectorAll('img[data-wg-ref-slot]')) {
    const [token, index] = (im.getAttribute('data-wg-ref-slot') || '').split(':');
    if (token !== id) continue;
    const url = im.currentSrc || im.src || '';
    let hash = null, why = '';
    if (/^(?:blob|data):/i.test(url)) {
      try { hash = hex(await crypto.subtle.digest('SHA-256', await (await fetch(url)).arrayBuffer())); }
      catch (e) { why = String(e).slice(0, 80); }
    } else why = 'remote preview';
    out.push({i: Number(index), hash, why, w: im.naturalWidth, h: im.naturalHeight});
  }
  return out;
}"""


class RefFile:
    """One validated reference image for a single upload. Read-only: never opened for writing."""

    def __init__(self, path, source, roles=()):
        self.path = Path(path)
        self.name = self.path.name
        self.source = source
        self.roles = list(roles)
        self.stamp = fingerprint(self.path)
        data = self.path.read_bytes()
        head = image_header(data)
        if isinstance(head, str):
            raise ValueError(f"{self.name}: {head}")
        self.fmt, self.width, self.height = head
        self.size = len(data)
        self.sha256 = hashlib.sha256(data).hexdigest()
        ext = "." + self.name.rsplit(".", 1)[-1].lower()
        self.mime, self.ext = ("image/png", ext) if self.fmt == "PNG" else ("image/jpeg", ext)
        if fingerprint(self.path) != self.stamp:
            raise ValueError(f"{self.name} changed while it was being read")

    def unchanged(self):
        return fingerprint(self.path) == self.stamp


VIEWER_FLAGS = ("bigCount", "hostFound", "downloadsFound", "filteredByPreviousControls",
                "viewerLabels", "closeCount", "foregroundCount", "covered", "conflicts", "reusedControls")


def diagnostics(state):
    return " ".join(f"{key}={state.get(key, 'unknown')!r}" for key in VIEWER_FLAGS)


class Slot:
    def __init__(self, page, number, cfg, lock, cooldown, episode_cids=None):
        self.page = page
        self.name = f"TAB-{number}"
        self.number = number
        self.cfg = cfg
        self.lock = lock
        self.cooldown = cooldown
        self.episode_cids: Dict[str, str] = {} if episode_cids is None else episode_cids
        self.switches = 0
        # Learned on this tab: one multi-file selection lost files or could not prove their order.
        self.force_incremental = False
        self.staged_upload = False
        self.reset()

    def reset(self):
        self.episode_cids.pop(self.name, None)
        self.cid, self.count = "", 0
        self.turn = self.user_id = self.upload_id = ""
        self.text = ""
        self.refs: List[RefFile] = []
        self.ref_names: List[str] = []
        self.ref_sizes: List[int] = []
        self.ref_types: List[Tuple[str, str]] = []
        self.ref = self.resync = self.preloaded = self.bound = False
        self.candidate = ""
        self.candidate_since = 0.0

    def other_chat(self, cid):
        return next((name for name, other in self.episode_cids.items()
                     if cid and name != self.name and other == cid), "")

    def assert_epoch(self, epoch):
        if epoch != self.switches:
            raise AccountSwitched(f"{self.name}: account changed during this turn")

    @asynccontextmanager
    async def transaction(self, epoch, *, sending=False):
        # Never wait for console input or a cooldown while holding the UI lock.
        while True:
            if sending:
                await self.cooldown.wait(self.name)
            else:
                await self.cooldown.resumed.wait()
            async with self.lock:
                self.assert_epoch(epoch)
                if not self.cooldown.resumed.is_set() or (sending and self.cooldown.remaining()):
                    continue
                yield
                return

    async def inspect(self, op="state", after=False, **kwargs):
        if not after and op != "sync" and not self.cooldown.resumed.is_set():
            raise Paused("Composition paused for an account change")
        epoch = self.switches
        page = self.page
        args = dict(op=op, id=self.cid, count=self.count, after=after, turn=self.turn,
                    userId=self.user_id, bound=self.bound, text=self.text, ref=self.ref,
                    uploadId=self.upload_id, refNames=list(self.ref_names), refSizes=list(self.ref_sizes),
                    types=[list(t) for t in self.ref_types], libraryNames=list(REFERENCE_ASSETS.values()),
                    limitPattern=UPLOAD_LIMIT_PATTERN, **kwargs)
        state = await asyncio.wait_for(page.evaluate(DOM, args), 12)
        self.assert_epoch(epoch)
        if self.page is not page:
            raise RuntimeError(f"{self.name}: bound page changed")
        cid = state.get("cid") or state.get("chat", "")
        owner = self.other_chat(cid)
        if owner:
            raise SameChat(f"{self.name} landed on {owner}'s conversation {cid}")
        if state.get("error"):
            if state.get("uploadLimit"):
                raise ReferenceRejected(f"{self.name}: {state['error']}. Nothing sent; no reference was dropped.")
            detail = " " + diagnostics(state) if op == "viewer" else ""
            raise ComposerError(state["error"] + detail)
        if op in ("sync", "dismiss", "viewer"):
            return state
        if after and self.cid and cid and cid != self.cid:
            raise RuntimeError(f"Unexpected chat {cid} (expected cid={self.cid})")
        if after and state.get("matched") and cid:
            if not self.cid:
                # Do not adopt arbitrary /c/ URLs from sync or transient redirects.
                if cid != self.candidate:
                    self.candidate, self.candidate_since = cid, time.monotonic()
                elif time.monotonic() - self.candidate_since >= 1.0:
                    self.cid = cid
                    self.episode_cids[self.name] = cid
                    log(f"{self.name}: own chat locked cid={cid}")
            if self.cid:
                self.bound = True
                self.user_id = state.get("userId") or self.user_id
        notice = state.get("notice", "")
        dialog_text = state.get("dialogText", "")
        if RATE_LIMIT_DIALOG_RE.search(dialog_text):
            raise Limited(dialog_text)
        if RATE_LIMIT_RE.search(notice):
            raise Limited(notice)
        if TOO_LONG_RE.search(notice) or TOO_LONG_RE.search(dialog_text):
            raise ConversationTooLong(snippet(notice or dialog_text))
        if any(rx.search(notice) for rx in (ERROR_RE, REFUSAL_RE)):
            raise RuntimeError(snippet(notice))
        return state

    async def fresh(self):
        if self.cid or self.count:
            raise RuntimeError(f"{self.name}: refusing to replace an established chat")
        await self.page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
        self.preloaded = True

    async def upload(self, refs):
        """Attach every planned reference to one unsent composer, in plan order, before any text."""
        self.upload_id = uuid.uuid4().hex
        names, sizes = [r.name for r in refs], [r.size for r in refs]
        if not refs or len({n.casefold() for n in names}) != len(names):
            raise ValueError("Reference plan is empty or repeats a file name; identity cannot be verified")
        for ref in refs:
            if not await asyncio.to_thread(ref.unchanged):
                raise ValueError(f"Reference changed after validation: {ref.path}")
        from playwright.async_api import TimeoutError as PlaywrightTimeout

        page = self.page
        row = page.locator(
            '[role=menuitem]:visible, [role=menu] button:visible, [role=menu] label:visible, '
            '[data-radix-popper-content-wrapper] button:visible'
        ).filter(has_text=re.compile(
            r"upload from computer|upload (?:photos|files|images)|add (?:photos|files|images)|"
            r"choose files|from (?:this )?device|फाइल अपलोड", re.I)).first
        expanded = page.locator(
            '[data-wg-plus=yes][aria-expanded=true]:visible, '
            '[data-wg-plus=yes][data-state=open]:visible, '
            '[data-testid=composer-plus-btn][aria-expanded=true]:visible'
        ).first

        async def dismiss_menu():
            if await expanded.is_visible() or await row.is_visible():
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.15)

        self.ref_types = sorted({(r.mime, r.ext) for r in refs})
        stage, single = 0, self.force_incremental
        self.staged_upload = True
        while stage < len(refs):
            # The JS gate verifies exactly `stage` earlier attachments before arming the input.
            self.ref_names, self.ref_sizes = names[:stage], sizes[:stage]
            # Also covers a restored draft or a previously interrupted upload.
            await dismiss_menu()
            state = await self.inspect("input", stage=stage)
            if state.get("input"):
                batch = refs[stage:] if state.get("multiple") and not single else refs[stage:stage + 1]
                await page.locator('[data-wg-file=yes]').set_input_files([str(r.path) for r in batch], timeout=12000)
            elif state.get("plus") or state.get("shortcut"):
                batch = await self._choose_files(page, state, refs, stage, single, row, dismiss_menu, PlaywrightTimeout)
            else:
                raise RuntimeError("Upload unavailable")
            stage += len(batch)
            self.staged_upload = self.staged_upload and len(batch) == 1
            self.ref_names, self.ref_sizes = names[:stage], sizes[:stage]
            if stage < len(refs):
                log(f"{self.name}: attached {stage}/{len(refs)} reference(s); adding the next in the same composer")
                await self.wait_attached(page, stage)
                # Tag the verified attachments; the next stage proves none of them moved.
                tags = await self.inspect("refslots")
                if tags.get("moved"):
                    raise ReferenceMismatch(f"{self.name}: earlier attachments changed position. Nothing sent.")

    async def _choose_files(self, page, state, refs, stage, single, row, dismiss_menu, PlaywrightTimeout):
        try:
            # One listener covers the direct chooser, menu and shortcut.
            async with page.expect_file_chooser(timeout=12000) as info:
                if state.get("plus"):
                    try:
                        await page.locator('[data-wg-plus=yes]').click(timeout=3000)
                        for _ in range(24):
                            if info.is_done():
                                break
                            if await row.is_visible() and not info.is_done():
                                await row.click(timeout=1800)
                                break
                            await asyncio.sleep(0.1)
                    except PlaywrightTimeout:
                        pass
                    # Allow a delayed chooser event before trying the shortcut.
                    for _ in range(10):
                        if info.is_done():
                            break
                        await asyncio.sleep(0.1)
                if not info.is_done():
                    await self.foreground(page)
                    if not info.is_done():
                        await dismiss_menu()
                    for _ in range(6):
                        if info.is_done():
                            break
                        focus = await self.inspect("uploadFocus")
                        if focus.get("focused"):
                            if not info.is_done() and self.page is page:
                                await page.keyboard.press("Control+u")
                            break
                        await asyncio.sleep(0.1)
                    else:
                        if not info.is_done():
                            raise RuntimeError(f"{self.name}: upload shortcut could not focus composer")
            chooser = await info.value
            await self.foreground(page)
            # FileChooser.element can be in Playwright's utility world. Run the
            # observer in the page world where this upload was authorized.
            if not await page.evaluate("([e,id,at]) => window.__wgWatchInput?.(e,id,at) === true",
                                       [chooser.element, self.upload_id, stage]):
                raise RuntimeError("Upload chooser no longer belongs to the composer or rejects these file types")
            batch = refs[stage:] if chooser.is_multiple() and not single else refs[stage:stage + 1]
            await chooser.set_files([str(r.path) for r in batch], timeout=10000)
            return batch
        finally:
            with suppress(Exception):
                await dismiss_menu()

    async def wait_attached(self, bound, count):
        """Upload finished: right count, loaded previews, no progress, selection evidence matches the plan."""
        st, stable = {}, 0
        try:
            async with asyncio.timeout(ATTACH_TIMEOUT_BASE_SEC + ATTACH_TIMEOUT_PER_FILE_SEC * count):
                while True:
                    st = await self.inspect()
                    shown = (st.get("dialogText") or "") + "\n" + (st.get("notice") or "")
                    limit = UPLOAD_LIMIT_RE.search(shown)
                    if limit:
                        # A dialog makes the page script return early, so the count limit is read here.
                        raise ReferenceRejected(f"{self.name}: ChatGPT rejected the reference attachment count: "
                                                f"{limit[0]}. Nothing sent; no reference was dropped.")
                    if st.get("background"):
                        await self.foreground(bound)
                        stable = 0
                        continue
                    if st.get("attached") and not st.get("busy"):
                        stable += 1
                        if stable >= 3:
                            return st
                    else:
                        stable = 0
                    await asyncio.sleep(0.25)
        except TimeoutError:
            shown, picked = st.get("units", "?"), st.get("picked", "?")
            if picked == count and isinstance(shown, int) and 0 < shown < count and not self.force_incremental:
                self.force_incremental = True
                log(f"{self.name}: ChatGPT kept {shown} of {count} files from one selection; "
                    "the next attempt adds references one at a time")
            raise TimeoutError(f"{self.name}: {count} reference attachment(s) not verified (shown={shown}, "
                               f"selected={picked}, loaded={st.get('loaded')}, busy={st.get('busy')}, "
                               f"remove buttons consistent={st.get('removeOk')}, foreign names={st.get('foreign')}). "
                               "Nothing sent.") from None

    async def verify_previews(self, bound, refs):
        """Compare local preview bytes with the planned files. A definite mismatch blocks the send."""
        tags = await self.inspect("refslots")
        for _ in range(3):
            if not tags.get("background"):
                break
            await self.foreground(bound)
            tags = await self.inspect("refslots")
        if tags.get("moved"):
            self.force_incremental = True
            raise ReferenceMismatch(f"{self.name}: attachments changed position after verification. Nothing sent.")
        if tags.get("slots") is None or tags.get("count") != len(refs):
            raise ReferenceMismatch(f"{self.name}: attachment previews changed before verification "
                                    f"({tags.get('count')} shown, {len(refs)} planned). Nothing sent.")
        rows = await asyncio.wait_for(bound.evaluate(PREVIEW_HASH_JS, self.upload_id), 20)
        found = {r.get("i"): r for r in rows}
        index = {r.sha256: i for i, r in enumerate(refs)}
        hashes, verified, unverified = set(), 0, []
        for i, ref in enumerate(refs):
            row = found.get(i) or {}
            digest = row.get("hash")
            if digest:
                if digest in hashes:
                    raise ReferenceMismatch(f"{self.name}: duplicate attachment preview at position {i + 1}. Nothing sent.")
                hashes.add(digest)
                if digest == ref.sha256:
                    verified += 1
                    continue
                if digest in index:
                    # Adding one file per selection fixes the order by construction.
                    self.force_incremental = True
                    raise OrderUnproven(f"{self.name}: attachment order mismatch, position {i + 1} shows "
                                            f"{refs[index[digest]].name} instead of {ref.name}. Nothing sent.")
            w, h = row.get("w") or 0, row.get("h") or 0
            if w and h:
                ratio = w / h
                own = abs(ratio / (ref.width / ref.height) - 1)
                other = [j for j, r in enumerate(refs) if j != i and abs(ratio / (r.width / r.height) - 1) <= 0.02]
                if own > 0.08 and other:
                    self.force_incremental = True
                    raise ReferenceMismatch(f"{self.name}: preview {i + 1} has the shape of {refs[other[0]].name}, "
                                            f"not {ref.name}. Nothing sent.")
            unverified.append(f"{i + 1}:{row.get('why') or 'transformed preview'}")
        if unverified and len(refs) > 1 and not self.staged_upload:
            # Without matching preview bytes a multi-file selection does not prove the attached order.
            self.force_incremental = True
            raise OrderUnproven(f"{self.name}: attachment order cannot be proven from previews "
                                f"({', '.join(unverified)}). Nothing sent.")
        detail = f"{verified}/{len(refs)} preview hashes match in order"
        if unverified:
            detail += ("; not hash-verifiable " + ", ".join(unverified) +
                       " (order fixed by one-file stages; names, sizes and count verified)")
        log(f"{self.name}: references verified: {detail}")
        return verified

    async def foreground(self, bound):
        if self.page is not bound or bound.is_closed():
            raise RuntimeError(f"{self.name}: bound tab changed or closed. Nothing sent.")
        await bound.bring_to_front()
        visible = await self.page.wait_for_function(
            "() => document.visibilityState === 'visible'", timeout=5000, polling=100)
        await visible.dispose()
        if self.page is not bound:
            raise RuntimeError(f"{self.name}: page binding changed. Nothing sent.")

    async def clear_draft(self, bound):
        # Reuse the same scoped keyboard and focus checks as prompt insertion.
        await self.native_paste(bound, clear_only=True)
        state = {}
        for round_no in range(2):
            for _ in range(12):
                await asyncio.sleep(0.15)
                state = await self.inspect()
                if state.get("editor") and not state.get("hasDraft"):
                    return
            if round_no == 0:
                # Ctrl+A + Backspace left text: press Delete, then clear the same editor in the DOM.
                await self.foreground(bound)
                if (await self.inspect("focused")).get("focused"):
                    await self.page.keyboard.press("Delete")
                await self.inspect("clearDraft")
        raise RuntimeError(f"{self.name}: restored draft did not clear "
                           f"(source={state.get('draftSource') or state.get('source', '-')}, "
                           f"left={state.get('draftPreview', '')!r})")

    async def clear_composer(self, bound):
        await self.foreground(bound)
        stable = 0
        for _ in range(60):
            state = await self.inspect("cleanup")
            if state.get("background"):
                await self.foreground(bound)
            elif state.get("preview"):
                await bound.locator('[data-wg-preview=yes]').hover(timeout=2000)
            elif state.get("editor") and not state.get("busy"):
                if state.get("hasDraft"):
                    await self.clear_draft(bound)
                elif state.get("empty"):
                    stable += 1
                    if stable >= 2:
                        return
                    await asyncio.sleep(0.25)
                    continue
            stable = 0
            await asyncio.sleep(0.25)
        raise RuntimeError(f"{self.name}: composer did not clear")

    async def clean_start(self):
        # Let hydration finish before clearing a restored draft or uploading.
        await self.foreground(self.page)
        stable = 0
        for _ in range(32):
            await asyncio.sleep(0.25)
            state = await self.inspect()
            stable = stable + 1 if state.get("editor") and not state.get("busy") else 0
            if stable >= 6:
                if not state.get("empty") or state.get("hasDraft"):
                    await self.clear_composer(self.page)
                return
            if state.get("dialogText"):
                return

    async def native_paste(self, bound, *, clear_only=False):
        """Use browser input on this tab only. No OS clipboard and no Enter."""
        await self.foreground(bound)
        target = await self.inspect("native")
        if not target.get("pasteId"):
            raise RuntimeError(f"{self.name}: no scoped native editor")
        token = target["pasteId"]
        ed_locator = self.page.locator(f'[data-wg-edit="{token}"]')
        await ed_locator.click(timeout=5000)

        async def verify_focus():
            if self.page is not bound or bound.is_closed():
                raise RuntimeError(f"{self.name}: native target tab changed")
            status = await self.inspect("focused", pasteId=token)
            if not status.get("focused"):
                raise RuntimeError(f"{self.name}: native keyboard focus left the composer")

        await verify_focus()
        await self.page.keyboard.press("Control+A")
        await verify_focus()
        await self.page.keyboard.press("Backspace")
        await verify_focus()
        if not clear_only:
            await self.page.keyboard.insert_text(self.text)
        return target

    async def click_primary(self, bound, token):
        if self.page is not bound or bound.is_closed():
            raise RuntimeError(f"{self.name}: primary button tab changed")
        try:
            await bound.locator(f'[data-wg-submit="{token}"]').click(timeout=5000)
            if not await bound.evaluate("id => window.__wgClickResult === id", token):
                raise UncertainSend(f"{self.name}: primary click was not confirmed")
        finally:
            with suppress(Exception):
                await bound.evaluate("() => window.__wgCancelSubmit?.()")

    async def restore(self):
        if self.page.is_closed():
            self.page = await self.page.context.new_page()
            self.preloaded = False
            self.resync = True
        if self.cid:
            expected = HOME + "c/" + self.cid
            if self.resync or self.page.url.split("?", 1)[0].rstrip("/") != expected:
                await self.page.goto(expected, wait_until="domcontentloaded", timeout=60000)
            current = await self.inspect("sync")
            if current.get("cid") != self.cid:
                raise RuntimeError(f"Could not restore {self.name} (expected cid={self.cid})")
            if current.get("viewer"):
                await self.close_viewer(self.page)
        elif self.count:
            # A fast explicit limit may arrive before the first redirect settles.
            current = await self.inspect("sync")
            if current.get("cid") and current["cid"] == self.candidate:
                self.cid = current["cid"]
                self.episode_cids[self.name] = self.cid
            elif current["href"].split("?", 1)[0] == HOME and not current["users"] and self.resync:
                self.count = 0
                self.preloaded = True
            else:
                raise UncertainSend(f"{self.name}: cannot safely recover the first conversation")
        elif not self.preloaded:
            await self.fresh()
        self.preloaded = self.resync = False

    async def send(self, refs, epoch=None):
        if epoch is None:
            epoch = self.switches
        async with self.transaction(epoch, sending=True):
            # Every attempt starts from an empty composer and rebuilds the complete reference set.
            self.refs = list(refs)
            self.ref = bool(self.refs)
            self.ref_names, self.ref_sizes, self.ref_types = [], [], []
            self.upload_id = ""
            recovering = self.resync
            await self.restore()
            bound = self.page
            await self.foreground(bound)
            if not self.cid:
                await self.clean_start()
            missing_since = None
            modal_reported = False
            async with asyncio.timeout(float(self.cfg["composer_wait_sec"])):
                while True:
                    st = await self.inspect()
                    if st.get("background"):
                        await self.foreground(bound)
                        continue
                    if st.get("dialogText") and not modal_reported:
                        log(f"{self.name}: a dialog is covering the composer. Close it in Brave to continue.")
                        modal_reported = True
                    if st.get("scopePending"):
                        missing_since = missing_since or time.monotonic()
                        if time.monotonic() - missing_since >= 15:
                            raise RuntimeError(f"{self.name}: no scoped composer buttons within 8 levels. Nothing sent.")
                    else:
                        missing_since = None
                    if st.get("editor") and not st["busy"]:
                        break
                    await asyncio.sleep(0.5)
            if recovering or not st.get("empty") or st.get("hasDraft"):
                await self.clear_composer(bound)
                st = await self.inspect()
            if not st.get("editor") or not st.get("empty") or st.get("hasDraft") or st.get("busy"):
                raise RuntimeError("Unexpected draft or attachment before composing")
            if self.refs:
                for again in range(2):
                    await self.upload(self.refs)
                    await self.wait_attached(bound, len(self.refs))
                    try:
                        await self.verify_previews(bound, self.refs)
                        break
                    except OrderUnproven as exc:
                        if again or self.staged_upload:
                            raise
                        # Same unsent composer, same try: clear it and attach one file per selection.
                        log(f"{exc} Clearing the composer and attaching one file at a time.")
                        await self.clear_composer(bound)
            before = None
            expected_units = len(self.text.encode("utf-16-le")) // 2
            for attempt in range(1, 4):
                if attempt > 1:
                    log(f"{self.name}: native input attempt {attempt}/3")
                pasted = await self.native_paste(bound)
                if not pasted.get("pasted") or not pasted.get("pasteId"):
                    raise RuntimeError(f"{self.name}: no verified paste in bound tab")
                if before is None:
                    before = pasted.get("before", "")
                binding = dict(before=before, pasteId=pasted["pasteId"])
                start = time.monotonic()
                deadline = time.monotonic() + 90
                stable = 0
                misses = 0
                while time.monotonic() < deadline:
                    await asyncio.sleep(0.45)
                    if self.page is not bound:
                        raise RuntimeError(f"{self.name}: page changed during readback")
                    st = await self.inspect(**binding)
                    if st.get("background"):
                        await self.foreground(bound)
                        stable = 0
                        continue
                    if st.get("scopePending"):
                        stable = 0
                        continue
                    if not st.get("exact"):
                        stable = 0
                        misses += 1
                        # Wait for editor remounts before replacing the existing draft.
                        if misses < 4:
                            continue
                        log(f"{self.name}: readback mismatch {attempt}/3, "
                            f"paste={pasted.get('editorTag')}#{pasted.get('editorId')} "
                            f"live={st.get('editorTag', 'missing')}#{st.get('editorId', '-')} "
                            f"live UTF-16 units={st.get('length', 0)} expected={expected_units} "
                            f"source={st.get('source', '-')}")
                        break
                    misses = 0
                    if (attempt < 3 and time.monotonic() - start > 6 and
                            st.get("attached") and not st.get("busy") and not st.get("ready")):
                        log(f"{self.name}: text matched but Send is inactive. Retrying native input.")
                        break
                    stable = stable + 1 if st.get("ready") else 0
                    if stable >= 3:
                        await self.foreground(bound)
                        if self.cooldown.remaining() or not self.cooldown.resumed.is_set():
                            raise Paused("Cooldown started before Send")
                        try:
                            check = await self.inspect("send", **binding)
                            if check.get("locatorSend"):
                                await self.click_primary(bound, binding["pasteId"])
                                check = {"clicked": True}
                        except (Limited, ConversationTooLong, SameChat, Paused, ReferenceRejected):
                            raise
                        except ComposerError as exc:
                            # Returned by the page script before its click: certainly not sent.
                            raise RuntimeError(f"{self.name}: Send refused before clicking, nothing sent. {exc}") from exc
                        except Exception as exc:
                            raise UncertainSend(f"{self.name}: no Send acknowledgement. {exc}") from exc
                        if check.get("clicked"):
                            self.count += 1
                            self.turn = binding["pasteId"]
                            self.bound, self.user_id = False, ""
                            log(f"{self.name}: sent once, verified {len(self.text)} characters via {st['source']}")
                            # The first user bubble and conversation must agree before
                            # the other tab can acquire this conversation id.
                            if not self.cid:
                                until = time.monotonic() + 12
                                while time.monotonic() < until and not self.cid:
                                    try:
                                        await self.inspect(after=True)
                                    except Exception as exc:
                                        if not transient_navigation(exc):
                                            raise
                                    if not self.cid:
                                        await asyncio.sleep(0.25)
                            return
                        stable = 0
                else:
                    raise TimeoutError(f"Upload or Send not ready, nothing sent. "
                                       f"refs={len(self.refs)} verified={st.get('attached')} "
                                       f"busy={st.get('busy')} live={st.get('editorTag')}#{st.get('editorId')} "
                                       f"UTF-16 units={st.get('length')}")
            raise ValueError("Integrity gate failed after 3 attempts, nothing sent")

    async def close_viewer(self, page):
        """Dismiss and verify the bound chat, including asynchronous portal teardown."""
        if page is not self.page or page.is_closed():
            raise ViewerStuck(f"{self.name}: page closed during viewer cleanup")
        state = {}
        for phase in range(2):
            if phase:
                log(f"{self.name}: viewer did not close cleanly. Restoring cid={self.cid}")
                await page.goto(HOME + "c/" + self.cid, wait_until="domcontentloaded", timeout=60000)
            stable = 0
            clicked = escaped = False
            for i in range(36):
                state = await self.inspect("dismiss", True)
                if not state["open"] and state["chatBack"]:
                    stable += 1
                    if stable >= 4:
                        await page.evaluate("""() => {
                            delete window.__wgViewer;
                            for(const b of document.querySelectorAll('[data-wg-close]'))
                                b.removeAttribute('data-wg-close');
                        }""")
                        return
                else:
                    stable = 0
                    if state["close"] and not clicked:
                        clicked = True
                        try:
                            await page.locator('[data-wg-close=yes]').click(timeout=2000)
                        except Exception as exc:
                            log(f"{self.name}: Close viewer click failed ({short_err(exc)})")
                    elif state["open"] and not escaped and (not clicked or i >= 6):
                        escaped = True
                        await page.keyboard.press("Escape")
                await asyncio.sleep(0.18)
        raise ViewerStuck(f"{self.name}: cannot verify closed viewer in cid={self.cid}, state={state}")

    async def download(self, result, folder, epoch=None):
        if epoch is None:
            epoch = self.switches
        key = result["key"]
        if not self.cid or result.get("cid") != self.cid or not self.bound:
            raise RuntimeError("Download has no confirmed turn and conversation")
        async with self.transaction(epoch):
            page = self.page
            await self.foreground(page)
            viewer = False
            owner_labels = ""
            action = {}
            failure = None

            async def click(kind, token):
                locator = page.locator(f'[data-wg-{kind}="{token}"]')
                try:
                    await locator.click(timeout=6000)
                    if not await page.evaluate("t => window.__wgClicked === t", token):
                        raise RuntimeError(f"Rejected stale {kind} click")
                finally:
                    with suppress(Exception):
                        await page.evaluate("() => window.__wgDisarm?.()")

            try:
                # Reacquire the current card after other-tab activity or virtualization.
                current = await self.inspect(after=True)
                if current.get("key") != key:
                    raise ResultChanged("The card changed before hover")
                target = page.locator(f'[data-wg-result="{key}"]')
                await target.scroll_into_view_if_needed(timeout=6000)
                await target.hover(timeout=6000)
                for _ in range(5):
                    await asyncio.sleep(0.25)
                    action = await self.inspect("download", True, key=key)
                    owner_labels = action.get("ownerLabels", owner_labels)
                    if action.get("button"):
                        break
                else:
                    action = await self.inspect("openViewer", True, key=key)
                    owner_labels = action.get("ownerLabels", owner_labels)
                    if action.get("viewer"):
                        # Arm cleanup before the click. Even a click timeout can open the portal.
                        viewer = True
                        await click("open", action["token"])
                        deadline = time.monotonic() + 25
                        while time.monotonic() < deadline:
                            await asyncio.sleep(0.25)
                            action = await self.inspect("viewer", True, key=key)
                            if action.get("button"):
                                break
                if not action.get("button"):
                    raise RuntimeError("No confirmed official Download button for this image")
                log(f"{self.name}: clicking official Download ({'viewer' if viewer else 'hover'})")
                async with page.expect_download(timeout=45000) as event:
                    await click("download", action["token"])
                download = await event.value
                # Keep the viewer alive until Chromium has finished transferring the file.
                with tempfile.TemporaryDirectory(dir=folder) as work:
                    tmp = Path(work) / "original.part"
                    try:
                        await asyncio.wait_for(download.save_as(str(tmp)), 300)
                        error = await asyncio.wait_for(download.failure(), 10)
                        if error:
                            raise OSError(f"Browser download failed: {error}")
                        data = tmp.read_bytes()
                        png, w, h = await asyncio.to_thread(decode, data)
                        if w < result["w"] or h < result["h"]:
                            raise ValueError(f"Download {w}x{h} smaller than the generated result")
                        return png
                    except BaseException:
                        with suppress(Exception):
                            await asyncio.wait_for(download.cancel(), 5)
                        raise
            except (Limited, SameChat, ConversationTooLong, ResultChanged):
                raise
            except Exception as exc:
                detail = str(exc)
                if "bigCount=" not in detail:
                    detail += f" ownerLabels=[{owner_labels}] " + diagnostics(action)
                failure = RuntimeError(detail)
                raise failure from exc
            finally:
                if viewer:
                    try:
                        await self.close_viewer(page)
                    except Exception as exc:
                        raise ViewerStuck(f"{failure or diagnostics(action)}. Viewer cleanup failed: {exc}") from exc

    async def generate(self, n, prompt, folder, plan=None, refs=()):
        if (n % 2 == 1) != (self.number == 1):
            raise RuntimeError(f"Wrong slot for IMG-{n:02}")
        epoch = self.switches
        refs = list(refs)
        if (plan is None and refs) or (plan is not None and len(plan.refs) != len(refs)):
            raise RuntimeError(f"IMG-{n:02}: {len(refs)} files resolved for "
                               f"{len(plan.refs) if plan else 0} planned references. Nothing sent.")
        self.text = message(n, prompt, plan)
        listing = "; ".join(f"{i}. {r.name} [{', '.join(r.roles) or r.source}]" for i, r in enumerate(refs, 1))
        log(f"{self.name}: IMG-{n:02} generating with {len(refs)} reference(s)" + (f": {listing}" if refs else ""))
        await self.send(refs, epoch)
        self.assert_epoch(epoch)
        deadline = time.monotonic() + float(self.cfg["generation_timeout_sec"])
        next_log = time.monotonic() + 20
        next_foreground = time.monotonic() + 45
        key, since = None, 0.0
        stalled_since = None
        reloads = transient = retries = 0
        while time.monotonic() < deadline:
            await asyncio.sleep(1)
            paused = time.monotonic()
            await self.cooldown.resumed.wait()
            deadline += time.monotonic() - paused
            self.assert_epoch(epoch)
            try:
                result = await self.inspect(after=True)
                transient = 0
            except Exception as exc:
                if transient_navigation(exc) and transient < 3:
                    transient += 1
                    key = None
                    continue
                raise
            now = time.monotonic()
            stalled = (self.cid and self.bound and result.get("matched") and not result.get("images")
                       and not result.get("stop") and not BUSY_TEXT_RE.search(result.get("notice", "")))
            if stalled and self.user_id:
                stalled_since = stalled_since or now
                if now - stalled_since >= 45 and reloads < 2:
                    async with self.transaction(epoch):
                        check = await self.inspect(after=True)
                        if check.get("matched") and not check.get("images") and not check.get("stop"):
                            log(f"{self.name} IMG-{n:02}: stalled, reloading bound chat ({reloads + 1}/2)")
                            await self.page.reload(wait_until="domcontentloaded", timeout=60000)
                            reloads += 1
                    stalled_since = key = None
                    continue
            else:
                stalled_since = None
            if now >= next_foreground:
                if not result.get("images") and (not result.get("stop") or not result.get("matched")):
                    async with self.transaction(epoch):
                        await self.foreground(self.page)
                next_foreground = time.monotonic() + 45
            if now >= next_log:
                log(f"{self.name} IMG-{n:02} waiting: turn={self.count} users={result.get('users', 0)} "
                    f"replies={result.get('replies', 0)} images={result.get('images', 0)} "
                    f"stop={result.get('stop', False)} cid={result.get('chat') or '-'} "
                    f"matched={result.get('matched', False)}")
                next_log = now + 20
            if key != result.get("key"):
                key, since = result.get("key"), now
            if key and self.bound and self.cid and now - since >= 4:
                try:
                    return await self.download(result, folder, epoch)
                except (Limited, SameChat, ConversationTooLong, ViewerStuck, AccountSwitched):
                    raise
                except Exception as exc:
                    if retries or time.monotonic() >= deadline:
                        raise
                    retries += 1
                    log(f"{self.name} IMG-{n:02}: retrying Download on the same turn ({exc})")
                    key = None
        if not self.bound:
            raise UncertainSend(f"{self.name}: could not confirm the submitted turn. No automatic resend.")
        raise TimeoutError(f"{self.name}: no stable result for turn {self.count} in {self.cid}")


def transient_navigation(exc):
    return any(s in str(exc) for s in ("Execution context was destroyed", "because of a navigation"))


SWITCH_PROMPT = (
    "RATE LIMIT HIT on current ChatGPT ID. To switch account now: log out & log into another ChatGPT ID "
    "in Brave, then type 's' + ENTER to resume immediately in fresh chats. "
    "Or press ENTER alone to wait out the cooldown."
)


def resolve_references(plan, folder, library, seen, stamps):
    """Validated files for one plan, aligned 1:1 with plan.refs. Episode files come only from this folder."""
    refs, digests = [], {}
    for ref in plan.refs:
        if ref.image is not None:
            m = ref.image
            if m not in seen:
                raise RuntimeError(f"IMG-{plan.n:02d} needs IMG-{m:02d}, which is not saved and validated yet")
            path = output(folder, m)
            if path.is_symlink() or path.is_junction() or path.resolve().parent != folder.resolve():
                raise ValueError(f"Refusing redirected reference {path}")
            stamp = fingerprint(path)
            if stamp != stamps.get(m):
                # Replaced on disk since validation: re-validate before it may guide another image.
                if stamp is None or not valid(path):
                    raise ValueError(f"IMG-{m:02d} changed and is no longer a valid anchor: {path.name}")
                log(f"IMG-{m:02d} changed on disk since validation; re-validated before use")
                stamps[m] = stamp
            item = RefFile(path, "CURRENT EPISODE", ref.roles)
        else:
            status = library.verified.get(ref.asset)
            if status is None:
                raise RuntimeError(f"Permanent reference {REFERENCE_ASSETS[ref.asset]} was not verified before startup")
            if fingerprint(status.path) != status.stamp:
                raise ValueError(f"Permanent reference changed during the run: {status.path}")
            item = RefFile(status.path, ref.source, ref.roles)
        if item.sha256 in digests:
            raise ValueError(f"IMG-{plan.n:02d}: {item.name} is byte-identical to {digests[item.sha256]}; "
                             "the same picture would be attached twice")
        digests[item.sha256] = item.name
        refs.append(item)
    return refs


async def episode(context, cfg, folder, items, cooldown, pages, preloaded=False, scan=None, plans=None, library=None):
    if len(pages) != 2 or pages[0] is pages[1] or any(p.context is not context for p in pages):
        raise RuntimeError("Two distinct Brave pages in the same profile are required")
    seen, pending = scan if scan is not None else await asyncio.to_thread(inventory, folder, items, report=True)
    if not pending:
        return
    if plans is None:
        raise RuntimeError(f"{folder.name}: no reference plans")
    library = library or ReferenceLibrary(folder.parent)
    blocks = effective_blocks(plans, set(seen))
    blocked = [f"IMG-{n:02d}: " + "; ".join(blocks[n]) for n in sorted(pending) if n in blocks]
    if blocked:
        raise ValueError(f"{folder.name}: reference plan blocked, nothing sent:\n" + "\n".join(blocked))
    needed = sorted({k for n in pending for k in plans[n].assets} - set(library.verified))
    if needed:
        problem = library.directory_problem()
        problems = [problem] if problem else await asyncio.to_thread(library.verify, needed)
        if problems:
            raise ValueError(f"{folder.name}: permanent references unavailable, nothing sent:\n" + "\n".join(problems))
    stamps = {n: fingerprint(output(folder, n)) for n in seen}
    rejected: Dict[int, str] = {}
    # As in the former IMG-01 phase and the phase after it, every image gets its own first try plus two catch-ups,
    # counted per image: a dependent never spends a try while it waits for a missing reference.
    attempts: collections.Counter = collections.Counter()
    ui = asyncio.Lock()
    save = asyncio.Lock()
    episode_cids: Dict[str, str] = {}
    slots = [Slot(p, i, cfg, ui, cooldown, episode_cids) for i, p in enumerate(pages, 1)]
    for slot in slots:
        slot.preloaded = preloaded
    switch_lock = asyncio.Lock()
    revision = 0

    async def switch_account():
        # Caller holds the UI lock. Invalidate pending evaluations before navigating either tab.
        for slot in slots:
            slot.switches += 1
            slot.reset()
        episode_cids.clear()
        cooldown.until = 0.0
        log(f"Switching ChatGPT ID. Restarting both chats for {len(pending)} unsaved image(s)")
        for slot in slots:
            if slot.page.is_closed():
                slot.page = await context.new_page()
            await slot.fresh()
        pages[:] = [s.page for s in slots]

    async def offer_switch(slot, error, epoch, observed):
        nonlocal revision
        async with switch_lock:
            if slot.switches != epoch:
                return
            if observed != revision:
                if cooldown.remaining():
                    cooldown.mark(str(error), slot.name)
                return
            cooldown.resumed.clear()
            cooldown.mark(str(error), slot.name)
            try:
                # Finish any in-flight UI operation before inviting a manual login change.
                async with ui:
                    pass
                try:
                    reply = await asyncio.to_thread(input, f"\n{SWITCH_PROMPT}\n> ")
                except EOFError:
                    reply = ""
                if reply.strip().lower() == "s":
                    async with ui:
                        await switch_account()
                else:
                    log("Waiting out the shared cooldown on this ChatGPT ID.")
                revision += 1
            finally:
                cooldown.resumed.set()

    async def produce(slot, n, retry):
        dst = output(folder, n)
        plan = plans[n]
        waits = 0
        while True:
            epoch, observed = slot.switches, revision
            try:
                # Re-resolved for every attempt: a retry rebuilds and re-verifies the complete set.
                refs = await asyncio.to_thread(resolve_references, plan, folder, library, seen, stamps)
                data = await slot.generate(n, items[n], folder, plan, refs)
                slot.assert_epoch(epoch)
                break
            except Paused:
                await cooldown.resumed.wait()
                continue
            except Limited as exc:
                if epoch != slot.switches:
                    continue
                slot.resync = True
                await offer_switch(slot, exc, epoch, observed)
                if epoch == slot.switches:
                    waits += 1
                    if retry or waits > MAX_RATE_LIMIT_WAITS_PER_ITEM:
                        raise
            except Exception:
                if epoch == slot.switches:
                    raise
                log(f"{slot.name}: IMG-{n:02} restarting after the ChatGPT ID switch")
        async with save:
            dh = await asyncio.to_thread(dhash_bits, data)
            if dh is None:
                raise ValueError("Cannot hash downloaded image")
            for prev, other in seen.items():
                if hamming(dh, other) <= DHASH_DUP_MAX_BITS:
                    raise ValueError(f"Possible duplicate IMG-{n:02} vs IMG-{prev:02}. Rejected.")
            for key in plan.assets:
                other = library.dhashes.get(key)
                if other is not None and hamming(dh, other) <= DHASH_DUP_MAX_BITS:
                    raise ValueError(f"IMG-{n:02} is a near copy of reference {REFERENCE_ASSETS[key]}. Rejected.")
            try:
                await asyncio.to_thread(atomic, dst, data, expected=pending[n])
                if not await asyncio.to_thread(valid, dst):
                    raise OSError(f"Saved PNG validation failed: {dst}")
            except Exception as exc:
                raise SaveFailed(f"Cannot safely save {dst}: {exc}") from exc
            seen[n] = dh
            stamps[n] = fingerprint(dst)
            del pending[n]
            log(f"{slot.name}: SAVED {dst.name}")
            if n == 1:
                log(f"Master verified: {dst.name}. TAB-1 odd / TAB-2 even.")

    class Round:
        def __init__(self, numbers):
            self.scheduled, self.done, self.failed = set(numbers), set(), set()
            self.tick = asyncio.Event()

        def notify(self):
            tick, self.tick = self.tick, asyncio.Event()
            tick.set()

    async def next_ready(slot, queue, state):
        """First queued item whose dependencies are saved. Items whose dependency failed wait for a later round."""
        noted = set()
        while queue:
            tick = state.tick
            for n in list(queue):
                waiting = [d for d in plans[n].deps if d not in seen]
                if not waiting:
                    return n
                dead = [d for d in waiting if d in state.failed or d in rejected or d not in state.scheduled
                        or d in state.done]
                if dead:
                    queue.remove(n)
                    state.failed.add(n)
                    state.done.add(n)
                    log(f"{slot.name}: IMG-{n:02} deferred, it needs IMG-{dead[0]:02d} which is not available this round")
                    state.notify()
                    continue
                if n not in noted:
                    noted.add(n)
                    log(f"{slot.name}: IMG-{n:02} waiting for " + ", ".join(f"IMG-{d:02d}" for d in waiting))
            if queue:
                await tick.wait()
        return None

    async def worker(slot, numbers, state):
        queue = list(numbers)
        try:
            while queue:
                n = await next_ready(slot, queue, state)
                if n is None:
                    return
                queue.remove(n)
                retry = attempts[n]
                attempts[n] += 1
                try:
                    await produce(slot, n, retry)
                except (SameChat, ConversationTooLong, ViewerStuck, UncertainSend, SaveFailed):
                    # A third chat or an unconfirmed resend would violate the episode contract.
                    raise
                except ReferenceRejected as exc:
                    slot.resync = True
                    rejected[n] = str(exc)
                    state.failed.add(n)
                    log(f"{slot.name}: IMG-{n:02} stopped: {exc}")
                except Exception as exc:
                    slot.resync = True
                    state.failed.add(n)
                    reason = " ".join(str(exc).split()) or "Timed out waiting for the composer, upload or result"
                    log(f"{slot.name}: IMG-{n:02} failed ({type(exc).__name__}) {reason}")
                finally:
                    state.done.add(n)
                    state.notify()
        finally:
            for n in queue:
                state.done.add(n)
            state.notify()

    def hopeless(n, seen_deps=()):
        """True when an image can never run: its own budget is spent or a reference can never exist."""
        if n in rejected or attempts[n] >= 3:
            return True
        return any(d in pending and d not in seen_deps and hopeless(d, seen_deps + (n,)) for d in plans[n].deps)

    async def complete(numbers):
        round_no = 0
        while True:
            missing = [n for n in numbers if n in pending and not hopeless(n)]
            if not missing:
                break
            if round_no:
                log(f"Catch-up round {round_no}: " + ", ".join(f"IMG-{n:02} (try {attempts[n] + 1}/3)" for n in missing))
            before = sum(attempts.values())
            state = Round(missing)
            workers = [asyncio.create_task(worker(slots[i], [n for n in missing if n % 2 == 1 - i], state))
                       for i in range(2)]
            try:
                await asyncio.gather(*workers)
            finally:
                for task in workers:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                pages[:] = [slot.page for slot in slots]
            round_no += 1
            if sum(attempts.values()) == before:
                break               # nothing could start: every remaining image waits for a missing reference
        missing = [n for n in numbers if n in pending]
        if missing:
            labels = ", ".join(f"IMG-{n:02}" for n in missing)
            why = "".join(f"\n  IMG-{n:02}: {rejected[n]}" for n in missing if n in rejected)
            raise RuntimeError(f"{folder.name}: still missing after up to 3 tries per image: {labels}{why}")

    if 1 in seen:
        log(f"Master verified: {output(folder, 1).name}. TAB-1 odd / TAB-2 even.")
    # One dependency-aware pass: an image waits only for the generated references it actually uses.
    await complete(sorted(items))
    _, missing = await asyncio.to_thread(inventory, folder, items)
    if missing:
        raise ValueError(f"Incomplete or duplicate episode outputs in {folder}: {list(missing)}")


class SaveFailed(RuntimeError):
    """Do not spend further generations when the file cannot be safely committed."""


PROFILE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
PROFILE_PORT_SPAN = 10


def windows_profiles():
    """Fixed ports may lack DevToolsActivePort and Brave can deny getBrowserCommandLine."""
    if os.name != "nt":
        return {}
    command = """Get-CimInstance Win32_Process -Filter "Name='brave.exe'" |
        Where-Object { $_.CommandLine -match '--remote-debugging-port=' -and $_.CommandLine -notmatch '--type=' } |
        Select-Object -ExpandProperty CommandLine"""
    try:
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                               "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; " + command],
                              capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        profiles = {}
        for line in proc.stdout.decode("utf-8-sig").splitlines():
            port = re.search(r"--remote-debugging-port=(\d+)", line)
            arg = re.search(r'"--user-data-dir=([^"]+)"|--user-data-dir=(?:"([^"]+)"|(\S+))', line)
            if port and arg:
                profiles.setdefault(int(port[1]), set()).add(Path(next(x for x in arg.groups() if x)).resolve())
        return profiles
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return {}


def profile_cdp_port(profile):
    for name in ("DevToolsActivePort", ".wg-cdp-port"):
        try:
            port_text, browser_id = (profile / name).read_text(encoding="utf-8").split()[:2]
            port = int(port_text)
            if endpoint_id(port) == browser_id:
                return port
        except (OSError, ValueError):
            continue
    return None


def choose_port(cfg, default_profile, named):
    profile = Path(cfg["brave_chatgpt_profile_dir"]).resolve()
    first = int(cfg["remote_debugging_port"])
    if not 1 <= first <= 65535 or (named and first + PROFILE_PORT_SPAN - 1 > 65535):
        raise ValueError("Invalid CDP port range")
    ports = range(first + 1, first + PROFILE_PORT_SPAN) if named and profile != default_profile else [first]
    running = profile_cdp_port(profile)
    if running and running in ports:
        return running, True
    active = windows_profiles()
    free = None
    for port in ports:
        if active.get(port) == {profile} and endpoint_id(port):
            return port, True
        if free is None and port not in active and port_available(port):
            free = port
    if free is None:
        raise RuntimeError(f"No isolated CDP port available for {profile}. Check running Brave profiles.")
    return free, False


async def connect(p, cfg, default_profile, named):
    port, running = await asyncio.to_thread(choose_port, cfg, default_profile, named)
    profile = Path(cfg["brave_chatgpt_profile_dir"]).resolve()
    log(f"  CDP port   : {port} ({profile.name})")
    if not running:
        exe = resolve_brave_executable(cfg["brave_executable_path"])
        if not exe:
            raise RuntimeError("Brave executable missing and no matching CDP endpoint")
        profile.mkdir(parents=True, exist_ok=True)
        launch_brave_detached(exe, port, profile, "about:blank")
        for _ in range(60):
            if await asyncio.to_thread(endpoint_id, port):
                break
            await asyncio.sleep(0.5)
        else:
            raise RuntimeError(f"Brave did not open CDP port {port} for {profile}")
    browser_id = await asyncio.to_thread(endpoint_id, port)
    if not browser_id:
        raise RuntimeError(f"CDP endpoint {port} disappeared")
    browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=30000)
    if not browser.contexts:
        raise RuntimeError("Missing default Brave profile context")
    session = await browser.new_browser_cdp_session()
    try:
        try:
            args = (await session.send("Browser.getBrowserCommandLine"))["arguments"]
        except Exception:
            args = []
        dirs = {Path(x.split("=", 1)[1].strip('"')).resolve() for x in args if x.startswith("--user-data-dir=")}
        if not dirs:
            dirs = (await asyncio.to_thread(windows_profiles)).get(port, set())
        if dirs and dirs != {profile}:
            raise RuntimeError(f"CDP profile mismatch, expected {profile}")
        if not dirs and not running:
            log(f"CDP cannot read Brave's command line. Verify {profile} at the login prompt.")
        if await asyncio.to_thread(endpoint_id, port) != browser_id:
            raise RuntimeError("Brave changed while connecting")
        if dirs:
            atomic(profile / ".wg-cdp-port", f"{port}\n{browser_id}\n".encode())
    finally:
        await session.detach()
    return browser.contexts[0]


def episode_folder(base, path):
    """The folder prepare() uses for this story, computed without creating anything."""
    return base / (build_ep_slug(path.stem) + "_IMAGES")


def light_png_ok(path):
    """Standard-library mirror of decode(): PNG signature and trailer, portrait, minimum side, size."""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    head = image_header(data)
    if isinstance(head, str) or head[0] != "PNG":
        return False
    _, w, h = head
    return min(w, h) >= MIN_IMAGE_SIDE and h > w and len(data) > 50 * 1024


def validate_reference_config(cfg):
    aliases = cfg.get("wo_gali_ghost_aliases", [])
    if not isinstance(aliases, list) or not all(isinstance(a, str) and a.strip() for a in aliases):
        raise ValueError("config.json: wo_gali_ghost_aliases must be a list of non-empty phrases")
    design = cfg.get("thumbnail_design_map", {})
    if not isinstance(design, dict):
        raise ValueError("config.json: thumbnail_design_map must map a design letter to a registered poster")
    for letter, target in design.items():
        kind, value = resolve_token(str(target))
        if not re.fullmatch(r"[A-Za-z]", str(letter)) or kind != "asset" or value not in POSTER_ASSETS:
            raise ValueError(f"config.json: thumbnail_design_map {letter!r}: {target!r} is not a registered poster")


def report_library(library):
    print(f"\nPERMANENT REFERENCE LIBRARY: {library.root}")
    problem = library.directory_problem()
    print("  Directory: " + (problem or "FOUND (read-only; never created, renamed or modified)"))
    statuses = {}
    for key, name in REFERENCE_ASSETS.items():
        statuses[key] = library.check(key)
        print(f"  {key:<18} {name!r:<42} {statuses[key].describe()}")
    return statuses


def report_plans(base, path, items, plans, statuses):
    """Print every ordered plan. Returns problems that would stop a live run for images still to generate."""
    ep_no = extract_episode_number(path.stem) or 0
    folder = episode_folder(base, path)
    print(f"  EPISODE OUTPUT FOLDER: {folder} ({'exists' if folder.is_dir() else 'created on the live run'})")
    done = {n for n in items if folder.is_dir() and light_png_ok(output(folder, n))}
    blocks = effective_blocks(plans, done)
    problems = []
    for n in sorted(items):
        plan = plans[n]
        print(f"\n  EP-{ep_no:02d} | IMG-{n:02d}" + (" | THUMBNAIL" if plan.thumbnail else "") + f" | plan source: {plan.origin}")
        print(f"    Output: {output(folder, n).name} - " +
              ("DONE (valid PNG header; resume keeps it)" if n in done else "TO GENERATE"))
        why_blocked = blocks.get(n, [])
        status, missing = ("BLOCKED" if why_blocked else "READY"), []
        for i, ref in enumerate(plan.refs, 1):
            if ref.image is not None:
                name = output(folder, ref.image).name
                if ref.image in done:
                    state = "READY (validated PNG header)"
                elif ref.image in items:
                    state = "PENDING (generated in this run before IMG-%02d)" % n
                    status = status if status == "BLOCKED" else "PENDING"
                else:
                    state, status = "BLOCKED (not generated in this episode)", "BLOCKED"
            else:
                asset = statuses[ref.asset]
                name = asset.name
                if asset.ok:
                    state = "READY (permanent asset)"
                else:
                    state, status = f"BLOCKED: MISSING OR INVALID PERMANENT ASSET - {asset.reason}", "BLOCKED"
                    missing.append(f"{asset.name}: {asset.reason}")
            print(f"    REF-{i:02d}:")
            print(f"      Source: {ref.source}")
            print(f"      Role: {'; '.join(ref.roles)}")
            print(f"      File: {name}")
            print(f"      Status: {state}")
            if ref.evidence:
                print(f"      Evidence: {' | '.join(ref.evidence)}")
        print(f"    Total References: {len(plan.refs)}")
        print(f"    Dependency Status: {status}")
        for note in plan.notes:
            print(f"    Note: {note}")
        for why in (why_blocked if n not in done else plan.blocked):
            print(f"    BLOCKED: {why}")
        print("    Expected Generated Images: 1")
        if n not in done and status == "BLOCKED":
            problems += [f"EP {ep_no} IMG-{n:02d}: {why}" for why in why_blocked + missing]
    return problems


def preflight(base, batch, library):
    """Stop before browser startup when an image still to generate has an unresolvable reference."""
    problems, needed = [], set()
    for path, items, plans in batch:
        folder = episode_folder(base, path)
        ep_no = extract_episode_number(path.stem)
        # Same rule as the run itself: invalid files and dHash duplicates are regenerated.
        pending = set(inventory(folder, items)[1]) if folder.is_dir() else set(items)
        blocks = effective_blocks(plans, set(items) - pending)
        for n in sorted(pending):
            problems += [f"EP {ep_no} IMG-{n:02d}: {why}" for why in blocks.get(n, [])]
            needed.update(plans[n].assets)
    if needed:
        problem = library.directory_problem()
        problems += [problem] if problem else library.verify(sorted(needed))
    if problems:
        raise ValueError("Batch stopped before browser startup. Reference problems:\n" + "\n".join(problems))
    if needed:
        log(f"Permanent references verified ({len(needed)}): " + ", ".join(REFERENCE_ASSETS[k] for k in sorted(needed)))


async def live(base, plans, profile=None, library=None):
    cfg = load_config(base / "config.json")
    default_profile = (base / cfg["brave_chatgpt_profile_dir"]).resolve()
    selected = base / "brave_profiles" / profile if profile else default_profile
    if profile and (selected.is_symlink() or selected.is_junction()):
        raise ValueError("Named Brave profile must be a distinct directory")
    cfg["brave_chatgpt_profile_dir"] = str(selected.resolve())
    for field in ("composer_wait_sec", "generation_timeout_sec"):
        if not 0 < float(cfg[field]) < float("inf"):
            raise ValueError(f"Invalid {field}")
    library = library or ReferenceLibrary(base)
    summary = ", ".join(f"EP{extract_episode_number(path.stem):02d} ({len(items)})" for path, items, _ in plans)
    log(f"AGENT 2 {VERSION} — CHATGPT DUAL-TAB IMAGE GENERATOR")
    log(f"Episodes: {summary}")
    log(f"Profile: {selected.resolve()}")
    log(f"Permanent reference library: {library.root}")
    pages = []
    cooldown = Cooldown()
    async with AsyncExitStack() as stack:
        context = None
        for path, items, refplans in plans:
            folder = prepare(base, path, items)
            scan = await asyncio.to_thread(inventory, folder, items, report=True)
            if not scan[1]:
                log(f"{folder.name}: all {len(items)} verified, skipped")
                continue
            if context is None:
                from playwright.async_api import async_playwright
                p = await stack.enter_async_context(async_playwright())
                context = await connect(p, cfg, default_profile, bool(profile))
                first = await context.new_page()
                await first.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                await asyncio.to_thread(input, "TAB-1: verify Brave profile and ChatGPT login, then press ENTER here. ")
                pages = [first, await context.new_page()]
            for i, page in enumerate(pages):
                if page.is_closed():
                    pages[i] = await context.new_page()
            await asyncio.gather(*(page.goto(HOME, wait_until="domcontentloaded", timeout=60000) for page in pages))
            await pages[0].bring_to_front()
            log("TAB-1 and TAB-2 opened in the same Brave context.")
            await episode(context, cfg, folder, items, cooldown, pages, preloaded=True, scan=scan,
                          plans=refplans, library=library)
            log(f"Complete: {folder.name} ({len(items)} verified)")


def main():
    setup_console()
    parser = argparse.ArgumentParser(description="WO GALI Agent 2 " + VERSION, allow_abbrev=False)
    parser.add_argument("selector", help="43 | 41-45 | 41,43,45")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--profile", metavar="NAME",
                        help="use ./brave_profiles/NAME on its own CDP port (default: config.json profile)")
    opt = parser.parse_args()
    if opt.profile is not None and (not PROFILE_NAME_RE.fullmatch(opt.profile) or opt.profile.endswith(".") or os.path.isreserved(opt.profile)):
        parser.error("--profile NAME: letters, digits, '_', '.', '-' only (no paths)")
    base = Path(__file__).resolve().parent
    cfg = load_config(base / "config.json")
    validate_reference_config(cfg)
    library = ReferenceLibrary(base)
    statuses = None
    if opt.dry_run:
        print(f"{VERSION} AUTOMATION ROOT: {base}" +
              ("" if base.name == "WO_GALI_AUTOMATION" else "  (note: folder is not named WO_GALI_AUTOMATION)"))
        statuses = report_library(library)
    plans, problems = [], []
    for path in discover(base, opt.selector):
        if opt.dry_run:
            print(f"\n{VERSION} {path}")
        details = {}
        items = parse(path, dry_run=opt.dry_run, details=details)
        refplans, _ = plan_episode(items, details, cfg)
        plans.append((path, items, refplans))
        if opt.dry_run:
            for n in (1, 2):
                if n not in items:
                    print(f"  FINAL IMG-{n:02d} skipped or absent")
                    continue
                composed = message(n, items[n], refplans[n])
                print(f"  FINAL IMG-{n:02d} chars={len(composed)} "
                      f"first160={composed[:160]!r} last140={composed[-140:]!r}")
            problems += report_plans(base, path, items, refplans, statuses)
    if opt.dry_run:
        total = sum(len(p) for _, p, _ in plans)
        refs = sum(len(rp[n].refs) for _, _, rp in plans for n in rp)
        if problems:
            print("\nDRY RUN FOUND REFERENCE PROBLEMS (a live run stops before browser startup):")
            for problem in problems:
                print("  " + problem)
            raise ValueError(f"{len(problems)} reference problem(s) in {len(plans)} stories; nothing was changed")
        print(f"DRY RUN OK: {len(plans)} stories, {total} prompts, {refs} planned reference attachments")
        return
    preflight(base, plans, library)
    prevent_windows_sleep(True)
    try:
        asyncio.run(live(base, plans, opt.profile, library))
    finally:
        prevent_windows_sleep(False)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        sys.exit(f"STOPPED: {type(exc).__name__}: {exc}")
