"""WO GALI Agent 2 V11.18 | Python 3.13 | Brave CDP.
Run in the automation directory. Dry run uses the standard library only.
Live dependencies: Pillow and playwright. Existing Brave windows stay open.

Reference images come from two places and are attached to one unsent message:
  * The Nun\\MASTER PROUMPT AND EXTREME_DARK_HORROR  (read-only owner library, see REFERENCE_ASSETS)
  * EP_<NN>_<Story_Slug>_IMAGES                      (this episode's saved, validated images)

Optional owner controls in a story file (outside the backtick prompts):
  **Ghost Reference:** WO GALI            use the library ghost for this episode ('STORY' turns it off)
  **Ghost Reference:** WO GALI (stranger) when the story has more than one ghost-like character
  [REF: poster_98, ghost_furious, IMG-04] exact ordered list for one image, on its heading line or a
                                          line below its prompt ([REF: none] attaches nothing)
  Design A = poster_98                    owner-approved thumbnail design mapping
Optional config.json keys: "wo_gali_ghost_episodes" ("all" or [39, 40]), "thumbnail_poster"
("poster_98", "poster_95" or "poster_download_1") and "poster_designs" ({"A": "poster_98"}).
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import difflib
import io
import json
import math
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zlib
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple
from urllib.parse import urlsplit


VERSION = "V11.18"
STATE_FILE = "_active_story_state.json"
MIN_IMAGE_SIDE = 512
COOLDOWN_MIN_SEC = 90
COOLDOWN_MARGIN_SEC = 15
COOLDOWN_DEFAULT_SEC = 300
COOLDOWN_MAX_SEC = 24 * 3600
MAX_RATE_LIMIT_WAITS_PER_ITEM = 8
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
        "upload_timeout_sec": 90,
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
IDENTITY_LOCK = (
    "IDENTITY LOCK: Preserve the exact established identity of every required character. Never exchange "
    "facial features between characters. Do not add any person, ghost or object that this scene does not describe."
)
SCENE_PRIORITY = (
    "CURRENT SCENE PRIORITY: Draw the exact new verbatim scene with its requested action, expression, camera "
    "angle, framing and lighting. Keep the same flat 2D dark webtoon art style. Do not copy old poses, "
    "compositions or unrelated background elements."
)
THUMBNAIL_PRIORITY = (
    "THUMBNAIL PRIORITY: Build the new poster exactly as the prompt describes, keeping its exact lettering, "
    "Hindi text, title, yellow banner, placement, stroke, colours, safe zones and aspect ratio. Never copy "
    "faces, titles, logos or watermarks from a composition reference."
)
REFERENCE_RULE = (
    "STRICT OUTPUT RULE: Generate ONLY ONE single finished vertical 9:16 image. The attached reference images "
    "only guide this single output: no second variation, no comparison, no split-panel and no collage."
)
# Read-only owner library. The folder spelling (PROUMPT) and every file name are exact.
REFERENCE_DIR_PARTS = ("The Nun", "MASTER PROUMPT AND EXTREME_DARK_HORROR")
REFERENCE_ASSETS = {
    "ghost_silent": "WO_GALI_GHOST_01_SILENT_WATCHER.png",
    "ghost_furious": "WO_GALI_GHOST_02_FURIOUS_ATTACK.png",
    "ghost_full_body": "WO_GALI_GHOST_03_FULL_BODY.png",
    "poster_98": "GPT RATING 9.8The Nun.jpeg",
    "poster_95": "GPT RATING 9.5 download.jpeg",
    "poster_download_1": "download (1).jpeg",
}
POSTER_KEYS = ("poster_98", "poster_95", "poster_download_1")
SECTION = re.compile(r"^[ \t]*#{1,6}[ \t]*SECTION[ \t]+([A-Z])\b.*$", re.I | re.M)
ROW = re.compile(r"^[ \t]*[-*][ \t]+\*\*(IMG-([0-9]+)\b[^*\n]*|REUSE\b[^*\n]*)\*\*", re.M | re.I)
REUSE = re.compile(r"\bREUSE\b[ \t·:—→-]*IMG-[0-9]+\b", re.I)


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


def parse(path, *, dry_run=False, meta=None):
    # Universal newline reading represents Windows CRLF as a single editor newline.
    text = path.read_text(encoding="utf-8-sig")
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
            if dry_run:
                print(f"  IMG-{n:02} SKIP REUSE")
            continue
        before, opening, rest = block.partition("`")
        prompt, closing, tail = rest.partition("`")
        if not opening or not closing or "`" in tail or tail.partition("\n")[0].strip() or not prompt.strip() or re.search(r"(?m)^\s*[-*]\s+\*\*", before):
            raise ValueError(f"{path.name}: IMG-{n:02} needs exactly one complete backtick prompt")
        if REUSE.fullmatch(prompt.strip()):
            if dry_run:
                print(f"  IMG-{n:02} SKIP REUSE")
            continue
        items[n] = prompt
        if meta is not None:
            meta[n] = f"{m[1]} {before}\n{tail}"
        if dry_run:
            print(f"  IMG-{n:02} chars={len(prompt)} first60={prompt[:60]!r} last60={prompt[-60:]!r}")
    if 1 not in items:
        raise ValueError(f"{path.name}: missing IMG-01 master anchor")
    return items


def message(prompt, refs=(), thumbnail=False):
    """Compose one single-line instruction; the owner's prompt stays verbatim."""
    if not refs:
        return prompt + " " + RULE
    lines = ["STRICT REFERENCE PRIORITY for the images attached to this message, numbered in attachment order."]
    lines += [f"REFERENCE IMAGE {i}: {ref.use}" for i, ref in enumerate(refs, 1)]
    lines += [IDENTITY_LOCK, THUMBNAIL_PRIORITY if thumbnail else SCENE_PRIORITY,
              "ORIGINAL VERBATIM IMAGE PROMPT: " + prompt, REFERENCE_RULE]
    return " ".join(lines)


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


# ---------------------------------------------------------------------------
# Reference planning. Standard library only, so --dry-run uses the same logic.
# Every decision comes from blueprint text or explicit owner settings. Nothing
# looks at pixels, so an identity that the text cannot establish is reported.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Ref:
    path: Path
    source: str       # "CURRENT EPISODE" or "PERMANENT LIBRARY"
    role: str         # diagnostics label
    use: str          # instruction sentence for this attachment
    number: int = 0   # episode image that must be saved first; 0 for library files


@dataclass
class Plan:
    refs: list = field(default_factory=list)
    error: str = ""
    notes: list = field(default_factory=list)
    thumbnail: bool = False

    @property
    def needs(self):
        return {ref.number for ref in self.refs if ref.number}


def probe_image(path):
    """Structural PNG/JPEG/WEBP check without Pillow. Returns (format, width, height)."""
    data = path.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        pos, width, height = 8, 0, 0
        while pos + 12 <= len(data):
            size, kind = int.from_bytes(data[pos:pos + 4], "big"), data[pos + 4:pos + 8]
            end = pos + 12 + size
            if end > len(data) or zlib.crc32(data[pos + 4:end - 4]) != int.from_bytes(data[end - 4:end], "big"):
                break
            if pos == 8 and kind == b"IHDR" and size == 13:
                width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
            if kind == b"IEND" and width and height:
                return "PNG", width, height
            pos = end
        raise ValueError("damaged or incomplete PNG")
    if data.startswith(b"\xff\xd8\xff"):
        pos, width, height = 2, 0, 0
        while pos + 4 <= len(data) and data[pos] == 0xFF:
            marker = data[pos + 1]
            if marker == 0xFF or marker == 0x01 or 0xD0 <= marker <= 0xD8:
                pos += 1 if marker == 0xFF else 2
                continue
            size = int.from_bytes(data[pos + 2:pos + 4], "big")
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = int.from_bytes(data[pos + 5:pos + 7], "big"), int.from_bytes(data[pos + 7:pos + 9], "big")
            if marker == 0xDA:
                if width and height and data.find(b"\xff\xd9", pos + 2 + size) >= 0:
                    return "JPEG", width, height
                break
            pos += 2 + size
        raise ValueError("damaged or incomplete JPEG")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 8 + int.from_bytes(data[4:8], "little"):
        return "WEBP", 0, 0
    raise ValueError("not a readable PNG, JPEG or WEBP image")


def reference_library(base):
    """Resolve the owner folder by exact names. Never creates anything."""
    expected = base.joinpath(*REFERENCE_DIR_PARTS)
    folder = base
    for part in REFERENCE_DIR_PARTS:
        try:
            names = sorted(e.name for e in os.scandir(folder) if e.is_dir())
        except OSError:
            names = []
        if part not in names:
            return expected, (f"reference folder missing: {expected} (no folder named {part!r} inside {folder}; "
                              f"folders found there: {', '.join(names) or 'none'})")
        folder = folder / part
    return folder, ""


def library_status(base):
    """{key: (path, problem, detail)} for the six registered assets."""
    folder, problem = reference_library(base)
    names = [] if problem else os.listdir(folder)
    status = {}
    for key, name in REFERENCE_ASSETS.items():
        path, issue, detail = folder / name, problem, ""
        if not issue and name not in names:
            close = [x for x in names if x.lower() == name.lower()] or difflib.get_close_matches(name, names, 3, 0.6)
            issue = f"missing {name!r} in {folder}" + (f" (similar files there: {', '.join(close)})" if close else "")
        elif not issue:
            try:
                if path.is_symlink() or not path.is_file():
                    raise ValueError("not a regular file")
                kind, width, height = probe_image(path)
                detail = f"{kind} {width}x{height}, " if width else f"{kind}, "
                detail += f"{path.stat().st_size / 1024:.0f} KiB"
                if kind != ("PNG" if name.endswith(".png") else "JPEG"):
                    detail += " (content does not match the extension)"
            except (OSError, ValueError) as exc:
                issue = f"unreadable {name!r}: {exc}"
        status[key] = (path, issue, detail)
    return status


POSTER_REQUESTS = {
    "poster_98": re.compile(r"(?<![\d.])9\.8[\s-]*(?:rated|rating)|rating[\s:-]*9\.8(?![\d])", re.I),
    "poster_95": re.compile(r"(?<![\d.])9\.5[\s-]*(?:rated|rating)|rating[\s:-]*9\.5(?![\d])", re.I),
    "poster_download_1": re.compile(r"download \(1\)\.jpeg|\bthird (?:approved |thumbnail )?(?:poster|thumbnail)", re.I),
}
def requested_assets(text):
    """Keys whose exact file name (or poster rating) the text asks for. Negated requests are ignored."""
    found = []
    for key, name in REFERENCE_ASSETS.items():
        matches = [m.start() for m in re.finditer(re.escape(name), text)]
        matches += [m.start() for m in POSTER_REQUESTS[key].finditer(text)] if key in POSTER_REQUESTS else []
        if any(not re.search(r"\b(?:no|not|never|avoid|without)\s+(?:\w+\s+){0,3}$", text[:at], re.I) for at in matches):
            found.append(key)
    return found


def resolve_asset(token):
    """Registry key for a key, exact file name or rating phrase, else ''."""
    token = token.strip().strip("*\"'").strip()
    for key, name in REFERENCE_ASSETS.items():
        if token.lower() == key or token == name:
            return key
    return next((key for key in POSTER_KEYS if POSTER_REQUESTS[key].search(token)), "")


THUMBNAIL_HEADING = re.compile(r"\bthumbnail\b", re.I)
THUMBNAIL_PROMPT = re.compile(r"\b(?:thumbnail poster|poster thumbnail|horror thumbnail|baked[^.]{0,60}?thumbnail)\b", re.I)
WOGALI_GHOST = re.compile(r"WO_GALI_GHOST|\bWO[ _]?GALI(?:['’]s)?\s+(?:signature\s+|canonical\s+)?(?:ghost|bhoot|churail)\b", re.I)

_NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
_NUMBER_WORDS.update({w: (i + 2) * 10 for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())})
_DECADES = {w: (i + 1) * 10 for i, w in enumerate(
    "teens twenties thirties forties fifties sixties seventies eighties nineties".split())}
_NUMERIC_AGE = (
    re.compile(r"\b(\d{1,3})-year-old"),
    re.compile(r"\b(?:about|aged|around|roughly|nearly)\s+(\d{1,3}\b|[a-z]+(?:-[a-z]+)?\b)(?!\s*(?:to\b|-|percent|%|cm|feet|met))", re.I),
    re.compile(r"^\s*of\s+((?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:-[a-z]+)?)\b", re.I),
)
_DECADE_AGE = re.compile(r"\bin (?:his|her) (?:(early|mid|late)[\s-]+)?(" + "|".join(_DECADES) + r")\b", re.I)
_MODIFIER = (r"(?:(?!(?:a|an|the|and|or|nor|no|not|without|of|at|on|in|to|from|with|into|as|is|by|for|than|his|her|its)\b)"
             r"[\w’'-]+,?\s+)")
_PERSON = re.compile(
    r"\b(?:an?|the)\s+" + _MODIFIER + r"{0,6}?"
    r"(ghost\s+(?:woman|man|bride|girl|boy|hand|face|fingers)|man|woman|boy|girl|bride|groom|lady|"
    r"ghost|entity|apparition|spirit|humanoid|creature)\b(?![\w’'-])", re.I)
_NATIONALITY = re.compile(r"\b(Indian|Pakistani|Bangladeshi|Nepali|Sri Lankan|Chinese|Japanese|Korean|Thai|"
                          r"Indonesian|Burmese|Afghan|Arab|Persian|Turkish|Egyptian|African|British|American|Russian)\b")
_GHOST_CUES = re.compile(r"\b(?:ghost|ghostly|entity|apparition|spirit|humanoid|corpse|eye sockets?|sockets|"
                         r"ash(?:en)?[- ](?:grey|gray)|unblinking|turned (?:fully )?backward|pinpoint|"
                         r"waterlogged|spectral|phantom|undead)\b", re.I)
_BODY_PART = (r"(?:hands?|wrists?|arms?|fingers?|feet|foot|shoulders?|knees?|ears?|cheeks?|back of the head|"
              r"photo(?:graph)?|portrait|picture|silhouette)")
_GHOST_NOUNS = ("ghost", "entity", "apparition", "spirit", "humanoid")
_PERSON_CUE = re.compile(r"\b(?:he|she|his|her|man|woman|boy|girl|face|hands?)\b", re.I)
_PERSON_NOUN = re.compile(r"\b(?:a|an|the)\s+(?:[\w-]+\s+){0,3}?(?:man|woman|boy|girl)\b", re.I)
_GHOST_WORD = re.compile(r"\bghost(?:['’]s)?\b(?![- ](?:story|stories|glow|light|town|gr[ae]y))", re.I)
_RULE_WORDS = re.compile(r"\b(?:never|not|no|must)\b", re.I)
_ROLE_NOUNS = frozenset(
    "nurse commuter stranger conductor driver guard constable watchman mother father son daughter wife husband "
    "brother sister sister-in-law grandmother grandfather bride groom shopkeeper vendor tenant landlord landlady "
    "passenger friend teacher student doctor patient uncle aunt commander protagonist forefather priest porter "
    "cook waiter clerk manager pilot captain boatman farmer shepherd child boy girl neighbour neighbor caretaker "
    "gatekeeper attendant officer soldier king queen dadi nani dada nana".split())
_NOT_NAMES = frozenset(
    "Setting Camera Ghost Main Middle Background Foreground Scene Style Palette Single Light Behind Beside Inside "
    "Outside Close Wide Medium Extreme Over Only Then Now Here There Above Below Across Through With Its His Her "
    "Both Each One Two Anchor Local First Second Seen Shot Left Right Front Back Also Still While".split())
_APPEARANCE_STOP = frozenset(
    "the and for with his her its their who whose that this these those about looks around very one two same "
    "young adult old elderly indian chinese japanese pakistani bangladeshi nepali man woman years from into "
    "over under above below".split())
_LOCATION_SKIP = re.compile(
    r"^(?:STRICT OUTPUT RULE|Style\b|Palette|Locked palette|Single light|Camera\b|Keep\b|No\b|Faces\b|All\b|"
    r"Flat 2D|Number plates|Only one|Text baked|V6|Lettering)|blurred and unreadable|\b80 percent\b|\b12 percent\b", re.I)


@dataclass
class Person:
    noun: str
    gender: str
    age: Optional[int]
    nationality: str
    ghost: bool
    words: set
    build: set
    face: set
    cues: set = field(default_factory=set)   # supernatural wording found in descriptions
    detail: str = ""                         # "with a lean build", to tell look-alike labels apart
    roles: set = field(default_factory=set)
    suffix: str = ""

    @property
    def label(self):
        noun = "ghost" if self.noun.startswith("ghost ") and self.noun.split()[1] in ("hand", "face", "fingers") else self.noun
        kind = " ".join(x for x in (f"{self.age}-year-old" if self.age else "", self.nationality, noun) if x)
        name = next((r for r in sorted(self.roles) if r[:1].isupper()), min(self.roles, default=""))
        shown = (name if name[:1].isupper() else f"the {name}") if name else f"the {kind}"
        if name and name != noun and (self.age or self.nationality):
            shown += f" ({kind})"
        shown += self.suffix
        return f"the ghost, {shown}" if self.ghost and "ghost" not in shown else shown


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s]


def parse_age(text):
    for rx in _NUMERIC_AGE:
        for m in rx.finditer(text):
            parts = m[1].lower().split("-")
            value = int(parts[0]) if parts[0].isdigit() else _NUMBER_WORDS.get(parts[0])
            if value is not None and len(parts) > 1 and value >= 20:
                value += _NUMBER_WORDS.get(parts[1], 0) % 10
            if value is not None and 5 <= value <= 110:
                return value
    m = _DECADE_AGE.search(text)
    return _DECADES[m[2].lower()] + {"early": 2, "late": 8}.get((m[1] or "").lower(), 5) if m else None


def role_before(pre):
    """'the nurse, ' -> 'nurse'; 'The elder brother is ' -> 'brother'; 'Main character: Ken, ' -> 'Ken'."""
    m = (re.search(r"\bthe\s+([\w-]+)\s+of\s+[A-Z][a-z]+\s*,\s*$", pre, re.I)
         or re.search(r"\bthe\s+(?:[\w-]+\s+){0,3}?([\w-]+)\s*(?:,|\s+is)\s*$", pre, re.I))
    if m:
        return m[1].lower() if m[1].lower() in _ROLE_NOUNS else ""
    m = re.search(r"(?<![\w-])([A-Z][a-z]{2,})\s*,\s*$", pre)
    if (m and m[1] not in _NOT_NAMES and not m[1].endswith(("ed", "ing", "ly"))
            and not re.search(r"\b(?:in|near|at|of|from)\s+" + m[1] + r"\s*,\s*$", pre)):
        return m[1]
    return ""


def only_a_part(before):
    """True for "the hand of ..." but not for "the face, shoulders and one reaching hand of ..."."""
    return bool(re.search(r"\b" + _BODY_PART + r"\s+(?:of|belonging to)\s+(?:(?:the|a|an)\s+(?:[\w-]+\s+){0,2})?$", before, re.I)
                and not re.search(r"\b(?:face|head|shoulders)\b", before[-80:], re.I))


def person_mentions(prompt):
    """Yield (Person, role, partial, start, strong) for each described person or ghost."""
    for m in _PERSON.finditer(prompt):
        noun = re.sub(r"\s+", " ", m[1].lower())
        tail = re.split(r"[.;](?:\s|$)|:\s", prompt[m.end():m.end() + 260])[0]
        other = _PERSON.search(tail)   # "...man with a mustard shirt, and the ghost..." is two people
        if other and re.fullmatch(r"\s*,\s*", tail[:other.start()]):
            continue
        tail = tail[:other.start()] if other else tail
        pre = prompt[max(0, m.start() - 60):m.start()]
        ghost_noun = noun.split()[0] in _GHOST_NOUNS
        if not re.match(r"\s*(?:,|who\b|about\b|with\b|wearing\b|aged\b|in (?:a|an|his|her)\b|around\b|of \w+)", tail):
            continue  # a bare mention ("the ghost never...") is not a description
        described = m[0] + tail[:220]
        head = noun.split()[-1]
        gender = "m" if head in ("man", "boy", "groom") else "f" if head in ("woman", "girl", "bride", "lady") else ""
        if not gender:
            found = re.search(r"\b(his|her|male|female)\b", described, re.I)
            gender = {"his": "m", "male": "m", "her": "f", "female": "f"}.get(found[1].lower(), "") if found else ""
        nationality = _NATIONALITY.search(m[0] + " " + tail[:30])
        cues = {c.lower().replace("grey", "gray") for c in _GHOST_CUES.findall(described)}
        if re.search(r"\b(?:ghost|entity|apparition|spirit)\b[^,.;]{0,40},\s*$", pre, re.I):
            cues.add("ghost")          # "the ghost of the drowned commander, a tall man ..."
        detail = re.search(r"\bwith (?:an? )?[\w-]+(?: [\w-]+){0,3}", tail)
        person = Person(
            noun=noun, gender=gender, age=parse_age(m[0]) or parse_age(tail[:90]),
            nationality=nationality[1] if nationality else "",
            ghost=ghost_noun or bool(cues), cues=cues,
            words={w for w in re.findall(r"[a-z]{3,}", (m[0] + " " + tail[:220]).lower()) if w not in _APPEARANCE_STOP},
            build={w.lower() for w in re.findall(
                r"\b(lean|stocky|slim|sturdy|thin|plump|wiry|athletic|heavy|broad|slight|medium|gaunt|frail|petite|burly)\b"
                r"(?=[\w -]{0,20}?\b(?:build|frame|figure|man|woman)\b)", m[0] + tail[:120], re.I)},
            face={w.lower() for w in re.findall(r"\b(oval|round|square|narrow|long|broad|heart-shaped|angular)\s+face\b", tail[:160], re.I)},
            detail=detail[0] if detail else "")
        partial = only_a_part(pre) or noun in ("ghost hand", "ghost fingers")
        strong = len(person.words) >= 4 and bool(person.age or person.nationality or person.ghost)
        yield person, role_before(pre), partial, m.start(), strong


def same_person(known, new, role):
    """0 means a different identity; larger scores are better matches."""
    if known.gender and new.gender and known.gender != new.gender:
        return 0
    ages = known.age and new.age
    if ages and abs(known.age - new.age) > 2:
        return 0
    if known.nationality and new.nationality and known.nationality != new.nationality:
        return 0
    if new.noun.split()[0] in _GHOST_NOUNS and known.noun.split()[0] in _GHOST_NOUNS:
        return 2.0
    if (known.build and new.build and not known.build & new.build) or (known.face and new.face and not known.face & new.face):
        return 0
    overlap = len(known.words & new.words) / max(1, min(len(known.words), len(new.words)))
    if role and role in known.roles:
        return 3.0 if known.ghost == new.ghost or (ages and known.age == new.age) or overlap >= 0.45 else 0
    if role and known.roles:
        return 0
    if ages and known.age == new.age:
        same_build = known.nationality == new.nationality and known.build & new.build
        return 1 + overlap if overlap >= 0.3 or same_build else 0
    return overlap if known.ghost == new.ghost and overlap >= 0.5 else 0


def denied(sentence, match):
    """'no ghost anywhere', 'the ghost is not visible' or a portrait of someone."""
    before, after = sentence[:match.start()], sentence[match.end():]
    return bool(re.search(r"\b(?:no|not|without)\b", match[0], re.I)
                or re.search(r"\b(?:no|without|not)\s+(?:(?:a|an|any|the|single|other)\s+)*(?:WO[ _]?GALI\s+|\w+\s+){0,1}$", before, re.I)
                or re.match(r"\s*(?:(?:is|stays|remains)\s+)?(?:absent|not (?:in|visible|shown|seen|present)|out of (?:frame|sight|view)|"
                            r"off[- ]?screen)|\s*(?:never|does not|doesn't) (?:appears?|shows?)\b", after, re.I)
                or re.search(r"\b(?:portrait|painting|photograph|photo|picture|poster|statue)\b[^,.]{0,40}$", before, re.I))


def repeated_sentences(items):
    """Sentences copied into many prompts: layout and house rules rather than what one image shows."""
    repeats = Counter(s for n in items for s in set(sentences(items[n])))
    return {s for s, k in repeats.items() if k >= max(3, math.ceil(0.3 * len(items)))}


def mentioned(prompt, pattern, rules):
    """A non-negated mention outside repeated house rules ("the ghost never touches the water")."""
    return any(not denied(x, m) for x in sentences(prompt) if not (x in rules and _RULE_WORDS.search(x))
               for m in pattern.finditer(x))


def identify_people(items):
    """Recurring identities and which images show them: (people, {n: {index: partial_only}}, {n: [(index, start)]})."""
    found = {n: list(person_mentions(items[n])) for n in sorted(items)}
    introductions = Counter(role for ms in found.values() for _, role, *_ in ms if role[:1].isupper())
    people, present, spans = [], {n: {} for n in found}, {n: [] for n in found}
    for n, mentions in found.items():
        for person, role, partial, start, strong in mentions:
            if role[:1].isupper() and introductions[role] < 2:
                role = ""
            scores = [(same_person(known, person, role), -i) for i, known in enumerate(people)]
            score, index = max(scores, default=(0, 0))
            index = -index
            if not score or (not strong and score < 2):
                if not strong:
                    continue
                index = len(people)
                people.append(person)
            known = people[index]
            known.age, known.gender = known.age or person.age, known.gender or person.gender
            known.nationality = known.nationality or person.nationality
            known.build, known.face = known.build or person.build, known.face or person.face
            known.cues |= person.cues
            if role:
                known.roles.add(role)
            present[n][index] = present[n].get(index, True) and partial
            spans[n].append((index, start))

    # Later images often say only "the stranger", "Ken" or "the young man". Layout sentences copied into
    # many prompts ("the nurse sits beside the commuter...") do not prove that someone is in the frame.
    layout = repeated_sentences(items)
    role_owners = Counter(role for person in people for role in person.roles)
    ghosts = [i for i, person in enumerate(people) if person.ghost]
    generic = (("young man", "m", 16, 35), ("young woman", "f", 16, 35), ("old man", "m", 60, 110),
               ("elderly man", "m", 60, 110), ("old woman", "f", 60, 110), ("elderly woman", "f", 60, 110))
    for n in found:
        if len(ghosts) == 1 and re.search(r"(?:^|[.;]\s+)Ghost:(?!\s*(?:none|no|not)\b)", items[n]):   # thumbnail label
            present[n].setdefault(ghosts[0], False)
        for sentence in sentences(items[n]):
            if sentence in layout:
                continue
            hits = []
            for i, person in enumerate(people):
                for role in person.roles:
                    if role_owners[role] != 1:
                        continue
                    pattern = r"\b" + re.escape(role) + r"\b" if role[:1].isupper() else \
                        r"\bthe\s+" + _MODIFIER + r"{0,2}?" + re.escape(role) + r"\b"
                    hits += [(i, m) for m in re.finditer(pattern, sentence, 0 if role[:1].isupper() else re.I)]
            for phrase, gender, low, high in generic:
                matching = [i for i, p in enumerate(people) if p.gender == gender and p.age and low <= p.age <= high]
                if len(matching) == 1:
                    hits += [(matching[0], m) for m in re.finditer(r"\bthe\s+" + phrase + r"\b", sentence, re.I)]
            if len(ghosts) == 1:   # "the ghost", "the same ash-grey ghost", "the long-armed entity"
                hits += [(ghosts[0], m) for m in re.finditer(
                    r"\bthe\s+" + _MODIFIER + r"{0,3}?(?:ghost|entity|apparition)\b(?![- ](?:story|glow|light))",
                    sentence, re.I)]
            for i, m in hits:
                if denied(sentence, m):
                    continue
                partial = only_a_part(sentence[:m.start()]) or bool(
                    re.match(r"['’]s\s+(?:\w+\s+){0,2}?" + _BODY_PART, sentence[m.end():], re.I))
                present[n][i] = present[n].get(i, True) and partial
    labels = Counter(person.label for person in people)
    for person in [p for p in people if labels[p.label] > 1 and p.detail]:
        person.suffix = " " + person.detail
    return people, present, spans


def location_shingles(items, spans):
    """8-word runs of each prompt, without the repeated character descriptions and style rules."""
    words = lambda text: re.findall(r"[a-z0-9]+", text.lower())
    starts = {}
    for n, found in spans.items():
        for index, start in found:
            sentence = re.split(r"(?<=[.!?])\s", items[n][start:])[0]
            starts.setdefault(index, []).append((n, start, words(sentence)))
    cuts = {n: [] for n in items}
    for entries in starts.values():
        for n, start, own in entries:
            length = max((len(os.path.commonprefix([own, other])) for m, _, other in entries if m != n), default=0)
            if length >= 5:
                end = next((x.end() for i, x in enumerate(re.finditer(r"[A-Za-z0-9]+", items[n][start:])) if i == length - 1), 0)
                cuts[n].append((start, start + end))
    result = {}
    for n, prompt in items.items():
        for start, end in sorted(cuts[n], reverse=True):
            prompt = prompt[:start] + ". " + prompt[end:]
        runs = set()
        for sentence in sentences(prompt):
            if not _LOCATION_SKIP.search(sentence):
                w = words(sentence)
                runs.update(tuple(w[i:i + 8]) for i in range(len(w) - 7))
        result[n] = runs
    return result


def ghost_declaration(outside, number, cfg):
    """(True/False/None, role, error). A story line beats config.json."""
    values = re.findall(r"(?im)^[ \t>*_#-]*(?:ghost reference|ghost identity|reference ghost)\**[ \t]*[:=]\**[ \t]*(.*?)[ \t*]*$", outside)
    if len(set(values)) > 1:
        return None, "", f"conflicting Ghost Reference lines: {' / '.join(values)}"
    if values:
        if re.match(r"(?:the )?wo[ _-]?gali\b", values[0], re.I):
            role = re.search(r"\(\s*(?:the\s+)?([^)]+?)\s*\)", values[0])
            return True, role[1] if role else "", ""
        if re.match(r"(?:story|none|no)\b", values[0], re.I):
            return False, "", ""
        return None, "", f"unrecognised Ghost Reference value {values[0]!r} (use WO GALI or STORY)"
    episodes = cfg.get("wo_gali_ghost_episodes") or []
    if episodes == "all":
        return True, "", ""
    return (True, "", "") if number in episodes else (None, "", "")


def ghost_keys(prompt, person, partial, others, rules, starts=()):
    """Which library ghost images this scene needs, judged only from wording about the ghost itself."""
    own = person.roles if person else set()
    terms = [r"ghost\w*", "entity", "apparition", "spirit", r"WO_GALI\w*", r"WO[ _]?GALI", "its"] + [re.escape(r) for r in own]
    rest = ["man", "woman", "boy", "girl", "people", "person"] + [re.escape(r) for r in others - own]
    actors, ghost_end = [], None
    for m in re.finditer(r"\b(?:(?P<ghost>" + "|".join(terms) + ")|(?:" + "|".join(rest) + r"))\b", prompt, re.I):
        # The noun inside the ghost's own description ("a pale middle-aged man ...") is the ghost.
        ghost = bool(m["ghost"]) or any(start <= m.start() <= start + 80 and person and m[0].lower() == person.noun
                                        for start in starts)
        # "the ghost of a drowned man" and "the stranger, a frail man" still speak about the ghost.
        if not ghost and ghost_end is not None and re.fullmatch(
                r"\s*(?:,|of)\s*(?:(?:an?|the)\s+)?(?:[\w-]+,?\s+){0,6}", prompt[ghost_end:m.start()]):
            continue
        actors.append((m.start(), ghost))
        ghost_end = m.end() if ghost else None
    skip = [(prompt.find(x), prompt.find(x) + len(x)) for x in sentences(prompt) if x in rules and _RULE_WORDS.search(x)]

    def said(pattern):
        for m in re.finditer(pattern, prompt, re.I):
            before = [ghost for start, ghost in actors if start <= m.start()]
            about = before[-1] if before else next((g for start, g in actors if start <= m.start() + 40), False)
            if (about and not any(a <= m.start() < b for a, b in skip)
                    and not re.search(r"\b(?:no|not|never|without)\s+(?:\w+\s+){0,3}$", prompt[:m.start()], re.I)):
                return True
        return False

    if partial or said(r"\bback[- ]turned\b|\b(?:her|his|its) back (?:to|toward)|\bfrom behind\b|"
                       r"\bturned away\b(?![^.]{0,60}\b(?:three-quarter|profile)\b)|"
                       r"\bface (?:is )?(?:hidden|covered|obscured)\b|\bhiding (?:her|his|its) (?:whole )?face\b|"
                       r"\bveil\w* (?:pulled )?(?:down )?(?:over|hiding|covering) (?:(?:her|his|its) )?(?:whole )?face\b"):
        return ["ghost_full_body"]
    furious = said(r"\bfurious\w*|\bfury\b|\benraged\b|\brag(?:e|ing)\b|\battack\w*|\blung(?:e|es|ed|ing)\b|"
                   r"\bcharg(?:es|ing) (?:at|toward)|\broar\w*|\bsnarl\w*|\bshriek\w*|\bbared (?:teeth|fangs)|"
                   r"\bwide[- ]open (?:jaw|mouth)|\bjaws? (?:wide )?(?:open|agape)|\baggressive\w*|\bpounc\w*")
    keys = ["ghost_furious" if furious else "ghost_silent"]
    camera = " ".join(x for x in sentences(prompt) if x.lower().startswith("camera")) or prompt[:250]
    whole_rx = r"full[- ](?:body|length|figure)|head[- ]to[- ]toe|entire body|whole body"
    whole = said(whole_rx) or re.search(whole_rx, camera, re.I)
    shown = said(r"\b(?:standing|stands|walk\w*|running|runs|crawl\w*|hover\w*|floating|silhouette|posture)\b") \
        or re.search(r"\b(?:long shot|wide shot|establishing shot)\b", camera, re.I)
    if whole or (shown and not re.search(r"close[- ]?up|close shot|head-and-shoulders|face fills", camera, re.I)):
        keys.append("ghost_full_body")
    return keys


ROLE_ORDER = {"MAIN CHARACTER": 0, "SUPPORTING CHARACTER": 1, "STORY GHOST": 2}
LIBRARY_USES = {
    "ghost_silent": ("GHOST FACE: SILENT", "Use ONLY for the approved WO GALI ghost's exact facial identity in its calm "
                     "silent expression: face anatomy, eyes, forehead details, veins, cheek marks, mouth and hair."),
    "ghost_furious": ("GHOST FACE: FURIOUS", "Use ONLY for the approved WO GALI ghost's exact facial identity in its furious "
                      "attack expression: face anatomy, eyes, forehead details, veins, cheek marks, mouth and hair."),
    "ghost_full_body": ("GHOST FULL BODY", "Use ONLY for the approved WO GALI ghost's full-body proportions, garment, hair "
                        "length, posture and silhouette. Keep the face hidden or turned away whenever the scene says so."),
    **{key: (f"POSTER COMPOSITION {key.split('_', 1)[1].upper().replace('_', ' ')}",
             "Use ONLY for thumbnail composition, framing, scale contrast and lighting. Never copy its faces, "
             "characters, titles, text, logos or watermarks.") for key in POSTER_KEYS},
}


def plan_episode(base, path, items, meta, cfg):
    """Ordered references for every image of one episode."""
    folder = base / (build_ep_slug(path.stem) + "_IMAGES")
    outside = re.sub(r"`[^`]*`", " ", path.read_text(encoding="utf-8-sig"))
    library = library_status(base)
    people, present, spans = identify_people(items)
    shingles = location_shingles(items, spans)
    declared, ghost_role, declare_error = ghost_declaration(outside, extract_episode_number(path.stem), cfg)
    default_poster = cfg.get("thumbnail_poster") or ""
    designs = {str(k).upper(): str(v) for k, v in (cfg.get("poster_designs") or {}).items()}
    designs.update({k.upper(): v for k, v in re.findall(
        r"(?im)^[ \t>*_#-]*design[ \t]+([A-Z])\**[ \t]*(?:=|:|->|→)\**[ \t]*(.+?)[ \t*]*$", outside)})
    thumbnail_notes = " ".join(re.findall(r"(?im)^[ \t>*_#-]*thumbnail reference\**[ \t]*[:=](.*)$", outside))
    thumbs = {n for n in items if THUMBNAIL_HEADING.search(meta.get(n, "").split("\n")[0])
              or THUMBNAIL_PROMPT.search(items[n])}
    scenes = [n for n in sorted(items) if n not in thumbs]

    rules = repeated_sentences(items)
    named = {n for n in items if mentioned(items[n], WOGALI_GHOST, rules)}
    library_ghost = declared is True or (declared is None and bool(named))
    says_ghost = named | {n for n in items if mentioned(items[n], _GHOST_WORD, rules)}
    ghosts = [i for i, p in enumerate(people) if p.ghost]
    if ghost_role:
        canonical = [i for i, p in enumerate(people) if ghost_role.lower() in {r.lower() for r in p.roles}]
        if not canonical:
            declare_error = f"Ghost Reference names {ghost_role!r} but no character is described with that role"
    else:
        # Prefer clearly supernatural identities; "unblinking" alone can describe a tired person.
        labelled = {r.lower() for x in items.values() for r in re.findall(r"\bGhost:\s+(?:the\s+)?([\w-]+),", x)}
        canonical = [i for i in ghosts if people[i].noun.split()[0] in _GHOST_NOUNS or len(people[i].cues) >= 2
                     or labelled & {r.lower() for r in people[i].roles}]
        canonical = canonical or [i for i in ghosts if not says_ghost or any(i in present[n] for n in says_ghost)]
    ambiguous = library_ghost and len(canonical) > 1 and not ghost_role
    others = {role for i, person in enumerate(people) if i not in canonical for role in person.roles}
    ghost_scenes = {n for n in items if library_ghost and (n in says_ghost or any(i in present[n] for i in canonical))}
    main_pool = [i for i, p in enumerate(people) if not p.ghost]
    appearances = {i: [n for n in scenes if i in present[n]] for i in range(len(people))}
    protagonist = max(main_pool, key=lambda i: (len(appearances[i]), -min(appearances[i], default=999)), default=None)
    described = {(n, i) for n, found in spans.items() for i, _ in found}
    anchors = {i: next((n for n in shown if not present[n][i] and (n, i) in described),
                       next((n for n in shown if not present[n][i]), shown[0]))
               for i, shown in appearances.items() if shown}

    def library_ref(key):
        role, use = LIBRARY_USES[key]
        return Ref(library[key][0], "PERMANENT LIBRARY", role, use)

    plans = {}
    for n in sorted(items):
        prompt, row = items[n], meta.get(n, "")
        plan = plans[n] = Plan(thumbnail=n in thumbs)
        if declare_error:
            plan.error = declare_error
        elif declared is False and n in named:
            plan.error = "Ghost Reference says STORY but this prompt names the WO GALI ghost"
        directive = re.findall(r"\[[ \t]*REFS?[ \t]*:([^\]\n]*)\]", row, re.I)
        chosen = {}     # episode image -> [priority, roles, identities, extra phrases]
        wanted = []     # library keys, in order

        def use_image(k, priority, role, person=None, phrase="", n=n, chosen=chosen):
            if k == n:
                return
            entry = chosen.setdefault(k, [priority, [], [], []])
            entry[0] = min(entry[0], priority)
            entry[1] += [role] if role not in entry[1] else []
            entry[2] += [person] if person is not None and person not in entry[2] else []
            entry[3] += [phrase] if phrase and phrase not in entry[3] else []

        if directive:
            order = []
            for token in (t.strip() for block in directive for t in re.split(r"[,;+|]", block)):
                image = re.fullmatch(r"IMG[-_ ]?0*(\d+)", token, re.I)
                key = resolve_asset(token)
                if image:
                    order.append(int(image[1]))
                elif key:
                    order.append(key)
                elif token and token.lower() != "none":
                    plan.error = f"unknown reference {token!r} in [REF: ...]"
            for item in dict.fromkeys(order):
                if isinstance(item, str):
                    plan.refs.append(library_ref(item))
                    continue
                who = [people[i].label for i in present.get(item, {}) if not (library_ghost and i in canonical)]
                detail = f" of {' and '.join(who)}" if who else ""
                plan.refs.append(Ref(output(folder, item), "CURRENT EPISODE", "OWNER-SELECTED",
                                     f"Use for the established identity, clothing and setting{detail} as this scene requires.", item))
            plan.notes.append("owner [REF: ...] list used exactly")
        else:
            thumb = n in thumbs
            for i in present[n]:
                if n in ghost_scenes and i in canonical:
                    continue      # the permanent library owns this identity
                person, anchor = people[i], anchors.get(i)
                role = "STORY GHOST" if person.ghost else "MAIN CHARACTER" if i == protagonist else "SUPPORTING CHARACTER"
                priority = (1 if person.ghost else 2 if i == protagonist else 3) if thumb else \
                    (3 if person.ghost else 1 if i == protagonist else 2)
                if anchor and anchor < n:
                    use_image(anchor, priority, role, i)
                else:
                    earlier = next((k for k in appearances[i] if k < n), None)
                    if earlier:
                        use_image(earlier, priority, role + " (details)",
                                  phrase=f"the skin, clothing and physical details of {person.label}")
            if thumb and protagonist is not None and protagonist not in present[n] and anchors.get(protagonist) \
                    and re.search(r"main character|protagonist", prompt, re.I):
                use_image(anchors[protagonist], 2, "MAIN CHARACTER", protagonist)

            covered = max((k for k in chosen if len(shingles[n] & shingles[k]) >= 25),
                          key=lambda k: len(shingles[n] & shingles[k]), default=None)
            matches = {k: len(shingles[n] & shingles[k]) for k in scenes if k < n}
            best = max(matches.values(), default=0)
            if best >= 25:
                if covered is not None:
                    chosen[covered][3].append("the established location, architecture and objects")
                else:
                    k = min(k for k, v in matches.items() if v >= max(25, 0.6 * best))
                    use_image(k, 4, "ENVIRONMENT", phrase="the established location, architecture and objects; "
                                                          "ignore its people and poses")
            if n in scenes and re.search(r"\b(?:a|one) (?:moment|second|instant|beat) later\b|\bmoments later\b|"
                                         r"\bsame moment\b|\bcontinuing from\b", prompt, re.I):
                previous = max((k for k in scenes if k < n), default=None)
                if previous:
                    use_image(previous, 5, "PREVIOUS SCENE", phrase="physical continuity with the previous moment")
            for found in re.findall(r"\bIMG[-_ ]?0*(\d{1,3})\b", prompt):
                use_image(int(found), 5, "NAMED IN PROMPT", phrase=f"the continuity this prompt asks from IMG-{int(found):02}")
            if (n > 1 and not thumb and not chosen and not present[n]
                    and (_PERSON_NOUN if people else _PERSON_CUE).search(prompt)):
                # A person the text does not identify: keep V11.17's IMG-01 continuity and say so.
                use_image(1, 1, "EPISODE ANCHOR", phrase="the established characters, clothing, setting and art style")
                plan.notes.append("unrecognised person description; IMG-01 used for continuity (override with [REF: ...])")

            if thumb:
                wanted += [key for key in requested_assets(f"{row} {prompt} {thumbnail_notes}") if key in POSTER_KEYS]
                for letter in re.findall(r"\b[Dd]esign[ -]([A-Z])\b", f"{row} {prompt}"):
                    key = resolve_asset(designs.get(letter, ""))
                    if key in POSTER_KEYS:
                        wanted.append(key)
                    elif not wanted:
                        plan.error = (f"Design {letter} has no approved poster mapping; add 'Design {letter} = poster_98' "
                                      "to the story, or config poster_designs")
                if len(set(wanted)) > 1:
                    plan.error = f"thumbnail asks for several posters ({', '.join(dict.fromkeys(wanted))}); choose with [REF: ...]"
                if not wanted and default_poster:
                    wanted.append(resolve_asset(default_poster))
                if not wanted:
                    plan.notes.append("no composition poster requested by the blueprint or config")
            wanted += [key for key in requested_assets(prompt) if REFERENCE_ASSETS[key] in prompt]

            if n in ghost_scenes:
                if ambiguous:
                    plan.error = (f"more than one ghost-like character ({', '.join(people[i].label for i in canonical)}); "
                                  "add **Ghost Reference:** WO GALI (role) to the story")
                elif not any(k.startswith("ghost_") for k in wanted):
                    target = next((i for i in canonical if i in present[n]), None)
                    wanted += ghost_keys(prompt, people[target] if target is not None else None,
                                         target is not None and present[n][target], others, rules,
                                         [start for i, start in spans[n] if i == target])
            if library_ghost and not ghost_scenes and not ambiguous:
                if cfg.get("wo_gali_ghost_episodes") == "all" and "ghost reference" not in outside.lower():
                    plan.notes.append("no ghost found in this episode; library ghost images not attached")
                else:
                    plan.error = ("WO GALI ghost is selected but no image mentions it; call it 'WO GALI ghost' in the "
                                  "prompts or add [REF: ...] lines")

            ghost_in_refs = any(k.startswith("ghost_") for k in wanted)
            ordered = []
            for key in dict.fromkeys(wanted):
                rank = 0 if key in POSTER_KEYS else (1 if thumb else 3)
                ordered.append((rank, 0, library_ref(key)))
            for k, (priority, roles, identities, phrases) in chosen.items():
                parts = []
                if identities:
                    ranked = sorted(identities, key=lambda i: (i != protagonist, people[i].ghost))
                    names = [("the main character, " if i == protagonist else "") + people[i].label for i in ranked]
                    parts.append("the exact established identity (face, hair, skin tone, age, build, clothing and "
                                 f"accessories) of {'; '.join(names)}")
                    roles = sorted(roles, key=lambda r: ROLE_ORDER.get(r, len(ROLE_ORDER)))
                use = "Use ONLY for " + ", and for ".join(parts + phrases) + "."
                if ghost_in_refs and any(i in present.get(k, {}) for i in canonical):
                    use += " Ignore the ghost visible in it; the ghost comes only from the WO GALI reference images."
                ordered.append((priority, k, Ref(output(folder, k), "CURRENT EPISODE", " + ".join(roles), use, k)))
            plan.refs = [ref for *_, ref in sorted(ordered, key=lambda x: x[:2])]
            if not library_ghost and any(people[i].ghost for i in present[n]):
                plan.notes.append("story ghost: library ghost images not attached (no WO GALI declaration)")
            if not plan.refs and n > 1:
                plan.notes.append("no earlier image shares a character or location; generated from the prompt alone")

        for ref in plan.refs:
            if ref.number and ref.number not in items:
                plan.error = f"IMG-{ref.number:02} is referenced but this blueprint does not generate it"
            elif ref.number in thumbs and n not in thumbs:
                plan.error = f"IMG-{ref.number:02} is a thumbnail and cannot guide a story image"
            elif not ref.number:
                issue = next(v[1] for v in library.values() if v[0] == ref.path)
                plan.error = plan.error or issue

    for n, plan in plans.items():
        seen, todo = set(), list(plan.needs)
        while todo:
            k = todo.pop()
            if k == n:
                plan.error = plan.error or "circular reference dependency"
                break
            if k not in seen and k in plans:
                seen.add(k)
                todo += plans[k].needs
    return plans


def blocked_images(plans, done, known=None):
    """{n: reason} for unsaved images that cannot be generated, including everything waiting on them."""
    blocked = {n: p.error for n, p in plans.items() if p.error and n not in done}
    blocked.update(known or {})
    while True:
        more = {n: f"waits for blocked IMG-{k:02}" for n, p in plans.items() if n not in done and n not in blocked
                for k in sorted(p.needs) if k not in done and k in blocked}
        if not more:
            return blocked
        blocked.update(more)


def check_reference(ref):
    """Full decode right before upload. References are only ever read."""
    if ref.number:
        if not valid(ref.path):
            raise ReferenceUnavailable(f"IMG-{ref.number:02} reference is missing or not a valid PNG: {ref.path}")
        return
    from PIL import Image
    try:
        if ref.path.is_symlink():
            raise ValueError("redirected file")
        with Image.open(ref.path) as im:
            im.load()
    except Exception as exc:
        raise ReferenceUnavailable(f"library reference unreadable: {ref.path} ({short_err(exc)})") from exc


def check_reference_settings(cfg):
    episodes = cfg.get("wo_gali_ghost_episodes", [])
    if not (episodes == "all" or isinstance(episodes, list) and all(type(x) is int for x in episodes)):
        raise ValueError('config.json wo_gali_ghost_episodes must be "all" or a list of episode numbers')
    designs = cfg.get("poster_designs") or {}
    values = list(designs.values()) if isinstance(designs, dict) else [None]
    values += [cfg["thumbnail_poster"]] if cfg.get("thumbnail_poster") else []
    if any(not isinstance(v, str) or resolve_asset(v) not in POSTER_KEYS for v in values):
        raise ValueError("config.json thumbnail_poster/poster_designs must name poster_98, poster_95 or poster_download_1")


def report_library(base, emit=print):
    folder, _ = reference_library(base)
    emit(f"PERMANENT REFERENCE DIRECTORY: {folder}")
    for key, (path, issue, detail) in library_status(base).items():
        emit(f"  {key:<18} {'OK     ' if not issue else 'PROBLEM'} {path.name}  {detail if not issue else issue}")


def report_plan(base, path, items, plans):
    """Dry-run listing. Reads the episode folder, never creates or changes anything."""
    folder = base / (build_ep_slug(path.stem) + "_IMAGES")
    done = set()
    for n in items:
        with suppress(OSError, ValueError):
            if probe_image(output(folder, n))[0] == "PNG":
                done.add(n)
    blocked = blocked_images(plans, done)
    print(f"  EPISODE OUTPUT FOLDER: {folder} ({'exists' if folder.is_dir() else 'created on the first live run'})")
    for n in sorted(items):
        plan = plans[n]
        print(f"\n  EP-{extract_episode_number(path.stem):02d} | IMG-{n:02d}{' | THUMBNAIL' if plan.thumbnail else ''}")
        for i, ref in enumerate(plan.refs, 1):
            state = "" if not ref.number else " (saved)" if ref.number in done else " (generated earlier in the run)"
            print(f"    REF-{i:02d}:\n      Source: {ref.source}\n      Role: {ref.role}\n      File: {ref.path.name}{state}")
        waiting = sorted(plan.needs - done)
        status = (f"BLOCKED ({blocked[n]})" if n in blocked else
                  "PENDING (waits for " + ", ".join(f"IMG-{k:02}" for k in waiting) + ")" if waiting else "READY")
        print(f"    Total References: {len(plan.refs)}\n    Dependency Status: {status}")
        print(f"    Expected Generated Images: {'0 (already saved, skipped on resume)' if n in done else 1}")
        for note in plan.notes:
            print(f"    Note: {note}")
    return blocked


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
 // 8x8 average luminance hash of a 256px copy, enough to tell whether previews were swapped.
 // Drawing straight to 8x8 samples differently for <img> and ImageBitmap sources.
 const fingerprint=source=>{
   const canvas=document.createElement('canvas');canvas.width=canvas.height=256;
   const g=canvas.getContext('2d',{willReadFrequently:true});
   g.drawImage(source,0,0,256,256);
   const d=g.getImageData(0,0,256,256).data,cells=new Array(64).fill(0);
   for(let p=0;p<65536;p++)cells[(p>>13)*8+((p&255)>>5)]+=d[p*4]*.299+d[p*4+1]*.587+d[p*4+2]*.114;
   const mean=cells.reduce((s,x)=>s+x,0)/64;
   return cells.map(x=>x>mean?1:0);
 };
 const distance=(x,y)=>x.reduce((n,bit,i)=>n+(bit!==y[i]),0);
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
 const thumbs=scoped('img').filter(i=>i.width>=24&&i.height>=24&&!i.closest('[role=menu],button[aria-label*=model i]'));
 // Two <img> nodes sharing one URL (placeholder plus preview) are one attachment.
 const urls=new Set();
 const previews=thumbs.filter(i=>{const u=i.currentSrc||i.src||i;return !urls.has(u)&&!!urls.add(u)});
 // A wrapper around several attachments also matches the chip selector. It is not one.
 const chipNodes=scoped(chipSelector).filter(e=>!e.matches(buttons));
 const single=chipNodes.filter(e=>previews.filter(i=>e.contains(i)).length<2&&
   chipNodes.filter(c=>c!==e&&e.contains(c)&&!c.contains(e)).length<2);
 const chips=single.filter(e=>!single.some(p=>p!==e&&p.contains(e)));
 const remove=actions(root).filter(b=>/^(?:remove|discard|delete (?:attachment|file)|हटाएं)(?:\s|$)/i.test(nameOf(b))
   &&!/background|\bbg\b|tool|mode|draft/i.test(nameOf(b))&&enabled(b));
 const busy=!!(root.matches(progress)||scoped(progress).length);
 const empty=!remove.length&&!thumbs.length&&!chips.length;
 // One attachment is a chip, or a preview image outside every chip.
 const tiles=chips.concat(previews.filter(i=>!chips.some(c=>c.contains(i))))
   .sort((x,y)=>x.compareDocumentPosition(y)&Node.DOCUMENT_POSITION_FOLLOWING?-1:1);
 const countIs=k=>previews.length<=k&&chips.length<=k&&remove.length<=k&&
   (Math.max(previews.length,chips.length)===k||tiles.length===k);
 const planned=a.files||[],want=a.expect||planned.length;
 const attrsOf=e=>['title','aria-label','data-filename','data-file-name','alt'].map(k=>e.getAttribute(k)||'').join(' ');
 const unitText=u=>[u,...all('*',u)].map(attrsOf).concat(u.textContent||'').join(' ');
 const fields=chips.map(e=>e.textContent||'').concat(
    deep('[title],[aria-label],[data-filename],[data-file-name],img',root)
     .filter(e=>!within(ed,e)&&!inUploadPopup(e)&&rendered(e)).map(attrsOf));
 const imgNames=fields.join(' ').match(/IMG_(?:[0-9]{2,})_[\p{L}\p{N}\p{M}_]+\.png\b|IMG[-_]\d+\.png\b/giu)||[];
 // Every file name the composer shows must belong to the plan. A truncated name proves nothing.
 const norm=s=>String(s||'').toLowerCase().replace(/[\s_]+/g,'');
 const stray=tiles.map(unitText).concat(remove.map(nameOf),imgNames).filter(t=>!/…|\.\.\./.test(t)).some(t=>{
   // Generic display names such as "image.png" say nothing about which file it is.
   let rest=norm(t.replace(/\b(?:image|photo|picture|upload|file|attachment|untitled)(?:[\s_-]*\(?\d+\)?)?\.(?:png|jpe?g|webp|gif)\b/gi,' | '));
   for(const f of planned)rest=rest.split(norm(f.name)).join('|');
   return /\.(?:png|jpe?g|webp|gif)/.test(rest);
 });
 const upload=window.__wgUpload;
 const record=a.uploadId&&upload?.token===a.uploadId?upload:null;
 const picked=record?record.picked:[];
 const wrong=picked.length>planned.length||picked.some((f,i)=>f.name!==planned[i].name||f.size!==planned[i].size);
 // Order: visible names, and preview pixels against the selected files when readable.
 // "checked" counts tiles whose position one of the two could actually confirm.
 let disorder=false,checked=0;
 const ordered=tiles.length===want?tiles:previews.length===want?previews:[];
 if(a.uploadId&&want>1){
   ordered.forEach((u,i)=>{
     const text=norm(unitText(u));
     const named=planned.slice(0,want).map((f,j)=>[norm(f.name),j]).filter(([name])=>text.includes(name))
       .sort((x,y)=>y[0].length-x[0].length)[0];
     if(named&&named[1]!==i)disorder=true;
     if(named){checked++;return}
     const img=u.tagName==='IMG'?u:u.querySelector('img'),own=record?.prints[i];
     if(!own||!img?.complete||!img.naturalWidth)return;
     try{
       record.shown=record.shown||new Map();
       const url=img.currentSrc||img.src;
       const seen=record.shown.get(url)||fingerprint(img);
       record.shown.set(url,seen);
       if(distance(seen,own)<=3)checked++;
       if(distance(seen,own)>16&&record.prints.some((other,j)=>j!==i&&other&&distance(seen,other)<=3))disorder=true;
     }catch{}
   });
 }
 const identity=!!(record&&picked.length===want&&!wrong&&!stray&&!disorder);
 const preview=countIs(want)&&previews.every(i=>i.complete&&i.naturalWidth>0);
 const attached=want?preview&&!busy&&identity:empty;
 if(a.uploadId&&a.op!=='cleanup'){
   const limit=alerts.match(/[^\n]*(?:you can only (?:upload|attach|add)|too many (?:files|images|photos|attachments)|(?:maximum|limit) of \d+ (?:files|images|photos|attachments)|up to \d+ (?:files|images|photos|attachments))[^\n]*/i);
   // A quota that refills with time is a rate limit: shared cooldown and account switch, not a block.
   if(limit){
     const timed=/try again|later|tomorrow|resets?\b|until|\bper (?:day|hour|week)|\bdaily\b|in \d+ (?:seconds?|minutes?|hours?)/i.test(limit[0]);
     const text=(timed?'Upload limit: ':'Attachment limit: ')+compact(limit[0]).slice(0,160);
     return timed?{error:text,quota:true}:{error:text,limit:true};
   }
   const draftText=String(ed.innerText||ed.value||'');
   if(/upload failed|failed to upload|could not upload|error uploading|unable to upload|unsupported file/i
       .test(alerts+' '+String(root.innerText).replace(draftText,'')))
     return fail('Reference upload failed');
   if(wrong||stray||disorder)
     return fail('Reference upload identity mismatch ('+(wrong?'selected files':stray?'unexpected file name':'order')+')');
 }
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
 if(a.op==='input'){
   // A follow-up selection appends to the verified attachments of the same unsent message.
   const done=a.done||0;
   if(busy||(done?!(countIs(done)&&picked.length===done):!empty))return fail('Composer not clear before upload');
   for(const el of deep('[data-wg-file],[data-wg-plus]')){
      el.removeAttribute('data-wg-file');el.removeAttribute('data-wg-plus');
   }
   const request=done&&upload?.token===a.uploadId?upload:{token:a.uploadId,picked:[],prints:[],lists:new WeakSet()};
   window.__wgUpload=request;
   window.__wgWatchInput=(field,id)=>{
     if(!id||id!==request.token||window.__wgUpload!==request||!field.matches('input[type=file]')||
         !enabled(field)||field.hasAttribute('capture'))return false;
     const remember=()=>{
       const list=field.files;
       if(window.__wgUpload!==request||!list?.length||request.lists.has(list))return;
       request.lists.add(list);
       for(const file of list){
         const i=request.picked.push({name:file.name,size:file.size})-1;
         createImageBitmap(file).then(bitmap=>{request.prints[i]=fingerprint(bitmap)}).catch(()=>{});
       }
     };
     field.addEventListener('input',remember,true);
     field.addEventListener('change',remember,true);
     return true;
   };
   const inputs=deep('input[type=file]').filter(e=>enabled(e)&&clean(e)&&!e.hasAttribute('capture')&&
     (!e.accept||/(?:^|,)\s*(?:image\/(?:\*|png|jpe?g)|\.png|\.jpe?g|\*\/\*)\s*(?:,|$)/i.test(e.accept)));
   const local=inputs.filter(e=>within(root,e));
   const marked=local.filter(e=>/upload|attach|composer|photos/i.test(e.id+' '+label(e)));
   const several=local.filter(e=>e.multiple);
   const target=local.length===1?local[0]:marked.length===1?marked[0]:planned.length>1&&several.length===1?several[0]:null;
   const useInput=e=>{
     if(!window.__wgWatchInput(e,a.uploadId))return fail('Invalid scoped file input');
     e.setAttribute('data-wg-file','yes');
     return {input:true};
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
         attachments:tiles.length,selected:picked.length,orderChecked:checked,
         notice:alerts,dialogText,length:value.length,source,draftSource:source,draftPreview:value.slice(0,40)};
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


class ReferenceUnavailable(RuntimeError):
    """A planned reference is missing or unreadable at send time. Nothing is sent."""


class AttachmentLimit(RuntimeError):
    """ChatGPT refused the required number of attachments. References are never dropped."""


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
        self.reset()

    def reset(self):
        self.episode_cids.pop(self.name, None)
        self.cid, self.count = "", 0
        self.turn = self.user_id = self.upload_id = ""
        self.text = ""
        self.files, self.expect = [], 0  # ordered attachments of the message being composed
        self.resync = self.preloaded = self.bound = False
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
                    userId=self.user_id, bound=self.bound, text=self.text,
                    uploadId=self.upload_id, files=self.files, expect=self.expect, **kwargs)
        state = await asyncio.wait_for(page.evaluate(DOM, args), 12)
        self.assert_epoch(epoch)
        if self.page is not page:
            raise RuntimeError(f"{self.name}: bound page changed")
        cid = state.get("cid") or state.get("chat", "")
        owner = self.other_chat(cid)
        if owner:
            raise SameChat(f"{self.name} landed on {owner}'s conversation {cid}")
        if state.get("limit"):
            raise AttachmentLimit(state["error"])
        if state.get("quota"):
            raise Limited(state["error"])
        if state.get("error"):
            detail = " " + diagnostics(state) if op == "viewer" else ""
            raise RuntimeError(state["error"] + detail)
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

    async def upload(self, paths, done=0):
        """One native file selection into the unsent composer. Returns how many files it carried."""
        if not done:
            self.upload_id = uuid.uuid4().hex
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

        # Also covers a restored draft or a previously interrupted upload.
        await dismiss_menu()
        state = await self.inspect("input", done=done)
        if state.get("input"):
            field = page.locator('[data-wg-file=yes]')
            batch = paths if await field.evaluate("e => e.multiple") else paths[:1]
            await field.set_input_files([str(p) for p in batch], timeout=12000 + 3000 * len(batch))
            return len(batch)
        if not (state.get("plus") or state.get("shortcut")):
            raise RuntimeError("Upload unavailable")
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
            if not await page.evaluate("([e,id]) => window.__wgWatchInput?.(e,id) === true",
                                       [chooser.element, self.upload_id]):
                raise RuntimeError("Upload chooser no longer belongs to the composer")
            batch = paths if chooser.is_multiple() else paths[:1]
            await chooser.set_files([str(p) for p in batch], timeout=10000 + 3000 * len(batch))
            return len(batch)
        finally:
            with suppress(Exception):
                await dismiss_menu()

    async def attach(self, bound, paths):
        """Put every reference into the same unsent composer and verify the set after each selection."""
        done, state = 0, {}
        while done < len(paths):
            done += await self.upload(paths[done:], done)
            self.expect = done
            stable = 0
            try:
                async with asyncio.timeout(float(self.cfg.get("upload_timeout_sec", 90)) + 20 * (done - 1)):
                    while stable < 3:
                        state = await self.inspect()
                        if state.get("background"):
                            await self.foreground(bound)
                        stable = stable + 1 if state.get("attached") and not state.get("busy") else 0
                        await asyncio.sleep(0.25)
            except TimeoutError:
                raise TimeoutError(f"{self.name}: reference set not verified, nothing sent "
                                   f"(expected={done} shown={state.get('attachments')} "
                                   f"selected={state.get('selected')} busy={state.get('busy')})") from None
        self.expect = len(paths)
        checked = state.get("orderChecked", 0)
        order = ("single attachment" if len(paths) == 1 else "order confirmed from the previews" if checked >= len(paths)
                 else f"order follows the file selection; previews confirm {checked} of {len(paths)}")
        log(f"{self.name}: {len(paths)}/{len(paths)} attachments verified "
            f"(selected files and sizes, count, upload finished; {order})")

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

    async def send(self, paths=(), epoch=None):
        if epoch is None:
            epoch = self.switches
        async with self.transaction(epoch, sending=True):
            self.files = [{"name": path.name, "size": path.stat().st_size} for path in paths]
            self.expect = len(self.files)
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
            if paths:
                await self.attach(bound, list(paths))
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
                        except (Limited, ConversationTooLong, SameChat, Paused):
                            raise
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
                                       f"references={len(self.files)} verified={st.get('attached')} "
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

    async def generate(self, n, prompt, folder, refs=(), thumbnail=False):
        if (n % 2 == 1) != (self.number == 1):
            raise RuntimeError(f"Wrong slot for IMG-{n:02}")
        epoch = self.switches
        self.text = message(prompt, refs, thumbnail)
        log(f"{self.name}: IMG-{n:02} generating with {len(refs)} reference(s)")
        for i, ref in enumerate(refs, 1):
            log(f"{self.name}:   REF-{i:02} {ref.role}: {ref.path.name}")
        await self.send([ref.path for ref in refs], epoch)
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


async def episode(context, cfg, folder, items, cooldown, pages, plans, preloaded=False, scan=None):
    """Generate every pending image once its references are saved. Returns {n: reason} for blocked images."""
    if len(pages) != 2 or pages[0] is pages[1] or any(p.context is not context for p in pages):
        raise RuntimeError("Two distinct Brave pages in the same profile are required")
    seen, pending = scan if scan is not None else await asyncio.to_thread(inventory, folder, items, report=True)
    if not pending:
        return {}
    blocked = blocked_images(plans, set(seen))
    attempts = Counter()
    progress = [asyncio.Event()]

    def notify():
        progress[0].set()
        progress[0] = asyncio.Event()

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
                for ref in plan.refs:
                    await asyncio.to_thread(check_reference, ref)
                data = await slot.generate(n, items[n], folder, plan.refs, plan.thumbnail)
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
            try:
                await asyncio.to_thread(atomic, dst, data, expected=pending[n])
                if not await asyncio.to_thread(valid, dst):
                    raise OSError(f"Saved PNG validation failed: {dst}")
            except Exception as exc:
                raise SaveFailed(f"Cannot safely save {dst}: {exc}") from exc
            seen[n] = dh
            del pending[n]
            log(f"{slot.name}: SAVED {dst.name}")

    async def worker(slot, queues, index, active):
        queue = queues[index]
        try:
            while queue:
                # Lowest image whose references are all saved and validated; dependencies may live on the other tab.
                n = next((n for n in queue if plans[n].needs <= seen.keys()), None)
                if n is None:
                    coming = active.union(*queues)
                    stuck = [n for n in queue if any(k not in seen and k not in coming for k in plans[n].needs)]
                    if not stuck:
                        await progress[0].wait()
                        continue
                    for n in stuck:
                        queue.remove(n)
                        missing = ", ".join(f"IMG-{k:02}" for k in sorted(plans[n].needs - seen.keys()))
                        log(f"{slot.name}: IMG-{n:02} waits for {missing}, not available in this round")
                    notify()
                    continue
                queue.remove(n)
                active.add(n)
                attempts[n] += 1
                try:
                    await produce(slot, n, attempts[n] > 1)
                except (SameChat, ConversationTooLong, ViewerStuck, UncertainSend, SaveFailed):
                    # A third chat or an unconfirmed resend would violate the episode contract.
                    raise
                except AttachmentLimit as exc:
                    slot.resync = True
                    blocked[n] = f"{exc} ({len(plans[n].refs)} references required, none were dropped)"
                    log(f"{slot.name}: IMG-{n:02} blocked. {blocked[n]}")
                except Exception as exc:
                    slot.resync = True
                    reason = " ".join(str(exc).split()) or "Timed out waiting for the composer, upload or result"
                    log(f"{slot.name}: IMG-{n:02} failed ({type(exc).__name__}) {reason}")
                finally:
                    active.discard(n)
                    notify()
        finally:
            notify()

    async def complete(numbers):
        while True:
            blocked.update(blocked_images(plans, set(seen), blocked))
            # Images with attempts left whose missing references can still be produced.
            viable = {n for n in numbers if n in pending and n not in blocked and attempts[n] < 3}
            while stale := {n for n in viable if plans[n].needs - seen.keys() - viable}:
                viable -= stale
            if not viable:
                break
            missing = sorted(viable)
            if any(attempts[n] for n in missing):
                log("Catch-up: " + ", ".join(f"IMG-{n:02} (attempt {attempts[n] + 1}/3)" for n in missing))
            queues = [[n for n in missing if n % 2 == 1-i] for i in range(2)]
            active = set()
            workers = [asyncio.create_task(worker(slots[i], queues, i, active)) for i in range(2)]
            try:
                await asyncio.gather(*workers)
            finally:
                for task in workers:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                pages[:] = [slot.page for slot in slots]
        missing = [n for n in numbers if n in pending and n not in blocked]
        if missing:
            labels = ", ".join(f"IMG-{n:02}" for n in missing)
            raise RuntimeError(f"{folder.name}: still missing after 2 catch-up retries: {labels}")

    log("TAB-1 odd / TAB-2 even. Each image waits until its references are saved and verified.")
    await complete(sorted(items))
    _, missing = await asyncio.to_thread(inventory, folder, items)
    missing = [n for n in missing if n not in blocked]
    if missing:
        raise ValueError(f"Incomplete or duplicate episode outputs in {folder}: {missing}")
    return blocked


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


async def live(base, plans, profile=None):
    """plans: [(story path, {n: prompt}, {n: Plan})] from main()."""
    cfg = load_config(base / "config.json")
    default_profile = (base / cfg["brave_chatgpt_profile_dir"]).resolve()
    selected = base / "brave_profiles" / profile if profile else default_profile
    if profile and (selected.is_symlink() or selected.is_junction()):
        raise ValueError("Named Brave profile must be a distinct directory")
    cfg["brave_chatgpt_profile_dir"] = str(selected.resolve())
    for key in ("composer_wait_sec", "generation_timeout_sec", "upload_timeout_sec"):
        if not 0 < float(cfg[key]) < float("inf"):
            raise ValueError(f"Invalid {key}")
    summary = ", ".join(f"EP{extract_episode_number(path.stem):02d} ({len(items)})" for path, items, _ in plans)
    log(f"AGENT 2 {VERSION} — CHATGPT DUAL-TAB IMAGE GENERATOR")
    log(f"Episodes: {summary}")
    log(f"Profile: {selected.resolve()}")
    report_library(base, log)
    problems = []
    pages = []
    cooldown = Cooldown()
    async with AsyncExitStack() as stack:
        context = None
        for path, items, refs in plans:
            folder = prepare(base, path, items)
            scan = await asyncio.to_thread(inventory, folder, items, report=True)
            if not scan[1]:
                log(f"{folder.name}: all {len(items)} verified, skipped")
                continue
            blocked = blocked_images(refs, set(scan[0]))
            for n in sorted(blocked):
                log(f"BLOCKED {folder.name} IMG-{n:02}: {blocked[n]}")
            if set(scan[1]) <= set(blocked):
                problems += [f"{folder.name} IMG-{n:02}: {blocked[n]}" for n in sorted(blocked)]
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
            blocked = await episode(context, cfg, folder, items, cooldown, pages, refs, preloaded=True, scan=scan)
            problems += [f"{folder.name} IMG-{n:02}: {why}" for n, why in sorted(blocked.items())]
            log(f"Complete: {folder.name} ({len(items) - len(blocked)}/{len(items)} verified)")
    if problems:
        raise RuntimeError("Blocked images (nothing was submitted for them):\n  " + "\n  ".join(problems))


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
    check_reference_settings(cfg)
    stories = discover(base, opt.selector)
    if opt.dry_run:
        report_library(base)
    plans, blocked = [], 0
    for path in stories:
        if opt.dry_run:
            print(f"\n{VERSION} {path}")
        meta = {}
        items = parse(path, dry_run=opt.dry_run, meta=meta)
        refs = plan_episode(base, path, items, meta, cfg)
        plans.append((path, items, refs))
        if opt.dry_run:
            for n in (1, 2):
                if n not in items:
                    print(f"  FINAL IMG-{n:02d} skipped or absent")
                    continue
                composed = message(items[n], refs[n].refs, refs[n].thumbnail)
                print(f"  FINAL IMG-{n:02d} chars={len(composed)} "
                      f"first160={composed[:160]!r} last140={composed[-140:]!r}")
            blocked += len(report_plan(base, path, items, refs))
    if opt.dry_run:
        totals = f"{len(plans)} stories, {sum(len(p) for _, p, _ in plans)} prompts"
        if blocked:
            sys.exit(f"DRY RUN FOUND PROBLEMS: {totals}, {blocked} image(s) BLOCKED (see Dependency Status above)")
        print(f"DRY RUN OK: {totals}")
        return
    prevent_windows_sleep(True)
    try:
        asyncio.run(live(base, plans, opt.profile))
    finally:
        prevent_windows_sleep(False)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        sys.exit(f"STOPPED: {type(exc).__name__}: {exc}")
