"""WO GALI Agent 2 V11.23 | Python 3.13 | Brave CDP.
Run in the automation directory. Dry run uses the standard library only.
Live dependencies: Pillow and playwright. Existing Brave windows stay open.
V11.19: permanent dual-folder reference routing. Folder 1 is the read-only library in
"The Nun/MASTER PROUMPT AND EXTREME_DARK_HORROR"; Folder 2 is the current episode's image folder
(EP_NN_Slug_IMAGES, or EP_NN_Slug/images for new episodes). Every image is routed by Rules 1-5
(IMG-01 zero uploads, non-ghost frames, first ghost frame, later ghost frames, thumbnail), uploaded as
one verified ordered set, generated in strict numeric order and saved before the next image starts.
Anchors: the approved WO GALI ghost's Folder 2 anchors come only from frames generated with G01/G02/G03 or an
earlier episode anchor (never from IMG-01 or a REF: NONE frame). IMG-G1 is the image Rule 4 uploads: the
first anchor frame, replaced by the face anchor once a frame that explicitly shows her face has run Rule 3.
An episode-specific ghost seen in IMG-01 gets IMG-01 as a provisional anchor, reported in the manifest.
V11.20: an accepted prompt is never sent twice (a per-image generation transaction is persisted before the click;
after it only that same turn is recovered, also across restarts; only a finished turn that keeps answering with a
refusal or a rate limit and never showed an image is a rejected request, and a refused thumbnail waits for the
owner); Design A/B/C in any letter case; thumbnails recognised from their heading or instruction; completed images
are checked against recorded input fingerprints (stale outputs are generated again, owner-approved images are
kept); dry run and live run share one inventory audit; generated outputs must meet the prompt's geometry (vertical
9:16 by default): a mismatched download is kept aside and never resent, an existing mismatched image is reported
and kept.
V11.21: the EP 07-EP 17 topic registry is the owner's exact mapping; a ghost the frame names but does not show ("is
not in this shot", "is off-screen", "Only the protagonist is visible") is no sighting and establishes no anchor; a
heading that places a thumbnail inside the scene or forbids one ("Thumbnail on phone", "No thumbnail") is no
thumbnail; output sizes are read in context (mandatory, approved, prohibited, or a reference/source size) and ratios
are checked exactly; a kept image that misses the current requirement without the owner's approval is never used as a
reference (another validated anchor is used where one serves every role, else the dependent image blocks; --approve
EP:IMG approves a kept image as it is).
V11.22: a ghost named only as obstructed, gone from the place, a sound, a dialogue mention or not yet on screen is
no sighting unless the sentence goes on to show her, and a clause whose subject "she" can only mean her (nobody else
in the frame may be "she") counts like a mention ("No part of her is visible"); a negation scoped to a photo, a
hidden face of a placed ghost or an off-screen body with a supernatural hand keeps the visible part; a face or a
body the prompt says is not shown is no face or costume anchor; a frame that says both that she is absent and
visible, or whose deciding words may be about somebody else, is blocked with a diagnostic (a REF line decides
instead; such a frame is no anchor); a numbered "Final Thumbnail" heading counts with an explicit poster-composition
instruction; input, source and ignored sizes never approve an output, a mandatory prompt size is not widened by
heading sizes, and "Generate/Make/Output ... at WxH" demands that size unless hedged or a size in the scene; a
replaced file is no approval of its geometry (approvals hold for the exact approved content), and a reference that
changes on disk during the run gets the next run's audit verdict before it is uploaded.
V11.23: permanent references are a versioned, data-driven registry (built in, or wg_reference_registry.json beside the
agent): ghost phases (P01 = the owner's existing three references, P02-P04 registered and disabled until their files
are supplied and approved), each one identity with G01 SILENT_WATCHER, G02 FURIOUS_ATTACK and G03 FULL_BODY, and
thumbnail designs A-J (A, B, C enabled). WEBP, PNG, JPG and JPEG are read everywhere; a file is used only when its
exact SHA-256, format and size are an approved variant (never for its name; --approve-asset approves an export).
Every story gets one ghost phase and one thumbnail design, OWNER-selected or least recently used (persistent SQLite
history, no immediate repetition, no episode rotation, nothing random), reserved atomically before its prompts are
written (--reserve prints the writer handoff) and adopted by retries, restarts, renumbering and the shared Hindi and
English artwork. An episode is bound to its phase: no other phase is ever resolved, cached or uploaded. A story in the
manifest workflow follows its approved routing manifest (wg.routing/1) exactly and never falls back to the prose.
Uploads pass one hard allowlist in both upload paths (the locked phase's views, the reserved poster for the
thumbnail only, strictly earlier verified episode images) and send the exact verified bytes; the composer must be
provably empty first (only the agent's own leftovers are cleared); attachments are accepted only by byte-identical
previews in order, and the request is revalidated right before Send. More references than the verified attachment
capacity (default 5) block with CAPACITY_EXCEEDED; nothing is truncated, dropped or substituted.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import copy
import ctypes
import hashlib
import io
import itertools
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
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit


VERSION = "V11.23"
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
# A standalone status line of a reply in progress ("Creating image", "Thinking", "Getting started"). Only a whole
# short line counts: "I can't help with creating an image ..." is a finished answer, not a status.
BUSY_LINE_RE = re.compile(
    r"\W*(?:(?:creating|generating|making|rendering|drawing|editing|preparing)\s+(?:(?:an?|the|your|one)\s+)?"
    r"(?:new\s+)?image|image creation in progress|thinking|working on (?:it|your (?:image|request))|getting started|"
    r"almost (?:done|there))\W*", re.I)


def busy_status(notice):
    """True when a line of the notice is only a status label of a reply that is still running."""
    return any(BUSY_LINE_RE.fullmatch(line.strip()) for line in (notice or "").splitlines() if line.strip())


# Owner-approved topic fallback for EP 07-EP 17 (V11.21). Used only when a story file names no Story Name or banner
# text; every other episode is read from its own story file, as before.
EPISODE_TOPIC_REGISTRY: Dict[int, Tuple[str, str]] = {
    7: ("पड़ोसी की खिड़की", "Padosi_ki_Khidki"),
    8: ("अस्पताल का वार्ड नंबर नौ", "Ward_Number_9"),
    9: ("ट्रेन की ऊपर वाली बर्थ", "Upar_wali_Berth"),
    10: ("पत्थर की आखिरी सीमा", "Patthar_ki_Seema"),
    11: ("दुकान की बूढ़ी ग्राहक", "Boodhi_Grahak"),
    12: ("छत का ताला", "Chhat_ka_Tala"),
    13: ("रात का पेट्रोल पंप", "Petrol_Pump"),
    14: ("आखिरी मेट्रो", "Aakhiri_Metro"),
    15: ("हॉस्टल का कमरा", "Hostel_ka_Kamra"),
    16: ("कराची की लाल दुल्हन", "Karachi_ki_Lal_Dulhan"),
    17: ("काठमांडू की उलटे पैरों वाली औरत", "Kathmandu_ki_Ulte_Pairon_Wali_Aurat"),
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


# ── Folder 1: permanent reference library ───────────────────────────────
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
    # Ghost files: the planner words these per scene (_g01_use, _g02_use, G03_USE); never garment or hairstyle.
    "ghost_silent": "the approved WO GALI ghost's quiet facial identity only: long narrow gaunt face, cold blue-grey "
                    "skin, pale amber eyes, forehead veins, the dark mark on her anatomical left cheek and facial "
                    "proportions",
    "ghost_furious": "the approved WO GALI ghost's attack mouth and teeth only",
    "ghost_full_body": "the approved ghost's body proportions, tall narrow silhouette, long thin limbs and hair length "
                       "only; never its black garment, neutral feet, pose or background",
    "poster_98": "thumbnail composition, framing, scale contrast and lighting only",
    "poster_95": "thumbnail composition, framing, scale contrast and lighting only",
    "poster_download_1": "thumbnail composition, framing, scale contrast and lighting only",
}
REFERENCE_MIN_SIDE = 64
# V11.23: a registered asset may exist as WEBP, PNG, JPG or JPEG (see the registry below).
IMAGE_EXTENSIONS = (".webp", ".png", ".jpg", ".jpeg")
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


# ── V11.23: data-driven permanent reference registry (Folder 1) ──────────────────────────────────────────────────
# One phase is one WO GALI ghost identity with three complementary views of that same identity (G01 quiet face, G02
# attack expression, G03 full body); one thumbnail design is one composition poster. Phases and designs are data: a
# new one is added in wg_reference_registry.json beside the agent, never in this code. Registered (listed), approved
# (an approved content hash exists for it), verified (the local file is exactly approved content) and enabled (the
# owner enabled it and every file of it verified) are distinct states.
REGISTRY_FILE = "wg_reference_registry.json"
REGISTRY_SCHEMA_VERSION = "wg.registry/1"
REGISTRY_FORMATS = {"webp": "WEBP", "png": "PNG", "jpg": "JPEG", "jpeg": "JPEG"}
FORMAT_MIME = {"WEBP": "image/webp", "PNG": "image/png", "JPEG": "image/jpeg"}
GHOST_VIEWS = ("G01", "G02", "G03")
VIEW_KEY = {"G01": "ghost_silent", "G02": "ghost_furious", "G03": "ghost_full_body"}
KEY_VIEW = {v: k for k, v in VIEW_KEY.items()}
VIEW_TITLE = {"G01": "SILENT_WATCHER", "G02": "FURIOUS_ATTACK", "G03": "FULL_BODY"}
# Designs A, B and C keep their V11.19 keys, so completed images keep their recorded input fingerprints.
LEGACY_DESIGN_KEYS = {"A": "poster_98", "B": "poster_95", "C": "poster_download_1"}
# An export suffix appended directly to an approved stem ("...SILENT_WATCHER(20261231-083211).webp", "(8)",
# "download (1)(9).webp"). The "(1)" of "download (1)" is part of that stem: it follows a space.
EXPORT_SUFFIX_RE = re.compile(r"\((?:[0-9]{1,4}|[0-9]{8}-[0-9]{6})\)")
PHASE_ID_RE = re.compile(r"P[0-9]{2,}")
DESIGN_ID_RE = re.compile(r"[A-Z][A-Z0-9_]{0,15}")
RATING_RE = re.compile(r"[0-9]{1,2}\.[0-9]{1,2}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
_OWNER_EVIDENCE = "owner order V11.23 (supplied reference evidence)"

DEFAULT_REGISTRY = {
    "schema_version": REGISTRY_SCHEMA_VERSION,
    "revision": 1,
    "reference_root": "The Nun/MASTER PROUMPT AND EXTREME_DARK_HORROR",
    "supported_extensions": ["webp", "png", "jpg", "jpeg"],
    "default_max_attachments": 5,
    "verified_capacity": None,
    "selection": {"ghost_mode": "AUTO", "thumbnail_mode": "AUTO", "strategy": "LEAST_RECENTLY_USED",
                  "avoid_consecutive_repetition": True},
    "phases": {
        "P01": {
            "identity_id": "WO_GALI_P01", "enabled": True,
            "approval": _OWNER_EVIDENCE + ": the owner's existing three approved WO GALI references are Phase 01",
            "views": {
                "G01": {"file": "WO_GALI_PHASE_01_GHOST_01_SILENT_WATCHER.webp",
                        "aliases": ["WO_GALI_GHOST_01_SILENT_WATCHER"],
                        "variants": [{"sha256": "79b394662996c9e7eae46a88ecc107809a502b4993ebc6f61247dc3ec23290a1",
                                      "width": 1080, "height": 1920, "format": "WEBP",
                                      "approval": _OWNER_EVIDENCE + " G01 WO_GALI_GHOST_01_SILENT_WATCHER"
                                                  "(20261231-083211).webp"}]},
                "G02": {"file": "WO_GALI_PHASE_01_GHOST_02_FURIOUS_ATTACK.webp",
                        "aliases": ["WO_GALI_GHOST_02_FURIOUS_ATTACK"],
                        "variants": [{"sha256": "0de6c3c0dbdd0298e6ed9e12282624111a52669d80373f5ea5e017c05b82a70a",
                                      "width": 1080, "height": 1920, "format": "WEBP",
                                      "approval": _OWNER_EVIDENCE + " G02 WO_GALI_GHOST_02_FURIOUS_ATTACK(8).webp"}]},
                "G03": {"file": "WO_GALI_PHASE_01_GHOST_03_FULL_BODY.webp",
                        "aliases": ["WO_GALI_GHOST_03_FULL_BODY"],
                        "variants": [{"sha256": "e7c699c3b29e1e7486488359fe399329e9254bce20b4e0b1241b7fc837088687",
                                      "width": 941, "height": 1672, "format": "WEBP",
                                      "approval": _OWNER_EVIDENCE + " G03 WO_GALI_GHOST_03_FULL_BODY"
                                                  "(20261231-083216).webp"}]}}},
        **{pid: {"identity_id": f"WO_GALI_{pid}", "enabled": False, "approval": "",
                 "views": {view: {"file": f"WO_GALI_PHASE_{pid[1:]}_GHOST_{view[1:]}_{VIEW_TITLE[view]}.webp",
                                  "aliases": [], "variants": []} for view in GHOST_VIEWS}}
           for pid in ("P02", "P03", "P04")},
    },
    "thumbnail_designs": {
        "A": {"file": "GPT RATING 9.8The Nun.webp", "rating": "9.8", "enabled": True,
              "approval": _OWNER_EVIDENCE + " Design A GPT RATING 9.8The Nun(9).webp",
              "variants": [{"sha256": "48d9b6d58841368a028b15a397148c038e665753fa816eefce0eb7cb77cb3bd1",
                            "width": 954, "height": 1697, "format": "WEBP",
                            "approval": _OWNER_EVIDENCE + " Design A"}],
              "composition": "a dominant cold upper portrait over a smaller warm lower scene: dramatic scale contrast, "
                             "a strong vertical silhouette and separated warm and cold lighting"},
        "B": {"file": "GPT RATING 9.5 download.webp", "rating": "9.5", "enabled": True,
              "approval": _OWNER_EVIDENCE + " Design B GPT RATING 9.5 download(7).webp",
              "variants": [{"sha256": "6254f4d5c52ec94c01b6252e9a9b83a18010fd4ec47b4f3f9f617a49094da3a9",
                            "width": 736, "height": 1043, "format": "WEBP",
                            "approval": _OWNER_EVIDENCE + " Design B"}],
              "composition": "deep symmetrical architectural framing around a central illuminated subject: an arched "
                             "visual structure, a dark threatening presence above, layered depth and controlled light"},
        "C": {"file": "download (1).webp", "rating": None, "enabled": True,
              "approval": _OWNER_EVIDENCE + " Design C download (1)(9).webp",
              "variants": [{"sha256": "7c2dc61da18aff45c09d63ea6d5e9e1dd1548dcf57bfdc509a6ffe30ec49adc0",
                            "width": 736, "height": 1104, "format": "WEBP",
                            "approval": _OWNER_EVIDENCE + " Design C"}],
              "composition": "layered foreground and background subjects: an imposing upper presence over a smaller "
                             "environmental layer, a dramatic visual hierarchy and strong separation of scales"},
        **{d: {"file": f"GPT RATING {r}.webp", "rating": r, "enabled": False, "approval": "", "variants": [],
               "composition": ""}
           for d, r in (("D", "9.9"), ("E", "9.7"), ("F", "9.6"), ("G", "9.4"), ("H", "9.3"), ("I", "9.2"),
                        ("J", "9.1"))},
    },
}


def _nfc(text):
    import unicodedata
    return unicodedata.normalize("NFC", text)


def _stem_ext(name):
    stem, dot, ext = name.rpartition(".")
    return (stem, ext.lower()) if dot else (name, "")


def strict_json_loads(raw, what="JSON"):
    """JSON with no duplicate keys, no NaN/Infinity and no float where an integer may be meant (the caller's type
    checks then reject floats). Raises ValueError with the exact problem."""
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError(f"{what}: duplicate key {key!r}")
            out[key] = value
        return out

    def constant(name):
        raise ValueError(f"{what}: invalid numeric value {name}")
    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what}: {exc}") from None


def canonical_json(obj):
    """Deterministic serialization for structured hashes: sorted keys, no whitespace, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def canonical_sha256(obj):
    return hashlib.sha256(canonical_json(obj)).hexdigest()


class RegistryAsset:
    """One registered permanent image: a ghost view of one phase or a thumbnail design poster."""

    def __init__(self, asset_id, kind, key, file, *, phase=None, view=None, identity=None, design=None, rating=None,
                 aliases=(), variants=(), enabled=False, approval="", composition="", directory=""):
        self.asset_id, self.kind, self.key, self.file = asset_id, kind, key, _nfc(file)
        self.phase, self.view, self.identity = phase, view, identity
        self.design, self.rating, self.composition = design, rating, composition
        self.aliases = [_nfc(a) for a in aliases]
        self.variants = [dict(v) for v in variants]
        self.enabled, self.approval, self.directory = bool(enabled), approval, directory
        self.revision = 0

    @property
    def stem(self):
        return _stem_ext(self.file)[0]

    def record(self):
        return {"asset_id": self.asset_id, "registry_revision": self.revision, "kind": self.kind,
                "phase": self.phase, "identity": self.identity, "view": self.view, "design": self.design,
                "rating": self.rating, "visual_role": ASSET_ROLE.get(self.key, self.kind), "canonical_file": self.file,
                "aliases": list(self.aliases), "variants": list(self.variants), "approval": self.approval,
                "enabled": self.enabled, "composition": self.composition or None, "directory": self.directory}


class Registry:
    """The validated runtime registry: phases, designs and selection defaults."""

    def __init__(self, data, source="built-in"):
        self.source = source
        problems = validate_registry_data(data)
        if problems:
            raise ValueError(f"{source}: invalid reference registry:\n  " + "\n  ".join(problems))
        self.data = data
        self.revision = data["revision"]
        self.root = data["reference_root"]
        self.extensions = [e.lower() for e in data["supported_extensions"]]
        self.default_max_attachments = data["default_max_attachments"]
        self.verified_capacity = data["verified_capacity"]
        self.selection = dict(data["selection"])
        self.phases: Dict[str, Dict] = {}
        self.designs: Dict[str, RegistryAsset] = {}
        self.assets: Dict[str, RegistryAsset] = {}
        for pid in sorted(data["phases"], key=_natural_key):
            p = data["phases"][pid]
            views = {}
            for view in GHOST_VIEWS:
                v = p["views"][view]
                v = {"file": v} if isinstance(v, str) else v
                asset = RegistryAsset(f"{pid}.{view}", "PHASE_VIEW", VIEW_KEY[view], v["file"], phase=pid, view=view,
                                      identity=p["identity_id"], aliases=v.get("aliases", []),
                                      variants=v.get("variants", []), enabled=p.get("enabled", False),
                                      approval=v.get("approval", p.get("approval", "")),
                                      directory=p.get("directory", ""))
                asset.revision = self.revision
                views[view] = asset
                self.assets[asset.asset_id] = asset
            self.phases[pid] = {"identity": p["identity_id"], "enabled": bool(p.get("enabled", False)),
                                "approval": p.get("approval", ""), "views": views,
                                "excluded_designs": list(p.get("excluded_designs", []))}
        for did in sorted(data["thumbnail_designs"], key=_natural_key):
            d = data["thumbnail_designs"][did]
            d = {"file": d} if isinstance(d, str) else d
            key = LEGACY_DESIGN_KEYS.get(did, f"poster_design_{did}")
            asset = RegistryAsset(f"DESIGN.{did}", "POSTER", key, d["file"], design=did, rating=d.get("rating"),
                                  aliases=d.get("aliases", []), variants=d.get("variants", []),
                                  enabled=d.get("enabled", False), approval=d.get("approval", ""),
                                  composition=d.get("composition", ""), directory=d.get("directory", ""))
            asset.revision = self.revision
            self.designs[did] = asset
            self.assets[asset.asset_id] = asset

    def poster_key(self, design):
        return self.designs[design].key if design in self.designs else None

    def design_of_key(self, key):
        return next((d for d, a in self.designs.items() if a.key == key), None)

    def view_asset(self, phase, key):
        p = self.phases.get(phase)
        return p["views"][KEY_VIEW[key]] if p is not None and key in KEY_VIEW else None

    def asset_for_key(self, key, phase=None):
        """The registry asset behind a plan key: a ghost view of the given phase, or a design poster."""
        if key in KEY_VIEW:
            return self.view_asset(phase, key)
        design = self.design_of_key(key)
        return self.designs.get(design) if design else None


def _natural_key(text):
    return [int(t) if t.isdigit() else t for t in re.split(r"([0-9]+)", str(text))]


def validate_registry_data(data):
    """Strict structural check of a registry document (every problem is listed; nothing is coerced)."""
    out = []

    def is_int(v):
        return isinstance(v, int) and not isinstance(v, bool)

    if not isinstance(data, dict):
        return ["the registry must be a JSON object"]
    allowed = {"schema_version", "revision", "reference_root", "supported_extensions", "default_max_attachments",
               "verified_capacity", "selection", "phases", "thumbnail_designs"}
    for key in sorted(set(data) - allowed):
        out.append(f"unknown field {key!r}")
    for key in sorted(allowed - set(data)):
        out.append(f"missing field {key!r}")
    if out:
        return out
    if data["schema_version"] != REGISTRY_SCHEMA_VERSION:
        out.append(f"schema_version must be {REGISTRY_SCHEMA_VERSION!r}")
    if not is_int(data["revision"]) or data["revision"] < 1:
        out.append("revision must be a positive integer")
    root = data["reference_root"]
    if (not isinstance(root, str) or not root.strip() or root.startswith(("/", "\\")) or ":" in root or
            any(part in ("", ".", "..") for part in re.split(r"[\\/]", root))):
        out.append("reference_root must be a relative path inside the automation directory (no '..', no drive)")
    exts = data["supported_extensions"]
    if (not isinstance(exts, list) or not exts or len(set(exts)) != len(exts) or
            any(not isinstance(e, str) or e.lower() not in REGISTRY_FORMATS for e in exts)):
        out.append(f"supported_extensions must be a list of distinct values from {sorted(REGISTRY_FORMATS)}")
    if not is_int(data["default_max_attachments"]) or not 1 <= data["default_max_attachments"] <= 5:
        out.append("default_max_attachments must be an integer from 1 to 5 (a higher capacity applies only with "
                   "verification evidence recorded by --probe-capacity)")
    if data["verified_capacity"] is not None:
        out.append("verified_capacity must be null: verified capacity is evidence recorded in the agent state by "
                   "--probe-capacity for one browser, profile, account, interface, model and upload method")
    sel = data["selection"]
    if not isinstance(sel, dict) or set(sel) != {"ghost_mode", "thumbnail_mode", "strategy",
                                                 "avoid_consecutive_repetition"}:
        out.append("selection must have exactly ghost_mode, thumbnail_mode, strategy, avoid_consecutive_repetition")
    else:
        if sel["ghost_mode"] not in ("AUTO", "OWNER") or sel["thumbnail_mode"] not in ("AUTO", "OWNER"):
            out.append("selection ghost_mode and thumbnail_mode must be AUTO or OWNER")
        if sel["strategy"] != "LEAST_RECENTLY_USED":
            out.append("selection strategy must be LEAST_RECENTLY_USED")
        if not isinstance(sel["avoid_consecutive_repetition"], bool):
            out.append("selection avoid_consecutive_repetition must be true or false")

    def check_file(where, value, extensions):
        record = {"file": value} if isinstance(value, str) else value
        if not isinstance(record, dict):
            out.append(f"{where}: must be a filename or an object")
            return
        extra = set(record) - {"file", "aliases", "variants", "approval", "rating", "enabled", "composition",
                               "directory"}
        if extra:
            out.append(f"{where}: unknown field(s) {sorted(extra)}")
        name = record.get("file")
        if not isinstance(name, str) or not name or "/" in name or "\\" in name or ":" in name:
            out.append(f"{where}: file must be a plain filename")
            return
        stem, ext = _stem_ext(name)
        if not stem or ext not in REGISTRY_FORMATS:
            out.append(f"{where}: {name!r} needs one of the extensions {sorted(REGISTRY_FORMATS)}")
        aliases = record.get("aliases", [])
        if not isinstance(aliases, list) or any(not isinstance(a, str) or not a.strip() or "/" in a or "\\" in a
                                                for a in aliases):
            out.append(f"{where}: aliases must be a list of filename stems")
        directory = record.get("directory", "")
        if directory and (not isinstance(directory, str) or any(p in ("", ".", "..") for p in re.split(r"[\\/]",
                                                                                                        directory)) or
                          ":" in directory or directory.startswith(("/", "\\"))):
            out.append(f"{where}: directory must be a relative subdirectory of reference_root")
        for i, v in enumerate(record.get("variants", []) if isinstance(record.get("variants", []), list) else [None]):
            if not isinstance(v, dict) or set(v) - {"sha256", "width", "height", "format", "approval"} or \
                    not isinstance(v.get("sha256"), str) or not SHA256_RE.fullmatch(v["sha256"]) or \
                    not is_int(v.get("width")) or not is_int(v.get("height")) or v["width"] < 1 or v["height"] < 1 or \
                    v.get("format") not in FORMAT_MIME or not isinstance(v.get("approval", ""), str):
                out.append(f"{where}: variant {i + 1} needs sha256 (64 lowercase hex), width, height (positive "
                           f"integers), format (WEBP, PNG or JPEG) and an approval text")

    phases = data["phases"]
    if not isinstance(phases, dict) or not phases:
        out.append("phases must be a non-empty object")
    else:
        for pid, p in phases.items():
            if not PHASE_ID_RE.fullmatch(pid):
                out.append(f"phase {pid!r}: the identifier must look like P01")
            if not isinstance(p, dict) or set(p) - {"identity_id", "enabled", "views", "approval", "directory",
                                                    "excluded_designs"}:
                out.append(f"phase {pid}: unknown or missing fields")
                continue
            if not isinstance(p.get("identity_id"), str) or not ID_RE.fullmatch(p["identity_id"]):
                out.append(f"phase {pid}: identity_id must be an identifier")
            if not isinstance(p.get("enabled", False), bool):
                out.append(f"phase {pid}: enabled must be true or false")
            views = p.get("views")
            if not isinstance(views, dict) or set(views) != set(GHOST_VIEWS):
                out.append(f"phase {pid}: views must be exactly G01, G02 and G03")
                continue
            for view in GHOST_VIEWS:
                check_file(f"phase {pid} {view}", views[view], data["supported_extensions"])
        identities = [p.get("identity_id") for p in phases.values() if isinstance(p, dict)]
        if len(set(identities)) != len(identities):
            out.append("two phases share one identity_id")
    designs = data["thumbnail_designs"]
    if not isinstance(designs, dict) or not designs:
        out.append("thumbnail_designs must be a non-empty object")
    else:
        ratings = []
        for did, d in designs.items():
            if not DESIGN_ID_RE.fullmatch(did):
                out.append(f"design {did!r}: the identifier must be an upper-case letter followed by upper-case "
                           "letters, digits or '_' (A, J, K2, AA)")
            check_file(f"design {did}", d, data["supported_extensions"])
            if isinstance(d, dict):
                rating = d.get("rating")
                if rating is not None and (not isinstance(rating, str) or not RATING_RE.fullmatch(rating)):
                    out.append(f"design {did}: rating must be an exact decimal string such as \"9.8\" or null")
                elif rating is not None:
                    ratings.append(rating)
                if not isinstance(d.get("enabled", False), bool):
                    out.append(f"design {did}: enabled must be true or false")
        if len(set(ratings)) != len(ratings):
            out.append("two designs share one rating string; a rating names exactly one design")
    owners = {}
    for where, value in ([(f"phase {pid} {v}", p["views"][v]) for pid, p in (phases or {}).items()
                          if isinstance(p, dict) and isinstance(p.get("views"), dict) for v in p["views"]] +
                         [(f"design {d}", v) for d, v in (designs or {}).items()]):
        for v in (value.get("variants") or []) if isinstance(value, dict) else []:
            sha = v.get("sha256") if isinstance(v, dict) else None
            if isinstance(sha, str):
                if sha in owners and owners[sha] != where:
                    out.append(f"{where} and {owners[sha]} approve the same content {sha[:12]}…; one approved image "
                               "belongs to exactly one registry asset")
                owners.setdefault(sha, where)
    names = {}
    for where, value in ([(f"phase {pid} {v}", p["views"][v]) for pid, p in (phases or {}).items()
                          if isinstance(p, dict) and isinstance(p.get("views"), dict) for v in p["views"]] +
                         [(f"design {d}", v) for d, v in (designs or {}).items()]):
        record = {"file": value} if isinstance(value, str) else value if isinstance(value, dict) else {}
        for stem in [_stem_ext(str(record.get("file", "")))[0]] + list(record.get("aliases", []) or []):
            folded = _nfc(str(stem)).casefold()
            if folded in names and names[folded] != where:
                out.append(f"{where} and {names[folded]} both claim the filename stem {stem!r}")
            names.setdefault(folded, where)
    return out


def load_registry(base):
    """The registry file beside the agent, else the built-in V11.23 registry (DEFAULT_REGISTRY)."""
    path = Path(base) / REGISTRY_FILE
    if not path.exists():
        return Registry(DEFAULT_REGISTRY)
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError(f"{path}: the registry must be a regular file")
    return Registry(strict_json_loads(path.read_text(encoding="utf-8-sig"), path.name), path.name)


def webp_header(data):
    """('WEBP', width, height, animated) from the RIFF container, or the reason it is invalid."""
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return "not a WebP file"
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        return "WebP is truncated or has trailing data (RIFF size does not match the file)"
    pos, width, height, animated, image = 12, None, None, False, False
    while pos + 8 <= len(data):
        tag, length = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
        body = data[pos + 8:pos + 8 + length]
        if len(body) != length:
            return "WebP chunk is truncated"
        if tag == b"VP8X":
            if length < 10:
                return "WebP VP8X header is damaged"
            animated = animated or bool(body[0] & 0x02)
            width, height = 1 + int.from_bytes(body[4:7], "little"), 1 + int.from_bytes(body[7:10], "little")
        elif tag == b"VP8 ":
            if length < 10 or body[3:6] != b"\x9d\x01\x2a":
                return "WebP VP8 frame header is damaged"
            image = True
            if width is None:
                width, height = (int.from_bytes(body[6:8], "little") & 0x3FFF,
                                 int.from_bytes(body[8:10], "little") & 0x3FFF)
        elif tag == b"VP8L":
            if length < 5 or body[0] != 0x2F:
                return "WebP VP8L header is damaged"
            image = True
            if width is None:
                bits = int.from_bytes(body[1:5], "little")
                width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        elif tag in (b"ANIM", b"ANMF"):
            animated = True
        pos += 8 + length + (length & 1)
    if pos != len(data):
        return "WebP chunk structure is damaged"
    if not image and not animated:
        return "WebP holds no image data"
    if not width or not height:
        return "WebP has no frame size"
    return "WEBP", width, height, animated


def png_is_animated(data):
    """True for an APNG (an acTL chunk before the image data)."""
    pos = 8
    while pos + 8 <= len(data):
        length, tag = int.from_bytes(data[pos:pos + 4], "big"), data[pos + 4:pos + 8]
        if tag == b"acTL":
            return True
        if tag in (b"IDAT", b"IEND"):
            return False
        pos += 12 + length
    return False


def reference_header(data):
    """Standard-library format check of a permanent reference: (format, width, height, animated) or a reason."""
    if data[:4] == b"RIFF":
        return webp_header(data)
    head = image_header(data)
    if isinstance(head, str):
        return "not a WebP, PNG or JPEG file" if head == "not a PNG or JPEG file" else head
    fmt, w, h = head
    return fmt, w, h, png_is_animated(data) if fmt == "PNG" else False


def decode_reference(data, fmt, width, height):
    """Full decode with Pillow: '' when the image decodes completely as one still frame of the header's size, else the
    reason (also when Pillow has no decoder for the format)."""
    try:
        from PIL import Image, features
    except ImportError:
        return "Pillow is not installed (full image decoding unavailable)"
    if fmt == "WEBP" and not features.check("webp"):
        return "this Pillow build has no WebP decoder"
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format != fmt:
                return f"decoder reports {im.format}, not {fmt}"
            if getattr(im, "is_animated", False) or getattr(im, "n_frames", 1) != 1:
                return "animated images are not permanent references"
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            if im.size != (width, height):
                return f"decoded size {im.size[0]}x{im.size[1]} differs from the header {width}x{height}"
    except Exception as exc:                                   # damaged, truncated or unsupported data
        return f"cannot be decoded ({type(exc).__name__}: {short_err(exc)})"
    return ""


def unsafe_path_problem(path, root):
    """'' when path is a plain regular file directly inside root (no link, junction, alternate data stream, hard link
    or redirected ancestor), else the reason."""
    path, root = Path(path), Path(root)
    name = path.name
    if ":" in name or name in ("", ".", ".."):
        return f"{name!r} is not a plain file name (alternate data stream or path syntax)"
    try:
        if path.parent.resolve(strict=True) != root.resolve(strict=True):
            return f"{path} is not directly inside {root}"
        for p in [path] + list(path.parents):
            if p.is_symlink() or p.is_junction():
                return f"{p} is a symbolic link or junction"
            if p == root.parent:
                break
        st = path.lstat()
    except OSError as exc:
        return f"{path.name}: {short_err(exc)}"
    import stat as stat_mod
    if not stat_mod.S_ISREG(st.st_mode):
        return f"{path.name} is not a regular file"
    if st.st_nlink != 1:
        return f"{path.name} has {st.st_nlink} hard links; a permanent or episode reference must have exactly one"
    # Windows reports the on-disk letter case in realpath(); a case-only difference is no redirection.
    if os.path.normcase(os.path.realpath(path)) != os.path.normcase(os.path.abspath(path)):
        return f"{path} is redirected to {os.path.realpath(path)}"
    return ""


class AssetStatus:
    """Availability of one registered permanent image. name is the file actually used; ok means verified: the file
    is exactly approved content (SHA-256 of an approved variant) with that variant's format and size."""

    def __init__(self, key, name, path, ok, reason="", fmt="", width=0, height=0, size=0, stamp=None, note="",
                 asset=None, sha256="", deep=False, variant=None):
        self.key, self.name, self.path, self.ok, self.reason = key, name, path, ok, reason
        self.fmt, self.width, self.height, self.size, self.stamp = fmt, width, height, size, stamp
        self.asset, self.sha256, self.deep, self.variant = asset, sha256, deep, variant
        self.registered = asset.file if asset is not None else REFERENCE_ASSETS.get(key, key)
        self.note = note

    @property
    def asset_id(self):
        return self.asset.asset_id if self.asset is not None else self.key

    @property
    def state(self):
        if self.ok:
            return "VERIFIED" if self.deep else "VERIFIED_HEADER"
        return "UNAPPROVED" if self.reason.startswith("UNAPPROVED") else "INVALID"

    def describe(self):
        if not self.ok:
            return self.reason
        level = "decoded" if self.deep else "header-checked"
        text = (f"READY ({self.fmt} {self.width}x{self.height}, {self.size / 1024:.0f} KiB, {level}, approved sha256 "
                f"{self.sha256[:12]}…)")
        return text + (f"; {self.note}" if self.note else "")


def load_approvals(base):
    """Exact-content approvals recorded with --approve-asset ({} without a state database). Read-only."""
    db = StateDB(base, readonly=True)
    try:
        return db.approvals()
    finally:
        db.close()


class ReferenceLibrary:
    """Read-only access to the registered permanent images in Folder 1. Never creates, renames or writes.
    V11.23: a library is bound to one ghost phase. Its plan keys ghost_silent, ghost_furious and ghost_full_body are
    that phase's G01, G02 and G03 and nothing else, so an episode can never resolve, verify, cache or upload a view of
    another phase. Thumbnail posters are shared by every phase. for_phase(p) is the same library bound to another
    phase; its caches are keyed by registry asset id, so two phases never share an entry. phase=None: no ghost phase
    is reserved (the ghost keys then resolve to nothing)."""

    def __init__(self, base, registry=None, approvals=None, phase="P01"):
        self.base = Path(base)
        self.registry = registry or REGISTRY
        self.root = self.base / Path(self.registry.root)
        self.approvals = load_approvals(self.base) if approvals is None else approvals
        self.phase = phase
        self.verified_ids: Dict[str, AssetStatus] = {}       # asset_id -> deep-verified status (shared by phases)
        self.dhash_ids: Dict[str, int] = {}                   # asset_id -> dHash
        self._listing: Dict[str, Optional[Tuple[List[str], Dict[str, List[str]]]]] = {}

    def for_phase(self, phase):
        """This library bound to another phase (registry, approvals and the asset-id caches are shared)."""
        lib = copy.copy(self)
        lib.phase = phase
        return lib

    # plan keys of the bound phase
    def keys(self):
        return list(VIEW_KEY.values()) + [a.key for a in self.registry.designs.values()]

    def asset(self, key):
        return self.registry.asset_for_key(key, self.phase)

    @property
    def verified(self):
        """{plan key: deep-verified status} of the bound phase's views and every poster."""
        out = {}
        for key in self.keys():
            a = self.asset(key)
            if a is not None and a.asset_id in self.verified_ids:
                out[key] = self.verified_ids[a.asset_id]
        return out

    @property
    def dhashes(self):
        out = {}
        for key in self.keys():
            a = self.asset(key)
            if a is not None and a.asset_id in self.dhash_ids:
                out[key] = self.dhash_ids[a.asset_id]
        return out

    # Folder 1 itself
    def directory_problem(self, directory=None):
        root = Path(directory) if directory is not None else self.root
        for p in (root, self.root):
            if p.is_symlink() or p.is_junction():
                return f"Refusing redirected reference directory {p}"
        if root.is_dir():
            return ""
        parent = root.parent
        if parent.is_dir():
            nearby = sorted(p.name for p in parent.iterdir() if p.is_dir())
            where = f"Directories inside {parent}: " + (" | ".join(nearby) if nearby else "(none)")
        else:
            nearby = sorted(p.name for p in self.base.iterdir()
                            if p.is_dir() and re.search(r"nun|proum|prompt|horror", p.name, re.I)) \
                if self.base.is_dir() else []
            where = f"Missing {parent}. Similar directories in {self.base}: " + (" | ".join(nearby) if nearby else "(none)")
        return f"Permanent reference directory not found: {root}. {where}"

    def asset_dir(self, asset):
        return self.root / Path(asset.directory) if asset.directory else self.root

    def listing(self, directory):
        key = str(directory)
        if key not in self._listing:
            try:
                entries = os.listdir(directory)
            except OSError:
                self._listing[key] = None
                return None
            groups = collections.defaultdict(list)
            for e in entries:
                groups[_nfc(e).casefold()].append(e)
            self._listing[key] = (entries, {k: v for k, v in groups.items() if len(v) > 1})
        return self._listing[key]

    def refresh(self):
        """Forget the directory listings (a file was added or renamed since the last check)."""
        self._listing.clear()

    def approved_variants(self, asset):
        return list(asset.variants) + list(self.approvals.get(asset.asset_id, []))

    def candidates(self, asset):
        """[(entry, how)] files that may hold this asset: the canonical stem, an approved alias stem, or either one
        followed directly by an export suffix, with a supported extension (case of the extension ignored). Names are
        compared after Unicode NFC normalization; the stem itself is compared exactly (case included)."""
        found = self.listing(self.asset_dir(asset))
        if found is None:
            return []
        entries, _ = found
        stems = [(asset.stem, "canonical")] + [(a, "alias") for a in asset.aliases]
        out = []
        for entry in entries:
            stem, ext = _stem_ext(_nfc(entry))
            if ext not in self.registry.extensions:
                continue
            for cand, how in stems:
                if stem == cand:
                    out.append((entry, how))
                    break
                if stem.startswith(cand) and EXPORT_SUFFIX_RE.fullmatch(stem[len(cand):]):
                    out.append((entry, how + "+export-suffix"))
                    break
        return out

    def claims(self, entry, directory):
        """Every registry asset whose stems match this directory entry (more than one is an ambiguity)."""
        out = []
        for asset in self.registry.assets.values():
            if self.asset_dir(asset) == directory and any(e == entry for e, _ in self.candidates(asset)):
                out.append(asset.asset_id)
        return out

    @staticmethod
    def integrity_problem(entry, data):
        """'' or why these bytes cannot be a permanent reference (signature, structure, format of the extension,
        animation, size): checked before approval, so a damaged file is reported as damaged."""
        head = reference_header(data)
        if isinstance(head, str):
            return head, None
        fmt, width, height, animated = head
        ext = _stem_ext(entry)[1]
        if fmt != REGISTRY_FORMATS.get(ext):
            return f"{fmt} data in a .{ext} file", head
        if animated:
            return "animated images are not permanent references", head
        if min(width, height) < REFERENCE_MIN_SIDE:
            return f"{width}x{height} is too small", head
        return "", head

    def check_asset(self, asset, *, deep=False):
        """The status of one registry asset. Verified means: exactly one candidate file, a plain regular file inside
        its registered directory, structurally valid (fully decoded when deep), and its exact SHA-256, format and size
        are those of an approved variant. A file is never approved for its name."""
        key = asset.key
        directory = self.asset_dir(asset)
        problem = self.directory_problem(directory)
        if problem:
            return AssetStatus(key, asset.file, directory / asset.file, False, "MISSING DIRECTORY", asset=asset)
        listing = self.listing(directory)
        if listing is None:
            return AssetStatus(key, asset.file, directory / asset.file, False, "UNREADABLE DIRECTORY", asset=asset)
        entries, collisions = listing
        found = self.candidates(asset)
        if not found:
            stems = [s.casefold() for s in [asset.stem] + asset.aliases]
            squash = lambda t: re.sub(r"[\s_\-]+", "", t.casefold())        # noqa: E731
            folded = [e for e in entries if _stem_ext(_nfc(e))[0].casefold() in stems]
            similar = [e for e in entries if e not in folded and _stem_ext(e)[1] in REGISTRY_FORMATS and
                       re.sub(EXPORT_SUFFIX_RE, "", squash(_stem_ext(_nfc(e))[0])) in {squash(x) for x in stems}]
            hint = f" Found different capitalization: {', '.join(map(repr, folded))}." if folded else ""
            hint += f" Similar file name(s), not used: {', '.join(similar)}." if similar else ""
            return AssetStatus(key, asset.file, directory / asset.file, False, "MISSING FILE." + hint, asset=asset)
        notes, usable = [], []
        approved = {v["sha256"]: v for v in self.approved_variants(asset)}
        for entry, how in found:
            group = collisions.get(_nfc(entry).casefold())
            if group:
                return AssetStatus(key, entry, directory / entry, False,
                                   "CASE OR UNICODE COLLISION: " + " | ".join(map(repr, group)), asset=asset)
            other = [a for a in self.claims(entry, directory) if a != asset.asset_id]
            if other:
                return AssetStatus(key, entry, directory / entry, False,
                                   f"AMBIGUOUS: {entry!r} matches {asset.asset_id} and {', '.join(other)}", asset=asset)
            path = directory / entry
            problem = unsafe_path_problem(path, directory)
            if problem:
                notes.append(f"{entry}: {problem}")
                continue
            try:
                stamp = fingerprint(path)
                data = path.read_bytes()
            except (OSError, ValueError) as exc:
                notes.append(f"{entry}: unreadable ({short_err(exc)})")
                continue
            sha = hashlib.sha256(data).hexdigest()
            bad, head = self.integrity_problem(entry, data)
            variant = approved.get(sha)
            if not bad and variant is not None and head[:3] != (variant["format"], variant["width"],
                                                                variant["height"]):
                bad = (f"{head[0]} {head[1]}x{head[2]} differs from its approved variant {variant['format']} "
                       f"{variant['width']}x{variant['height']}")
            usable.append((entry, how, path, stamp, data, sha, variant, bad, head))
        winners = [u for u in usable if u[6] is not None and not u[7]]
        exact = [u for u in winners if u[0] == asset.file]
        if len(winners) > 1 and len(exact) == 1:
            notes.append("AMBIGUITY WARNING: also found " + " | ".join(u[0] for u in winners if u is not exact[0]) +
                         " (not used; the exact canonical file name wins)")
            winners = exact
        elif len(winners) > 1:
            return AssetStatus(key, winners[0][0], winners[0][2], False,
                               "AMBIGUOUS: " + " | ".join(u[0] for u in winners) + f" all hold approved content of "
                               f"{asset.asset_id}; keep exactly one of them", asset=asset)
        others = [u for u in usable if u not in winners]
        if winners and others:
            notes.append("ignored unapproved or invalid candidate(s): " + " | ".join(u[0] for u in others))
        if not winners:
            damaged = next((u for u in usable if u[7]), None)
            if damaged is not None:
                return AssetStatus(key, damaged[0], damaged[2], False, f"INVALID IMAGE: {damaged[7]}", asset=asset,
                                   sha256=damaged[5])
            if usable:
                entry, how, path, stamp, data, sha, _, _, head = usable[0]
                owner = next((a.asset_id for a in self.registry.assets.values() if a.asset_id != asset.asset_id and
                              sha in {v["sha256"] for v in self.approved_variants(a)}), None)
                if owner:
                    return AssetStatus(key, entry, path, False,
                                       f"DUPLICATE CONTENT: {entry} is byte-identical to the approved content of "
                                       f"{owner}; one file is never shared by two registry assets", asset=asset,
                                       sha256=sha)
                return AssetStatus(key, entry, path, False,
                                   f"UNAPPROVED: {entry} ({head[0]} {head[1]}x{head[2]}, sha256 {sha}) is not an "
                                   f"approved variant of {asset.asset_id}; a file is never approved for its name. "
                                   f"Approve this exact file with --approve-asset {asset.asset_id} after checking it",
                                   asset=asset, sha256=sha)
            return AssetStatus(key, found[0][0], directory / found[0][0], False,
                               "INVALID FILE: " + "; ".join(notes), asset=asset)
        entry, how, path, stamp, data, sha, variant, _, head = winners[0]
        fmt, width, height, _ = head
        if deep:
            problem = decode_reference(data, fmt, width, height)
            if problem:
                return AssetStatus(key, entry, path, False, f"INVALID IMAGE: {problem}", asset=asset, sha256=sha)
            if fingerprint(path) != stamp:
                return AssetStatus(key, entry, path, False, "CHANGED WHILE BEING VERIFIED", asset=asset, sha256=sha)
        if how != "canonical":
            notes.append(f"resolved {how} variant file {entry} (canonical name {asset.file})")
        return AssetStatus(key, entry, path, True, "", fmt, width, height, len(data), stamp, "; ".join(notes),
                           asset=asset, sha256=sha, deep=deep, variant=variant)

    def check_id(self, asset_id, *, deep=False):
        return self.check_asset(self.registry.assets[asset_id], deep=deep)

    def duplicate_problems(self, statuses):
        """Two distinct registry assets holding the same bytes is an identity conflict: both are unusable."""
        by_sha = collections.defaultdict(list)
        for s in statuses:
            if s.ok:
                by_sha[s.sha256].append(s)
        out = {}
        for group in by_sha.values():
            ids = sorted({s.asset_id for s in group})
            if len(ids) > 1:
                for s in group:
                    out[s.asset_id] = f"DUPLICATE CONTENT: {s.name} is byte-identical to " + \
                                      ", ".join(i for i in ids if i != s.asset_id)
        return out

    def all_statuses(self, *, deep=False):
        """{asset_id: status} for every registered asset, with cross-asset duplicate content rejected."""
        out = {aid: self.verified_ids.get(aid) or self.check_asset(a, deep=deep)
               for aid, a in self.registry.assets.items()}
        for aid, why in self.duplicate_problems(out.values()).items():
            s = out[aid]
            out[aid] = AssetStatus(s.key, s.name, s.path, False, why, asset=s.asset, sha256=s.sha256)
        return out

    def phase_state(self, phase, statuses=None):
        """(active, problems) of one phase: the owner enabled it and its three views verified as three distinct files
        of that one identity."""
        p = self.registry.phases.get(phase)
        if p is None:
            return False, [f"phase {phase} is not registered"]
        statuses = statuses or self.all_statuses()
        problems = []
        if not p["enabled"]:
            problems.append(f"phase {phase} is registered but not enabled in the registry")
        views = [statuses[p["views"][v].asset_id] for v in GHOST_VIEWS]
        for view, s in zip(GHOST_VIEWS, views):
            if not s.ok:
                problems.append(f"{phase}.{view}: {s.reason}")
        shas = [s.sha256 for s in views if s.ok]
        if len(set(shas)) != len(shas):
            problems.append(f"phase {phase}: two views are the same file")
        return not problems, problems

    def design_state(self, design, statuses=None):
        a = self.registry.designs.get(design)
        if a is None:
            return False, [f"Design {design} is not registered"]
        statuses = statuses or self.all_statuses()
        s = statuses[a.asset_id]
        problems = [] if a.enabled else [f"Design {design} is registered but not enabled in the registry"]
        if not s.ok:
            problems.append(f"Design {design}: {s.reason}")
        return not problems, problems

    def _gated(self, key, status, every):
        """A verified status is usable only when its phase is active or its design is enabled."""
        if not status.ok:
            return status
        a = status.asset
        if a.kind == "PHASE_VIEW":
            ok, problems = self.phase_state(a.phase, every)
        else:
            ok, problems = self.design_state(a.design, every)
        if ok:
            return status
        return AssetStatus(key, status.name, status.path, False, "NOT ACTIVE: " + "; ".join(problems), asset=a,
                           sha256=status.sha256)

    def statuses(self, *, deep=False):
        """{plan key: status} of one episode: its phase's three views and every design poster."""
        every = self.all_statuses(deep=deep)
        out = {}
        for key in self.keys():
            a = self.asset(key)
            if a is None:
                why = ("NO GHOST PHASE RESERVED for this story" if self.phase is None else
                       f"NOT REGISTERED: phase {self.phase}")
                out[key] = AssetStatus(key, REFERENCE_ASSETS.get(key, key), self.root / key, False, why)
            else:
                out[key] = self._gated(key, every[a.asset_id], every)
        return out

    def check(self, key, *, deep=False):
        """The status of one plan key of the bound phase (V11.22 interface)."""
        a = self.asset(key)
        if a is None:
            return AssetStatus(key, REFERENCE_ASSETS.get(key, key), self.root / key, False,
                               f"NOT REGISTERED: {key} (phase {self.phase})")
        return self.verified_ids.get(a.asset_id) or self.check_asset(a, deep=deep)

    def verify(self, keys):
        """Deep-check the assets a run needs (Pillow decode included) and that their phase is active (all three views
        verified and distinct) or their design enabled. Returns problems; caches verified assets and their dHashes by
        asset id."""
        problems = []
        every = None
        for key in keys:
            asset = self.asset(key)
            if asset is None:
                problems.append(f"{key}: no registered asset for phase {self.phase}")
                continue
            if asset.asset_id not in self.verified_ids:
                status = self.check_asset(asset, deep=True)
                if not status.ok:
                    problems.append(f"{asset.asset_id} {status.name}: {status.reason}")
                    continue
                dh = dhash_bits(status.path)
                if dh is None:
                    problems.append(f"{status.name}: cannot be hashed")
                    continue
                self.verified_ids[asset.asset_id], self.dhash_ids[asset.asset_id] = status, dh
            every = every or self.all_statuses()
            gated = self._gated(key, self.verified_ids[asset.asset_id], every)
            if not gated.ok:
                problems.append(f"{asset.asset_id} {gated.name}: {gated.reason}")
                self.verified_ids.pop(asset.asset_id, None)
        for aid, why in self.duplicate_problems(self.verified_ids.values()).items():
            problems.append(why)
            self.verified_ids.pop(aid, None)
        return problems

    def usable_statuses(self):
        """{asset_id: status} with each verified status gated by its phase being active or its design enabled."""
        every = self.all_statuses()
        return {aid: self._gated(s.key, s, every) for aid, s in every.items()}

    def dhash_for(self, key):
        a = self.asset(key)
        return self.dhash_ids.get(a.asset_id) if a is not None else None

    def verified_status(self, key):
        a = self.asset(key)
        return self.verified_ids.get(a.asset_id) if a is not None else None


def install_registry(registry):
    """Make one registry the agent's catalogue: plan keys, filenames, poster phrases, masks and directive tokens."""
    global REGISTRY, REFERENCE_ASSETS, POSTER_ASSETS, DESIGN_POSTERS, POSTER_DESIGN, POSTER_PHRASES, POSTER_ANCHOR_RE
    global FILENAME_MASK_RE, TOKEN_INDEX, FOLDER1_SHORT
    REGISTRY = registry
    p01 = registry.phases.get("P01") or next(iter(registry.phases.values()))
    REFERENCE_ASSETS = {VIEW_KEY[v]: p01["views"][v].file for v in GHOST_VIEWS}
    REFERENCE_ASSETS.update({a.key: a.file for a in registry.designs.values()})
    POSTER_ASSETS = tuple(a.key for a in registry.designs.values())
    DESIGN_POSTERS = {d: a.key for d, a in registry.designs.items()}
    POSTER_DESIGN = {v: k for k, v in DESIGN_POSTERS.items()}
    for d, a in registry.designs.items():
        ASSET_ROLE[a.key] = f"THUMBNAIL COMPOSITION (DESIGN {d})"
        ASSET_USE[a.key] = ("thumbnail composition, framing, scale contrast and lighting only" +
                            (f" ({a.composition})" if a.composition else ""))
    words = r"(?:poster|rating|rated|reference|composition|thumbnail|design)"
    phrases, anchors = [], {}
    for d, a in registry.designs.items():
        if a.rating:
            r = r"(?<![0-9.])" + re.escape(a.rating) + r"(?![0-9])"
            anchors[a.key] = re.compile(r)
            phrases.append((a.key, re.compile(rf"{r}(?:[^.\n]{{0,40}}\b{words}\b)|\b{words}\b[^.\n]{{0,40}}{r}", re.I)))
    if "poster_download_1" in POSTER_DESIGN:
        anchors["poster_download_1"] = re.compile(r"\bdownload\s*\(1\)|\bthird\b", re.I)
        phrases.append(("poster_download_1", re.compile(
            r"\bdownload\s*\(1\)|\bthird\s+(?:approved\s+)?(?:poster|thumbnail reference|composition reference|"
            r"reference poster)\b", re.I)))
    POSTER_PHRASES, POSTER_ANCHOR_RE = tuple(phrases), anchors
    stems = sorted({_stem_ext(a.file)[0] for a in registry.assets.values()} |
                   {s for a in registry.assets.values() for s in a.aliases}, key=len, reverse=True)
    FILENAME_MASK_RE = re.compile(
        "|".join(re.escape(s) + r"(?:\((?:[0-9]{1,4}|[0-9]{8}-[0-9]{6})\))?(?:\.(?:webp|png|jpe?g))?" for s in stems) +
        r"|\b(?:GHOST|POSTER)_[A-Z0-9_.()]+\b|\bWO_GALI_PHASE_[0-9]{2,}_GHOST_[0-9]{2}_[A-Z_]+\b", re.I)
    tokens = {alias: key for key, aliases in TOKEN_ALIASES.items() for alias in aliases + (key.upper(),)}
    for d, a in registry.designs.items():
        for alias in (f"DESIGN_{d}", f"POSTER_{d}", f"THUMBNAIL_DESIGN_{d}", a.key.upper()):
            tokens.setdefault(_norm_token(alias), a.key)
        if a.rating:
            for alias in (f"RATING_{a.rating}", f"GPT_RATING_{a.rating}", f"POSTER_{a.rating}", f"{a.rating}_POSTER"):
                tokens.setdefault(_norm_token(alias), a.key)
    TOKEN_INDEX = tokens
    FOLDER1_SHORT = {**{VIEW_KEY[v]: v for v in GHOST_VIEWS},
                     **{a.key: f"DESIGN {d}" for d, a in registry.designs.items()}}
    global DESIGN_MENTION_RE, FILE_NAME_RE, FILE_NAME_INDEX
    # Every registered file name a blueprint may write (canonical or alias stem, an optional export suffix and any
    # supported extension), with the plan key and the phase it belongs to (None for a design poster).
    index = {}
    for pid, p in registry.phases.items():
        for a in p["views"].values():
            for stem in [a.stem] + a.aliases:
                index.setdefault(_nfc(stem).casefold(), (a.key, pid, a.asset_id))
    for a in registry.designs.values():
        for stem in [a.stem] + a.aliases:
            index.setdefault(_nfc(stem).casefold(), (a.key, None, a.asset_id))
    FILE_NAME_INDEX = index
    FILE_NAME_RE = re.compile(
        "(?<![\\w])(" + "|".join(re.escape(stem) for stem in sorted(index, key=len, reverse=True)) +
        r")(?:\((?:[0-9]{1,4}|[0-9]{8}-[0-9]{6})\))?(?:\.(?:webp|png|jpe?g))?(?![\w])", re.I)
    multi = sorted((d for d in registry.designs if len(d) > 1), key=len, reverse=True)
    DESIGN_MENTION_RE = re.compile(r"\b(design)\s+(" + "".join(re.escape(d) + "|" for d in multi) + r"[a-z])\b", re.I)
    return registry


DEFAULT_ATTACHMENT_CAPACITY = 5


def library_names(library=None):
    """Every file name a registered permanent image may carry: each canonical and alias stem with each supported
    extension, plus the files actually found for them (export-suffix names included). The page script reports such a
    name in the composer that is not in the current plan as a stale or foreign attachment."""
    reg = library.registry if library is not None else REGISTRY
    names = {f"{stem}.{ext}" for a in reg.assets.values() for stem in [a.stem] + a.aliases for ext in reg.extensions}
    if library is not None:
        for a in reg.assets.values():
            names.update(entry for entry, _ in library.candidates(a))
    return sorted(names)


# ── V11.23: durable agent state (SQLite): story identity, reservations, usage history, approvals, manifests,
# attachment capability evidence and job locks ────────────────────────────────────────────────────────────────────
STATE_DB_FILE = "_wg_agent2_state.sqlite3"
STATE_DB_SCHEMA = 1
JOB_LOCK_STALE_SEC = 600
CAPABILITY_REVISION = 1          # bump when the upload or preview-verification code changes incompatibly
ID_PATTERN = r"[A-Za-z][A-Za-z0-9_.-]*"
ID_RE = re.compile(ID_PATTERN)
STORY_META_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?\*\*[ \t]*(?P<k>Story[ \t]+UID|Artwork[ \t]+UID|Story[ \t]+Revision|Language|"
    r"Reservation[ \t]+ID|Ghost[ \t]+Phase|Thumbnail[ \t]+Design)[ \t]*:?[ \t]*\*\*[ \t]*:?[ \t]*(?P<v>[^\n]*?)[ \t]*$",
    re.I | re.M)


class StateDB:
    """The agent's transactional store beside the agent. Every write runs in one BEGIN IMMEDIATE transaction, so two
    workers never interleave a reservation, a usage-history entry or a lock. The dry run opens it read-only and never
    creates it."""

    def __init__(self, base, *, readonly=False):
        import sqlite3
        self.path = Path(base) / STATE_DB_FILE
        self.readonly = readonly
        self.sqlite3 = sqlite3
        if readonly:
            if not self.path.exists():
                self.conn = None
                return
            uri = self.path.resolve().as_uri() + "?mode=ro"
            self.conn = sqlite3.connect(uri, uri=True, timeout=30, isolation_level=None)
        else:
            if self.path.is_symlink() or self.path.is_junction():
                raise ValueError(f"Refusing redirected state database {self.path}")
            self.conn = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
            self.conn.execute("PRAGMA journal_mode=DELETE")
            self.conn.execute("PRAGMA synchronous=FULL")
            self.migrate()
        self.conn.row_factory = sqlite3.Row

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    @contextmanager
    def tx(self):
        if self.conn is None or self.readonly:
            raise ValueError("the agent state database is read-only here (dry run): nothing is reserved or recorded")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def migrate(self):
        ddl = """
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reservations(
            reservation_id TEXT PRIMARY KEY, artwork_uid TEXT NOT NULL, story_uid TEXT NOT NULL,
            episode TEXT NOT NULL, story_revision INTEGER NOT NULL, language TEXT NOT NULL,
            registry_revision INTEGER NOT NULL, phase TEXT, identity TEXT, design TEXT NOT NULL,
            phase_mode TEXT NOT NULL, design_mode TEXT NOT NULL, excluded TEXT NOT NULL, snapshot TEXT NOT NULL,
            selection_sha256 TEXT NOT NULL, reasons TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('ACTIVE','SUPERSEDED')), created_at TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS reservations_one_active ON reservations(artwork_uid) WHERE status='ACTIVE';
        CREATE TABLE IF NOT EXISTS reservation_stories(
            story_uid TEXT PRIMARY KEY, artwork_uid TEXT NOT NULL, language TEXT NOT NULL, added_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS usage_history(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL CHECK(kind IN ('PHASE','DESIGN')),
            asset TEXT NOT NULL, reservation_id TEXT NOT NULL, at TEXT NOT NULL, UNIQUE(kind, reservation_id));
        CREATE TABLE IF NOT EXISTS story_aliases(
            alias TEXT PRIMARY KEY, story_uid TEXT NOT NULL, added_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS asset_approvals(
            asset_id TEXT NOT NULL, sha256 TEXT NOT NULL CHECK(length(sha256)=64), width INTEGER NOT NULL,
            height INTEGER NOT NULL, format TEXT NOT NULL, approval TEXT NOT NULL, approved_at TEXT NOT NULL,
            PRIMARY KEY(asset_id, sha256));
        CREATE TABLE IF NOT EXISTS manifests(
            story_uid TEXT NOT NULL, revision INTEGER NOT NULL, manifest_sha256 TEXT NOT NULL,
            md_sha256 TEXT NOT NULL, metadata_sha256 TEXT NOT NULL, approved_at TEXT NOT NULL,
            PRIMARY KEY(story_uid, revision));
        CREATE TABLE IF NOT EXISTS manifest_workflow(story_uid TEXT PRIMARY KEY, entered_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS capabilities(
            context_sha256 TEXT PRIMARY KEY, context TEXT NOT NULL, tested_count INTEGER NOT NULL,
            verification_revision INTEGER NOT NULL, verified_at TEXT NOT NULL, evidence TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS job_locks(
            job TEXT PRIMARY KEY, owner TEXT NOT NULL, pid INTEGER NOT NULL, host TEXT NOT NULL,
            acquired_at TEXT NOT NULL, heartbeat REAL NOT NULL);
        """
        with self.tx() as c:
            for statement in ddl.split(";"):
                if statement.strip():
                    c.execute(statement)
            row = c.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
            if row is None:
                c.execute("INSERT INTO meta(key, value) VALUES('schema', ?)", (str(STATE_DB_SCHEMA),))
            elif int(row[0]) > STATE_DB_SCHEMA:
                raise ValueError(f"{self.path.name} was written by a newer agent (schema {row[0]}); refusing to use it")

    def rows(self, sql, args=()):
        if self.conn is None:
            return []
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    # approvals of exact permanent-reference content
    def approvals(self):
        out = collections.defaultdict(list)
        for r in self.rows("SELECT * FROM asset_approvals ORDER BY approved_at"):
            out[r["asset_id"]].append({"sha256": r["sha256"], "width": r["width"], "height": r["height"],
                                       "format": r["format"], "approval": r["approval"]})
        return dict(out)

    def approve_asset(self, asset_id, sha, width, height, fmt, approval):
        other = self.rows("SELECT asset_id FROM asset_approvals WHERE sha256=? AND asset_id<>?", (sha, asset_id))
        if other:
            raise ValueError(f"this exact content is already approved for {other[0]['asset_id']}; one approved image "
                             "belongs to exactly one registry asset")
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO asset_approvals VALUES(?,?,?,?,?,?,?)",
                      (asset_id, sha, width, height, fmt, approval, _now()))

    # usage history and reservations
    def history(self):
        return self.rows("SELECT kind, asset, reservation_id, seq FROM usage_history ORDER BY seq")

    def active_reservation(self, artwork_uid):
        rows = self.rows("SELECT * FROM reservations WHERE artwork_uid=? AND status='ACTIVE'", (artwork_uid,))
        return rows[0] if rows else None

    def story_reservation(self, story_uid):
        rows = self.rows("SELECT r.* FROM reservations r JOIN reservation_stories s ON s.artwork_uid=r.artwork_uid "
                         "WHERE s.story_uid=? AND r.status='ACTIVE'", (story_uid,))
        return rows[0] if rows else None

    def resolve_alias(self, alias):
        rows = self.rows("SELECT story_uid FROM story_aliases WHERE alias=?", (alias,))
        return rows[0]["story_uid"] if rows else None

    def acquire_job(self, job, owner):
        """A per-episode live job lock. A live lock of another process refuses the job; a stale one (no heartbeat for
        JOB_LOCK_STALE_SEC) is taken over, which never authorizes a resend: the episode transactions still decide."""
        import socket as _socket
        now = time.time()
        with self.tx() as c:
            row = c.execute("SELECT * FROM job_locks WHERE job=?", (job,)).fetchone()
            if row is not None and row["owner"] != owner and now - row["heartbeat"] < JOB_LOCK_STALE_SEC:
                raise ValueError(f"{job} is being produced by another Agent 2 process (pid {row['pid']} on "
                                 f"{row['host']}, since {row['acquired_at']}); nothing sent")
            stale = row is not None and row["owner"] != owner
            c.execute("INSERT OR REPLACE INTO job_locks VALUES(?,?,?,?,?,?)",
                      (job, owner, os.getpid(), _socket.gethostname(), _now(), now))
        return stale

    def heartbeat(self, job, owner):
        """Refresh this process's lock; False when another process has taken it over (stop before the next Send)."""
        with self.tx() as c:
            updated = c.execute("UPDATE job_locks SET heartbeat=? WHERE job=? AND owner=?",
                                (time.time(), job, owner)).rowcount
        return updated > 0

    def release_job(self, job, owner):
        with self.tx() as c:
            c.execute("DELETE FROM job_locks WHERE job=? AND owner=?", (job, owner))

    # attachment capacity evidence (Requirement 20)
    def capability(self, context, count):
        """The evidence record that proves `count` ordered, hash-verified attachments in exactly this context at the
        current verification revision, or None."""
        rows = self.rows("SELECT * FROM capabilities WHERE context_sha256=? AND tested_count>=? AND "
                         "verification_revision=?", (canonical_sha256(context), count, CAPABILITY_REVISION))
        return rows[0] if rows else None

    def capabilities(self):
        return self.rows("SELECT * FROM capabilities ORDER BY verified_at")

    def record_capability(self, context, count, evidence):
        """Record (or raise) the verified attachment count of one context. Only called after a request's previews
        were verified by their bytes, in order."""
        sha = canonical_sha256(context)
        with self.tx() as c:
            row = c.execute("SELECT tested_count, verification_revision FROM capabilities WHERE context_sha256=?",
                            (sha,)).fetchone()
            if row is not None and row[1] == CAPABILITY_REVISION and row[0] >= count:
                return
            c.execute("INSERT OR REPLACE INTO capabilities VALUES(?,?,?,?,?,?)",
                      (sha, canonical_json(context).decode("utf-8"), count, CAPABILITY_REVISION, _now(), evidence))

    # routing manifests (Requirements 14 and 29)
    def manifest_approval(self, story_uid, revision):
        rows = self.rows("SELECT * FROM manifests WHERE story_uid=? AND revision=?", (story_uid, revision))
        return rows[0] if rows else None

    def approve_manifest(self, story_uid, revision, manifest_sha, md_sha, metadata_sha):
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO manifests VALUES(?,?,?,?,?,?)",
                      (story_uid, revision, manifest_sha, md_sha, metadata_sha, _now()))
            c.execute("INSERT OR IGNORE INTO manifest_workflow VALUES(?,?)", (story_uid, _now()))

    def in_manifest_workflow(self, story_uid):
        return bool(self.rows("SELECT 1 FROM manifest_workflow WHERE story_uid=?", (story_uid,)))


def _now():
    return datetime.now().isoformat(timespec="seconds")


def story_metadata(text):
    """Owner and writer metadata lines of a story file ("**Story UID:** ...", "**Ghost Phase:** P03", ...)."""
    out = {}
    for m in STORY_META_RE.finditer(text):
        key = re.sub(r"\s+", "_", m["k"].strip().lower())
        out.setdefault(key, m["v"].strip().strip("`*").strip())
    return out


class StoryIdentity:
    """Stable identity of one story: survives renumbering, renaming, slug changes, restarts and retries. story_uid and
    artwork_uid come from the writer's metadata (Story UID / Artwork UID lines or the intent file); a legacy story
    without them gets a deterministic identity from its Story Name, so renumbering and renaming keep it."""

    def __init__(self, story_uid, artwork_uid, revision, language, source, episode, slug, md_sha256):
        self.story_uid, self.artwork_uid, self.revision, self.language = story_uid, artwork_uid, revision, language
        self.source, self.episode, self.slug, self.md_sha256 = source, episode, slug, md_sha256

    def as_dict(self):
        return {"story_uid": self.story_uid, "artwork_uid": self.artwork_uid, "story_revision": self.revision,
                "language": self.language, "identity_source": self.source, "episode_number": str(self.episode or ""),
                "slug": self.slug, "md_sha256": self.md_sha256}


def story_identity(path, raw=None, intent=None):
    """The identity of one story file. raw: its exact bytes (the md_sha256 binding includes BOM and line endings)."""
    path = Path(path)
    raw = path.read_bytes() if raw is None else raw
    text = raw.decode("utf-8-sig", errors="replace")
    meta = story_metadata(text)
    episode = extract_episode_number(path.stem)
    slug = build_ep_slug(path.stem) if re.fullmatch(r"STORY_([0-9]+)_(.+)", path.stem, re.I) else path.stem
    uid = (intent or {}).get("story_uid") or meta.get("story_uid")
    artwork = (intent or {}).get("artwork_uid") or meta.get("artwork_uid")
    language = (intent or {}).get("language") or meta.get("language")
    revision = (intent or {}).get("revision") or meta.get("story_revision") or 1
    try:
        revision = int(revision)
    except (TypeError, ValueError):
        raise ValueError(f"{path.name}: Story Revision {revision!r} is not a positive integer") from None
    if revision < 1:
        raise ValueError(f"{path.name}: Story Revision must be a positive integer")
    source = "metadata" if uid else "legacy-story-name"
    if not uid:
        name = re.search(r"\*\*Story\s+Name:?\*\*\s*:?\s*(.+)", text, re.I)
        basis = " ".join((name[1] if name else "").split()).casefold()
        if not basis:
            # No Story Name: the IMG-01 prompt identifies the story (stable across renumbering and renaming).
            first = re.search(r"\*\*IMG-0*1\b[^`]*`([^`]+)`", text)
            basis = " ".join((first[1] if first else path.stem).split()).casefold()
            source = "legacy-img01"
        uid = "S" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:20].upper()
    if not language:
        head = text[:400].upper()
        language = "hi" if "HINDI" in head else "en" if "ENGLISH" in head else "und"
    for what, value in (("Story UID", uid), ("Artwork UID", artwork or uid), ("Language", language)):
        if not ID_RE.fullmatch(str(value)):
            raise ValueError(f"{path.name}: {what} {value!r} is not a valid identifier ({ID_PATTERN})")
    return StoryIdentity(uid, artwork or uid, revision, language, source, episode, slug, hashlib.sha256(raw).hexdigest())


# ── V11.23: ghost-phase and thumbnail-design selection (OWNER or AUTO, persistent least recently used) ───────────
class SelectionError(ValueError):
    """An explicit selection is unavailable, invalid, incompatible or prohibited; nothing is substituted."""


def eligible_phases(library, statuses):
    return [pid for pid in library.registry.phases if library.phase_state(pid, statuses)[0]]


def eligible_designs(library, statuses, excluded=()):
    return [d for d in library.registry.designs if d not in excluded and library.design_state(d, statuses)[0]]


def _lru_pick(candidates, history, kind, avoid_repeat):
    """Least recently used candidate (never used first), avoiding an immediate repeat of the latest pick when another
    candidate exists; ties by stable registered identifier. -> (choice, reason)."""
    last_use = {}
    latest = None
    for row in history:
        if row["kind"] == kind:
            last_use[row["asset"]] = row["seq"]
            latest = row["asset"]
    pool = list(candidates)
    reason = "least recently used"
    if avoid_repeat and latest in pool and len(pool) > 1:
        pool.remove(latest)
    elif avoid_repeat and latest in pool:
        reason = f"repetition of {latest} unavoidable: it is the only eligible {kind.lower()}"
    pool.sort(key=lambda c: (last_use.get(c, -1), _natural_key(c)))
    choice = pool[0]
    if last_use.get(choice) is None:
        reason = "never used before" + ("" if reason == "least recently used" else f"; {reason}")
    return choice, reason


def _inactive(kind, items, problems):
    enabled = [i for i in items if not any("not enabled" in p for p in problems(i))]
    detail = " | ".join(p for i in enabled for p in problems(i))
    off = [i for i in items if i not in enabled]
    return (f"no {kind} is active" + (f": {detail}" if detail else "") +
            (f" ({', '.join(off)} registered but not enabled)" if off else ""), enabled)


def select_assets(library, statuses, history, *, phase_request=None, design_request=None, excluded=(),
                  ghost_needed=True, thumbnail_needed=True, existing_phase=None, existing_design=None,
                  diagnose=False):
    """The ghost phase and thumbnail design of one story. OWNER requests win and are never substituted; an existing
    approved output adopts the selection it was made with; otherwise least recently used over the approved, enabled
    and verified candidates (phase first, then a design compatible with it). -> selection dict.
    diagnose (dry run only, never reserved): when no candidate is active, the least recently used *enabled* one is
    simulated so that the report names the exact missing or invalid files of the images that need it."""
    reg = library.registry
    excluded = sorted(set(excluded))
    phases = eligible_phases(library, statuses)
    out = {"phase": None, "identity": None, "phase_mode": "NONE", "design": None, "design_mode": "AUTO",
           "excluded_designs": excluded, "reasons": {}}
    if phase_request:
        if phase_request not in reg.phases:
            raise SelectionError(f"Ghost Phase {phase_request} is not registered")
        ok, problems = library.phase_state(phase_request, statuses)
        if not ok and not (diagnose and reg.phases[phase_request]["enabled"]):
            raise SelectionError(f"Ghost Phase {phase_request} cannot be used: " + "; ".join(problems))
        out.update(phase=phase_request, phase_mode="OWNER",
                   reasons={"phase": "owner selection" + ("" if ok else " (DIAGNOSIS ONLY: " + "; ".join(problems) +
                                                         ")")})
    elif existing_phase:
        ok, problems = library.phase_state(existing_phase, statuses)
        if not ok and not (diagnose and existing_phase in reg.phases and reg.phases[existing_phase]["enabled"]):
            raise SelectionError(f"existing outputs were made with Ghost Phase {existing_phase}, which cannot be used "
                                 "now: " + "; ".join(problems))
        out.update(phase=existing_phase, phase_mode="AUTO",
                   reasons={"phase": "adopted from existing approved outputs" +
                            ("" if ok else " (DIAGNOSIS ONLY: " + "; ".join(problems) + ")")})
    elif ghost_needed and reg.selection["ghost_mode"] == "OWNER":
        raise SelectionError("the registry's selection ghost_mode is OWNER: this story needs an explicit Ghost Phase "
                             "(a **Ghost Phase:** line or --reserve --phase); none is chosen automatically")
    elif ghost_needed:
        if not phases:
            why, enabled = _inactive("ghost phase", list(reg.phases), lambda i: library.phase_state(i, statuses)[1])
            if not (diagnose and enabled):
                raise SelectionError(why)
            choice, _ = _lru_pick(enabled, history, "PHASE", reg.selection["avoid_consecutive_repetition"])
            out.update(phase=choice, phase_mode="AUTO", reasons={"phase": f"DIAGNOSIS ONLY, never reserved: {why}"})
        else:
            choice, why = _lru_pick(phases, history, "PHASE", reg.selection["avoid_consecutive_repetition"])
            out.update(phase=choice, phase_mode="AUTO", reasons={"phase": why})
    if out["phase"]:
        out["identity"] = reg.phases[out["phase"]]["identity"]
        excluded = sorted(set(excluded) | set(reg.phases[out["phase"]]["excluded_designs"]))
        out["excluded_designs"] = excluded
    if design_request:
        if design_request not in reg.designs:
            raise SelectionError(f"Thumbnail Design {design_request} is not registered")
        if design_request in excluded:
            raise SelectionError(f"Thumbnail Design {design_request} is requested but prohibited "
                                 f"(excluded: {', '.join(excluded)})")
        ok, problems = library.design_state(design_request, statuses)
        if not ok and not (diagnose and reg.designs[design_request].enabled):
            raise SelectionError(f"Thumbnail Design {design_request} cannot be used: " + "; ".join(problems))
        out.update(design=design_request, design_mode="OWNER")
        out["reasons"]["design"] = "owner selection" + ("" if ok else " (DIAGNOSIS ONLY: " + "; ".join(problems) + ")")
    elif existing_design:
        if existing_design in excluded:
            raise SelectionError(f"the existing thumbnail was made with Design {existing_design}, which the story now "
                                 "prohibits; revise the reservation explicitly")
        out.update(design=existing_design, design_mode="AUTO")
        out["reasons"]["design"] = "adopted from the existing approved thumbnail"
    elif thumbnail_needed and reg.selection["thumbnail_mode"] == "OWNER":
        raise SelectionError("the registry's selection thumbnail_mode is OWNER: this story needs an explicit Thumbnail "
                             "Design (a **Thumbnail Design:** line, the thumbnail prompt, or --reserve --design); none "
                             "is chosen automatically")
    elif thumbnail_needed:
        designs = eligible_designs(library, statuses, excluded)
        if not designs:
            why, enabled = _inactive("thumbnail design", [d for d in reg.designs if d not in excluded],
                                     lambda d: library.design_state(d, statuses)[1])
            if not (diagnose and enabled):
                raise SelectionError(why + (f"; prohibited: {', '.join(excluded)}" if excluded else ""))
            choice, _ = _lru_pick(enabled, history, "DESIGN", reg.selection["avoid_consecutive_repetition"])
            out.update(design=choice, design_mode="AUTO")
            out["reasons"]["design"] = f"DIAGNOSIS ONLY, never reserved: {why}"
        else:
            choice, why = _lru_pick(designs, history, "DESIGN", reg.selection["avoid_consecutive_repetition"])
            out.update(design=choice, design_mode="AUTO")
            out["reasons"]["design"] = why
    return out


def selection_snapshot(identity, selection, library, statuses):
    """The immutable approved reservation snapshot (its canonical SHA-256 is selection_sha256)."""
    reg = library.registry
    hashes, roles = {}, {}
    if selection["phase"]:
        for view in GHOST_VIEWS:
            asset = reg.phases[selection["phase"]]["views"][view]
            hashes[asset.asset_id] = statuses[asset.asset_id].sha256 or None
            roles[asset.asset_id] = {"G01": "quiet facial identity: long narrow gaunt face, cold blue-grey skin, deep "
                                            "dark eye sockets, pale amber eyes, forehead veins, the dark mark on her "
                                            "anatomical left cheek, facial proportions and quiet threatening "
                                            "expression",
                                     "G02": "the same identity's furious attack expression: open attack mouth, sharp "
                                            "exposed teeth, aggressive facial tension (never the quiet face of "
                                            "ordinary scenes)",
                                     "G03": "full-body proportions: tall narrow silhouette, long thin limbs, hair "
                                            "length and body structure (never its black garment, neutral feet, pose "
                                            "or background when the story requires otherwise)"}[view]
    design = reg.designs.get(selection["design"]) if selection["design"] else None
    if design is not None:
        hashes[design.asset_id] = statuses[design.asset_id].sha256 or None
    return {"story_uid": identity.story_uid, "artwork_uid": identity.artwork_uid,
            "episode_number": str(identity.episode or ""), "story_revision": identity.revision,
            "language": identity.language, "registry_revision": reg.revision, "selected_phase": selection["phase"],
            "selected_identity": selection["identity"], "selected_thumbnail_design": selection["design"],
            "phase_mode": selection["phase_mode"], "design_mode": selection["design_mode"],
            "approved_reference_roles": roles,
            "approved_composition_brief": (design.composition if design is not None else ""),
            "compatibility_constraints": {"one_phase_per_episode": True, "poster_only_in_final_thumbnail": True,
                                          "excluded_designs": selection["excluded_designs"]},
            "excluded_designs": selection["excluded_designs"], "approved_reference_hashes": hashes,
            "selection_reasons": selection["reasons"]}


def reserve(db, library, identity, statuses, *, phase_request=None, design_request=None, excluded=(),
            ghost_needed=True, thumbnail_needed=True, existing_phase=None, existing_design=None, revise=False):
    """Reserve the ghost phase and thumbnail design of one artwork atomically, before its prompts are written. An
    existing ACTIVE reservation of the same artwork is reused idempotently (retries never advance the usage history);
    a conflicting owner request needs revise=True, which supersedes the old reservation explicitly. -> handoff."""
    with db.tx() as c:
        row = c.execute("SELECT * FROM reservations WHERE artwork_uid=? AND status='ACTIVE'",
                        (identity.artwork_uid,)).fetchone()
        if row is not None and not revise:
            row = dict(row)
            conflict = [f"Ghost Phase {phase_request} (reserved {row['phase']})" for _ in [0]
                        if phase_request and phase_request != row["phase"]]
            conflict += [f"Thumbnail Design {design_request} (reserved {row['design']})" for _ in [0]
                         if design_request and design_request != row["design"]]
            conflict += [f"Design {row['design']} is now prohibited" for _ in [0] if row["design"] in excluded]
            if conflict:
                raise SelectionError(f"{identity.artwork_uid}: an approved reservation {row['reservation_id']} exists; "
                                     f"the request conflicts with it: {'; '.join(conflict)}. It is never changed "
                                     "silently: rerun with --reserve --revise to supersede it explicitly")
            c.execute("INSERT OR REPLACE INTO reservation_stories VALUES(?,?,?,?)",
                      (identity.story_uid, identity.artwork_uid, identity.language, _now()))
            return reservation_handoff(row, identity=identity)
        history = [dict(r) for r in c.execute("SELECT kind, asset, reservation_id, seq FROM usage_history ORDER BY seq")]
        selection = select_assets(library, statuses, history, phase_request=phase_request,
                                  design_request=design_request, excluded=excluded, ghost_needed=ghost_needed,
                                  thumbnail_needed=thumbnail_needed, existing_phase=existing_phase,
                                  existing_design=existing_design)
        snapshot = selection_snapshot(identity, selection, library, statuses)
        rid = "R" + uuid.uuid4().hex[:16].upper()
        snapshot["reservation_id"] = rid
        if row is not None:
            c.execute("UPDATE reservations SET status='SUPERSEDED' WHERE reservation_id=?", (row["reservation_id"],))
        c.execute("INSERT INTO reservations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (rid, identity.artwork_uid, identity.story_uid, str(identity.episode or ""), identity.revision,
                   identity.language, library.registry.revision, selection["phase"], selection["identity"],
                   selection["design"] or "", selection["phase_mode"], selection["design_mode"],
                   json.dumps(selection["excluded_designs"]), canonical_json(snapshot).decode("utf-8"),
                   canonical_sha256(snapshot), json.dumps(selection["reasons"]), "ACTIVE", _now()))
        c.execute("INSERT OR REPLACE INTO reservation_stories VALUES(?,?,?,?)",
                  (identity.story_uid, identity.artwork_uid, identity.language, _now()))
        if selection["phase"]:
            c.execute("INSERT INTO usage_history(kind, asset, reservation_id, at) VALUES('PHASE',?,?,?)",
                      (selection["phase"], rid, _now()))
        if selection["design"]:
            c.execute("INSERT INTO usage_history(kind, asset, reservation_id, at) VALUES('DESIGN',?,?,?)",
                      (selection["design"], rid, _now()))
        return reservation_handoff(dict(c.execute("SELECT * FROM reservations WHERE reservation_id=?",
                                                  (rid,)).fetchone()), identity=identity)


def reservation_handoff(row, simulated=False, identity=None):
    """The machine-readable writer handoff of one reservation (or of a simulated dry-run selection). identity: the
    requesting story; the Hindi and English versions of one artwork share the selection, each gets its own story
    identity in its handoff."""
    snap = json.loads(row["snapshot"]) if isinstance(row.get("snapshot"), str) else dict(row["snapshot"])
    snap.update(reservation_id=row["reservation_id"], selection_sha256=row["selection_sha256"],
                status="SIMULATED (dry run: not reserved)" if simulated else row.get("status", "ACTIVE"))
    if identity is not None:
        snap.update(story_uid=identity.story_uid, episode_number=str(identity.episode or ""),
                    story_revision=identity.revision, language=identity.language, slug=identity.slug)
    return snap


def simulate_selection(library, identity, statuses, history, **kwargs):
    """The selection a live run would reserve, computed without writing anything (dry run)."""
    selection = select_assets(library, statuses, history, diagnose=True, **kwargs)
    snap = selection_snapshot(identity, selection, library, statuses)
    snap["reservation_id"] = "SIMULATED"
    row = {"reservation_id": "SIMULATED", "snapshot": snap, "selection_sha256": canonical_sha256(snap)}
    return reservation_handoff(row, simulated=True, identity=identity), selection


# ── deterministic dual-folder reference planner ───────────────────────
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
    r"(?:=|:|->|→)[ \t]*(?:\*\*)?[ \t]*(?P<target>[^\n]+?)[ \t]*(?:\*\*)?[ \t]*$", re.M | re.I)
# Thumbnail purpose (EpisodeText.is_thumbnail): a heading segment such as "Final cover" or "Poster", an opening such
# as "Final YouTube Shorts thumbnail ...", or a sentence-initial instruction "Generate the final YouTube thumbnail".
THUMB_HEADER_SEGMENT_RE = re.compile(
    r"(?:(?:the|final|finished|episode|youtube|shorts|cinematic|baked|official|v6\.1|wo\s+gali)\s+)*"
    r"(?:cover|poster)(?:\s+(?:art|image|design|frame))?", re.I)
# A heading segment that names a thumbnail, cover or poster as something inside the story ("Thumbnail on phone",
# "Looking at a thumbnail", "Movie poster on bedroom wall", "Scene showing a video cover") or forbids one ("No
# thumbnail", "Do not generate a thumbnail") does not make the item the episode thumbnail.
_SCREEN_OBJECTS = (r"phone|mobile|screen|laptop|tablet|tv|television|monitor|computer|display|wall|board|"
                   r"noticeboard|hand|hands|feed|app|browser|desk|table|door|window|billboard|shop|stall|cinema")
# Where a thumbnail is shown inside a scene; "Thumbnail at the haunted window" or "on a black wall background"
# describe the thumbnail's own picture.
_THUMB_DEVICES = (r"phone|mobile|smartphone|screen|laptop|tablet|tv|television|monitor|computer|display|feed|app|"
                  r"browser|gallery|notification|lock\s+screen")
# The negation must apply to the thumbnail itself ("No thumbnail", "Not a thumbnail", "Do not generate a YouTube
# thumbnail", "Thumbnail not needed", "Thumbnail: none"); "No-text Thumbnail" or "Not a story image — Thumbnail"
# still name the episode thumbnail.
THUMB_HEADING_NEGATION_RE = re.compile(
    r"\b(?:no|not|never|without|avoid|skip|non|don['’]t|doesn['’]t|do\s+not|does\s+not|must\s+not|should\s+not|"
    r"instead\s+of)(?:[\s-]+(?:a|an|the|any|this|one|be|is|generate|create|make|render|produce|draw|add|use|include|"
    r"need|needed|want|show|separate|extra|additional|another|final|finished|youtube|shorts|episode|baked|official|"
    r"cinematic|v6\.1|video|wo|gali))*[\s-]+(?:thumbnail|cover|poster)s?\b|"
    r"\b(?:thumbnail|cover|poster)s?\s*(?:[:=–—-]\s*|\s(?:is|are)\s+)?(?:(?:none|n/?a)\s*(?=$|[|·:();,.])|"
    r"not\s+(?:needed|required|wanted|applicable|generated|included)\b|skipped\b|excluded\b)", re.I)
THUMB_HEADING_SCENE_RE = re.compile(
    r"\bthumbnails?\s+(?:on|in|at|inside|across|from)\s+(?:(?:a|an|the|his|her|their|its|my|your)\s+)?"
    rf"(?:[\w'’-]+\s+){{0,2}}?(?:{_THUMB_DEVICES})\b|"
    rf"\b(?:{_THUMB_DEVICES})s?\s+(?:with|showing|displaying|playing)\s+(?:a|an|the|his|her)\s+(?:[\w'’-]+\s+){{0,2}}?"
    r"thumbnails?\b|"
    r"\bthumbnails?\s+(?:notification|icon|alert)s?\b|"
    r"\bthumbnails?\s+(?:(?:that|which)\s+)?(?:he|she|they|we|i|you)\s+[a-z]+|"
    r"\b(?:cursed|haunted|forbidden|secret|mysterious|strange|leaked|deleted|missing|same|that|this)\s+"
    r"thumbnails?\b|"
    r"\b(?:cover|poster)s?\s+(?:on|in|at|inside|over|across|from)\s+(?:(?:a|an|the|his|her|their|its|my|your)\s+)?"
    rf"(?:[\w'’-]+\s+){{0,2}}?(?:{_SCREEN_OBJECTS})\b|"
    r"\b(?:thumbnail|cover|poster)s?\s+(?:is\s+|are\s+)?(?:visible|shown|seen|appears?|appearing|pops?\s+up|popping\s+up|"
    r"glowing|glows?|displayed|playing|hanging|hangs?|pinned|taped|torn|peeling|flicker(?:s|ing)?|lights?\s+up)"
    r"(?=\s*$|\s+(?:on|in|at|across|from|inside)\b)|"
    r"\b(?:look(?:s|ing|ed)?|stares?|staring|glanc\w+|gaz\w+|watch\w*|scroll\w*|views?|viewing|sees?|seeing|holds?|"
    r"holding|shows?|showing|displays?|displaying|opens?|opening|clicks?|clicking|taps?|tapping|finds?|reads?|"
    r"reading|edit(?:s|ed|ing)?|post(?:s|ed|ing)?|upload(?:s|ed|ing)?|delet(?:e|es|ed|ing)|shar(?:e|es|ed|ing)|"
    r"swip(?:e|es|ed|ing))\b(?!-)[^|·:()]{0,30}\b(?:thumbnail|cover|poster)s?\b|"
    r"\b(?:movie|film|video|wall|old|torn|faded|missing[- ]person|wanted|concert|election|book|album|magazine|"
    r"record|dvd|vhs|cd|game|comic)\s+(?:poster|cover)s?\b", re.I)
# A numbered story scene ("Scene 2", "Scene 01 · ...", "Shot 4"): its heading describes the scene.
SCENE_NUMBER_SEGMENT_RE = re.compile(r"(?:scene|shot|frame|panel|beat)\s*[-#]?\s*\d+\b", re.I)
# A segment that is only a production-role label ("Thumbnail", "Final Thumbnail", "Baked V6.1 Terror Duo Thumbnail",
# "YouTube Video Thumbnail", "No-text Thumbnail poster"): no verb, preposition, pronoun or article before the noun.
# What may follow the noun in a label: "Thumbnail Design B", "Thumbnail image", "Thumbnail for EP 40", "Thumbnail
# 1080x1920", "YouTube thumbnail with banner".
_THUMB_TRAILER = (r"(?:\s+(?:design\s+[abc]|image|art|shot|frame|version|cover|poster(?:\s+design)?(?:\s+[abc])?|"
                  r"for\s+ep(?:isode)?\s*\d+|\d{3,4}[x×]\d{3,4}|with\s+(?:a\s+|the\s+)?(?:banner|title|text)))*")
THUMB_LABEL_SEGMENT_RE = re.compile(
    r"(?:(?!(?:on|in|at|of|with|for|from|to|into|onto|by|inside|over|under|behind|near|his|her|their|its|my|your|our|"
    r"he|she|they|it|a|an|old|torn|faded|blurry|cracked|broken|leaked|posted|uploaded|deleted|another|looks?|looking|"
    r"looked|stares?|staring|shows?|showing|shown|holds?|holding|sees?|seeing|watch\w*|scroll\w*|edit\w*|opens?|"
    r"opening|appears?|visible|glowing|displayed|playing|click\w*|tap\w*|post\w*|upload\w*|delet\w*|shar\w*|swip\w*|"
    r"cursed|haunted|forbidden|secret|mysterious|strange|missing|same|this|that)\b(?!-))[\w.'’-]+\s+){0,6}"
    rf"(?:poster\s+)?thumbnails?{_THUMB_TRAILER}", re.I)
# In the heading of a numbered story scene only an explicit production label counts: "Thumbnail", "Final Thumbnail",
# "Baked V6.1 Thumbnail", "Final Cover"; "The cursed thumbnail", "Clicking the thumbnail", "The cover" or "Poster" are
# scene titles there.
_PRODUCTION_WORD = (r"(?:final|finished|official|baked|youtube|shorts|episode|ep|v\d+(?:\.\d+)?|cinematic|premium|"
                    r"wo|gali|vertical|9:16|\d{3,4}[x×]\d{3,4}|no-text|text-free|textless|true)")
_LABEL_STYLE = (r"(?:horror|scary|creepy|spooky|eerie|gothic|haunting|terrifying|dramatic|stylized|stylised|"
                r"illustrated|painted|digital|minimal|bold|dark|main)")
THUMB_NUMBERED_LABEL_RE = re.compile(
    rf"(?:the\s+)?(?:(?:{_PRODUCTION_WORD}|{_LABEL_STYLE})\s+)*(?:poster\s+)?thumbnails?{_THUMB_TRAILER}|"
    rf"(?:the\s+)?(?:{_PRODUCTION_WORD}\s+)+(?:cover|poster)(?:\s+(?:art|image|design|frame))?{_THUMB_TRAILER}|"
    rf"(?:cover|poster)\s+(?:image|art){_THUMB_TRAILER}", re.I)
# A thumbnail's own features in the prompt or heading: its text, typography or design ("Top banner reading exactly
# ...", "title ... across the top", "Design B"); "a news headline about ..." or "a torn election banner" inside a
# scene are no such feature.
THUMB_IN_SCENE_TEXT_RE = re.compile(
    r"\b(?:phone|laptop|tablet|monitor|tv|television|sign|signboard|page|billboard|notification|cinema|shop|wall|"
    r"newspaper|book|card|channel|video|website|app|feed|gallery|preview)s?\b|"
    r"\b(?:scroll|brows|watch|star(?:e|es|ing)|look|hold|click|tap)\w*\b", re.I)
# The prompt's first sentence calls the image a thumbnail or poster composition: "Dramatic vertical YouTube Shorts
# thumbnail illustration.", "Premium cinematic 2D horror movie poster composition for a vertical YouTube Shorts ...".
THUMB_SELF_RE = re.compile(
    r"\b(?:youtube\s+(?:shorts\s+)?thumbnail|thumbnail\s+(?:illustration|composition|image|art|artwork|design|poster)|"
    r"poster\s+(?:composition|illustration|design|artwork)|cover\s+(?:art|artwork|illustration))\b", re.I)
# V11.22: an instruction to take the composition from the attached poster: one sentence names the attached, uploaded
# or reference poster (cover, thumbnail) and its composition or layout, in either order ("Use the attached poster only
# for composition", "Composition from the attached poster only.", "Use the poster I attached as a composition guide").
# A layout or design of something else ("Use the reference layout of IMG-01") is continuity, not a poster.
COMPOSITION_POSTER_RE = re.compile(
    r"\b(?:attached|uploaded|provided|given|reference|supplied|enclosed|sample|example)\s+(?:[\w'’-]+\s+){0,2}?"
    r"(?:poster|cover|thumbnail)s?\b|"
    r"\b(?:poster|cover|thumbnail)s?\s+(?:(?:that|which)\s+(?:is|was)\s+|(?:i|we|you)\s+(?:have\s+)?)?(?:attached|"
    r"uploaded|provided|supplied|sent|gave|shared)\b", re.I)
COMPOSITION_WORD_RE = re.compile(r"\b(?:compos(?:e|es|ed|ing|ition|itions)|layouts?|framing|arrangement|structure)\b",
                                 re.I)
# ... or the composition of a poster named in the instruction itself ("Use the poster only for composition", "Take the
# composition from the poster", "the movie poster's layout"); not "The cover layout of the old diary is torn".
_COMPOSITION_WORD = r"(?:composition|layout|framing|structure|arrangement)"
# A poster, a thumbnail, or a cover in its poster sense ("the movie cover"; not "the cover shot", "the drain cover").
_POSTER_NOUN = (r"(?:posters?|thumbnails?|(?:attached|uploaded|reference|movie|film|book|album|magazine|episode|"
                r"final|poster)\s+covers?|covers?(?=\s+(?:art|artwork|design|image|poster)\b))")
POSTER_COMPOSITION_RE = re.compile(
    rf"\b{_COMPOSITION_WORD}\s+(?:of|from|like|as|in)\s+(?:the|this|that|its|a)\s+(?:[\w'’-]+\s+){{0,2}}?"
    rf"{_POSTER_NOUN}\b|"
    rf"\b{_POSTER_NOUN}\b(?:\s+[\w'’-]+){{0,3}}?,?\s+(?:but\s+)?(?:only\s+)?(?:for|as)\s+(?:the\s+|a\s+|its\s+)?"
    rf"(?:[\w-]+\s+)?{_COMPOSITION_WORD}\b|"
    rf"\b(?:posters?|thumbnails?)['’]s\s+{_COMPOSITION_WORD}\b", re.I)
# ... "Base the composition on the poster.", "Let the poster guide the composition.", "Compose the image like the
# poster." (not "Keep the same composition as IMG-01, with the torn poster still on the door").
POSTER_GUIDES_RE = re.compile(
    rf"\b(?:base|model|pattern)\s+(?:the|its|your)\s+(?:[\w-]+\s+)?{_COMPOSITION_WORD}\s+(?:on|after|upon)\s+"
    rf"(?:the|this|that|a)\s+(?:[\w'’-]+\s+){{0,2}}?{_POSTER_NOUN}\b|"
    rf"\b{_POSTER_NOUN}\s+(?:to\s+)?guides?\s+(?:the|its|your)\s+(?:[\w-]+\s+)?{_COMPOSITION_WORD}\b|"
    rf"\bcompose\s+(?:the\s+(?:image|frame|thumbnail|shot)\s+|it\s+)?like\s+(?:the|this|that)\s+(?:[\w'’-]+\s+){{0,2}}?"
    rf"{_POSTER_NOUN}\b", re.I)
THUMB_PROMPT_CUE_RE = re.compile(
    r"\b(?:(?:top|bottom|title|headline)\s+banner|banner\s+(?:text|reading|reads|says)|title\s+text|headline\s+text|"
    r"reading\s+exactly|text\s+reads?|typography|lettering|design\s+[abc]\b)|\btitle\b[^.]{0,60}\bacross\s+the\s+"
    r"(?:top|bottom)\b", re.I)


def _thumbnail_cue(header, prompt):
    """The item has a thumbnail's own features: a design letter in its heading, a first prompt sentence that calls the
    image a thumbnail or poster composition, an instruction to take the composition from the attached poster (V11.22),
    or overlay text or typography in a sentence of the prompt that is not about
    text on something inside the scene ("the notification text reads ...", "faded lettering peels off the old
    sign")."""
    if re.search(r"\bdesign\s+[abc]\b", header, re.I):
        return True
    sentences = [sentence for _, _, sentence in _sentences(prompt)]
    if sentences and THUMB_SELF_RE.search(sentences[0]) and not THUMB_IN_SCENE_TEXT_RE.search(sentences[0]):
        return True
    for i, sentence in enumerate(sentences):         # "Use the attached poster only for composition." (V11.22)
        if THUMB_IN_SCENE_TEXT_RE.search(sentence):
            continue
        if ((COMPOSITION_POSTER_RE.search(sentence) and COMPOSITION_WORD_RE.search(sentence)) or
                POSTER_COMPOSITION_RE.search(sentence) or POSTER_GUIDES_RE.search(sentence)):
            return True
        nxt = sentences[i + 1] if i + 1 < len(sentences) else ""
        if COMPOSITION_POSTER_RE.search(sentence) and re.match(rf"\W*(?:only\s+)?its\s+{_COMPOSITION_WORD}\b", nxt,
                                                               re.I):
            return True                    # "Use the attached poster. Only its composition matters."
    return any(THUMB_PROMPT_CUE_RE.search(sentence) and not THUMB_IN_SCENE_TEXT_RE.search(sentence)
               for sentence in sentences)


def _heading_names_thumbnail(header, prompt=""):
    """The heading gives the item the production role of the episode thumbnail. A segment (between |, ·, :,
    brackets or a dash) that is a production-role label counts: 'Thumbnail', 'Final Thumbnail', 'YouTube Thumbnail',
    'Final cover', 'Poster'. A label with other words ('Baked V6.1 Terror Duo Thumbnail', 'Viral thumbnail poster'),
    and any label in the heading of a numbered story scene ('Scene 19 | Final Thumbnail'), counts only together with
    the thumbnail's own features (_thumbnail_cue); 'Scene 7 | YouTube thumbnail' above a scene prompt is a scene title.
    Elsewhere a segment counts unless it places the thumbnail inside the scene ('Thumbnail on phone'). A negated
    thumbnail ('No thumbnail', 'Thumbnail: none') never counts."""
    text = THUMB_HEADING_NEGATION_RE.sub(" | ", header)
    segments = [seg.strip(" *.-–—") for seg in re.split(r"[|·:()\[\]]|\s[-–—]\s|[–—]", text)]
    numbered = any(SCENE_NUMBER_SEGMENT_RE.match(seg) for seg in segments)
    for seg in segments:
        seg = SCENE_NUMBER_SEGMENT_RE.sub("", seg, count=1).strip(" *.-–—") if numbered else seg
        if not seg or not (re.search(r"\bthumbnail\b", seg, re.I) or THUMB_HEADER_SEGMENT_RE.fullmatch(seg)):
            continue
        strict = THUMB_NUMBERED_LABEL_RE.fullmatch(seg) or THUMB_HEADER_SEGMENT_RE.fullmatch(seg)
        free = THUMB_LABEL_SEGMENT_RE.fullmatch(seg)
        if not numbered and free and re.match(rf"(?:the\s+)?{_PRODUCTION_WORD}(?![\w])", seg, re.I):
            strict = True                  # "Baked V6.1 Terror Duo Thumbnail", "EP 41 Thumbnail"
        if numbered or (free and not strict):
            if (strict or free) and _thumbnail_cue(header, prompt):
                return True
            continue
        if strict:
            return True
        if THUMB_HEADING_SCENE_RE.search(seg):
            continue
        return True
    return False


# Matched only at the very start of the prompt: "Final YouTube Shorts thumbnail ..." labels the item, while
# "Riya looks at a YouTube thumbnail on her phone" or "The episode thumbnail glows ..." later on is scene content.
# The label must end there ("Final YouTube thumbnail: ...", "... thumbnail for EP 40", "... thumbnail, 9:16"):
# "The final thumbnail she posted glows ..." starts a scene sentence.
# "Baked V6.1 thumbnail poster ...", "Finished 1080x1920 true vertical WO GALI V6.1 thumbnail poster, ...",
# "Thumbnail archetype Terror Duo ..." label the image; "Riya looks at a thumbnail poster on her phone" is scene content:
# every word before the phrase in its sentence must be a label word (article, style word, size, number).
THUMB_POSTER_PHRASE_RE = re.compile(r"\b(?:thumbnail\s+(?:poster|archetype)|poster\s+thumbnail)\b", re.I)
THUMB_LABEL_WORD_RE = re.compile(
    r"(?:the|a|an|this|one|our|baked|youtube|shorts|horror|v\d+(?:\.\d+)?|cinematic|premium|final|finished|complete|"
    r"completed|vertical|9:16|wo|gali|dark|flat|2d|webtoon|official|true|episode|ep|new|bold|scary|creepy|spooky|eerie|"
    r"gothic|haunting|haunted|terrifying|dramatic|stylized|stylised|illustrated|painted|digital|minimal|high|contrast|"
    r"\d+|\d{3,4}[x×]\d{3,4}|[a-z0-9]+(?:-[a-z0-9]+)+|[^\w\s]+)", re.I)
# A relative clause belongs to the noun before it: "Thumbnail poster of a ghost that stands behind Riya".
RELATIVE_CLAUSE_RE = re.compile(r"\b(?:that|which|who|whom|whose|where|while)\b", re.I)


def _main_clause_verb(text):
    """A finite scene verb in text, ignoring relative clauses ('... of a ghost that stands behind Riya')."""
    return bool(SCENE_VERB_RE.search(RELATIVE_CLAUSE_RE.split(text, maxsplit=1)[0]))


def _thumb_poster_label(text):
    """A 'thumbnail poster' / 'poster thumbnail' / 'thumbnail archetype' phrase used as the image's label."""
    for m in THUMB_POSTER_PHRASE_RE.finditer(text):
        start = max(text.rfind(c, 0, m.start()) for c in ".;:!?\n") + 1
        # "V6.1" and "9:16" are not sentence ends.
        while start > 0 and re.search(r"(?:\bV\d|\b\d{1,2})[.:]$", text[:start], re.I):
            start = max(text.rfind(c, 0, start - 1) for c in ".;:!?\n") + 1
        words = [w for w in (re.sub(r"^[^\w]+|[^\w]+$", "", w) for w in text[start:m.start()].split()) if w]
        # "A thumbnail poster hangs on the wall" continues as a scene sentence.
        clause = re.split(r"[,.;:!?\n]", text[m.end():], maxsplit=1)[0]
        if len(words) <= 12 and all(THUMB_LABEL_WORD_RE.fullmatch(w) for w in words) and not _main_clause_verb(clause):
            return True
    return False
THUMB_OPENING_RE = re.compile(
    r"\s*(?:[^\w\s]\s*)*(?:(?:the|a|an|this|one)\s+)?(?:(?:cinematic|vertical|9:16|premium|dark|horror)\s+)*"
    r"(?:(?:final|finished|baked|v6\.1|episode)\s+(?:youtube\s+)?|youtube\s+)(?:shorts\s+)?(?:horror\s+)?thumbnail\b",
    re.I)
THUMB_LABEL_END_RE = re.compile(r"\s*(?:[:,(.\-–—|·*]|$)|\s+(?:for|poster|image|design)\b", re.I)
THUMB_LABEL_LINK_RE = re.compile(r"\s+(?:of|showing|featuring|with)\b", re.I)
# Finite verbs of a scene sentence: "Final YouTube thumbnail of her channel shows a ghost" describes the scene.
SCENE_VERB_RE = re.compile(
    r"\b(?:is|are|was|were|has|have|had|shows?|showed|glows?|glowed|hangs?|hung|appears?|appeared|flickers?|sits?|sat|"
    r"stands?|stood|lies|lay|looks?|looked|stares?|stared|sees?|saw|holds?|held|watch(?:es|ed)|scrolls?|scrolled|"
    r"glances?|glanced|points?|pointed|reads?|opens?|opened|finds?|found|posted|pins?|pinned|peels?|tears?|tore|lights?|"
    r"lit|shines?|shone|fades?|faded|falls?|fell|moves?|moved|walks?|walked|runs?|ran|plays?|played|loads?|loaded|"
    r"pops?|popped|fills?|filled|says?|said|flashes|flashed|blinks?|blinked)\b", re.I)


def _thumb_opening(prompt):
    """The prompt opens with a thumbnail label: "Final YouTube thumbnail: ...", "Final thumbnail - ...", "A cinematic
    YouTube Shorts thumbnail of Riya screaming ...". "The final thumbnail she posted glows ..." opens a scene."""
    m = THUMB_OPENING_RE.match(prompt)
    if not m:
        return False
    rest = prompt[m.end():]
    if THUMB_LABEL_END_RE.match(rest):
        return True
    link = THUMB_LABEL_LINK_RE.match(rest)
    return bool(link) and not _main_clause_verb(re.split(r"[.;!?\n]", rest[link.end():], maxsplit=1)[0])
# A thumbnail instruction: "Generate the final YouTube thumbnail", "Render a finished episode cover", "Render the final
# cinematic poster ...". A bare cover or poster needs a thumbnail qualifier: "Make the cover slide off the well" and
# "Draw a poster of the missing girl" describe the scene.
_THUMB_ADJ = (r"final|finished|complete|completed|episode|youtube|shorts|baked|v6\.1|cinematic|horror|official|single|"
              r"vertical|wo\s+gali|9:16|1080x1920")
_THUMB_QUALIFIER = r"final|finished|complete|completed|episode|youtube|shorts|baked|v6\.1|official|wo\s+gali"
THUMB_INSTRUCTION_RE = re.compile(
    r"(?:^\s*|[.;:!?]\s+|\n\s*)(?:please\s+)?(?:now\s+)?(?:generate|create|render|make|produce|design|build|draw|compose|"
    r"paint|illustrate)\s+(?:(?:the|a|an|this|one|our|your)\s+)?"
    rf"(?:(?:(?:{_THUMB_ADJ})\s+)*thumbnail|(?:(?:{_THUMB_ADJ})\s+)*(?:{_THUMB_QUALIFIER})\s+(?:(?:{_THUMB_ADJ})\s+)*"
    rf"(?:cover|poster)|(?:(?:{_THUMB_ADJ})\s+)*(?:cover|poster)(?:\s+(?:image|art|design))?\s+for\s+"
    r"(?:(?:this|the)\s+(?:episode|video|short)s?|(?:ep|episode)\s*\d+))(?![\w-])", re.I)
PROTAGONIST_WORD_RE = re.compile(r"\b(?:the\s+)?(?:protagonist|main character|lead character|hero|heroine)\b", re.I)
DESIGN_MENTION_RE = re.compile(r"\b(design)\s+([a-z])\b", re.I)
# "Design" used as the verb: at the start of a sentence or clause, or after "to", "please", "then" ...
DESIGN_VERB_POSITION_RE = re.compile(
    r"(?:^|[.;:!?\n(\[]|\b(?:to|please|now|then|and|also|first|next|just|simply))[\s*_\"'“‘]*$", re.I)
# Words that cannot follow the article "a": after them, "a" is the design letter ("Design a and design b").
DESIGN_LETTER_FOLLOWER_RE = re.compile(
    r"\s+(?:and|or|nor|not|but|is|are|was|were|only|instead|rather|with|without|please|for|in|from|as|vs)(?![\w-])", re.I)
# "Design a layout." names the design's layout; "Design a layout where Riya screams ..." is the verb and the article.
DESIGN_REFERENCE_NOUN_RE = re.compile(
    r"\s+(?:layout|composition|template|style|format|reference|rotation)\s*(?:[.,;:!?)\]]|$)", re.I)


def _design_mentions(text, defined=("A", "B", "C")):
    """[(start, end, LETTER)] for every 'Design A/B/C' mention in any letter case ('Design b', 'design c', 'DESIGN A').
    The letter is normalized to upper case. 'Design D' written with capitals is kept so that an undefined design is
    reported; a lowercase letter counts only for a defined design. A lowercase 'a' after the verb 'design' and before
    a word is the article: 'Design a YouTube thumbnail ...', 'Design a poster ...', 'to design a 9:16 cover'."""
    out = []
    for m in DESIGN_MENTION_RE.finditer(text):
        word, letter = m[1], m[2]
        upper = letter.upper()
        if not (letter.isupper() and word[0].isupper()) and upper not in defined:
            continue
        if letter == "a" and re.match(r"\s+[\w\"'“‘]", text[m.end():m.end() + 2]) and \
                not DESIGN_LETTER_FOLLOWER_RE.match(text, m.end()) and \
                not DESIGN_REFERENCE_NOUN_RE.match(text, m.end()) and \
                DESIGN_VERB_POSITION_RE.search(text[max(0, m.start() - 24):m.start()]):
            continue
        out.append((m.start(), m.end(), upper))
    return out


GHOST_ALIAS_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?[ \t]*WO[ \t_-]*GALI[ \t]+GHOST[ \t]+ALIAS(?:ES)?[ \t]*(?:\*\*)?[ \t]*[:=]"
    r"[ \t]*(?:\*\*)?(?P<aliases>[^\n]+?)[ \t]*(?:\*\*)?[ \t]*$", re.I | re.M)
REFERENCE_LABEL_RE = re.compile(r"\bREFERENCE[ \t]+IMAGE[ \t]+([0-9]{1,2})[ \t]*[:\-–—]")
DEFAULT_GHOST_RE = re.compile(
    r"\bWO[\s_-]*GALI(?:['’]s)?[\s_-]+(?:ghost|nun|spirit|entity|watcher|bhoot|chudail|demon|apparition)\b", re.I)
# V11.23: the canonical ghost named by its approval: "the woman, the approved ghost", "One single ghost matching the
# three approved WO GALI references: a tall gaunt adult woman".
APPROVED_GHOST_RE = re.compile(
    r"\bthe\s+approved\s+(?:WO[\s_-]*GALI\s+)?(?:ghost|spirit|entity|figure)\b|"
    r"\b(?:(?:one|a)\s+(?:single\s+)?)?(?:ghost|spirit|figure|woman)\s+matching\s+the\s+(?:three\s+)?approved\s+"
    r"WO[\s_-]*GALI\s+(?:ghost\s+)?references?\b", re.I)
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
    r"shoulders|back|knuckle|knuckles|shadow|reflection|silhouette|palm|wrist|wrists|nails?)"
    r"(?:\s+(?:edge|edges|tip|tips|outline))?\s+of\s*$", re.I)
# "a second ghost", "another ghost", "a different pale spirit": by its own words a ghost other than the one named
# before. The lead word must modify the ghost noun itself, with at most one adjective between them: "through the
# other window the ghost" or "on another night the ghost" are about her.
OTHER_GHOST_LEAD_RE = re.compile(
    r"\b(?:second|another|other|different|separate|third|new|unknown)\s+(?:(?:[a-z'’-]+(?:ly|ed|en|ish|ous|ful|less|al|"
    r"ic|ive|y)|pale|tall|female|male|young|old|small|little|dark|black|white|grey|gray|wet|veiled|bridal|child|"
    r"woman|girl|boy|man|lady)\s+)?$", re.I)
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
        self.labelled = False                 # the owner wrote a role for this reference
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


class RefPlan:
    """Ordered dual-folder references for one image plus its routing facts (rule, category, design, text mode)."""

    def __init__(self, n, thumbnail):
        self.n, self.thumbnail = n, thumbnail
        self.refs: List[PlanRef] = []
        self.origin = "AUTO"
        self.blocked: List[str] = []
        self.notes: List[str] = []
        self.numbered = False
        self.label_count = 0
        self.exact = False
        self.exclusions: List[Tuple[str, object]] = []
        self.rule, self.category = "RULE 2", "NORMAL"
        self.text_mode = "N/A"
        self.design: Optional[str] = None     # letter of the poster actually uploaded (thumbnails only)
        self.poster: Optional[str] = None     # registry key of that poster
        self.design_reason = ""
        self.has_visible_ghost = self.furious = self.is_first_ghost = False
        self.sighting = None
        self.geometry = None                  # approved output geometry (set by plan_episode)
        self.peer_geometry = {}               # {image: geometry} of every image of the episode (V11.22)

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


def file_token(text):
    """(plan key, phase or None, asset id) when text is exactly one registered file name (any variant), else None."""
    m = FILE_NAME_RE.fullmatch(_nfc(text.strip()))
    return FILE_NAME_INDEX.get(m[1].casefold()) if m else None


def token_phase(token):
    """The ghost phase a token names explicitly (a phase-specific file name such as WO_GALI_PHASE_02_GHOST_01_...),
    else None (generic tokens such as GHOST_SILENT follow the story's locked phase)."""
    hit = file_token(token.strip().strip("*`'\"“”").strip())
    return hit[1] if hit else None


def resolve_token(token):
    """('image', n) | ('asset', key) | ('none', None) | ('error', reason) for one directive token."""
    raw = token.strip().strip("*`'\"“”").strip()
    if not raw:
        return "error", "empty reference token"
    hit = file_token(raw)
    if hit:
        return "asset", hit[0]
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
    names = []

    def keep(m):
        names.append(m[0])
        return f" @{len(names) - 1}@ "
    text = FILE_NAME_RE.sub(keep, body)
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
        asset = re.fullmatch(r"@(\d+)@", part.strip())
        tokens.append((names[int(asset[1])] if asset else part, role))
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


GHOST_MODIFIERS = {"ghost", "ghostly", "phantom", "spectral", "undead"}


def _ghost_handle(handle):
    """'the chudail', 'the ghost bride', 'the phantom rider': the handle itself names a ghost. 'the witch doctor'
    and 'the ghost hunter' name people."""
    words = handle.split()
    if words and words[0].lower() == "the":
        words = words[1:]
    if not words or NOT_A_GHOST_RE.search(" ".join(words)):
        return False
    return bool(GENERIC_GHOST_RE.fullmatch(words[-1]) or any(w.lower() in GHOST_MODIFIERS for w in words[:-1]))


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
        self.descs: List[str] = []          # appositive descriptions, used to tell who an episode ghost is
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
        # Story images that may guide later images. plan_episode(unavailable=...) removes existing images that are
        # kept but not eligible as references (V11.21), so the planner looks for another validated anchor.
        self.unavailable = frozenset()
        self.usable = list(self.story)
        outside = re.sub(r"`[^`]*`", " ", text)
        self.anchor_lines = [(m["handle"].strip(), int(m["n"]), (m["role"] or "").strip()) for m in ANCHOR_LINE_RE.finditer(outside)]
        self.design_lines = [(m["d"].upper(), m["target"].strip()) for m in DESIGN_LINE_RE.finditer(outside)]
        aliases = [a.strip(" .\"'“”") for m in GHOST_ALIAS_LINE_RE.finditer(outside) for a in m["aliases"].split(",")]
        aliases += [str(a) for a in cfg.get("wo_gali_ghost_aliases", [])]
        self.alias_res = [DEFAULT_GHOST_RE, APPROVED_GHOST_RE] + [_phrase_re(a) for a in aliases if a.strip()]
        self.ghosts: List[GhostEntity] = []
        self.approved_ghost: Optional[GhostEntity] = None
        self.wo_gali_disabled = False
        # V11.23: the registry is the only authority for what a design id means (its approved poster, its usage
        # history and the upload allowlist). A config or story DESIGN line that restates it is harmless; one that
        # remaps a design to another poster, or names an unregistered design, blocks the thumbnail.
        self.design_map = dict(DESIGN_POSTERS)
        self.design_conflicts = []
        remaps = [(str(k).strip().upper(), str(v), "config.json thumbnail_design_map")
                  for k, v in cfg.get("thumbnail_design_map", {}).items()]
        remaps += [(letter.upper(), target, "the story's DESIGN line") for letter, target in self.design_lines]
        for letter, target, where in remaps:
            kind, value = resolve_token(target)
            if DESIGN_POSTERS.get(letter) is None:
                self.design_conflicts.append(f"{where} maps Design {letter}, which is not a registered design "
                                             f"(registry revision {REGISTRY.revision}); designs are added only in the "
                                             "registry")
            elif kind != "asset" or value != DESIGN_POSTERS[letter]:
                self.design_conflicts.append(f"{where} remaps Design {letter} to {target}, but the registry defines "
                                             f"Design {letter} as {REFERENCE_ASSETS[DESIGN_POSTERS[letter]]}; a story "
                                             "never remaps a registered design")
        self.sentences = {n: _sentences(items[n]) for n in items}
        self.characters = self._learn_characters()
        self._index_shingles()

    def header(self, n):
        return self.rows.get(n, {}).get("header", "")

    def is_thumbnail(self, n):
        """The item's production purpose is the episode thumbnail: its heading says so ('Thumbnail', 'Final cover',
        'Poster'), or the prompt itself instructs one ('Generate the final YouTube thumbnail', 'Render a finished
        episode cover', 'Baked ... thumbnail poster'). A poster or thumbnail inside a scene ('A movie poster hangs
        on the wall', 'looks at a thumbnail on his phone') and a negated instruction do not count, in the heading
        ('Thumbnail on phone', 'No thumbnail') as in the prompt."""
        header = self.header(n)
        prompt = self.items[n].replace(RULE, "")
        if _heading_names_thumbnail(header, prompt):
            return True
        opening = prompt[:400]
        if _thumb_poster_label(opening) or _thumb_opening(prompt) or THUMB_INSTRUCTION_RE.search(prompt):
            return True
        # "Thumbnail: Design B ..." - an explicit thumbnail designation together with a design letter.
        return bool(_design_mentions(header + " " + prompt) and re.search(
            r"(?:^|[.;:!?]\s+)(?:the\s+)?(?:final\s+|episode\s+|youtube\s+)?(?:thumbnail|cover)\b\s*[:\-–—]", prompt, re.I))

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
                        # "the daughter of Anwar, a bride of 24" describes the daughter; "a close-up of Riya, a
                        # 24-year-old woman" describes Riya.
                        relative = pre.strip().lower() == "of" and re.search(
                            r"\b(?:daughter|son|wife|husband|mother|father|sister|brother|friend|grandson|"
                            r"granddaughter|widow|bride|groom|servant|driver)\s+$", sentence[:m.start("pre")])
                        if relative or pre.strip().lower() in ("the", "a", "an") or \
                                any(w in NAME_STOP for w in key.split()):
                            continue
                    char = chars.setdefault(key, Character(key, kind))
                    before = sentence[:m.start("handle")]
                    chunk = before.rsplit(",", 1)[-1]
                    strong = not (DISTANCE_LEAD_RE.search(sentence) or DISTANCE_RE.search(chunk) or PART_OF_RE.search(before))
                    # Only the first description decides; a ghost word in the handle itself ("the chudail, a pale
                    # woman ...") counts like one in the description ("the red bride, a female ghost ...").
                    if not char.intros and not char.seen and (GHOST_CUE_RE.search(head) or _ghost_handle(handle)):
                        char.ghost = True
                    char.seen = True
                    if len(char.descs) < 6:
                        char.descs.append(" ".join(desc.split()[:16]))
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
        for c in recurring.values():
            if any(rx.search(c.label) for rx in self.alias_res[1:]):
                c.ghost = True      # a WO GALI GHOST ALIAS line names this figure: the ghost, not a human character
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
        # A thumbnail "Ghost:" segment that opens with a handle names the episode ghost; decided before the
        # most-mentioned fallback so a frequently shown ghost never becomes the protagonist.
        for char in heads(r"ghost"):
            if not char.main:
                char.ghost = True
        # Every introduced person, recurring or not: a thumbnail that asks for "the protagonist" in an episode without
        # a recurring one uses the first person a story frame introduced.
        self.introduced = sorted((c for c in chars.values() if not c.ghost and c.intros),
                                 key=lambda c: min(i[0] for i in c.intros))
        if not any(c.main for c in recurring.values()):
            humans = [c for c in recurring.values() if not c.ghost]
            if humans:
                max(humans, key=lambda c: (sum(1 for n in self.items if c.pattern.search(self.items[n])),
                                           -min([i[0] for i in c.intros] or [999]))).main = True
        return recurring

    def labeled(self, n):
        """(label, text) segments such as 'Main character: ...' and 'Ghost: ...'."""
        prompt = self.items[n]
        marks = [(m.start(), m.end(), m[1]) for m in re.finditer(
            r"(?:^|(?<=[.;]\s))([A-Z][A-Za-z0-9 '’\-]{1,40}):\s", prompt)]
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



CHARACTER_USE = {
    "MAIN CHARACTER": "the established protagonist's exact face, hairstyle, clothing, accessories, body proportions "
                      "and footwear ({who})",
    "SUPPORTING CHARACTER": "the established supporting character's exact identity and costume ({who})",
    "CHARACTER": "the established identity and costume of {who}",
    "EPISODE GHOST": "the established face, body and costume of this episode's ghost ({who})",
}
ENVIRONMENT_USE = "the established environment and spatial continuity: architecture, doors, windows, furniture and vehicles"
STYLE_USE = ("the episode's flat 2D dark horror webtoon art style, line work and color treatment; do not copy its "
             "characters, objects or composition")
POSTER_USE = "thumbnail composition, framing, lighting, scale contrast and visual hierarchy"
DESIGN_POSTERS = {"A": "poster_98", "B": "poster_95", "C": "poster_download_1"}
POSTER_DESIGN = {v: k for k, v in DESIGN_POSTERS.items()}
POSTER_PHRASES = (
    ("poster_98", re.compile(r"\b9\.8\b(?:[^.\n]{0,40}\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b)|"
                             r"\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b[^.\n]{0,40}\b9\.8\b", re.I)),
    ("poster_95", re.compile(r"\b9\.5\b(?:[^.\n]{0,40}\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b)|"
                             r"\b(?:poster|rating|rated|reference|composition|thumbnail|design)\b[^.\n]{0,40}\b9\.5\b", re.I)),
    ("poster_download_1", re.compile(r"\bdownload\s*\(1\)|\bthird\s+(?:approved\s+)?(?:poster|thumbnail reference|"
                                     r"composition reference|reference poster)\b", re.I)),
)
NO_POSTER_RE = re.compile(r"\b(?:no|without(?: any)?)\s+(?:poster|composition)\s+reference\b|\bPOSTER\s*[:=]\s*NONE\b", re.I)
TEXT_REQUEST_RE = re.compile(
    r"\b(?:reading exactly|reads exactly|reading|reads|lettering|lettered|letters|typography|headline|title|titles|"
    r"tagline|subtitle|captions?|banner|devanagari|text baked|words?\s+(?:read|reading)|warning text|written|"
    r"wordmark|logo text)\b|\b(?:text|title|caption|words)\s*[:=]|[\"“][^\"”\n]{0,8}(?-i:[A-Z0-9])[^\"”\n]{1,60}[\"”]", re.I)
TEXT_FREE_RE = re.compile(
    r"\b(?:text-free|text free|no text at all|without any text|no lettering|no typography|no words)\b|"
    r"(?:^|[.;]\s*)no text\b", re.I)
DIRECT_CONTINUATION_RE = re.compile(
    r"\b(?:continu(?:es|ing|ation) (?:from|of) the previous (?:shot|scene|image|frame)|a moment later|moments later|"
    r"seconds later|the next (?:instant|second|moment)|immediately after(?:wards)?|in the same (?:instant|moment))\b", re.I)
SAME_FRAMING_RE = re.compile(r"\bsame (?:framing|composition|camera|angle|shot)\b|\bmirror(?:s|ing) the opening\b", re.I)
NEG_USE_RE = re.compile(r"\b(?:do not|don't|never|must not|mustn't|should not|shouldn't|without|avoid|exclude|"
                        r"excluding|no|not)\s+(?:use|upload|attach|include|reference|reuse|re-use|copy|using|"
                        r"uploading|attaching|reusing)?\s*(?:the\s+)?$", re.I)
# "IMG-02 must not be used", "... is not to be used", "... cannot be used", "IMG-02, which shows X, must not be used".
NEG_AFTER_USE_RE = re.compile(
    r"^[\s\"'”’`*)]{0,4}(?:\([^)\n]{0,40}\)\s*)?(?:,\s*(?:which|that|showing|where)\b[^.;]{0,80}?,\s*)?"
    r"(?:(?:is|are|must|should|may|will|can|shall|could|would)\s+)?(?:not|never|no longer|cannot|can't|mustn't|"
    r"shouldn't|won't|isn't|aren't|may not)\s+(?:to\s+)?(?:be\s+)?(?:used|uploaded|attached|referenced|included|"
    r"reused|shown to|given to)\b|"
    r"^[\s\"'”’`*)]{0,4}(?:is|are)\s+(?:(?:strictly|completely|absolutely)\s+)?(?:excluded|forbidden|prohibited|"
    r"banned|disallowed|not allowed|not permitted|off[- ]limits)\b", re.I)
DIRECTIVE_RE = re.compile(
    r"^\s*(?:[-*+]\s+)?(?:\*\*)?\s*(?P<kw>UPLOAD[_ ]REFS?|EXACT[_ ]REFS?|REFS?|REFERENCES?|"
    r"REFERENCE\s+(?:PLAN|IMAGES|SET)|EXCLUDE(?:[_ ]REFS?)?|NO[_ ]REFS?|DO\s+NOT\s+USE|DON'?T\s+USE)"
    r"(?P<only>\s+ONLY)?\s*(?:\((?P<paren>[A-Za-z ]+)\))?\s*(?:\*\*)?\s*[:=]\s*(?:\*\*)?(?P<body>.*?)\s*(?:\*\*)?\s*:?\s*$",
    re.I)
REGISTRY_ALIAS_RE = re.compile(r"IMG[\s_-]*(?P<a>P|S|G)\s*0*(?P<k>[0-9])", re.I)
GROUP_ORDER = {
    "RULE 2": ("protagonist", "supporting", "character", "environment", "continuity", "style"),
    "RULE 3": ("g01", "g02", "g03", "ghost_wardrobe", "ghost_partial", "protagonist", "supporting", "character",
               "other_ghost", "environment", "continuity"),
    "RULE 4": ("ghost_identity", "ghost_wardrobe", "protagonist", "supporting", "character", "other_ghost",
               "environment", "continuity", "g02", "g03"),
    "RULE 3-E": ("other_ghost", "protagonist", "supporting", "character", "environment", "continuity"),
    "RULE 4-E": ("other_ghost", "protagonist", "supporting", "character", "environment", "continuity"),
    "RULE 5": ("poster", "g01", "g02", "g03", "ghost_identity", "ghost_wardrobe", "ghost_partial", "other_ghost",
               "protagonist", "supporting", "character", "environment", "continuity", "g02x", "g03x"),
}
ROLE_CODES = (("MAIN CHARACTER", "PROTAGONIST_IDENTITY"), ("SUPPORTING CHARACTER", "SUPPORTING_CHARACTER_IDENTITY"),
              ("CHARACTER", "CHARACTER_IDENTITY"), ("EPISODE GHOST WARDROBE", "EPISODE_GHOST_WARDROBE"),
              ("EPISODE GHOST BODY", "EPISODE_GHOST_BODY"),
              ("EPISODE GHOST PARTIAL", "PARTIAL_GHOST_REFERENCE"), ("EPISODE GHOST", "EPISODE_GHOST_IDENTITY"),
              ("SILENT GHOST FACE", "CANONICAL_GHOST_IDENTITY"), ("FURIOUS GHOST FACE", "FURIOUS_ANATOMY_REFERENCE"),
              ("ATTACK EXPRESSION", "ATTACK_EXPRESSION_ONLY"), ("GHOST FULL BODY", "GHOST_BODY_PROPORTIONS"),
              ("ENVIRONMENT", "ENVIRONMENT_CONTINUITY"), ("CONTINUITY", "PREVIOUS_SCENE_CONTINUITY"),
              ("STYLE BASE", "EPISODE_STYLE_BASE"), ("THUMBNAIL COMPOSITION", "THUMBNAIL_COMPOSITION"))


def role_code(role):
    return next((code for prefix, code in ROLE_CODES if role.startswith(prefix)), "OWNER_ASSIGNED")


def _neg_use(text, start, end):
    """'Do not use X', 'without X', 'X must not be used' or 'keep X out': the mention excludes X."""
    before, after = text[max(0, start - 40):start], text[end:end + 70]
    return bool(NEG_USE_RE.search(before) or NEG_AFTER_USE_RE.match(after) or
                (re.search(r"\bkeep\s+(?:the\s+)?$", before, re.I) and re.match(r"\s+(?:out|away)\b", after, re.I)))


POSTER_ANCHOR_RE = {"poster_98": re.compile(r"\b9\.8\b"), "poster_95": re.compile(r"\b9\.5\b"),
                    "poster_download_1": re.compile(r"\bdownload\s*\(1\)|\bthird\b", re.I)}


def _poster_mentions(text):
    """[(key, negated)] for every poster the text names: filename, rating phrase or 'Design X'. The negation is
    read at the name itself ('Use the 9.8 poster; do not use the 9.5 poster' requests only 9.8)."""
    found, spans = [], []
    for m in FILE_NAME_RE.finditer(text):
        key = FILE_NAME_INDEX[m[1].casefold()][0]
        if key in POSTER_ASSETS:
            spans.append((m.start(), m.end()))
            found.append((m.start(), key, _neg_use(text, m.start(), m.end())))
    for key, rx in POSTER_PHRASES:
        for m in rx.finditer(text):
            anchor = POSTER_ANCHOR_RE[key].search(text, m.start(), m.end())
            a, b = (anchor.start(), anchor.end()) if anchor else (m.start(), m.end())
            if any(x <= a < y for x, y in spans):
                continue
            found.append((a, key, _neg_use(text, a, b) or _neg_use(text, m.start(), m.end())))
    return [(key, neg) for _, key, neg in sorted(found)]


def _poster_requests(text):
    """Posters the text asks for, in order. Negated mentions are not requests."""
    return list(dict.fromkeys(key for key, neg in _poster_mentions(text) if not neg))


def _design_negations(ep, text):
    """Registry keys of posters the text forbids: negated filenames, rating phrases or Design letters."""
    keys = [key for key, neg in _poster_mentions(text) if neg]
    for a, b, letter in _design_mentions(text, tuple(ep.design_map)):
        target = ep.design_map.get(letter)
        kind, value = resolve_token(target) if target else ("error", None)
        if kind == "asset" and value in POSTER_ASSETS and _neg_use(text, a, b):
            keys.append(value)
    return list(dict.fromkeys(keys))


def _directives(ep, n):
    """[(kind, body)] with kind 'include', 'exact' or 'exclude', from the bold header and the lines after the prompt."""
    row = ep.rows.get(n, {})
    texts = [seg.strip().rstrip("*").strip() for seg in
             re.split(r"[|·]", row.get("header", "") + " " + row.get("before", "").split("\n")[0])]
    for line in row.get("tail", "").split("\n")[1:]:
        if not line.strip():
            break
        texts.append(line)
    out = []
    for text in texts:
        m = DIRECTIVE_RE.match(text)
        if not m:
            continue
        kw, body = m["kw"].upper().replace("_", " "), m["body"].strip()
        if re.match(r"(?:EXCLUDE|NO REF|DO NOT USE|DON'?T USE)", kw):
            out.append(("exclude", body))
            continue
        exact = bool(m["only"] or kw.startswith("EXACT") or re.fullmatch(r"\s*(?:EXACT|ONLY|EXHAUSTIVE)\s*", m["paren"] or "", re.I))
        trailing = re.search(r"\s*(?:\(\s*(?:ONLY|EXACTLY)\s*\)|\b(?:ONLY|EXACTLY))\s*\.?\s*$", body, re.I)
        if trailing:
            exact, body = True, body[:trailing.start()].strip()
        out.append(("exact" if exact else "include", body))
    return out


def _numbered_labels(prompt):
    marks = list(REFERENCE_LABEL_RE.finditer(prompt))
    return [(int(m[1]), prompt[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(prompt)])
            for i, m in enumerate(marks)]


def _label_target(text):
    found = []
    head = re.split(r"(?<=[.;])\s", text.strip(), maxsplit=1)[0]
    for m in FILE_NAME_RE.finditer(head):
        found.append(("asset", FILE_NAME_INDEX[m[1].casefold()][0]))
    for m in REGISTRY_ALIAS_RE.finditer(head):
        found.append(("alias", f"{m['a'].upper()}{m['k']}"))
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
# The face reference follows the face: expression words decide first, actions only when the face is not described.
# Teeth and fangs count only when shown or used ("bared teeth", "showing sharp teeth", "biting"): a ghost's fixed
# description ("ash-grey skin and sharp teeth") repeats in calm frames too.
FURIOUS_FACE_RE = re.compile(
    r"\b(?:furious\w*|fury|rage|raging|enraged|angry|anger|snarl\w*|shriek\w*|scream\w*|roar\w*|hiss\w*|"
    r"(?:bar(?:es|ed|ing)|expos(?:es|ed|ing)|show(?:s|ed|ing)|reveal(?:s|ed|ing)?|gnash(?:es|ed|ing)|"
    r"snap(?:s|ped|ping)|grit(?:s|ted|ting)|clench(?:es|ed|ing)) (?:(?:her|his|its|their) )?(?:[\w-]+ ){0,3}?"
    r"(?:teeth|fangs)|(?:lips?|mouth) (?:peel|peels|peeled|peeling|curl|curls|curled|curling|pull|pulls|pulled) back|"
    r"(?:teeth|fangs) (?:are )?(?:bared|exposed|showing|gnashing|snapping|clenched)|"
    r"bit(?:es|ing)\b(?! (?:marks?|wounds?|scars?|cold|wind|chill|frost|air))|(?:to|will|would|about to) bite|"
    r"bites? (?:down|into|at|through)|sinks? (?:her|his|its) (?:teeth|fangs)|"
    r"(?:jaws?|mouth) (?:is |are )?(?:gaping|wide open|open wide|opens? wide|stretch(?:es|ed|ing)? (?:wide|open)|"
    r"unhing\w*|drops? open|falls? open|hangs? open)|gaping mouth|open-mouthed|ferocious\w*)\b",
    re.I)
CALM_FACE_RE = re.compile(
    r"\b(?:expressionless|emotionless|impassive|serene\w*|blank (?:face|stare|expression|eyes)|"
    r"(?:calm|neutral|still|quiet) (?:face|expression|stare|gaze)|"
    r"(?:her|his|its) face (?:is |stays |remains |kept )?(?:calm|blank|expressionless|emotionless|neutral|serene|"
    r"unmoving|impassive|still(?= *(?:[,.;]|and\b))))", re.I)
# Quiet wording outweighs an attack verb alone ("lunges silently"), never an explicit furious face. Only adverbs
# of the ghost's own action count: "the room falls silent" says nothing about her.
QUIET_RE = re.compile(r"\b(?:silently|soundlessly|noiselessly|without (?:a|any) sound|in (?:total |complete )?silence|"
                      r"(?:her|his|its) (?:mouth|lips) (?:stays? |remains? )?(?:closed|shut|sealed|pressed))\b", re.I)
FACE_ADJ = (r"(?:pale|white|grey|gray|ashen|ash-grey|ash-gray|twisted|contorted|wide|hollow|black|red|glowing|"
            r"bloodshot|sunken|rotting|rotted|bloody|blank|empty|milky|dead|lifeless|staring|furious|calm|"
            r"expressionless|cracked|veined|burned|scarred|wrinkled|gaunt|grinning|snarling|screaming|smiling|weeping|"
            r"tear-streaked|bruised|swollen|decayed|skeletal|bulging|unblinking|blind|clouded|glassy|yellow|"
            r"white-eyed|lidless|fixed)")
# A described face is a shown face: "her face pale and twisted", "her hollow eyes fixed on Riya", "revealing her
# pale face". A face merely pointing somewhere ("her face and heels pointing up toward the lane") is not.
FACE_DESC_RE = re.compile(
    # V11.23: a face placed in plain view ("her face is upright, frontal and level with his eyes", "her face comes
    # level with his", "her face is lit from below").
    r"\b(?:her|his|its)\s+face\s+(?:is\s+|stays\s+|remains\s+|now\s+)?(?:upright|frontal|fully\s+visible|"
    r"clearly\s+visible|level\s+with|lit\s+(?:from|by)|illuminated\s+by)\b|"
    r"\b(?:her|his|its)\s+face\s+(?:comes|came|has\s+(?:just\s+)?come)\b[^.;]{0,30}?\blevel\s+with\b|"
    r"\b(?:her|his|its)\s+(?:" + FACE_ADJ + r"[\s,]+(?:and\s+)?){1,3}(?:face|eyes|eye sockets)\b|"
    r"\b(?:her|his|its)\s+(?:face|eyes)\s+(?:is\s+|are\s+|look\s+|looks\s+)?" + FACE_ADJ + r"\b|"
    r"\breveal(?:s|ing|ed)?\s+(?:her|his|its)\s+(?:[\w-]+\s+){0,2}?(?:face|eyes)\b|"
    r"\b(?:turns?|turning|turned|spins?|whirls?)\s+(?:a?round\s+)?(?:to\s+face\b|(?:her|his|its)\s+(?:[\w-]+\s+)?"
    r"face\s+(?:to|toward|towards)\b)|"
    r"\b(?:stares?|staring|glares?|glaring|gazes?|gazing|peers?|peering|looks?|looking)\s+(?:straight\s+|directly\s+|"
    r"right\s+|unblinkingly\s+|silently\s+|down\s+|up\s+)?(?:at|into|toward|towards)\b", re.I)
ATTACK_RE = re.compile(
    r"\b(?:attack\w*|lung(?:e|es|ing)|pounc\w+|charg(?:es|ing)(?: at| toward)?|grab(?:s|bing)|strik(?:es|ing)|"
    r"clawing|claws out|aggressive\w*|violent\w*|rush(?:es|ing) at)\b", re.I)
SHE_HEAD_RE = re.compile(r"^\W*(?:(?:then|and|also|again|suddenly|slowly|now|finally)\s+)*(?:she|her)\b", re.I)
FEMALE_PERSON_RE = re.compile(
    r"\b(?:woman|women|lady|ladies|girl|girls|female|mother|daughter|sister|wife|bride|grandmother|grandma|granny|"
    r"widow|aunt|aunty|auntie|maid|queen|princess|nun|nurse|actress|nani|dadi|amma|ammi|maa|mausi|chachi|bua|"
    r"bhabhi|didi|behen|ladki|policewoman|landlady|schoolgirl|madam|memsahib|begum|rani)\b", re.I)


def _ghost_clauses(ep, text, res, resume=False):
    """Text about one ghost: its clause from the mention on, comma parts not headed by another character,
    and later clauses or sentences only when they start with a pronoun for the ghost. With resume, a later
    pronoun sentence continues the ghost's text even after a clause about someone else (the caller has
    established that the pronoun can only mean this ghost)."""
    out, taking, seen = [], False, False
    for a, b, sentence in _sentences(text):
        taking = (taking or (resume and seen)) and bool(PRONOUN_HEAD_RE.match(sentence))
        for major in MAJOR_SPLIT_RE.split(sentence):
            if not major.strip():
                continue
            hit = next((m for rx in res for m in rx.finditer(major)
                        if not _negated(major, m.start(), m.end())), None)
            if hit:
                taking, seen, major = True, True, major[hit.start():]
            elif taking and not PRONOUN_HEAD_RE.match(major):
                taking = False
            if not taking:
                continue
            for part in re.split(r",", major):
                head = " ".join(part.split()[:4])
                if any(c.pattern.match(head) for c in ep.characters.values() if not c.ghost):
                    continue          # "..., Riya screaming in terror" describes Riya, not the ghost
                out.append(part)
    return " ".join(out)


class GhostState:
    """Folder 2 anchors established for one ghost by the images already planned before the current one."""

    def __init__(self):
        self.g1 = self.face = self.costume = self.first = None
        self.partials: List[int] = []
        self.first_done = False

    @property
    def identity(self):
        """IMG-G1: the image Rule 4 uploads as the ghost's identity. The face anchor replaces the first
        anchor once a later frame has established the face."""
        return self.face if self.face is not None else self.g1


class AnchorRegistry:
    """EPISODE_BASE_ANCHOR, PROTAGONIST_ANCHOR (IMG-P1), SUPPORTING_CHARACTER_ANCHORS (IMG-S1, IMG-S2, ...),
    FIRST_GHOST_APPEARANCE, GHOST_FACE_ANCHOR, GHOST_COSTUME_ANCHOR, EPISODE_GHOST_ANCHOR (IMG-G1),
    ENVIRONMENT_ANCHORS and the thumbnail design. Built in strict numeric order, so every anchor is an
    earlier image of the same episode."""

    def __init__(self, ep, episode):
        self.ep, self.episode = ep, episode
        self.ghost = {e.key: GhostState() for e in ep.ghosts}
        self.sightings = {n: {e.key: ghost_sighting(ep, n, e) for e in ep.ghosts} for n in sorted(ep.items)}
        self.ghost_frames = {n for n, row in self.sightings.items() if any(s.visible for s in row.values())}
        self.environment: List[int] = []
        self.previous: Dict[int, List[int]] = {}
        humans = [c for c in ep.characters.values() if not c.ghost]
        story = set(ep.story)
        main = [c for c in humans if c.main]
        support = sorted((c for c in humans if not c.main and c.anchor(10 ** 6, story)[0] is not None),
                         key=lambda c: (c.anchor(10 ** 6, story)[0], c.key))
        self.protagonist = main[0] if main else None
        self.supporting = support

    def canonical(self, char):
        return char.anchor(10 ** 6, set(self.ep.usable))[0]

    def aliases(self, n):
        """Internal routing names that resolve before image n: P1, S1, S2, ..., G1."""
        out = {}
        if self.protagonist is not None:
            m = self.protagonist.anchor(n, set(self.ep.usable))[0]
            if m is not None:
                out["P1"] = m
        for i, c in enumerate(self.supporting, 1):
            m = c.anchor(n, set(self.ep.usable))[0]
            if m is not None:
                out[f"S{i}"] = m
        primary = self.ep.approved_ghost or next(iter(self.ep.ghosts), None)
        if primary is not None and self.ghost[primary.key].identity is not None:
            out["G1"] = self.ghost[primary.key].identity
        return out

    def record(self, n, plan=None):
        """Register the anchors image n establishes once it has been generated and saved.
        The approved WO GALI ghost's anchors come only from frames generated with her identity source: G01 (face
        anchor), G01 or G02 (identity anchor), G03 (body) or an established episode anchor. A frame drawn without
        them (REF: NONE, an exhaustive REF list or exclusions) is recorded as an appearance only, like IMG-01."""
        if n in self.ep.thumbs or n in self.ep.unavailable:
            return
        refs = plan.refs if plan is not None else []
        assets = {r.asset for r in refs if r.asset}
        images = {r.image for r in refs if r.image is not None}
        for e in self.ep.ghosts:
            s, st = self.sightings[n][e.key], self.ghost[e.key]
            if not s.visible:
                continue
            if st.first is None:
                st.first = n
            if n > 1:
                st.first_done = True
            if n == 1 and e.approved:
                continue          # Rule 1: an unreferenced IMG-01 ghost is never a canonical identity
            level = s.anchor
            if e.approved:
                # The face anchor needs the canonical silent face (G01, as every Rule 3 frame has) or the existing
                # face anchor: a Rule 4 attack frame with G02 never becomes IMG-G1 for later calm frames.
                face_ref = "ghost_silent" in assets or st.face in images
                ident_ref = face_ref or "ghost_furious" in assets or st.g1 in images
                body_ref = ident_ref or "ghost_full_body" in assets or st.costume in images
                any_ref = body_ref or bool(images & set(st.partials))
            else:
                # An episode-specific ghost has no permanent reference: its first clear frame is its anchor.
                face_ref = ident_ref = body_ref = any_ref = True
            if level in ANCHOR_WORTHY and ident_ref:
                st.g1 = st.g1 or n
            if level in ("FULL", "FACE") and face_ref:
                st.face = st.face or n
            if level in BODY_SEEN and body_ref:
                st.costume = st.costume or n
            if level not in ANCHOR_WORTHY and level != "NONE" and any_ref and not (e.approved and level == "SHADOW"):
                st.partials.append(n)
            if plan is not None and level != "NONE" and not any_ref:
                plan.notes.append(f"{e.label} is shown without G01, G02, G03 or an episode ghost anchor: recorded as "
                                  "an appearance only, never as an episode ghost anchor")
            elif plan is not None and level in ("FULL", "FACE") and not face_ref and st.face is None:
                plan.notes.append(f"{e.label}: not a GHOST_FACE_ANCHOR (generated without G01 or an episode face "
                                  "anchor)")

    def snapshot(self):
        out = {"EPISODE_BASE_ANCHOR": "IMG-01"}
        if self.protagonist is not None:
            m = self.canonical(self.protagonist)
            out["PROTAGONIST_ANCHOR"] = {"alias": "IMG-P1", "image": f"IMG-{m:02d}" if m else None,
                                         "character": self.protagonist.label}
        out["SUPPORTING_CHARACTER_ANCHORS"] = [
            {"alias": f"IMG-S{i}", "image": f"IMG-{self.canonical(c):02d}", "character": c.label}
            for i, c in enumerate(self.supporting, 1)]
        ghosts = []
        for e in self.ep.ghosts:
            st = self.ghost[e.key]
            ident = st.identity
            ghosts.append({"ghost": e.label, "approved_wo_gali_ghost": e.approved, "reason": e.reason,
                           "FIRST_GHOST_APPEARANCE": f"IMG-{st.first:02d}" if st.first else None,
                           "EPISODE_GHOST_ANCHOR": f"IMG-{ident:02d}" if ident else None,
                           "EARLIER_EPISODE_GHOST_ANCHOR": f"IMG-{st.g1:02d}" if st.g1 and st.g1 != ident else None,
                           # IMG-01 serves this episode-specific ghost as anchor or partial reference although it
                           # was generated without references.
                           "PROVISIONAL_IMG01_REFERENCE": bool(not e.approved and 1 in (ident, st.g1, *st.partials)),
                           "GHOST_FACE_ANCHOR": f"IMG-{st.face:02d}" if st.face else None,
                           "GHOST_COSTUME_ANCHOR": f"IMG-{st.costume:02d}" if st.costume else None,
                           "PARTIAL_GHOST_REFERENCES": [f"IMG-{m:02d}" for m in st.partials]})
        out["GHOSTS"] = ghosts
        out["ENVIRONMENT_ANCHORS"] = [f"IMG-{m:02d}" for m in sorted(set(self.environment))]
        out["RELEVANT_PREVIOUS_SCENES"] = {f"IMG-{n:02d}": [f"IMG-{m:02d}" for m in ms]
                                           for n, ms in sorted(self.previous.items()) if ms}
        return out


class Route:
    """Automatic references for one image, each in a named group that fixes its upload order."""

    def __init__(self):
        self.items: List[Tuple[str, PlanRef]] = []
        self.rule, self.category, self.notes = "RULE 2", "NORMAL", []
        self.first_ghost = self.furious = self.conflict = False
        self.vis_conflict = ""                # contradictory ghost visibility (V11.22)

    def add(self, group, image=None, asset="", *, role, use, evidence=""):
        for g, ref in self.items:
            if ref.image == image and ref.asset == asset:
                ref.add(role, use, evidence)
                return ref
        ref = PlanRef(image, asset)
        ref.add(role, use, evidence)
        self.items.append((group, ref))
        return ref

    def ordered(self):
        order = GROUP_ORDER[self.rule if self.rule in GROUP_ORDER else "RULE 2"]
        rank = lambda g: order.index(g) if g in order else len(order)
        groups = {}
        for g, ref in self.items:
            groups[id(ref)] = min(rank(g), groups.get(id(ref), 99))
        return [ref for g, ref in sorted(self.items, key=lambda x: (groups[id(x[1])], x[1].image if x[1].image is not None
                                                                     else 99, list(REFERENCE_ASSETS).index(x[1].asset)
                                                                     if x[1].asset else 0))]


# V11.23 (Requirement 08): the owner's visual authority of each view.
G01_IDENTITY = ("the approved WO GALI ghost's quiet facial identity only: long narrow gaunt face, cold blue-grey skin, "
                "pale amber eyes, forehead veins, the dark mark on her anatomical left cheek and facial proportions")
G02_ATTACK = "the required furious attack expression only: open attack mouth and sharp teeth"
G02_ANATOMY = ("the anatomy of her attack mouth and teeth only; this scene is not an attack, so never copy its "
               "expression")


# V11.23 (Requirement 18, F-24): anatomical left and right are kept; a mirror swaps them in the image only.
MIRROR_CLAUSE = ("; she is seen in a mirror here, so the image swaps left and right while the mark stays on her "
                 "anatomical left cheek")
SIDE_CLAUSES = {
    "LEFT": "; her anatomical left side faces the viewer, so the mark on her left cheek is visible",
    "RIGHT": "; her anatomical right side faces the viewer, so the mark on her left cheek is turned away",
    "BOTH": "; she faces the viewer, so the mark on her anatomical left cheek appears on the viewer's right"}
SIDE_CLAUSES_MIRRORED = {
    "LEFT": "; her anatomical left side faces the mirror, so the mark on her left cheek is visible in it",
    "RIGHT": "; her anatomical right side faces the mirror, so the mark on her left cheek is turned away from it",
    "BOTH": "; she faces the mirror, so in it the mark on her anatomical left cheek appears on the viewer's left"}


WATER_CLAUSE = ("; she is seen reflected in still water here, so the picture is upside down while the mark stays on "
                "her anatomical left cheek")


def _reflection_clause(s, prompt=""):
    """F-24, R4-10: the mirror swap for a reflection in a mirror, glass or window; still water flips it instead."""
    if s is None or s.vis != "REFLECTION":
        return ""
    if WATER_REFLECTION_RE.search(prompt or "") and not MIRROR_SURFACE_RE.search(prompt or ""):
        return WATER_CLAUSE
    return MIRROR_CLAUSE


def _g01_use(s, prompt=""):
    use = G01_IDENTITY
    if s is not None and s.vis not in FACE_SEEN:
        use += "; her face stays exactly as hidden or distant as the prompt describes"
    return use + _reflection_clause(s, prompt)    # F-24: the prose path names the mirror swap too


def _side_clause(e):
    """F-24: the anatomical side of the canonical ghost a manifest entity shows (side LEFT / RIGHT / BOTH; NA: none),
    for a clearly seen face only; a mirrored entity says it of the mirror."""
    if e is None or e.get("face") != "CLEAR":
        return ""
    return (SIDE_CLAUSES_MIRRORED if e.get("mirrored") else SIDE_CLAUSES).get(e.get("side"), "")


def _g02_use(s, exception):
    if exception or (s is not None and s.furious):
        return G02_ATTACK
    return G02_ANATOMY


G03_USE = ("the approved ghost's body proportions, tall narrow silhouette, long thin limbs and hair length only; never "
           "its black garment, neutral feet, pose or background")


def _ghost_route(ep, n, reg, r, thumb):
    """Rules 3 and 4 for the approved WO GALI ghost, and 3-E/4-E for an episode-specific ghost."""
    approved = ep.approved_ghost
    row = reg.sightings[n]
    r.vis_conflict = "; ".join(x.diagnostic for x in row.values() if x.diagnostic)
    s = row.get(approved.key) if approved else None
    if s is not None and s.visible and s.vis == "SHADOW":
        # V11.23: only her shadow: no ghost portraits are attached and the frame is no anchor of any kind.
        r.notes.append(f"{approved.label}: shadow only; no permanent ghost reference is attached and this frame "
                       "establishes no ghost anchor")
        s = None
    if s is not None and s.visible:
        st = reg.ghost[approved.key]
        face_seen, body_seen = s.vis in FACE_SEEN, s.vis in BODY_SEEN
        label = approved.label
        # The face is established again only where the prompt explicitly shows it (a face close-up or a described
        # face): Rule 3 repeats at the first clear face while no trusted face anchor exists (V11.23, Requirement 16);
        # a frame merely read as fully visible keeps Rule 4 and the existing IMG-G1.
        face_needed = s.face_shown
        if not st.first_done or st.g1 is None or (face_needed and st.face is None):
            r.rule = "RULE 3"
            r.first_ghost = not st.first_done
            why = ("first ghost frame after IMG-01" if not st.first_done else
                   "no sufficient episode ghost anchor yet" if st.g1 is None else
                   "first frame showing the ghost's face")
            if thumb:
                r.notes.append(f"BLOCK: the thumbnail shows {label}, but no earlier image established her "
                               + ("identity" if st.g1 is None else "face") + "; a thumbnail uses the established episode "
                               "identity, never the permanent portraits alone")
            r.add("g01", asset="ghost_silent", role="SILENT GHOST FACE", use=_g01_use(s, ep.items[n]),
                  evidence=f"Rule 3: {why}")
            r.add("g02", asset="ghost_furious", role="FURIOUS GHOST FACE", use=_g02_use(s, False),
                  evidence=f"Rule 3: {why}")
            r.add("g03", asset="ghost_full_body", role="GHOST FULL BODY", use=G03_USE, evidence=f"Rule 3: {why}")
            if st.costume is not None and body_seen:
                r.add("ghost_wardrobe", image=st.costume, role=f"EPISODE GHOST WARDROBE ({label})",
                      use=f"the episode ghost's established regional attire, garment color, hair and body ({label})",
                      evidence=f"GHOST_COSTUME_ANCHOR IMG-{st.costume:02d}")
            elif st.g1 is None and st.partials:
                m = st.partials[-1]
                r.add("ghost_partial", image=m, role=f"EPISODE GHOST PARTIAL ({label})",
                      use=f"continuity of the episode ghost's partly seen appearance ({label}): skin, hair and "
                          "garment colors", evidence=f"latest partial ghost frame IMG-{m:02d}")
            r.furious = s.furious and face_seen
        else:
            r.rule = "RULE 4"
            anchor_vis = reg.sightings[st.g1][approved.key].vis if st.g1 in reg.sightings else "NONE"
            if st.face is not None or anchor_vis in FACE_SEEN:
                ident = st.identity
                r.add("ghost_identity", image=ident, role=f"EPISODE GHOST ({label})",
                      use=f"the episode ghost's canonical identity and regional attire ({label}): face, hair, garment, "
                          "garment color and body" + _reflection_clause(s, ep.items[n]),
                      evidence=f"EPISODE_GHOST_ANCHOR IMG-{ident:02d}")     # R3-07: a mirror swaps left and right
            else:
                # V11.23: no frame has shown her face yet and this one does not show it either: the anchor guides only
                # what it established (body, attire, hair), never a face.
                ident = st.costume if st.costume is not None else st.g1
                r.add("ghost_identity", image=ident, role=f"EPISODE GHOST BODY ({label})",
                      use=f"the episode ghost's established body, regional attire, garment color and hair only "
                          f"({label}); its face is not shown there, so never take a face from it",
                      evidence=f"{'GHOST_COSTUME_ANCHOR' if st.costume is not None else 'GHOST_BODY_ANCHOR'} "
                               f"IMG-{ident:02d} (no face anchor yet)")
            if body_seen and st.costume is not None and st.costume != ident:
                r.add("ghost_wardrobe", image=st.costume, role=f"EPISODE GHOST WARDROBE ({label})",
                      use=f"the episode ghost's established regional attire, garment color, hair and body ({label})",
                      evidence=f"GHOST_COSTUME_ANCHOR IMG-{st.costume:02d}")
            if s.furious and face_seen:
                r.furious = True
                r.add("g02x" if thumb else "g02", asset="ghost_furious", role="ATTACK EXPRESSION",
                      use=_g02_use(s, True), evidence=f"furious attack exception ({s.basis})")
            if body_seen and st.costume is None:
                r.add("g03x" if thumb else "g03", asset="ghost_full_body", role="GHOST FULL BODY", use=G03_USE,
                      evidence="body shown before any episode image established it")
        r.conflict = s.conflict and face_seen     # resolved or blocked in plan_item
    # Episode-specific ghosts keep their own Folder 2 anchors, also in a frame that shows the approved ghost.
    for e in ep.ghosts:
        if e.approved:
            continue
        se = row[e.key]
        if not se.visible:
            continue
        st = reg.ghost[e.key]
        ident = st.identity
        if ident is not None:
            if r.rule == "RULE 2":
                r.rule = "RULE 4-E"
            r.add("other_ghost", image=ident, role=f"EPISODE GHOST ({e.label})",
                  use=CHARACTER_USE["EPISODE GHOST"].format(who=e.label),
                  evidence=f"episode-specific ghost anchor IMG-{ident:02d}"
                           + (" (provisional: IMG-01 was generated without references)" if ident == 1 else "")
                           + f"; WO GALI references not used ({e.reason})")
        else:
            if r.rule == "RULE 2":
                r.rule = "RULE 3-E"
                r.first_ghost = st.first is None or st.first == 1
            if st.partials:
                m = st.partials[-1]
                r.add("other_ghost", image=m, role=f"EPISODE GHOST PARTIAL ({e.label})",
                      use=f"continuity of the partly seen appearance of this episode's ghost ({e.label})",
                      evidence=f"latest partial appearance IMG-{m:02d}"
                               + (" (provisional: IMG-01 was generated without references)" if m == 1 else ""))
    return s if s is not None and s.visible else None


def _character_anchor(char, n, ep, reg, ghost_free):
    """(image, why): the character's first prominent earlier image; for a ghost-free scene the first ghost-free one."""
    m, why = char.anchor(n, set(ep.usable))
    if m is None or not ghost_free or m not in reg.ghost_frames:
        return m, why
    clean = [k for k, strong, _ in char.intros if strong and k < n and k in ep.usable and k not in reg.ghost_frames]
    if clean:
        return clean[0], f"first prominent ghost-free description in IMG-{clean[0]:02d} (IMG-{m:02d} also shows a ghost)"
    return m, why + "; no ghost-free alternative"


def _route(ep, n, reg):
    """Automatic dual-folder references for image n under Rules 2 to 5."""
    r = Route()
    prompt = ep.items[n]
    thumb = n in ep.thumbs
    s = _ghost_route(ep, n, reg, r, thumb)
    ghost_here = n in reg.ghost_frames
    ghost_free = not ghost_here and not thumb
    ghost_res = [rx for e in ep.ghosts for rx in e.res]
    present = []
    for char in ep.characters.values():
        if char.ghost or not ep.mentions(n, char):
            continue
        m, why = _character_anchor(char, n, ep, reg, ghost_free)
        if m is None:
            continue
        role = "MAIN CHARACTER" if char.main else "SUPPORTING CHARACTER"
        if char.override and char.override[1] and not re.search(r"main|support|ghost", char.override[1], re.I):
            role = char.override[1].upper()
        present.append(char)
        r.add("protagonist" if char.main else "supporting", image=m, role=f"{role} ({char.label})",
              use=CHARACTER_USE.get(role, CHARACTER_USE["CHARACTER"]).format(who=char.label),
              evidence=f"{char.label}: {why}")
    if thumb:
        # A thumbnail may describe the main character without the usual handle.
        segments = {label.lower(): text for label, text in ep.labeled(n)}
        text = segments.get("main character")
        mains = [c for c in ep.characters.values() if c.main and not c.ghost]
        if text is not None and len(mains) == 1 and mains[0] not in present and PERSON_CUE_RE.search(text):
            m, why = mains[0].anchor(n, set(ep.usable))
            if m is not None:
                present.append(mains[0])
                r.add("protagonist", image=m, role=f"MAIN CHARACTER ({mains[0].label})",
                      use=CHARACTER_USE["MAIN CHARACTER"].format(who=mains[0].label),
                      evidence=f"thumbnail 'Main character:' segment describes {mains[0].label}; {why}")
    # Unnamed recurring people and environments through verbatim descriptions.
    env_votes, env_cover = collections.Counter(), collections.Counter()
    people: Dict[int, List[Tuple[int, int, str, str]]] = collections.defaultdict(list)
    for m, a, b, words, sidx in ep.passages(n):
        s_start, s_end, sentence = ep.sentences[n][sidx]
        phrase = [t[0] for t in ep.tokens[n][a:b + 1]]
        snippet_text = " ".join(phrase[:9])
        in_setting = any(x <= ep.tokens[n][a][2] < y for x, y in ep.setting_spans(n))
        names_char = any(c.pattern.search(sentence) for c in ep.characters.values())
        start_char = ep.tokens[n][a][2]
        near = sentence[:max(0, start_char - s_start)].split()[-12:] + phrase[:6]
        if not in_setting and PERSON_CUE_RE.search(" ".join(near)) and not names_char and words >= PERSON_PASSAGE_MIN:
            if any(rx.search(sentence) for rx in ghost_res + list(ep.alias_res)) or GENERIC_GHOST_RE.search(sentence):
                continue
            holders = [h for h in ep.holders_of(n, a, b) if h in ep.usable]
            if ghost_free and any(h not in reg.ghost_frames for h in holders):
                holders = [h for h in holders if h not in reg.ghost_frames]
            anchor = next((h for h in holders if ep.sentence_strength(h, phrase)), holders[0] if holders else m)
            people[sidx].append((anchor, words, snippet_text, " ".join(near)))
        elif in_setting and words >= SETTING_PASSAGE_MIN:
            holders = [h for h in ep.holders_of(n, a, b) if h in ep.usable]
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
        words = sum(w for _, w, _, _ in found)
        r.add("character", image=anchor, role=f"CHARACTER ({who})",
              use=CHARACTER_USE["CHARACTER"].format(who=f"the person described as '{who}'"),
              evidence=f"{words} words of verbatim description first seen in IMG-{anchor:02d}")
    if thumb and not any(g in ("protagonist", "supporting", "character") for g, _ in r.items) and any(
            not _negated(prompt, w.start(), w.end()) for w in PROTAGONIST_WORD_RE.finditer(prompt)):
        # "Show the protagonist." names the main character without a handle, segment or shared description;
        # without a recurring protagonist the first person a story frame introduced is meant.
        mains = [c for c in ep.characters.values() if c.main and not c.ghost] or ep.introduced[:1]
        if len(mains) == 1:
            m, why = mains[0].anchor(n, set(ep.usable))
            if m is not None:
                r.add("protagonist", image=m, role=f"MAIN CHARACTER ({mains[0].label})",
                      use=CHARACTER_USE["MAIN CHARACTER"].format(who=mains[0].label),
                      evidence=f"the thumbnail asks for the protagonist ({mains[0].label}); {why}")
    if env_votes:
        # One environment anchor: an image already attached that shows the setting, else the best source.
        held = [ref.image for _, ref in r.items if ref.image is not None and env_cover[ref.image]]
        votes = dict(env_votes)
        if ghost_free:
            clean = [h for h in held if h not in reg.ghost_frames]
            held = clean if clean or not held else held
            clean_votes = {h: v for h, v in votes.items() if h not in reg.ghost_frames}
            covered = {h: v for h, v in env_cover.items() if h not in reg.ghost_frames}
            if not held and not clean_votes and covered:
                clean_votes = covered
            votes = clean_votes or votes
        anchor = max(held, key=lambda h: (env_cover[h], -h)) if held else max(votes, key=lambda h: (votes[h], -h))
        r.add("environment", image=anchor, role="ENVIRONMENT", use=ENVIRONMENT_USE,
              evidence=f"setting description shared with IMG-{anchor:02d} "
                       f"({max(env_cover[anchor], env_votes.get(anchor, 0))} words)")
    # "the same <description>" names an earlier visual element explicitly.
    for match in SAME_RE.finditer(prompt):
        words = match[1].split()
        lead = prompt[max(0, match.start() - 40):match.start()]
        if SAME_SKIP_RE.search(match[1]) or GENERIC_GHOST_RE.search(match[1]) or \
                any(rx.search("the " + match[1]) for rx in ghost_res) or \
                any(c.pattern.search("the " + match[1]) for c in ep.characters.values()) or \
                (PERSON_CUE_RE.search(match[1]) and any(c.pattern.search(lead) for c in ep.characters.values())):
            continue
        for size in range(len(words), 2, -1):
            phrase = " ".join(words[:size])
            if sum(w.lower() not in STOPWORDS for w in words[:size]) < 2:
                continue
            rx = _phrase_re(phrase)
            holders = [m for m in ep.usable if m < n and rx.search(ep.items[m])]
            clean = [m for m in holders if m not in reg.ghost_frames] if ghost_free else []
            source = clean[0] if clean else holders[0] if holders else None
            if source is not None:
                r.add("continuity", image=source, role=f"CONTINUITY (the same {phrase})",
                      use=f"continuity of the same {phrase}",
                      evidence=(f"'the same {phrase}' first appears in IMG-{source:02d}" if source == holders[0] else
                                f"'the same {phrase}' first appears in IMG-{holders[0]:02d}, which shows a ghost; "
                                f"IMG-{source:02d} is the first ghost-free image with it"))
                reg.previous.setdefault(n, []).append(source)
                break
    if DIRECT_CONTINUATION_RE.search(prompt) and not thumb:
        earlier = [m for m in ep.usable if m < n]
        if earlier:
            m = earlier[-1]
            r.add("continuity", image=m, role=f"CONTINUITY (previous scene IMG-{m:02d})",
                  use=f"direct continuity with the previous scene (IMG-{m:02d}): positions, objects and lighting state",
                  evidence=f"the prompt continues directly from IMG-{m:02d}")
            reg.previous.setdefault(n, []).append(m)
    env = [ref.image for g, ref in r.items if g == "environment"]
    reg.environment += env
    if thumb:
        r.rule, r.category = "RULE 5", "THUMBNAIL"
    elif s is not None and s.visible:
        base = ("ATTACK" if r.rule == "RULE 4" and r.furious else "GHOST" if r.rule == "RULE 4" else
                "FIRST GHOST" if r.first_ghost else "GHOST ESTABLISH")
        suffix = {"PARTIAL": " (PARTIAL)", "SHADOW": " (SHADOW)", "REFLECTION": " (REFLECTION)",
                  "DISTANT": " (DISTANT)"}.get(s.vis, "")
        r.category = base + suffix
    elif r.rule in ("RULE 3-E", "RULE 4-E"):
        r.category = "EPISODE GHOST (FIRST)" if r.rule == "RULE 3-E" else "EPISODE GHOST"
    else:
        groups = {g for g, _ in r.items}
        r.category = ("SUPPORT" if "supporting" in groups else "NORMAL" if "protagonist" in groups else
                      "CHARACTER" if "character" in groups else "ENVIRONMENT" if groups & {"environment", "continuity"}
                      else "NO REFERENCES")
    return r


def _design(ep, n, episode):
    """(registry key or None, design id, reason, problem) for a thumbnail item. V11.23: the design is the story's
    reserved selection (OWNER or least recently used, chosen before the prompts were written); an explicit request in
    the prompt must name that same design, a prohibited design is never used and nothing is substituted. There is no
    episode-number rotation any more."""
    text = ep.header(n) + " " + ep.items[n]
    requested = list(_poster_requests(text))
    letters = [letter for a, b, letter in _design_mentions(text, tuple(ep.design_map)) if not _neg_use(text, a, b)]
    for letter in dict.fromkeys(letters):
        target = ep.design_map.get(letter)
        if target is None:
            return None, letter, "", (f"Design {letter} is requested but only Designs "
                                      f"{', '.join(sorted(ep.design_map, key=_natural_key))} are registered")
        kind, value = resolve_token(target)
        if kind != "asset" or value not in POSTER_ASSETS:
            return None, letter, "", f"Design {letter} maps to {target!r}, which is not a registered poster"
        if value not in requested:
            requested.append(value)
    if len(requested) > 1:
        names = " and ".join(REFERENCE_ASSETS[k] for k in requested)
        return None, "", "", f"two thumbnail designs requested ({names}); a thumbnail uses exactly one poster"
    selection = ep.selection or {}
    reserved = selection.get("design")
    mode = selection.get("design_mode", "AUTO")
    rid = selection.get("reservation_id", "SIMULATED")
    if requested:
        key = requested[0]
        design = _design_letter(ep, key)
        if reserved and design != reserved:
            return None, design, "", (f"the thumbnail prompt asks for Design {design}, but Design {reserved} is "
                                      f"reserved for this story ({mode}, {rid}); an approved selection is never "
                                      "changed silently: correct the prompt or revise the reservation explicitly "
                                      "(--reserve --revise)")
        return key, design, "explicit request in the thumbnail prompt" + (f" (reserved {rid})" if reserved else ""), ""
    if NO_POSTER_RE.search(text):
        return None, "", "the thumbnail prompt asks for no poster reference", ""
    if not reserved:
        return None, "", "", ("no thumbnail design is reserved for this story: the dry run simulates one and the live "
                              "run reserves one before the first image (or run --reserve)")
    key = REGISTRY.poster_key(reserved)
    if key is None:
        return None, reserved, "", f"the reserved Design {reserved} is not registered in the current registry"
    why = selection.get("reasons", {}).get("design", "")
    return key, reserved, f"reserved {mode} selection {rid}" + (f": {why}" if why else ""), ""


def _design_letter(ep, key):
    return next((letter for letter, target in sorted(ep.design_map.items(), key=lambda x: _natural_key(x[0]))
                 if resolve_token(target)[1] == key), POSTER_DESIGN.get(key, ""))


# "no text, no captions", "without any letters or title": a negation also covers text words joined to it.
TEXT_NEGATION_RE = re.compile(
    r"\b(?:no|not|never|without|nor|free of)\s+(?:(?:any|other|more|visible|text|words?|letters?|lettering|titles?|"
    r"captions?|typography|logos?|watermarks?|banners?|signs?)[\s,]+(?:(?:or|and|nor|no)\s+)?){0,4}$", re.I)


STRONG_TEXT_FREE_RE = re.compile(
    r"\b(?:text-free|text free|no text at all|without any text|no lettering|no typography|no words|"
    r"do not (?:add|write|render|include|draw|put) any (?:text|title|caption|lettering|words))\b", re.I)
STRONG_TEXT_REQUEST_RE = re.compile(
    r"[\"“][^\"”\n]{0,8}(?-i:[A-Z0-9])[^\"”\n]{1,60}[\"”]|\b(?:reading|reads) exactly\b|"
    r"\b(?:title|text|caption|words|banner|headline|tagline)\s*[:=]|\bbanner reading\b|\blettering reads?\b|"
    r"\btext baked\b|\bheadline\b|\bdevanagari\b", re.I)


def text_mode(prompt):
    """AS_PROMPTED unless the thumbnail prompt asks for no text. An explicit text-free statement ('text-free',
    'no text at all') holds unless the prompt also gives exact text to render (quoted text, 'reading exactly',
    'Title:'). Boilerplate such as 'No text, no captions, no watermark' holds only if nothing asks for text at all
    (a title, banner, letters or caption)."""
    def asked(rx):
        return any(not TEXT_NEGATION_RE.search(prompt[max(0, m.start() - 60):m.start()]) for m in rx.finditer(prompt))
    if STRONG_TEXT_FREE_RE.search(prompt):
        return "AS_PROMPTED" if asked(STRONG_TEXT_REQUEST_RE) else "TEXT_FREE"
    if TEXT_FREE_RE.search(prompt) and not asked(TEXT_REQUEST_RE):
        return "TEXT_FREE"
    return "AS_PROMPTED"


def _in_prompt_refs(ep, n):
    """Registered filenames and IMG-NN named in the prompt: (includes, excludes)."""
    prompt, inc, exc = ep.items[n], [], []
    spans = []
    for m in FILE_NAME_RE.finditer(prompt):
        spans.append((m.start(), m.end(), ("asset", FILE_NAME_INDEX[m[1].casefold()][0])))
    for m in IMG_TOKEN_RE.finditer(prompt):
        if not any(a <= m.start() < b for a, b, _ in spans):
            spans.append((m.start(), m.end(), ("image", int(m[1]))))
    labels = [(m.start(), m.end()) for m in REFERENCE_LABEL_RE.finditer(prompt)]
    for a, b, ident in sorted(spans):
        if ident[0] == "image" and ident[1] == n:
            continue
        if _neg_use(prompt, a, b):
            exc.append(ident)
        elif not labels:
            inc.append(ident)
    return list(dict.fromkeys(inc)), list(dict.fromkeys(exc))


def _resolve(kind, value, reg, n):
    if kind == "alias":
        m = reg.aliases(n).get(value)
        return ("image", m) if m is not None else ("error", f"IMG-{value} is not established before IMG-{n:02d}")
    return kind, value


def _token_ident(token, reg, n):
    raw = token.strip().strip("*`'\"“”").strip()
    a = REGISTRY_ALIAS_RE.fullmatch(raw)
    if a:
        return _resolve("alias", f"{a['a'].upper()}{a['k']}", reg, n)
    return resolve_token(raw)


def _asset_use(key, s=None, attack=False):
    """Wording for a permanent file the owner names. Ghost files keep the regional-lock wording of Rules 3 and 4:
    face and body only, never the black garment or the hairstyle. attack: an owner G02 asks for the expression."""
    if key == "ghost_silent":
        return _g01_use(s)
    if key == "ghost_furious":
        return _g02_use(s, attack)
    if key == "ghost_full_body":
        return G03_USE
    return ASSET_USE[key]


def _owner_use(ref, role, s=None, attack=False):
    where = f"IMG-{ref.image:02d} of this episode" if ref.image is not None else REFERENCE_ASSETS[ref.asset]
    if ref.asset:
        return f"{role} ({_asset_use(ref.asset, s, attack)})"
    if re.search(r"environment|location|setting|room|corridor|street|interior|exterior|place|background", role, re.I):
        return f"the established {role} and its spatial continuity ({where})"
    return f"the exact established appearance of {role} ({where})"


def plan_item(ep, n, reg, episode=None):
    plan = RefPlan(n, n in ep.thumbs)
    prompt = ep.items[n]
    directives = _directives(ep, n)
    labels = _numbered_labels(prompt)
    prompt_inc, prompt_exc = _in_prompt_refs(ep, n)
    plan.text_mode = text_mode(prompt) if plan.thumbnail else "N/A"
    plan.has_visible_ghost = n in reg.ghost_frames
    # Exclusions from EXCLUDE lines and "do not use ..." in the prompt.
    exclusions = list(prompt_exc)
    for kind, body in directives:
        if kind != "exclude":
            continue
        for token, _ in split_tokens(body):
            ident = _token_ident(token, reg, n)
            if ident[0] in ("image", "asset"):
                exclusions.append(ident)
            else:
                plan.blocked.append(f"{ident[1]} in an EXCLUDE line")
    if plan.thumbnail:
        exclusions += [("asset", k) for k in _design_negations(ep, ep.header(n) + " " + prompt)]
    plan.exclusions = list(dict.fromkeys(exclusions))
    if n == 1:
        plan.rule, plan.category = "RULE 1", "BASE"
        if any(k != "exclude" for k, _ in directives) or labels or prompt_inc:
            plan.notes.append("IMG-01 reference instruction not used: Rule 1 generates IMG-01 with zero uploads")
        for e in ep.ghosts:
            s1 = reg.sightings[1][e.key]
            if not s1.visible:
                continue
            if e.approved or s1.anchor == "NONE":
                plan.notes.append(f"{e.label} is visible in IMG-01: recorded as FIRST_GHOST_APPEARANCE only; IMG-01 is "
                                  "never used as "
                                  + ("the WO GALI ghost's identity anchor (Rule 1)" if e.approved else "its anchor"))
            else:
                use = ("provisional EPISODE_GHOST_ANCHOR" if s1.anchor in ANCHOR_WORTHY else
                       "provisional partial ghost reference")
                plan.notes.append(f"{e.label} (episode-specific ghost: {e.reason}) is visible in IMG-01, which is "
                                  f"generated without references: IMG-01 becomes its {use} for later frames, never a "
                                  "permanent or verified identity; the permanent WO GALI references are not used")
        return plan
    route = _route(ep, n, reg)
    plan.rule, plan.category = route.rule, route.category
    plan.furious = route.furious
    for note in route.notes:
        if note.startswith("BLOCK: "):
            plan.blocked.append(note[7:])
        else:
            plan.notes.append(note)
    approved_s = reg.sightings[n].get(ep.approved_ghost.key) if ep.approved_ghost else None
    prompt_poster = planned_poster = None      # a poster the thumbnail prompt itself selects is never overridden
    if plan.thumbnail:
        plan.blocked += list(getattr(ep, "design_conflicts", []))
        key, letter, why, problem = _design(ep, n, episode)
        plan.design_reason, planned_poster = why, key
        if problem:
            plan.blocked.append(problem)
        elif key is not None:
            if why.startswith("explicit"):
                prompt_poster = key
            if ("asset", key) in plan.exclusions:
                plan.blocked.append(f"Design {letter} ({REFERENCE_ASSETS[key]}) is prohibited by the blueprint; another "
                                    "design is never substituted for a reserved one: revise the reservation explicitly")
            else:
                route.add("poster", asset=key, role=f"THUMBNAIL COMPOSITION (DESIGN {letter})", use=POSTER_USE,
                          evidence=why)
        elif why:
            plan.notes.append(why)
    elif _poster_requests(ep.header(n) + " " + prompt):
        plan.notes.append("poster wording ignored: posters are only attached to thumbnail items")
    auto = route.ordered()
    # Explicit references first, in the owner's order.
    explicit: List[Tuple[Tuple[str, object], str]] = []
    exact = False
    include_bodies = [(k, body) for k, body in directives if k in ("include", "exact")]
    if include_bodies:
        plan.origin = "REF directive"
        for kind, body in include_bodies:
            exact = exact or kind == "exact"
            tokens = split_tokens(body)
            if any(resolve_token(t)[0] == "none" for t, _ in tokens):
                if len(tokens) > 1:
                    plan.blocked.append("REF directive mixes NONE with other references")
                exact = True
                continue
            for token, role in tokens:
                problem = _phase_conflict(ep, token)
                if problem:
                    plan.blocked.append(problem)
                explicit.append((_token_ident(token, reg, n), role))
        if len(include_bodies) > 1:
            plan.notes.append(f"{len(include_bodies)} REF directives combined in order")
    if labels:
        numbers = [k for k, _ in labels]
        if numbers != list(range(1, len(numbers) + 1)):
            plan.blocked.append(f"prompt REFERENCE IMAGE numbering {numbers} is not 1..{len(numbers)}")
        targets = []
        for k, text in labels:
            target = _label_target(text)
            if target is None:
                plan.blocked.append(f"REFERENCE IMAGE {k} in the prompt does not name exactly one asset "
                                    "(add IMG-NN, a registry key or an exact filename)")
                continue
            targets.append(_resolve(*target, reg, n))
        listed = [ident for ident, _ in explicit]
        if explicit and listed[:len(targets)] != targets:
            plan.blocked.append("the REF directive order differs from the prompt's REFERENCE IMAGE labels")
        explicit = [(t, "") for t in targets] + explicit[len(targets):]
        plan.origin = "prompt REFERENCE IMAGE labels" + (" + REF directive" if include_bodies else "")
        plan.numbered = True
        plan.label_count = len(targets)
    for m in FILE_NAME_RE.finditer(prompt):
        problem = _phase_conflict(ep, m[0])
        if problem and problem not in plan.blocked:
            plan.blocked.append(problem)
    for ident in prompt_inc:
        if ident not in [i for i, _ in explicit]:
            explicit.append((ident, ""))
            plan.notes.append(f"the prompt names {_ident_name(ident)}")
    # An owner GHOST_FURIOUS where the route has none (a frame read as calm, or a furious/calm conflict) asks for
    # the attack expression: it is worded so and sets the furious flag. Inside Rule 3, where G02 is always
    # attached, it keeps the scene's wording.
    auto_assets = {r.asset for r in auto if r.asset}
    owner_faces = {v for (k, v), _ in explicit if k == "asset" and v in ("ghost_silent", "ghost_furious")}
    owner_furious = "ghost_furious" in owner_faces and ("ghost_furious" not in auto_assets or
                                                       (route.conflict and owner_faces == {"ghost_furious"}))
    seen = set()
    for ident, role in explicit:
        kind, value = ident
        if kind == "error":
            plan.blocked.append(f"{value} (use IMG-NN, IMG-P1/S1/G1, a registry key such as GHOST_SILENT, "
                                "or an exact filename)")
            continue
        if ident in seen:
            plan.notes.append(f"duplicate reference {_ident_name(ident)} merged")
            if plan.numbered:
                plan.blocked.append("the prompt's REFERENCE IMAGE labels repeat one picture; give every label one "
                                    "distinct image")
            continue
        seen.add(ident)
        if ident in plan.exclusions:
            plan.blocked.append(f"{_ident_name(ident)} is both requested and excluded")
            continue
        ref = PlanRef(value if kind == "image" else None, value if kind == "asset" else "", explicit=True)
        attack = value == "ghost_furious" and owner_furious
        if role:
            ref.add(role.upper(), _owner_use(ref, role, approved_s, attack), "owner-assigned in the blueprint")
            ref.labelled = True
        elif kind == "asset":
            ref.add("ATTACK EXPRESSION" if attack else ASSET_ROLE[value], _asset_use(value, approved_s, attack),
                    "owner-assigned in the blueprint")
            ref.labelled = attack          # keep the attack wording when the route also has G02
        plan.refs.append(ref)
    if owner_furious and plan.rule in ("RULE 4", "RULE 5") and plan.find(asset="ghost_furious") is not None:
        plan.furious = True
        if plan.category.startswith("GHOST"):
            plan.category = "ATTACK" + plan.category[len("GHOST"):]
        plan.notes.append("the owner's GHOST_FURIOUS reference sets the attack expression")
    if route.vis_conflict:
        # V11.22: the prompt states that the ghost is not in the image and that it is visible, or a 'she'/'her'
        # statement that decides it may be about another woman; nothing is guessed.
        if plan.origin == "AUTO":
            advice = ("" if "unclear ghost visibility" not in route.vis_conflict else
                      " (say whose part it is)" if "a part of it" in route.vis_conflict else
                      " (name the ghost instead of 'she' or 'her')")
            plan.blocked.append(f"{route.vis_conflict}. Rewrite the prompt so that it states clearly whether the ghost "
                                f"is in this image{advice}, or add a REF line that lists the references of this image")
        else:
            plan.notes.append(f"{route.vis_conflict}: the owner's REF line decides the references; no ghost visibility "
                              "was assumed for the anchors")
            st = reg.ghost.get(ep.approved_ghost.key) if ep.approved_ghost else None
            anchor = st.identity if st is not None and st.first_done else None
            if plan.rule == "RULE 2" and not plan.thumbnail:
                # The owner lists the episode ghost anchor (Rule 4) or the permanent ghost files (Rule 3): they go out
                # with the instructions of that rule.
                if anchor is not None and any(r.image == anchor for r in plan.refs):
                    plan.rule, plan.category = "RULE 4", "GHOST"
                    label = ep.approved_ghost.label
                    for ref in plan.refs:
                        if ref.image == anchor and not ref.labelled and not ref.roles:
                            ref.add(f"EPISODE GHOST ({label})", f"the episode ghost's canonical identity and regional "
                                    f"attire ({label}): face, hair, garment, garment color and body",
                                    "owner-assigned in the blueprint; EPISODE_GHOST_ANCHOR")
                elif any(r.asset in GHOST_ASSETS for r in plan.refs):
                    plan.rule, plan.category = "RULE 3", "GHOST"
    if route.conflict:
        # The prompt describes the WO GALI ghost's face as furious and as calm; the owner's face file decides.
        if owner_faces == {"ghost_furious"}:
            plan.furious = True
            plan.notes.append("furious and calm face wording: resolved as furious by the owner's GHOST_FURIOUS reference")
        elif owner_faces == {"ghost_silent"}:
            plan.furious = False
            plan.notes.append("furious and calm face wording: resolved as calm by the owner's GHOST_SILENT reference")
        elif owner_faces:
            plan.blocked.append("the WO GALI ghost's face is described both as furious and as calm, and the blueprint "
                                "names both GHOST_SILENT and GHOST_FURIOUS; keep exactly one of them")
        else:
            plan.blocked.append("the WO GALI ghost's face is described both as furious and as calm; add "
                                "REF: GHOST_SILENT or REF: GHOST_FURIOUS to this item")
    _validate(plan, ep)
    # Automatic complements: Section 15 keeps them unless the directive is explicitly exhaustive.
    plan.exact = exact
    if exact:
        if auto:
            plan.notes.append("exhaustive REF directive: automatic references not added")
    else:
        for ref in auto:
            ident = ("image", ref.image) if ref.image is not None else ("asset", ref.asset)
            if ident in plan.exclusions:
                plan.notes.append(f"{_ident_name(ident)} excluded by the blueprint")
                continue
            if ref.asset in POSTER_ASSETS and any(r.asset in POSTER_ASSETS for r in plan.refs):
                continue                       # an owner-named poster replaces the design rotation
            existing = plan.find(ref.image, ref.asset)
            if existing is not None:
                # A bare owner token ("REF: IMG-01") takes the scene-specific roles; labelled and numbered
                # owner references keep the roles the owner wrote.
                if not plan.numbered and not existing.labelled:
                    existing.pairs, existing.roles, existing.uses = [], [], []
                    for role, use in ref.pairs:
                        existing.add(role, use)
                    existing.evidence += [e for e in ref.evidence if e not in existing.evidence]
                continue
            plan.refs.append(ref)
    for ref in plan.refs:
        if not ref.roles:
            ref.add("EXPLICIT CONTINUITY", f"continuity with {ref.key} of this episode, as named by the blueprint",
                    "owner-assigned in the blueprint")
    if not plan.thumbnail and plan.rule == "RULE 2" and not plan.refs and not exact and not plan.has_visible_ghost:
        if 1 in ep.items and 1 not in reg.ghost_frames and ("image", 1) not in plan.exclusions:
            ref = PlanRef(1, "")
            ref.add("STYLE BASE", STYLE_USE, "EPISODE_BASE_ANCHOR: no recurring character, ghost or setting detected")
            plan.refs.append(ref)
            plan.category = "STYLE"
        else:
            plan.notes.append("no recurring character, ghost or setting detected and IMG-01 shows a ghost or is "
                              "excluded; generated without references (reference-free Rule 2 instruction added)")
    if exact and not plan.refs:
        plan.category = "NO REFERENCES"
        plan.notes.append("intentional reference-free instruction (REF: NONE)")
    posters = [r.asset for r in plan.refs if r.asset in POSTER_ASSETS]
    if plan.thumbnail:
        names = " and ".join(REFERENCE_ASSETS[k] for k in posters)
        if len(posters) > 1:
            plan.blocked.append(f"two thumbnail designs requested ({names}); a thumbnail uses exactly one poster")
        elif prompt_poster and posters and posters[0] != prompt_poster:
            plan.blocked.append(f"the thumbnail prompt selects Design {POSTER_DESIGN.get(prompt_poster, '?')} "
                                f"({REFERENCE_ASSETS[prompt_poster]}) but a REF line names {names}; a thumbnail uses "
                                "exactly one poster")
        # Reported design = the poster actually uploaded.
        plan.poster = posters[0] if posters else None
        plan.design = _design_letter(ep, plan.poster) if plan.poster else None
        explicit_poster = next((r for r in plan.refs if r.asset == plan.poster and r.explicit), None)
        if explicit_poster is not None and plan.poster != planned_poster:
            plan.design_reason = "named by the owner's REF directive"
        elif plan.poster is None and planned_poster is not None:
            plan.design_reason = "no poster uploaded (exhaustive REF list or exclusion)"
    return plan


def _phase_conflict(ep, token):
    """A token that names a view file of another ghost phase than the story's locked phase (Requirement 06: phases are
    never mixed in one episode)."""
    phase = token_phase(token)
    locked = (getattr(ep, "selection", None) or {}).get("phase")
    if phase is None or phase == locked:
        return ""
    return (f"{token.strip()} is a view of ghost phase {phase}, but this story's ghost phase is "
            f"{locked or 'not reserved'}; phases are never mixed in one episode (reserve that phase explicitly)")


def _ident_name(ident):
    kind, value = ident
    return f"IMG-{value:02d}" if kind == "image" else REFERENCE_ASSETS.get(value, str(value))


def _validate(plan, ep):
    for ref in list(plan.refs):
        if ref.image is None:
            if ref.asset in POSTER_ASSETS and not plan.thumbnail:
                plan.blocked.append(f"{REFERENCE_ASSETS[ref.asset]} is a thumbnail poster; it may not guide story "
                                    f"image IMG-{plan.n:02d}")
            continue
        m = ref.image
        if m not in ep.items and m in ep.reuse and ep.reuse[m] in ep.items:
            target = ep.reuse[m]
            plan.notes.append(f"IMG-{m:02d} is REUSE IMG-{target:02d}; using IMG-{target:02d}")
            existing = plan.find(image=target)
            if existing is not None and existing is not ref:
                for role, use in ref.pairs:
                    existing.add(role, use)
                plan.refs.remove(ref)
                if plan.numbered:
                    plan.blocked.append("the prompt's REFERENCE IMAGE labels repeat one picture through a REUSE "
                                        "alias; give every label one distinct image")
                continue
            ref.image = m = target
        if m == plan.n:
            plan.blocked.append(f"IMG-{m:02d} cannot reference itself")
        elif m not in ep.items:
            plan.blocked.append(f"IMG-{m:02d} is not generated in this episode")
        elif m > plan.n:
            plan.blocked.append(f"IMG-{m:02d} is generated after IMG-{plan.n:02d} in strict sequential order, so it "
                                "cannot be a reference")
        elif m in ep.thumbs and not plan.thumbnail:
            plan.blocked.append(f"IMG-{m:02d} is a thumbnail; its typography may not guide story image IMG-{plan.n:02d}")


def story_design_requests(ep):
    """(requested design ids, prohibited design ids) that the thumbnail items of one story state themselves."""
    requested, prohibited = [], []
    for n in sorted(ep.thumbs):
        text = ep.header(n) + " " + ep.items[n]
        for key in _poster_requests(text):
            requested.append(POSTER_DESIGN.get(key) or _design_letter(ep, key))
        for a, b, letter in _design_mentions(text, tuple(ep.design_map)):
            if not _neg_use(text, a, b) and letter in ep.design_map:
                kind, value = resolve_token(ep.design_map[letter])
                if kind == "asset" and value in POSTER_ASSETS:
                    requested.append(POSTER_DESIGN.get(value, letter))
        for key in _design_negations(ep, text):
            prohibited.append(POSTER_DESIGN.get(key) or _design_letter(ep, key))
        # A poster the owner's REF or EXCLUDE line names for the thumbnail is the owner's request or prohibition too.
        for kind, body in _directives(ep, n):
            for token, _ in split_tokens(body):
                what, value = resolve_token(token)
                if what == "asset" and value in POSTER_ASSETS:
                    (prohibited if kind == "exclude" else requested).append(POSTER_DESIGN.get(value))
    return list(dict.fromkeys(d for d in requested if d)), list(dict.fromkeys(d for d in prohibited if d))


def offline_selection(ep):
    """V11.23: the selection of a story planned without the agent state (unit tests and helpers): Phase 01 and the
    story's own explicit design, else the first registry-enabled design it does not prohibit. Labelled SIMULATED; the
    dry run and the live run always pass the selection made with the verified library and the usage history."""
    requested, prohibited = story_design_requests(ep)
    design = requested[0] if len(requested) == 1 and requested[0] not in prohibited else None
    reason = "explicit request in the thumbnail prompt" if design else ""
    if design is None and not requested:
        design = next((d for d, a in REGISTRY.designs.items() if a.enabled and d not in prohibited), None)
        reason = "first registry-enabled design (no reservation, empty usage history)"
    phase = next((pid for pid, p in REGISTRY.phases.items() if p["enabled"]), None)
    return {"phase": phase, "identity": REGISTRY.phases[phase]["identity"] if phase else None, "phase_mode": "AUTO",
            "design": design, "design_mode": "OWNER" if requested else "AUTO", "excluded_designs": prohibited,
            "reservation_id": "SIMULATED", "reasons": {"design": reason, "phase": "first registry-enabled phase"}}


def plan_episode(items, details, cfg, episode=None, slug=None, unavailable=frozenset(), selection=None):
    """Deterministic routing for every image, built in strict numeric order (anchors only from earlier images).
    unavailable: existing images that must not guide any other image (kept, not eligible as references).
    selection (V11.23): the story's reserved or simulated ghost phase and thumbnail design; without one the planner
    simulates the registry's first eligible design for this story's own requests and exclusions (unit tests)."""
    ep = EpisodeText(items, details.get("rows", []), details.get("text", ""), cfg)
    ep.source = (items, details, cfg, episode, slug, selection)
    ep.selection = selection if selection is not None else offline_selection(ep)
    ep.unavailable = frozenset(unavailable)
    ep.usable = [n for n in ep.story if n not in ep.unavailable]
    analyze_ghosts(ep, cfg)
    reg = AnchorRegistry(ep, episode)
    ep.registry, ep.episode, ep.slug = reg, episode, slug
    plans = {}
    primary = ep.approved_ghost or next(iter(ep.ghosts), None)
    first_after = None
    if primary is not None:
        first_after = next((n for n in sorted(items) if n > 1 and n not in ep.thumbs and
                            reg.sightings[n][primary.key].visible and
                            not (primary.approved and reg.sightings[n][primary.key].vis == "SHADOW")), None)
    for n in sorted(items):
        plan = plan_item(ep, n, reg, episode)
        plan.is_first_ghost = n == first_after
        plan.sighting = reg.sightings[n].get(primary.key) if primary is not None else None
        plan.geometry = output_geometry(items[n], ep.header(n))
        plans[n] = plan
        reg.record(n, plan)
    # V11.22: every plan knows the required geometry of the episode's images, so a reference that changes on disk
    # during the run is checked against the geometry of its own image before it is uploaded.
    geometries = {m: p.geometry for m, p in plans.items()}
    for plan in plans.values():
        plan.peer_geometry = geometries
    return plans, ep


def effective_blocks(plans, done, ineligible=None):
    """Reasons each image still to generate cannot run. A saved image satisfies the images that depend on it,
    unless it is kept without being eligible as a reference (ineligible: {image: reason}, V11.21)."""
    blocks = {n: list(p.blocked) for n, p in plans.items() if n not in done}
    for n in blocks:
        for d in plans[n].deps:
            if ineligible and d in ineligible:
                blocks[n].append(f"needs IMG-{d:02d}, which is kept but not eligible as a reference: {ineligible[d]}")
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

# ── V11.19 episode ghost analysis ─────────────────────────────────────
# The permanent library holds one approved female ghost identity (WO GALI ghost). An episode ghost uses it
# only when the blueprint names it (WO GALI ghost or an alias) or when the episode ghost is described as a
# woman (woman, bride, chudail, sari, ...). Male, creature, child or undescribed ghosts are episode-specific:
# they get their own Folder 2 anchor and never a permanent ghost reference.
GENERIC_GHOST_RE = re.compile(
    r"\b(?:ghost(?:ly)?|chudail|churel|chudel|daayan|dayan|bhootni|pishachini|spirit|apparition|phantom|"
    r"spectre|specter|wraith|revenant)\b", re.I)
NOT_A_GHOST_RE = re.compile(
    r"\bghost(?:ly)?\s+(?:stor(?:y|ies)|towns?|lights?|glow|lighting|signs?|hunt\w*|writers?|images?|effects?|"
    r"trails?|prints?|ships?|nets?)\b|\b(?:like|as)\s+(?:a\s+)?ghost\b|"
    r"\bghost of (?:a|an)\s+(?:smile|chance|doubt|idea)\b|\bholy (?:ghost|spirit)\b|"
    r"\bspirits?\s+(?:lamp|level|stove)\b|\bin (?:high|good|low) spirits\b", re.I)
GHOST_FEMALE_RE = re.compile(
    r"\b(?:woman|women|lady|ladies|bride|nun|chudail|churel|chudel|daayan|dayan|bhootni|pishachini|witch|female|"
    r"maiden|widow|wife|mother|grandmother|daughter|sister|queen|princess|sari|saree|lehenga|dupatta|ghunghat|"
    r"ghoonghat|choli|mangalsutra|bangles?|anklets?|payal|gajra|bridal)\b", re.I)
GHOST_MALE_RE = re.compile(
    r"\b(?:man|men|gentleman|male|husband|father|grandfather|uncle|son|brother|king|prince|commander|soldier|"
    r"monk|priest|sadhu|groom|moustache|mustache|beard|bearded|stubble)\b", re.I)
GHOST_CREATURE_RE = re.compile(
    r"\b(?:creature|humanoid|monster|beast|animal|dog|cat|wolf|snake|serpent|spider|insect|skeleton|demon|"
    r"inhuman|entity|thing)\b", re.I)
GHOST_CHILD_RE = re.compile(r"\b(?:child|children|kid|kids|toddler|baby|infant|schoolgirl|schoolboy|"
                            r"(?:[1-9]|1[0-2])[- ]year[- ]old)\b", re.I)
GHOST_YOUTH_RE = re.compile(r"\b(?:girl|girls|boy|boys)\b", re.I)
GHOST_ADULT_RE = re.compile(
    r"\b(?:adult|grown|(?:1[89]|[2-9][0-9])[- ]?(?:year|yr)s?[- ]old|aged (?:1[89]|[2-9][0-9])|"
    r"of (?:eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|1[89]|[2-9][0-9])\b|"
    r"in (?:her|his) (?:late teens|twenties|thirties|forties|fifties|sixties|seventies|eighties))", re.I)
# A gender or child word after a possessive, a preposition or a verb names someone else ("waiting for her
# groom", "cradling a baby"); after "of" it names the figure itself ("the ghost of the zamindar's daughter").
GENDER_OBJECT_RE = re.compile(
    r"(?:\b(?:her|his|their|its|my|your|our|whose)|[\w-]['’]s|\b(?:of|for|by|with|beside|than|at|toward|towards|behind|"
    r"near|over|into|from|after|to|about|among|amid|between|holding|cradling|carrying|clutching|hugging|nursing|"
    r"rocking|holds|cradles|carries|clutches|hugs|nurses|rocks|mourning|mourns|calling|calls|misses|chasing|chases|"
    r"following|follows|haunting|haunts|watching|watches|killing|kills))\s+(?:[\w'’-]+\s+){0,2}$|"
    r"\b(?:who|whom|that|which)\s+(?:[\w'’-]+\s+){1,2}$", re.I)
ATTIRE_WORDS = (r"(?:sari|saree|sarees|saris|lehenga|ghagra|odhni|dupatta|chunni|choli|blouse|salwar|kameez|kurta|"
                r"sherwani|dhoti|lungi|mekhela|chador|nauvari|abaya|burqa|hijab|veil|ghunghat|ghoonghat|shawl|gown|"
                r"dress|frock|skirt|robe|robes|rags|nightgown|nightdress|uniform|coat|suit|jacket|shirt|clothes|"
                r"garment|garments|cloth|turban|cap|pallu|bridal\s+\w+)")
OF_IDENTITY_RE = re.compile(r"\b(?:ghosts?|spirits?|phantom|apparition|soul|wraith|shade|corpse|remains)\s+of\s+"
                            r"(?:the\s+|a\s+|an\s+)?(?:[\w'’-]+\s+){0,2}$", re.I)
# Garments and facial hair describe whoever wears them ("a ghost with a red sari"), wherever they stand.
WORN_RE = re.compile(r"(?:sari|saree|lehenga|dupatta|ghunghat|ghoonghat|choli|mangalsutra|bangles?|anklets?|payal|"
                     r"gajra|bridal|moustache|mustache|beard|bearded|stubble)", re.I)


def _describing(text, rx):
    """Matches of rx that describe the figure itself rather than a relative, a possession or an object."""
    out = []
    for m in rx.finditer(text):
        before = text[max(0, m.start() - 60):m.start()]
        if WORN_RE.fullmatch(m[0]) or OF_IDENTITY_RE.search(before) or not GENDER_OBJECT_RE.search(before):
            out.append(m)
    return out
WO_GALI_GHOST_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:\*\*)?[ \t]*WO[ \t_-]*GALI[ \t]+GHOST[ \t]*(?:\*\*)?[ \t]*[:=][ \t]*(?:\*\*)?[ \t]*"
    r"(?:NONE|OFF|NO|DISABLED?)\b", re.I | re.M)
GHOST_PART_AFTER_RE = re.compile(
    r"^(?:['’]s)?\s+(?:[\w-]+\s+){0,3}?(?:hand|hands|fingers?|feet|foot|arms?|nails?|legs?|eyes?|eye|knuckles?|"
    r"wrists?|palms?|toes?|hem|thumbs?|fingernails?|talons?|claws?|fists?|forearms?|soles?|heels?)\b", re.I)
# "the bride's pale face" (possessive; the "'s" may sit inside the mention match) or "turns to face Riya".
# "the bride with her face and heels pointing up toward the lane" says where the face points, not that it is seen.
GHOST_FACE_AFTER_RE = re.compile(r"^(?:['’]s)?\s+(?:[\w-]+\s+){0,2}?face\b", re.I)
TURN_FACE_RE = re.compile(
    r"^\s+(?:turns?|turning|turned|spins?|spinning|whirls?|swings?|lifts?|lifting|raises?|raising)\s+(?:a?round\s+)?"
    r"(?:to\s+face\b|(?:her|his|its)\s+(?:[\w-]+\s+)?face\b(?!\s+away))", re.I)
GHOST_PART_BEFORE_RE = re.compile(
    r"\b(?P<part>hand|hands|fingers|finger|fist|feet|foot|arm|arms|nails?|palm|wrist|shadow|reflection|silhouette|"
    r"sleeve|hem|hair|eye|eyes|toes|legs?|knuckles|shape|outline|blur)\s+of\s+(?:the\s+|a\s+|an\s+)?$", re.I)
GHOST_FACE_BEFORE_RE = re.compile(r"\b(?:face|head|eyes and face)\s+of\s+(?:the\s+)?$", re.I)
# V11.23 (Requirement 19): "the ghost's shadow / silhouette / outline" is no picture of her (SHADOW: no portraits, no
# anchor); "the ghost's footprints / handprint", "a handprint of the ghost" is a visual trace only (no sighting). Her
# voice, whisper, scream or footsteps stay with the V11.22 sound rules. The evidence patterns are defined after the
# action vocabulary (GHOST_EVIDENCE_AFTER_RE, GHOST_EVIDENCE_BEFORE_RE).
SHADOW_WORDS_RE = re.compile(r"shadows?|silhouettes?|outlines?", re.I)
# "waits, hidden and unseen" is hidden; "watches, unseen by Riya" or "stands, invisible to Riya" is on screen
# (another character cannot see her), and a comma further back belongs to another clause.
_HIDDEN_WORDS = r"(?<!half )(?<!partly )(?<!partially )(?:hidden\b(?!\s+face)|hides\b|out of sight|cannot be seen|" \
                r"can't be seen|not visible)"
# After a comma only explicit concealment counts: ", unseen" or ", invisible" usually means unseen by the others.
GHOST_HIDDEN_AFTER_RE = re.compile(
    r"^\W{0,3}(?:(?:[\w'’-]+\s+){0,3}?(?:is\s+|stays\s+|remains\s+|keeps\s+)?(?:" + _HIDDEN_WORDS + r"|unseen|invisible)|"
    r"(?:[\w'’-]+\s+){0,3}?[\w'’-]+,\s+" + _HIDDEN_WORDS + r")"
    r"(?!\s+(?:by|to|from)\s+(?!(?:view|sight|the camera|the viewer|the audience)\b))", re.I)
# "the chudail's red odhni lies on the floor": a belonging of the ghost, not the ghost. Worn ("the bride's veil
# sways as she turns") it is a partial sighting; lying, left or hanging somewhere it is no sighting at all.
GHOST_OBJECT_AFTER_RE = re.compile(
    r"^(?:['’]s)?\s+(?:[\w-]+\s+){0,3}?(?:odhni|dupatta|chunni|chunari|sari|saree|veil|ghunghat|ghoonghat|shawl|"
    r"scarf|stole|pallu|bangles?|anklets?|payal|bindi|sindoor|mangalsutra|necklace|earrings?|nath|jewel\w*|"
    r"slippers?|chappals?|sandals?|shoes?|footprints?|lehenga|ghagra|choli|blouse|clothes|garments?|cloth|"
    r"hairpin|comb|doll|belongings|trunk|letter|diary|locket|topi)\b", re.I)
STATIC_OBJECT_RE = re.compile(
    r"\b(?:lies|lying|lay|lie|left|rests?|resting|abandoned|discarded|folded|dropped|forgotten|sits|sitting|"
    r"on the (?:floor|ground|bed|table|chair|shelf|step|steps|stairs|road|tracks|seat)|in the corner|caught on|"
    r"tied to|hangs? (?:on|from) (?:a|the) (?:hook|nail|peg|line|rope|branch|door|railing)|"
    r"hanging (?:on|from) (?:a|the) (?:hook|nail|peg|line|rope|branch|door|railing))\b", re.I)
REFLECTION_CUE_RE = re.compile(r"\b(?:mirror|mirrors|reflection|reflections|reflected|reflects|reflecting)\b", re.I)
REFLECTION_AFTER_RE = re.compile(r"^[^.;]{0,60}\b(?:in|on)\s+the\s+(?:[\w-]+\s+)?(?:mirror|glass|window pane|water surface)\b", re.I)
GHOST_DISTANT_RE = re.compile(
    r"\b(?:far|farther|further|distant|distance|small|tiny|background|faint|faintly|blurred|soft[- ]focus|"
    r"out of focus|three lamps|two lamps|far end)\b", re.I)
GHOST_BACK_RE = re.compile(
    r"\b(?:with (?:her|his|its) back (?:(?:squarely|directly|fully|half|partly|slightly|completely|firmly|straight) )?"
    r"(?:to|toward|towards|turned)|(?<!down )(?<!down his )(?:her|his|its) back (?:is )?"
    r"(?:still )?(?:stays )?(?:(?:squarely|directly|fully|completely) )?(?:to|toward|towards|turned)|back turned|"
    r"(?:seen|viewed|shown|drawn|shot|framed)\b[^.,;]{0,25}\bfrom (?:just )?behind|"
    r"from (?:just )?behind (?:the|her|his|its) (?:head|back|shoulders?)|"
    r"(?:veil|ghunghat|ghoonghat|pallu|dupatta|hair) (?:hiding|covering|hides|covers|conceals|concealing) "
    r"(?:all of )?(?:her|his|its) face|hair\b[^.;:]{0,40}?\b(?:over|across|in front of) (?:her|his|its) face|"
    r"face (?:is |stays |remains |kept |still |always |completely |fully |entirely )*(?:hidden|covered|veiled|"
    r"obscured|concealed|turned away|averted)|(?:her|his|its) (?:hidden|veiled|covered|unseen|averted) face|"
    r"(?:does not|doesn't|never) show (?:her|his|its) face|faceless)\b", re.I)
BODY_PART_WORD_RE = re.compile(r"\b(?:hip|hips|waist|feet|foot|hand|hands|fingers|hem|legs?|toes|shoulder|knees?|"
                               r"ankles?|wrists?|nails|heels)\b", re.I)
DISTANT_TAIL_RE = re.compile(r"\b(?:in the (?:far |deep |soft-focus )?(?:background|distance)|far away|far behind|"
                             r"far off|at the far end|small and soft)\b", re.I)
CLOSE_UP_RE = re.compile(r"\b(?:close-?up|closeup|extreme close|macro|fills the frame|fill the frame)\b", re.I)
FACE_WORD_RE = re.compile(r"\b(?:face|faces|eyes|mouth|teeth|lips|forehead|cheek|cheeks|head)\b", re.I)
VIS_RANK = {"NONE": -1, "HIDDEN": 0, "SHADOW": 1, "PARTIAL": 2, "REFLECTION": 3, "DISTANT": 4, "BODY": 5, "FACE": 6,
            "FULL": 7}
FACE_SEEN = {"FULL", "FACE", "REFLECTION"}
BODY_SEEN = {"FULL", "BODY"}
ANCHOR_WORTHY = {"FULL", "FACE", "BODY"}


class GhostEntity:
    """One ghost of an episode and the phrases that name it."""

    def __init__(self, key, label, char=None):
        self.key, self.label, self.char = key, label, char
        self.res: List[re.Pattern] = []
        self.generic = False                  # also named by generic words such as "the ghost"
        self.windows: List[str] = []
        self.kind, self.approved, self.reason = "UNKNOWN", False, ""

    def classify(self):
        found = lambda rx: any(_describing(w, rx) for w in self.windows)
        adult = any(GHOST_ADULT_RE.search(w) for w in self.windows)
        female, male = found(GHOST_FEMALE_RE), found(GHOST_MALE_RE)
        creature, child = found(GHOST_CREATURE_RE), found(GHOST_CHILD_RE)
        # "girl" or "boy" is a child unless an adult age is given ("a village girl of nineteen").
        if found(GHOST_YOUTH_RE):
            if not adult:
                child = True
            else:
                female = female or any(_describing(w, re.compile(r"\bgirls?\b", re.I)) for w in self.windows)
                male = male or any(_describing(w, re.compile(r"\bboys?\b", re.I)) for w in self.windows)
        if child:
            self.kind = "CHILD"
        elif creature and not female:
            self.kind = "CREATURE"
        elif female and not male:
            self.kind = "FEMALE"
        elif male and not female:
            self.kind = "MALE"
        elif female and male:
            self.kind = "AMBIGUOUS"
        return self.kind


class Sighting:
    """How visible one ghost is in one image, decided from the words of its own clauses."""

    def __init__(self, entity, vis="NONE", furious=False, conflict=False, basis="", evidence="", anchor="NONE"):
        self.entity, self.vis, self.furious, self.conflict = entity, vis, furious, conflict
        self.basis, self.evidence = basis, evidence
        self.face_shown = False       # the prompt explicitly shows the face (close-up or described face)
        # Visibility of the descriptive mentions only ("the stranger, a frail man ..."); a passing reference
        # such as "where the stranger stands" can show a ghost but never makes an image its anchor.
        self.anchor = anchor
        # V11.22: the prompt states both that the ghost is not in the image and that it is visible.
        self.diagnostic = ""

    @property
    def visible(self):
        return self.vis not in ("NONE", "HIDDEN")


FILENAME_MASK_RE = re.compile(
    "|".join(re.escape(name.rsplit(".", 1)[0]) + r"(?:\.(?:png|jpe?g))?" for name in REFERENCE_ASSETS.values()) +
    r"|\b(?:GHOST|POSTER)_[A-Z0-9_.()]+\b", re.I)


def _masked(text):
    """Registered filenames and registry keys blanked (same length), so 'WO_GALI_GHOST_02_...' is not a ghost."""
    return FILENAME_MASK_RE.sub(lambda m: " " * len(m[0]), text)


def _policy_sentence(ep, n, pos):
    """A sentence repeated in most prompts is a rule for the whole episode, not something shown in this image."""
    for a, b, s in ep.sentences[n]:
        if a <= pos < b:
            return len(ep.items) >= 4 and ep.sentence_df[" ".join(s.split())] >= 0.75 * len(ep.items)
    return False


def _segment_label(text, m):
    """A 'Ghost:' segment label. It shows the episode ghost in a thumbnail but describes no ghost by itself."""
    return bool(re.match(r"\s*:", text[m.end():m.end() + 3]) and
                re.search(r"(?:^|[.;!?|]\s*)$", text[max(0, m.start() - 4):m.start()]))


def _not_a_ghost(text, m):
    """'ghost story', 'ghost light', 'pale as a ghost' and similar phrases are not ghosts."""
    start = max(0, m.start() - 20)
    return any(x.start() <= m.start() - start < x.end() for x in NOT_A_GHOST_RE.finditer(text[start:m.end() + 40]))


def _ghost_window(text, m):
    """The noun phrase of one generic ghost mention: modifiers before it, its head noun and an appositive."""
    before = re.split(r"[,;:.()]", text[max(0, m.start() - 80):m.start()])[-1]
    words = re.findall(r"[\w'’-]+", before)[-3:] + [m[0]]
    after = text[m.end():m.end() + 260]
    head = re.match(r"\s*([\w'’-]+)", after)
    if head:
        words.append(head[1])
    # Five words, so an age after the noun stays in the window ("the ghost of a village girl of nineteen").
    of = re.match(r"\s+of\s+(?:the\s+|a\s+|an\s+|his\s+|her\s+|their\s+)?((?:[\w'’-]+\s+){0,4}[\w'’-]+)", after)
    if of:
        words += of[1].split()
    app = re.match(r"(?:\s+[\w'’-]+)?\s*,\s+(an?\s+[^.;:!?]{3,220})", after)
    if app:
        words += app[1].split()[:14]
    # "a ghost in a white sari", "a ghost with a long grey beard": attire names who the ghost is. A place
    # phrase ("in front of the little boy", "in the doorway") is not attire.
    attire = re.match(r"(?:\s+[\w'’-]+)?\s+(?:with|wearing|dressed in|clad in|draped in|in(?=\s+(?:a|an|her|his|its|the)"
                      r"\s+(?:[\w'’-]+\s+){0,3}?" + ATTIRE_WORDS + r"\b))\s+([^.;:!?,]{3,120})", after, re.I)
    if attire and not app:
        words += ["with"] + attire[1].split()[:12]
    return " ".join(words)


def analyze_ghosts(ep, cfg):
    """Episode ghost entities and which one, if any, is the approved WO GALI ghost."""
    outside = re.sub(r"`[^`]*`", " ", ep.text)
    ep.wo_gali_disabled = bool(WO_GALI_GHOST_LINE_RE.search(outside))
    entities: List[GhostEntity] = []
    used_alias = any(rx.search(_masked(p)) for p in ep.items.values() for rx in ep.alias_res)
    if used_alias:
        alias = GhostEntity("wo_gali", "the WO GALI ghost")
        alias.res = list(ep.alias_res)
        alias.kind, alias.approved = "ALIAS", not ep.wo_gali_disabled
        alias.reason = "named as the WO GALI ghost or by a configured alias"
        entities.append(alias)
    # "the ghost of the drowned commander" makes that character an episode ghost.
    for n in sorted(ep.items):
        for m in re.finditer(r"\bghost of (?P<x>the\s+(?:[\w'’-]+\s+){0,2}[\w'’-]+)", ep.items[n], re.I):
            for c in ep.characters.values():
                if c.pattern.match(m["x"]) and not c.main:
                    c.ghost = True
    by_char = {}
    for c in ep.characters.values():
        if c.ghost and used_alias and any(rx.search(c.label) for rx in ep.alias_res[1:]):
            continue                     # the alias entity above is this figure
        if c.ghost:
            e = GhostEntity(c.key, c.label, c)
            # Every handle word, in order, with adjectives allowed: "the frail ash-gray stranger" is the
            # stranger, while "the bride" is not "the red bride".
            words = c.key.split() if c.kind == "role" else []
            adj = r"(?:(?!(?:the|and|or|of|a|an|with|to|in|on|at|his|her|its)\b)[\w'’-]+\s+)"
            e.res = [re.compile(r"\b[Tt]he\s+" + adj + "{0,3}?" + (r"\s+" + adj + "{0,2}?").join(map(re.escape, words)) +
                                r"(?:['’]s)?(?![\w'’-])") if words else c.pattern]
            e.windows = list(c.descs) + [c.key]
            entities.append(e)
            by_char[c.key] = e
    generic_windows = []
    for n in sorted(ep.items):
        prompt = ep.items[n]
        for m in GENERIC_GHOST_RE.finditer(prompt):
            if _policy_sentence(ep, n, m.start()) or _not_a_ghost(prompt, m):
                continue
            if any(rx.search(prompt[max(0, m.start() - 40):m.end() + 40]) for rx in ep.alias_res):
                continue                                   # part of "WO GALI ghost" or an alias
            if _segment_label(prompt, m):
                # "Ghost: the red bride ..." names a known ghost; "Ghost: a faceless woman in a white sari ..."
                # describes the episode ghost in its own words.
                segment = prompt[m.end():].lstrip(" :")
                if not any(e.char.pattern.match(segment) for e in by_char.values()):
                    generic_windows.append(" ".join(re.split(r"[.;]", segment, maxsplit=1)[0].split()[:16]))
                continue
            lead = next((s[:m.start() - a] for a, b, s in ep.sentences[n] if a <= m.start() < b), "")
            owner = None
            for e in by_char.values():
                hits = list(e.char.pattern.finditer(lead))
                if hits and len(lead) - hits[-1].end() < 160:
                    owner = e                              # "the red bride, a tall emaciated female ghost ..."
            if owner is None:
                after = prompt[m.end():m.end() + 80]
                owner = next((e for e in by_char.values() if re.match(r"\s+of\s+", after) and
                              e.char.pattern.match(after.split(" of ", 1)[1].lstrip())), None)
            window = _ghost_window(prompt, m)
            if owner is not None:
                owner.windows.append(window)
            else:
                generic_windows.append(window)
    if generic_windows:
        alias = next((e for e in entities if e.key == "wo_gali"), None)
        chars = list(by_char.values())
        probe = GhostEntity("ghost", "the ghost")
        probe.windows = generic_windows
        probe.classify()
        target = None
        if alias is not None and not chars:
            target = alias
        elif len(chars) == 1:
            single = chars[0]
            single.classify()
            clash = {probe.kind, single.kind} == {"FEMALE", "MALE"}
            target = None if clash else single
        if target is None:
            probe.res = [GENERIC_GHOST_RE]
            probe.generic = True
            entities.append(probe)
        else:
            target.windows += generic_windows
            target.res.append(GENERIC_GHOST_RE)
            target.generic = True
    for e in entities:
        if e.key != "wo_gali":
            e.classify()
    if not ep.wo_gali_disabled and not any(e.approved for e in entities):
        female = [e for e in entities if e.kind == "FEMALE"]
        if female:
            first = min(female, key=lambda e: min([n for n in ep.items if _entity_named(ep, n, e)] or [999]))
            first.approved = True
            first.reason = "the episode ghost is described as a woman"
    for e in entities:
        if not e.approved:
            e.reason = ("WO GALI GHOST: NONE in the blueprint" if ep.wo_gali_disabled else
                        {"MALE": "described as a man", "CREATURE": "described as a creature or inhuman entity",
                         "CHILD": "described as a child", "AMBIGUOUS": "described with both female and male words",
                         "UNKNOWN": "no female description"}.get(e.kind, e.kind.lower()))
    ep.ghosts = entities
    ep.approved_ghost = next((e for e in entities if e.approved), None)
    return entities


# ── V11.21: what the viewer sees of a named ghost ──────────────────────────────────────────────────────────────
# A ghost can be named in a frame that does not show it: "is not in this shot", "is off-screen", "remains off
# camera", "must not appear", "is mentioned but never shown", "is heard but remains invisible", "Only the protagonist
# is visible", "No supernatural figure is present". Character awareness is no absence: in "Riya cannot see the ghost
# behind her", "unseen by Riya" or "invisible to her" the viewer still sees the ghost. A visible part keeps the ghost
# in the image: "is off-screen, but its reflection is visible in the mirror".
# The image itself, not a part of it or a physical frame: "this shot's foreground", "the frame of the door", "the door
# frame" or "the photo on the wall" are not the image.
_ABSENT_FRAME = r"(?:shot|frame|scene|image|picture|view|panel|composition|clip)"
_FRAME_END = r"\b(?!['’]s\b|\s+of\b)"
_FRAME_MOD = (r"(?:(?:same|final|opening|closing|wide|close|close-up|medium|current|main|whole|entire|actual|single|"
              r"establishing)\s+)?")
_ABSENT_COPULA = (r"(?:is|are|was|were|stays|stay|remains|remain|keeps|keep|will\s+be|must\s+be|should\s+be|"
                  r"has\s+to\s+be|needs\s+to\s+be|is\s+kept)")
_ABSENT_ADVERB = r"(?:(?:still|completely|entirely|fully|just|always|also|itself|herself|himself|again|safely|yet)\s+)"
# V11.22: places a ghost can leave ("has left the room") and channels that only tell of her ("mentioned only in
# dialogue").
_ABSENT_PLACE = (r"(?:room|rooms|house|home|corridor|hall|hallway|ward|flat|apartment|building|platform|station|train|"
                 r"coach|compartment|carriage|car|bus|frame|scene|shot|image|place|area|kitchen|bedroom|bathroom|attic|"
                 r"cellar|basement|stairwell|staircase|street|lane|road|village|temple|church|courtyard|garden|office|"
                 r"classroom|hostel|dormitory|shop|store|doorway|balcony|terrace|roof|well|forest|field|tunnel|bridge)")
_NARRATION = (r"(?:dialogue|dialog|dialogues|conversation|conversations|narration|narrative|voice-?over|voiceover|"
              r"caption|captions|subtitles?|story|stories|tale|tales|text|letter|letters|note|notes|diary|call|"
              r"phone\s+call|message|messages|whispers?|rumou?rs?|gossip|legend|legends|news|radio|song|songs|words|"
              r"line|lines|thoughts?|memory|memories|flashback|description|script|lyrics)")
_ABSENT_NOT = (rf"(?:(?:{_ABSENT_COPULA}\s+{_ABSENT_ADVERB}{{0,2}})?(?:not|never|nowhere|no\s+longer)|"
               r"(?:isn['’]t|aren['’]t|wasn['’]t|weren['’]t))\s+")
# "by Riya", "to her": somebody in the story does not see it; "to the camera" or "from view" is the viewer.
_VIEWER = r"(?:(?:the\s+)?(?:camera|viewers?|audience|lens|view|sight|readers?)|us|you|anyone\s+watching)"
_FOR_VIEWER = rf"(?!\s+(?:by|to|from|for)\s+(?!{_VIEWER}\b))"
# "as a monster", "as human; ...", "as smoke or mist." describe how she looks; "as Riya opens the door" or "as the
# door swings open" is a time clause.
_NOT_A_VERB = r"(?![a-z]+(?<![su'’])s\b)"
_AS_LOOK = (rf"(?:(?:a|an)\s+(?:{_NOT_A_VERB}[\w'’-]+\s+){{0,3}}?{_NOT_A_VERB}[\w'’-]+\s*(?:[;,.:!?]|$|\b(?:but|and|"
            r"with|in|on|at|of|like|standing|sitting|walking|floating|wearing|whose|who|that|which)\b)|"
            r"(?!(?:before|always|usual|usually|expected|planned|promised|ever|yet|now|then|well|such|soon|long)\b)"
            r"(?:[\w-]+['’]s\s+)?[\w-]+(?:\s+(?:or|and)\s+[\w-]+)?\s*(?:[;,.:!?]|$|\bbut\b))")
# After "not shown / never depicted / not visible": the end of the clause, a frame or viewer phrase, or a conjunction.
# "is not depicted as a monster", "is never shown smiling" or "is not visible in the mirror" say how or where she
# appears instead.
_ABSENT_TAIL = (r"(?=\s*(?:$|[.;:,!?)\]—–]|-\s)|\s+(?:here|now|yet|at\s+all|anywhere|directly|either|in\s+full|"
                rf"in\s+(?:the\s+|this\s+|that\s+|any\s+)?{_FRAME_MOD}{_ABSENT_FRAME}{_FRAME_END}|on[\s-]?screen\b|"
                rf"in\s+view\b|to\s+{_VIEWER}\b|(?:but|and|yet|only|though|although|while|until|when|or)\b|"
                rf"as\s+(?!{_AS_LOOK})))")
# "laughing off-screen", "whispers from off-screen", "waits off-screen": sound and waiting verbs. An entry verb
# ("emerges / lunges / reaches in from off-screen") or "half off-screen" brings her (or a part of her) into the frame.
_OFFSCREEN_VERB = (r"(?:(?:whisper|laugh|call|hum|sing|scream|speak|talk|wait|lurk|linger|hover|watch|moan|wail|"
                   r"giggl|knock|cough|murmur|mutter|mumbl|hiss|growl|shriek|screech|chant|echo|sob|breath|howl|groan|"
                   r"sigh|weep|cackl|whimper|rasp|croak|gasp|chuckl|snicker|shout|yell|whistl|pray|stand|sit|remain|"
                   r"stay)(?:s|es|e|ed|d|ing|ming|ting)?|cr(?:y|ies|ied|ying)|hid(?:es?|ing|den)?|sang|spoke|wept)\s+"
                   r"(?:(?:his|her|their|my|your|its|the|a|an)\s+(?:[\w'’-]+\s+){1,2}?)?"
                   r"(?:(?:softly|quietly|faintly|loudly|again|still|somewhere|out|just|right|silently|nearby)\s+)?")
# V11.22: where she is while only heard: not in the frame ("walks across the floor above", "from the other side of the
# door"); not "floats above the bed".
_OFFSTAGE = (r"(?:(?:floor|room|ceiling|attic|flat|apartment|storey|story)\s+(?:above|below)|from\s+(?:above|below|"
             r"upstairs|downstairs|outside|next\s+door)|upstairs|downstairs|next\s+door|(?:from|on)\s+the\s+other\s+"
             r"side|behind\s+the\s+(?:locked\s+|closed\s+)?(?:wall|walls|door|curtain|partition)|in\s+the\s+(?:next|"
             r"other|adjoining)\s+room|beyond\s+the\s+(?:door|wall)|through\s+the\s+(?:wall|walls|ceiling|floor))")
GHOST_ABSENT_AFTER_RE = re.compile(
    r"^\W{0,3}(?:(?:who|which|that)\s+(?=(?:is|are|remains|remain|stays|stay|keeps|must|should|does|will|never|"
    r"isn['’]t|aren['’]t|doesn['’]t|won['’]t|cannot|can['’]t)\b))?"
    r"(?:(?:however|though|here|for\s+now|this\s+time),?\s+)?(?:"
    rf"{_ABSENT_NOT}{_ABSENT_ADVERB}{{0,2}}(?:in|inside|within|on)\s+(?:the\s+|this\s+|that\s+|any\s+)?{_FRAME_MOD}"
    rf"{_ABSENT_FRAME}{_FRAME_END}|"
    rf"{_ABSENT_NOT}{_ABSENT_ADVERB}{{0,2}}(?:shown|depicted|drawn|rendered|pictured|included|on[\s-]?screen|in\s+view|"
    rf"present|visible|seen)\b{_FOR_VIEWER}{_ABSENT_TAIL}|"
    rf"(?:{_ABSENT_COPULA}\s+{_ABSENT_ADVERB}{{0,2}})?(?:out[\s-]+of[\s-]+(?:the[\s-]+|this[\s-]+)?"
    r"(?:frame|shot|view|picture|image)|off[\s-]?(?:screen|camera|frame)|outside\s+(?:the\s+|this\s+)?(?:frame|shot))"
    rf"{_FRAME_END}|"
    rf"{_OFFSCREEN_VERB}(?:from\s+)?(?:off[\s-]?(?:screen|camera)|out[\s-]+of[\s-]+(?:the[\s-]+)?(?:frame|shot|view))"
    rf"{_FRAME_END}|"
    r"(?:must|should|does|did|will|may|can|is\s+to)\s*(?:not|n['’]t)\s+(?:appear|show\s+up|be\s+(?:shown|seen|visible|"
    rf"depicted|drawn|rendered|pictured|present|included|in\s+(?:the\s+|this\s+)?{_ABSENT_FRAME}))\b{_FOR_VIEWER}|"
    r"(?:is|are)\s+not\s+to\s+be\s+(?:shown|seen|visible|depicted|drawn|rendered|pictured|present|included)\b"
    rf"{_FOR_VIEWER}|"
    rf"(?:doesn['’]t|don['’]t|mustn['’]t|shouldn['’]t|won['’]t|didn['’]t|never)\s+(?:appears?|shows?\s+up|"
    rf"enters?\s+(?:the\s+)?{_ABSENT_FRAME})\b|"
    rf"{_ABSENT_COPULA}\s+{_ABSENT_ADVERB}{{0,2}}(?:absent\b(?!-)|(?:invisible|unseen)\b{_FOR_VIEWER})|"
    r"(?:(?:is|are)\s+)?(?:only\s+)?(?:mentioned|heard|felt|sensed|implied|talked\s+about|referred\s+to)\b,?\s*"
    r"(?:(?:but|and|yet)\s+)?(?:(?:is|it|she|he|they|remains|stays)\s+){0,2}(?:(?:never|not)\s+(?:seen|shown|visible|"
    r"depicted|on[\s-]?screen)|invisible|unseen|off[\s-]?screen|out\s+of\s+(?:frame|sight|view))\b|"
    # V11.22: not yet in the image ("has not appeared yet", "is yet to appear", "will appear only later")
    r"(?:has|have|had)\s+(?:not|n['’]t)\s+(?:yet\s+)?(?:appeared|arrived|entered|come\s+in|shown\s+up|"
    r"materiali[sz]ed)\b"
    r"(?!\s+(?:in|on|at)\s+(?:the\s+|a\s+)?(?:mirror|photo|photograph|picture|window|glass|painting)s?\b)|"
    r"(?:is|are|has|have)\s+yet\s+to\s+(?:appear|arrive|enter|show\s+up|be\s+(?:seen|shown|visible)|materiali[sz]e)\b|"
    r"(?:will|is\s+going\s+to)\s+(?:only\s+)?(?:appear|arrive|enter|show\s+up)\s+(?:only\s+)?(?:later|"
    r"in\s+(?:a\s+)?later\s+"
    r"(?:shot|frame|scene|image)|in\s+the\s+next\s+(?:shot|frame|scene|image))\b|"
    r"(?:is|are)\s+about\s+to\s+(?:appear|enter|arrive|show\s+up)\b|"
    # V11.22: completely hidden by something ("is completely obscured by the wall")
    rf"{_ABSENT_COPULA}\s+(?:(?:still|now|again|always)\s+)?(?:completely|fully|entirely|totally|"
    rf"wholly)\s+(?:(?:obscured|"
    r"hidden|concealed|blocked|masked)(?=\s*(?:$|[.;:,!?)])|\s+(?:by|behind|beneath|under|inside|from\s+(?:view|"
    r"sight))\b)|"
    r"swallowed\s+by\s+(?:the\s+)?(?:darkness|dark|shadows?|fog|mist|smoke|night|blackness)\b|out\s+of\s+(?:sight|"
    r"view)\b)|"
    # V11.22: gone from the place shown ("has left the room", "has gone.")
    r"(?:has|have|had)\s+(?:already\s+|just\s+|long\s+|now\s+)?(?:(?:left|exited|fled|departed\s+from)\s+(?:the|this|"
    r"her|"
    rf"his|its|(?-i:[A-Z][a-z]+)['’]s)\s+(?:[\w'’-]+\s+){{0,2}}?{_ABSENT_PLACE}\b|(?:left|gone|departed|fled|"
    rf"withdrawn|retreated)"
    r"(?=\s*(?:$|[.;:,!?)])|\s+(?:now|already|again|for\s+good|and|but)\b))|"
    # V11.22: only told of ("is mentioned only in dialogue", "is described in the letter")
    r"(?:is|are|was|were)\s+(?:(?:only|just|merely|solely)\s+(?:mentioned|referenced|referred\s+to|talked\s+about|"
    r"spoken\s+"
    r"(?:of|about)|discussed|named|described)|(?:mentioned|referenced|referred\s+to|talked\s+about|spoken\s+(?:of|"
    r"about)|"
    r"discussed|named|described)\s+(?:only|just|merely|solely))\s+(?:in|through|by|via|during|within)\s+(?:the\s+|a\s+|"
    r"an\s+|"
    rf"his\s+|her\s+|their\s+|its\s+)?(?:[\w-]+\s+){{0,2}}?{_NARRATION}\b|"
    # V11.22: somewhere else ("waits elsewhere in the hostel", "is in another room")
    r"(?:(?:is|are|stays?|remains?|waits?|lurks?|hides?|lingers?)\s+)?(?:still\s+|"
    r"now\s+)?(?:elsewhere|somewhere\s+else|"
    r"in\s+(?:another|a\s+different|the\s+next)\s+(?:room|part\s+of\s+the\s+(?:house|hostel|building)|building|house|"
    r"carriage|coach|compartment|ward))\b|"
    # V11.22: only heard ("is only heard", "can only be heard", "is heard moaning in the next room")
    r"(?:is|are)\s+(?:only\s+|just\s+|merely\s+)?heard\b"
    r"(?![^.]{0,160}?(?:\b(?:then|suddenly|before|until|and)|;)\s*,?\s*(?:(?:then|soon|now|finally|suddenly|at\s+once|"
    r"a\s+moment\s+later|moments?\s+later|seconds?\s+later|minutes?\s+later)\s*,?\s+)*she\s+(?:steps?|appears?|"
    r"emerges?|bursts?|lunges?|comes?|enters?|rushes?|leaps?|jumps?|crawls?|stands?)\b)"
    rf"(?:(?=[^.;,]{{0,80}}\b{_OFFSTAGE}\b)|"
    r"(?![^.;]{0,90}\b(?:she\s+(?:\w+\s+)?(?:stands?|steps?|appears?|"
    r"emerges?|lunges?|floats?|drifts?|glides?|crawls?|looms?|leans?|walks?)|her\s+(?:[\w'’-]+\s+){0,2}?(?:face|hands?|"
    r"fingers?|eyes?|body|figure|shadow|reflection|silhouette)\s+(?:\w+\s+)?(?:is\s+|are\s+)?(?:visible|appears?|"
    r"emerges?|looms?|shows?)|seen|visible|shown|appears?|"
    r"appearing|steps?|stands?|standing|emerges?|enters?|lunges?|drifts?|floats?|glides?|walks?|crawls?|moves?|"
    r"approaches?|rushes?|leans?|reaches?|looms?|hovers?)\b))|"
    r"(?:can|could)\s+only\s+be\s+(?:heard|felt|sensed|smelled|smelt)\b|"
    r"(?:is|are)\s+(?:only|just|merely|nothing\s+but)\s+(?:a|an)\s+(?:voice|sound|whisper|presence|feeling|rumou?r|"
    r"story|"
    r"legend|memory|thought|name)\b"
    r")", re.I)
# V11.22: told of in a dialogue or a story without "only" ("is mentioned in the dialogue"): this mention shows nothing.
TOLD_OF_RE = re.compile(
    r"^\W{0,3}(?:is|are|was|were)\s+(?:mentioned|referenced|referred\s+to|talked\s+about|"
    r"spoken\s+(?:of|about)|discussed|"
    r"described|recalled|remembered|written\s+about|pictured)\s+(?:in|through|by|via|during|"
    r"within)\s+(?:the\s+|a\s+|an\s+|"
    rf"his\s+|her\s+|their\s+|its\s+)?(?:[\w-]+\s+){{0,2}}?{_NARRATION}\b", re.I)
# V11.22: the ghost named only as the source of a sound, a story or a memory ("Only the sound of the ghost is
# heard", "the protagonist talks about the ghost"): no sighting of its own.
NONVISUAL_LEAD_RE = re.compile(
    r"\b(?:sound|sounds|noise|noises|voice|voices|whisper|whispers|whispering|laughter|laugh|laughing|giggle|giggling|"
    r"cackle|cackling|scream|screams|screaming|shriek|shrieks|cry|cries|crying|wail|wails|wailing|moan|moans|moaning|"
    r"groan|groans|song|songs|singing|humming|hum|lullaby|footsteps?|footfalls?|breath|breathing|scent|smell|stench|"
    r"perfume|presence|echo|echoes|call|calls|knock|knocks|knocking|name|story|stories|legend|legends|tale|tales|"
    r"sob|sobs|sobbing|weeping|howl|howls|howling|sigh|sighs|sighing|murmur|murmurs|murmuring|hiss|hissing|chant|"
    r"chants|chanting|melody|tune|music|whimper|whimpers|whimpering|shrieking|groaning|gasp|gasps|gasping|"
    r"warnings|articles?|reports?|books?|poems?|accounts?|descriptions?|gossip|"
    r"rumou?rs?|memory|memories|thought|thoughts|warning|curse|mention)\s+(?:of|about|regarding|concerning)\s+"
    r"(?:the\s+|a\s+|an\s+|that\s+|this\s+)?$|"
    r"\b(?:mentions?|mentioned|mentioning|talks?\s+about|talked\s+about|talking\s+about|speaks?\s+(?:of|about)|"
    r"spoke\s+(?:of|about)|speaking\s+(?:of|about)|asks?\s+about|asked\s+about|hears?\s+(?:about|of|stories\s+about)|"
    r"heard\s+(?:about|of)|reads?\s+about|tells?\s+(?:\w+\s+){0,2}?(?:about|of)|told\s+(?:\w+\s+){0,2}?(?:about|of)|"
    r"warns?\s+(?:\w+\s+){0,2}?(?:about|of)|warned\s+(?:\w+\s+){0,2}?(?:about|of)|stories\s+(?:about|of)|"
    r"rumou?rs?\s+(?:about|of)|news\s+(?:about|of)|jokes?\s+about|thinks?\s+about|wonders?\s+about|"
    r"dreams?\s+(?:about|of))\s+(?:the\s+|a\s+|an\s+|that\s+|this\s+)?$|"
    # V11.23: "We only hear the ghost whispering", "you can only hear the ghost": heard, not seen
    r"\b(?:we|you|they|he|she|the\s+(?:viewer|audience|protagonist|narrator))\s+(?:can\s+|could\s+)?(?:only|just|"
    r"merely)\s+(?:hear|hears|heard)\s+(?:the\s+|a\s+|an\s+)?$", re.I)
# V11.22: "waits by the window", "waits for him in the doorway"; not "waits outside" or "waits in the next room".
_WAITS_HERE = (r"wait(?:s|ing)?\s+(?:for\s+(?:him|her|them|us|me|(?:the|his|her)\s+[\w-]+|[A-Z][a-z]+)\s+)?"
               r"(?!outside\b|elsewhere\b|(?:in|inside)\s+(?:the\s+|an?\s+)?(?:next|another|other|"
               r"adjoining)\b)(?:right\s+|silently\s+|quietly\s+|motionless\s+)?(?:behind|beside|"
               r"next\s+to|by|near|at|in|"
               r"on|under|beneath|inside|against|among|across)\b")
# V11.22: "she is in the room", "she is right here": placed in the frame.
_IN_THE_ROOM = (r"(?:is\s+)?(?:right\s+|still\s+|now\s+)?(?:here\b|in\s+(?:the|this)\s+(?:same\s+)?(?:room|frame|shot|"
                r"scene)\b|in\s+the\s+doorway\b)(?=\s*(?:[,;.:!?]|$)|\s+with\s+(?:him|her|them|the\s+protagonist)\b|"
                r"\s+(?:right\s+)?(?:behind|beside|next\s+to|close\s+to)\s+(?:him|her|them|the\s+protagonist|"
                r"(?-i:[A-Z][a-z]+)(?!['’]s))\b)")
# V11.22: she (or a part of her) does something that shows her in a later clause of the same sentence: "... as she
# lunges at him", "; her furious face looms inches from his", "where her pale figure stands", "; her bare grey feet
# appear under the door". Only these verbs: a sound ("as she wails", "she whispers") or a knock shows nothing.
_SHOWN_ACTION = (r"(?:stand|sit|float|hover|lunge|crawl|loom|lean|crouch|step|glide|drift|rise|peer|stare|kneel|attack|"
                 r"clutch|reach|grab|grip|rest|touch|press|appear|emerge|glow|hang|dangle|curl|wrap|claw|seize|drag|"
                 r"pull|push|strangle|choke|bite|scratch|slide|creep|watch|lurk|tower|stretch|walk|run|rush|charge|"
                 r"approach|enter|climb|jump|leap|turn|twist|block|hold|lift|raise|stroke|brush|look|gaze|glare|"
                 r"smile|grin|bend|sway|swing|fall|spread|move|flicker|slip|pass|cross|shift)")
_SHOWN_ACTION_ING = (r"(?:standing|sitting|floating|hovering|lunging|crawling|looming|leaning|crouching|kneeling|"
                     r"lurking|watching|reaching|creeping|gliding|drifting|walking|running|rushing|staring|peering|"
                     r"towering|climbing|approaching|grabbing|clutching|pressing|stepping|emerging|appearing)")
# V11.22: "she is right behind him", "she is in the doorway": placed in the frame.
_IS_PLACED = (r"is\s+(?:right\s+|still\s+|now\s+|already\s+|standing\s+)?(?:behind|beside|next\s+to|in\s+front\s+of|"
              r"at\s+the\s+(?:door|window|foot)|in\s+the\s+(?:doorway|corner))\b")
SHE_ACTS_RE = re.compile(
    r"(?:[;,:]|\b(?:as|while|when|and|then|before|after|until|but|yet|where|that))\s+(?:(?:at\s+once|suddenly|now|then|"
    r"instantly|immediately|already|still|slowly|silently)\s*,?\s+)?(?:she\s+(?:now\s+|still\s+|"
    rf"suddenly\s+|slowly\s+|silently\s+)?(?:{_WAITS_HERE}|{_SHOWN_ACTION}(?:s|es)|{_IS_PLACED}|"
    rf"is\s+(?:now\s+|still\s+)?{_SHOWN_ACTION_ING})|"
    r"her\s+(?:[\w'’-]+\s+){0,2}?(?:face|hands?|"
    r"fingers?|eyes?|body|figure|arms?|feet|hair|shadow|reflection|silhouette)\s+(?:now\s+|still\s+|suddenly\s+|"
    rf"slowly\s+|silently\s+)?(?:{_SHOWN_ACTION}(?:s|es)?|(?:is|are)\s+(?:clearly\s+)?visible))\b", re.I)
# V11.22: where she moves while only heard: not in the frame ("walks across the floor above", "from the other side").
OFFSTAGE_RE = re.compile(rf"\b{_OFFSTAGE}\b", re.I)
# An entrance from an offstage place shows her ("emerges through the wall", "lunges at him from behind the door",
# "walks in from the other side", "creeps out from behind the curtain", "her pale hand pushes through the wall");
# anything else there does not ("walks across the floor above", "she is behind the locked door", "she sits in the room
# next door").
_ENTRANCE_RE = re.compile(
    r"\b(?:appears?|emerges?|enters?|lunges?|materiali[sz]es?|bursts?|(?:steps?|walks?|comes?|creeps?|crawls?|runs?|"
    r"rushes?|leaps?|jumps?|glides?|floats?|drifts?|reaches?|slides?|bursts?|push(?:es)?|pokes?|breaks?|seeps?|"
    r"slips?|claws?)\s+(?:in|out|into|through|inside|toward|towards|at|forward)|crosses\s+the\s+threshold)\b", re.I)
# Movement that keeps her where she is ("walks across the floor above", "approaches the door from the other side"); an
# entrance ("emerges through the wall", "lunges at him from behind the door") shows her.
_STAYING_MOVE_RE = re.compile(r"\b(?:walk|walks|walking|move|moves|moving|approach|approaches|approaching|pace|paces|"
                              r"pacing|wander|wanders|wandering|roam|roams|roaming|pass|passes|passing|cross|crosses|"
                              r"crossing|climb|climbs|climbing|run|runs|running|creep|creeps|creeping)\b", re.I)
# Actions only the ghost does in these stories ("rises from the well", "her bare grey feet appear under the door").
_GHOSTLY_ACTION_RE = re.compile(r"\b(?:float|hover|glide|drift|loom|emerge|appear|crawl|lunge|rise|materiali[sz]e)",
                                re.I)
# V11.22: a ghost that is in the frame by her own action or position (an empty room does not hide her then).
PRESENCE_RE = re.compile(
    r"\b(?:stands?|standing|sits?|sitting|floats?|floating|hovers?|hovering|lunges?|lunging|crawls?|crawling|"
    r"watch(?:es|ing)|leans?|leaning|appears?|appearing|emerges?|emerging|reach(?:es|ing)|grabs?|grabbing|looms?|"
    r"looming|crouch(?:es|ing)|steps?|stepping|glides?|gliding|drifts?|drifting|rises?|rising|peers?|peering|"
    rf"stares?|staring|kneels?|kneeling|attacks?|attacking|clutch(?:es|ing)|lurks?|lurking|{_WAITS_HERE}|"
    rf"{_IS_PLACED})\b",
    re.I)
# V11.23 (Requirement 19; review rounds 2-5): the possessive phrase decides ("the ghost's ... <evidence noun>").
# - Only modifiers before the noun ("long, crooked", "eerie", "fresh", "wet", "bloody", "muddy foot-prints"): her
#   shadow, silhouette or outline (SHADOW) or a trace of her (no sighting).
# - A part of her body, her figure, face, smile, gaze or a garment there shows that part ("the ghost's figure stands in
#   shadow", "the ghost's finger traces a symbol", "the ghost's feet leave wet prints"), except prints of a part
#   ("the ghost's bloody thumb prints", "muddy sole prints"): a trace.
# - Anything else that reaches an evidence noun ("long and thin shadow", "reflection and shadow", "presence casts
#   shadows", "traces a line"): unclear, BLOCK_FOR_REVIEW. A compound ("shadow-black eyes") or a longer word
#   ("shadowy") is no evidence noun.
_BODY_OR_BELONGING = (
    r"face|faces|head|eyes?|eyelids?|eyebrows?|lashes|pupils?|mouth|lips?|teeth|fangs?|tongue|jaws?|nose|cheeks?|chin|"
    r"forehead|brows?|temples?|ears?|skin|hair|neck|throat|shoulders?|arms?|forearms?|elbows?|wrists?|hands?|fists?|"
    r"palms?|fingers?|fingertips?|fingernails?|thumbs?|nails?|claws?|talons?|knuckles?|chest|back|body|bodies|torso|"
    r"belly|waist|hips?|thighs?|legs?|knees?|calf|calves|ankles?|feet|foot|soles?|heels?|toes?|figure|form|frame|"
    r"limbs?|bones?|spine|ribs?|veins?|blood|gaze|glare|stare|smile|grin|expression|reflection|visage|features|"
    r"apparition|braids?|plaits?|tresses|locks|shroud|cloak|rags|kurta|kurti|lehenga|ghagra|choli|blouse|salwar|"
    r"petticoat|odhni|dupatta|chunni|"
    r"chunari|sari|saree|veil|ghunghat|ghoonghat|shawl|scarf|stole|pallu|dress|gown|robe|garments?|clothes|clothing|"
    r"sleeves?|hem|bangles?|anklets?|payal|jewel\w*|necklace|earrings?")
BODY_WORD_RE = re.compile(rf"(?:{_BODY_OR_BELONGING})", re.I)
_NOT_A_MODIFIER = (
    r"(?:the|a|an|this|that|these|those|of|in|on|at|into|onto|across|through|over|under|behind|beside|by|from|to|"
    r"toward|towards|with|without|within|against|along|around|near|above|below|beneath|upon|and|or|but|as|while|when|"
    r"where|who|which|is|are|was|were|be|been|being|has|have|had|her|his|its|their|she|he|it|they|cast|casts|leave|"
    rf"leaves|make|makes|throw|throws|forms|creates?|becomes?|lies|burns|drips|{_SHOWN_ACTION}(?:s|es))")
_EVIDENCE_NOUN = (r"(?P<what>shadows?|silhouettes?|outlines?|foot[\s-]?prints?|hand[\s-]?prints?|palm[\s-]?prints?|"
                  r"finger[\s-]?prints?|prints?|traces?)(?![\w'’-])")
# The possessive phrase up to the first evidence noun (at most eight words, within its clause).
GHOST_EVIDENCE_NEAR_RE = re.compile(rf"^(?:['’]s)?\s+(?P<words>(?:[^\s.;:!?]+\s+){{0,10}}?){_EVIDENCE_NOUN}", re.I)
PLACE_WORDS_RE = re.compile(r"\b(?:the|a|an|of|in|into|on|onto|at|from|through|across|under|behind|beneath|within|"
                            r"among|toward|towards|over|by|with)\b", re.I)
FIGURE_IS_SHADOW_RE = re.compile(
    r"^(?:['’]s)?\s+(?:[\w'’-]+\s+){0,2}?(?:figure|form|body|shape|presence)\s+(?:is|appears|remains|becomes|stays)\s+"
    r"(?:only|just|nothing\s+but|no\s+more\s+than|merely|little\s+more\s+than)\s+(?:a|an)\s+(?:[\w'’-]+\s+){0,2}?"
    r"(?P<what>shadow|silhouette|outline)\b(?!\s+of\b)", re.I)
# After "<part> prints" a trace is certain only before one of these ("the ghost's bloody thumb prints smear ...").
PRINTS_THEN_RE = re.compile(r"\s*(?:[,.;:!?]|$|(?:smear|smears|cover|covers|lead|leads|mark|marks|stain|stains|line|"
                            r"lines|dot|dots|glisten|glistens|show|shows|appear|appears|remain|remains|run|runs|trail|"
                            r"trails|are|is|on|across|along|in|over|near|beside|by|under|beneath|around|up|down)\b)",
                            re.I)
# An evidence word followed by its object is a verb ("traces a line", "shadows Ravi's face").
EVIDENCE_AS_VERB_RE = re.compile(r"\s+(?:(?i:a|an|the|his|her|their|its|my|your|our|him|them|it|this|that|these|those|"
                                 r"every|each)\b|[A-Z][a-z]+\b)")
# "the shadow of the ghost", "a wet handprint of the ghost", "faint traces of the ghost", "the shadow cast by the
# ghost"; "a trace of the ghost's face / figure" is her, faintly seen (not "... muddy feet face the door", "... body
# heat").
GHOST_EVIDENCE_BEFORE_RE = re.compile(
    r"\b(?P<what>shadows?|silhouettes?|outlines?|foot[\s-]?prints?|hand[\s-]?prints?|palm[\s-]?prints?|"
    r"finger[\s-]?prints?|prints?|traces?)\s+(?:of|(?:(?<=prints\s)|(?<=print\s)|(?<=traces\s)|(?<=trace\s))from|"
    r"belonging\s+to|(?:cast|left|made|thrown)(?:\s+behind)?\s+by|"
    r"of\s+(?:a|an|the)\s+(?:[\w'’-]+\s+)?(?:woman|girl|lady|bride|widow|figure|person)\s*,)\s+"
    r"(?:the\s+|a\s+|an\s+)?$", re.I)
GHOST_EVIDENCE_APPOSITIVE_RE = re.compile(
    r"\b(?P<what>shadows?|silhouettes?|outlines?|foot[\s-]?prints?|hand[\s-]?prints?|palm[\s-]?prints?|"
    r"finger[\s-]?prints?|prints?|traces?)\s*[,(—–-]\s*(?:the\s+|a\s+|an\s+)?$", re.I)
_FACE_OR_FIGURE = r"face|figure|body|form|eyes?|visage|features|lips|mouth|smile|gaze|apparition"
TRACE_OF_HER_RE = re.compile(
    rf"^(?:['’]s)?\s+(?:(?!(?:{_BODY_OR_BELONGING})(?![\w'’-]))[\w'’-]+\s+|(?:{_FACE_OR_FIGURE})\s+(?:and\s+)?){{0,3}}?"
    rf"(?:face|figure|body|form|eyes?|visage|features|apparition)(?![\w'’-])"
    r"(?!\s+(?:a|an|the|heat|warmth|odou?r|smell|scent|temperature|print|prints|marks?|paint|powder|makeup|cream|"
    r"mask|fluids?|sweat|stains?|dust|ash|imprint)\b)(?!\s*[,(—–-]\s*(?:a|an|the|two|three|some|few)\s+"
    r"(?:(?!(?:glowing|burning|shining|blazing|gleaming|staring|blinking|living)\b)[\w'’-]+\s+){0,2}?"
    r"(?:outlines?|shadows?|silhouettes?|prints?|stains?|marks?|imprints?|shapes?|smudges?|"
    r"streaks?|smears?|spots?|blotch(?:es)?|drops?)\b)", re.I)
# Pronouns after her shadow, silhouette, outline or a trace of her (review rounds 2-5). Every 'she' (also "she's",
# "she herself") counts except a plain statement that she is not visible or a sound with nothing after it ("while she
# screams", "she screams somewhere in the house"); every 'her' counts except her shadow, silhouette, outline or prints.
_SOUND_VERB = (r"(?:scream|shriek|wail|whisper|laugh|giggle|cackle|cr(?:y|ie)|sob|moan|groan|hum|sing|call|speak|say|"
               r"mutter|murmur|sigh|howl|hiss|chant|weep|croon|keen|whimper)")
SHE_CLAUSE_RE = re.compile(
    r"\bshe(?:['’](?:s|ll|d))?\b(?:\s+herself\b)?\s*,?\s+(?:(?:[a-z]+ly|now|still|then|again|just|already|once\s+more)"
    r"\s*,?\s+){0,3}(?P<verb>[a-z][\w'’-]*)", re.I)
SHE_NOT_VISIBLE_RE = re.compile(
    r"(?:\bshe(?:['’]s)?\s+(?:is\s+|stays\s+|remains\s+)?(?:not|never|nowhere)\s+(?:to\s+be\s+)?(?:visible|seen|shown|"
    r"in\s+(?:the|this)\s+(?:frame|shot|image|picture))\b|\bshe\s+cannot\s+be\s+seen\b|\bshe\s+(?:is|stays|remains)\s+"
    r"(?:invisible|unseen|off[\s-]?(?:screen|camera|frame)|out\s+of\s+(?:frame|sight|view))\b)"
    r"(?!\s+(?:to|by|from)\s+(?!(?:the\s+)?(?:camera|viewer|audience)\b))", re.I)
SOUND_ONLY_AFTER_RE = re.compile(r"\s*(?:[.!?]?\s*$|(?:somewhere|(?:from\s+)?(?:far\s+)?(?:away|outside|elsewhere|"
                                 r"upstairs|downstairs))\b[^,;:]*$)", re.I)
HER_WORD_RE = re.compile(
    r"\bhers?\b(?!\s+(?:own\s+)?(?:shadows?|silhouettes?|outlines?|foot[\s-]?prints?|hand[\s-]?prints?|prints?)"
    r"(?![\w'’-]))", re.I)
SHE_WORD_RE = re.compile(r"\bshe(?:['’](?:s|ll|d))?\b", re.I)
CONTRAST_AFTER_RE = re.compile(r"\b(?:but|yet|though|although|however|instead|while|still|only|except|save)\b", re.I)
# UP: after her shadow or trace, a part of a body nobody owns at the head of a clause ("A grey hand reaches out", "Inside,
# two glowing amber eyes stare", "Long black hair hangs from the ceiling", "A face presses against the window").
LOOSE_PART_RE = re.compile(
    r"(?:^|[.;:!?]\s+|,\s+|\b(?:and|while|as|then|inside|outside|behind|above|below|beneath|under|suddenly)\s*,?\s+)"
    r"(?:(?:a|an|one|two|some|the)\s+)?(?P<lead>(?:[\w'’-]+\s+){0,3}?)(?P<part>hands?|fingers?|arms?|faces?|eyes|hair|"
    r"feet|foot|figure|head|legs?|claws?|nails)\b", re.I)
# Something nobody names that may be her ("Something with long black hair crouches", "a dark figure stands").
SOMETHING_RE = re.compile(r"\b(?:something|someone|somebody|(?:a|an|one|the|two|three|several|some)\s+"
                          r"(?:[\w'’-]+\s+){0,2}?(?:figures?|shapes?|forms?|presences?|apparitions?|entit(?:y|ies)|"
                          r"spirits?|creatures?|things?))\b(?![\w'’-])", re.I)
# 'her' not followed by a plain noun phrase: an object ("sees her standing", "turns to face her", "off her").
OBJECT_HER_AFTER_RE = re.compile(
    r"\s*(?:[,.;:!?)]|$)|\s+(?:[a-z]+ing\b|by|from|with|to|into|toward|towards|as|while|and|or|in|on|at|up|down|back|"
    r"away|close|tight|tightly|again|off|out|over|under|against|onto|across|through|behind|before|for|so|too|there|here|"
    r"now|is|was|who|that|which|than)\b", re.I)
# Humans do not do this: the 'she' is the ghost (or unclear), never the woman named before it.
GHOSTLY_PLACE_RE = re.compile(
    r"\b(?:upside[\s-]down|(?:from|on|across|along)\s+the\s+ceiling|through\s+the\s+(?:wall|door|floor|mirror|glass)|"
    r"in\s+mid[\s-]?air|levitat\w*|without\s+touching\s+the\s+(?:floor|ground)|reversed\s+feet|feet\s+(?:turned|"
    r"pointing)\s+backwards?|backward[\s-]facing\s+feet)\b", re.I)
# R4-10: a mirror or a window swaps left and right; still water flips the picture upside down instead.
WATER_REFLECTION_RE = re.compile(r"\b(?:pond|puddle|lake|river|stream|pool|ghat|water)\b|\b(?:the|a|an|old|dry|village|"
                                 r"stone|deep|ancient|abandoned)\s+well\b(?![\w'’-])(?!\s+(?:lit|kept|known|dressed|made|built)\b)|"
                                 r"\bwell(?:['’]s|\s+water)\b",
                                 re.I)
MIRROR_SURFACE_RE = re.compile(r"\b(?:mirrors?|glass|window|windowpane|screen|wardrobe\s+door)\b", re.I)
# "at midnight", "every night", "every full moon", "last night", "used to", "the villagers say": a habit, the past or
# a story, not this image ("once again" and "as though she would strike" are this image).
NOT_NOW_RE = re.compile(
    r"\b(?:every|each)\s+(?:(?:full|new|other|single)\s+)?(?:night|evening|morning|day|week|month|year|moon|"
    r"winter|summer|monsoon|time|amavasya)\b|\b(?:at\s+midnight|at\s+night|nightly|always|usually|often|sometimes|"
    r"used\s+to|last\s+(?:night|week|month|year)|yesterday|years?\s+ago|long\s+ago|back\s+then|in\s+those\s+days|"
    r"when\s+(?:he|she|they|i|we)\s+first|before\s+(?:she|he)\s+died|(?<!\bat\s)once(?!\s+(?:again|more)))\b|"
    r"^\s*would\b", re.I)
# V11.22: what people tell about her, anywhere in the rest of the sentence ("..., the villagers say").
REPORTED_SPEECH_RE = re.compile(
    r"\b(?:(?:the\s+)?(?:villagers|locals|people|neighbou?rs|elders|old\s+(?:women|men)|they|everyone|others)\s+"
    r"(?:say|said|claim|claimed|believe|believed|whisper)|it\s+is\s+said|legend\s+(?:says|has\s+it)|according\s+to|"
    r"(?:the\s+)?(?:story|legend|tale|rumou?r)\s+goes)\b|"
    # "..., his grandfather says.", "..., the old book says." (a speaker, never "..., and she whispers.")
    r",\s*(?:(?:the|his|her|their|an?|my|our)\s+(?:[\w'’-]+\s+){0,2}?|(?-i:[A-Z][a-z]+)\s+)(?:says?|said|"
    r"claims?|claimed|insists?|"
    r"insisted|swears?|swore|believes?|believed|whispers?|whispered|writes?|wrote|recalls?|recalled|remembers?|"
    r"remembered|warns?|warned|explains?|explained)\s*[.!?]?\s*$", re.I)
# V11.22: a story frame before 'she' ("In the village legend, she waits by the old well").
STORY_FRAME_BEFORE_RE = re.compile(
    r"\b(?<!\bas\s)(?<!\blike\s)(?:in|according\s+to|from)\s+(?:the\s+|his\s+|her\s+|their\s+|an?\s+)?"
    r"(?:[\w'’-]+\s+){0,2}?"
    r"(?:legends?|story|stories|tales?|myths?|folklore|rumou?rs?|diary|letters?|books?|articles?|newspapers?|reports?|"
    r"dreams?|nightmares?|memory|memories|flashbacks?|imagination|accounts?|songs?|poems?|films?|movies?)\b", re.I)
# V11.22: the words before a colon report what somebody says, believes or writes ("warns him about the ghost: she
# walks the corridors"); "The presence of the ghost is unmistakable: she floats above the bed" shows her.
SPEECH_BEFORE_COLON_RE = re.compile(
    r"\b(?:says?|said|tells?|told|warns?|warned|whispers?|whispered|explains?|explained|writes?|wrote|reads?|"
    r"insists?|insisted|claims?|claimed|believes?|believed|thinks?|thought|remembers?|remembered|recalls?|recalled|"
    r"swears?|swore|mutters?|muttered|murmurs?|murmured|asks?|asked|shouts?|shouted|screams?|screamed|cries|cried|"
    r"warning|rumou?rs?|legend|story|stories|diary|letter|note|message)\b[^:]*:\s*$", re.I)
# V11.22: a negation scoped to a picture inside the scene ("is not visible in the photo"): it says nothing about the
# room itself.
SCOPED_NEGATION_RE = re.compile(
    r"^\W{0,3}(?:[\w'’-]+\s+){0,2}?(?:is|are|remains|stays|does\s+not\s+appear|doesn['’]t\s+appear|never\s+appears)?\s*"
    r"(?:not\s+(?:visible|shown|seen|there)|invisible|absent|missing|nowhere)?\s*(?:in|on|from|inside|"
    r"within)\s+(?:the\s+|a\s+|"
    r"an\s+|this\s+|that\s+|her\s+|his\s+|its\s+|their\s+)?(?:[\w'’-]+\s+){0,2}?(?:photo|photograph|picture|portrait|"
    r"painting|mirror|reflection|glass|window|screen|video|footage|feed|monitor|phone|tv|drawing|sketch|poster)s?\b",
    re.I)
# V11.22: the next sentence places her in the room: "... not visible in the photo. She stands behind the protagonist."
SHE_PRESENT_RE = re.compile(
    r"^\W*(?:(?:but|yet|instead|still|however|and),?\s+)?she\s+(?:is\s+|still\s+)?(?:stands?|standing|sits?|sitting|"
    rf"{_WAITS_HERE}|{_IN_THE_ROOM}|lurks?|looms?|hovers?|"
    r"crouch(?:es)?|leans?\s+(?:over|in|toward|towards)|right\s+behind|behind|watch(?:es)?|watching|reach(?:es)?|"
    r"grabs?|lunges?|floats?|floating|glides?|appears?\s+(?:behind|beside|in\s+the\s+(?:room|doorway|corner))|"
    r"steps?\s+(?:out|in|into|forward|closer))\b", re.I)
# V11.22: a possessive part that is not shown ("the ghost's face is not shown"): only that part is hidden.
PART_SUBJECT_NEGATED_RE = re.compile(
    r"^(?:['’]s)?\s+(?:[\w-]+\s+){0,2}?(?P<part>face|faces|features|eyes?|head|mouth|expression|hands?|fingers?|feet|"
    r"foot|legs?|arms?|hair|teeth)\s+(?:is\s+|are\s+|stays?\s+|remains?\s+|keeps?\s+)?(?:still\s+|completely\s+|"
    r"fully\s+|"
    r"entirely\s+)?(?:not\s+(?:shown|visible|seen|depicted|drawn|revealed|in\s+(?:the\s+|this\s+)?(?:frame|shot|view))|"
    r"never\s+(?:shown|seen|visible|revealed)|hidden|covered|veiled|obscured|concealed|out\s+of\s+(?:frame|view|"
    r"shot))\b",
    re.I)
_FACE_PARTS = ("face", "faces", "features", "eye", "eyes", "head", "mouth", "expression", "teeth")
# V11.22: an explicit visibility statement about the ghost itself ("full body visible", "is clearly visible").
EXPLICIT_VISIBLE_RE = re.compile(
    r"\b(?:(?:full[- ]body|full[- ]length|whole\s+body|entire\s+body|full\s+figure|her\s+face|its\s+face|face|figure|"
    r"body)\s+(?:is\s+)?(?:clearly\s+|fully\s+|plainly\s+)?visible|(?:is|are|stands?|appears?)\s+(?:clearly\s+|"
    r"fully\s+|"
    r"plainly\s+)?(?:visible|on[\s-]?screen|in\s+(?:full\s+)?view|in\s+(?:the|this)\s+(?:frame|shot))|(?:clearly|"
    r"fully)\s+"
    r"visible|in\s+full\s+view)\b", re.I)
# V11.22: "No part of her is visible", "Nothing of the ghost can be seen".
NO_PART_RE = re.compile(
    r"\b(?:no|not\s+(?:a|one|any))\s+(?:part|trace|sign|bit|glimpse|inch|hint|portion)\s+of\s+(?P<who>her|him|it|the\s+"
    r"(?:[\w'’-]+\s+){0,3}?[\w'’-]+)\s+(?:is|are|can\s+be|could\s+be|was|will\s+be|should\s+be|must\s+be|may\s+be)\s+"
    r"(?:visible|seen|shown|on[\s-]?screen|in\s+(?:the\s+|this\s+)?(?:frame|shot|view))\b|"
    r"\bnothing\s+of\s+(?P<who2>her|him|it|the\s+(?:[\w'’-]+\s+){0,3}?[\w'’-]+)\s+(?:is|can\s+be)\s+(?:visible|seen|"
    r"shown)\b",
    re.I)
# V11.22: "she" as the subject of a clause: sentence start or after ; , : or a conjunction.
SHE_SUBJECT_RE = re.compile(r"(?:(?<=^)|(?<=[.;:!?,])\s*|\b(?:yet|but|and|while|as|when|then|so|though|although|"
                            r"until|that)\s+)"
                            r"(?P<she>she)\b", re.I)
# "Off-screen, the ghost whispers his name."
GHOST_ABSENT_BEFORE_RE = re.compile(
    r"(?:^|[,;:]\s*|\b(?:while|as|but|and)\s+)(?:still\s+|completely\s+)?(?:off[\s-]?(?:screen|camera|frame)|"
    r"out[\s-]+of[\s-]+(?:the[\s-]+)?(?:frame|shot|view)|not\s+(?:shown|visible|on[\s-]?screen|in\s+(?:the\s+|this\s+)?"
    r"(?:frame|shot)))\s*,\s*(?:the\s+|an?\s+)?$", re.I)
# "We never see the ghost in this shot." (not "We never see the ghost's face": that hides a part only)
VIEWER_NEVER_SEES_RE = re.compile(
    r"\b(?:we|you|the\s+(?:viewer|viewers|audience|camera|lens))\s+(?:never|do\s+not|don['’]t|does\s+not|doesn['’]t|"
    r"cannot|can['’]t|won['’]t|will\s+not)\s+(?:see|sees|show|shows|reveal|reveals|catch|catches)\s+(?:the\s+|an?\s+)?$",
    re.I)
# "remains outside the door, but its fingers are visible through the glass": only that part is in the image.
GHOST_BEYOND_AFTER_RE = re.compile(
    r"^\W{0,3}(?:is|stays|remains|waits|stands|lingers|lurks|hovers)\s+(?:just\s+|still\s+)?(?:outside|beyond|behind)\s+"
    r"(?:the|a)\s+(?:[\w'’-]+\s+){0,2}?(?:door|doorway|window|glass|wall|curtain|gate|bars|pane|screen|partition)\b",
    re.I)
_GHOST_PARTS = (r"reflections?|shadows?|silhouettes?|outline|shape|hands?|fingers?|fingertips?|arms?|feet|foot|nails?|"
                r"hair|hem|eyes?|face|veil|glow|figure|form")
# The clause right after the absence statement, or the next sentence, continues with her part: "is off-screen; its
# reflection is visible in the mirror", "is out of frame. Only her pale hand is visible".
PRONOUN_PART_RE = re.compile(
    rf"\s*(?:(?:(?:and\s+)?(?:but|yet)|however|still|though|even\s+so|nevertheless|instead),?\s+)?(?:only\s+)?"
    rf"(?P<owner>its|her|his)\s+(?:[\w'’-]+\s+){{0,2}}?(?P<part>{_GHOST_PARTS})\b(?P<rest>[^.;]*)", re.I)
# V11.22: an absolute phrase right after the absence clause describes its subject, the ghost: "stands a step off-screen,
# one pale hand gripping the door frame", "is out of frame, a long shadow falling across the floor".
OWNERLESS_PART_RE = re.compile(
    r"\s*(?:and\s+|with\s+)?(?:only\s+)?(?:one|a|an|the|two|both)\s+(?P<adj>(?:(?![\w-]+['’]s\b)(?!(?:protagonist|man|"
    r"woman|boy|girl|child|"
    r"person)\b)[\w'’-]+\s+){0,3}?)(?P<part>hands?|fingers?|fingertips?|arms?|feet|foot|nails?|claws?|hair|hem|eyes?|"
    r"shadow|reflection|silhouette)\b(?P<rest>[^.;]*)", re.I)
# What makes such a part the ghost's: a look no living person has ("pale", "bony", "clawed", "rotting") or a claw.
GHOSTLY_PART_RE = re.compile(
    r"\b(?:pale|deathly|death-pale|ashen|ash-grey|ash-gray|grey-skinned|gray-skinned|bloodless|bony|skeletal|clawed|"
    r"taloned|long-nailed|withered|rotting|rotten|decayed|decaying|blackened|charred|translucent|ghostly|ghastly|"
    r"spectral|corpse-like|corpse-white|cadaverous|unnaturally|impossibly)\b", re.I)
# ... unless it is described as a living person's ("a trembling hand"), or another owner is named ("the hand of the
# old man", "belongs to Riya", "is Riya's").
HUMAN_PART_RE = re.compile(r"\b(?:trembling|shaking|quivering|sweaty|sweating|nervous|frightened|terrified)\b", re.I)
PART_OWNER_RE = re.compile(r"^\s+of\s+(?!(?:her|its)\b)|\b(?:belongs?\s+to|(?:is|are)\s+(?:the\s+)?(?:[\w-]+['’]s|his|"
                           r"theirs|mine|yours|ours)\b)", re.I)
# Parts that are hers without a ghostly look when nobody else owns them: her shadow, silhouette or reflection.
_SHAPE_PARTS = ("shadow", "reflection", "silhouette")
# The clause after the absence statement: ", one pale hand ...", "; one pale hand ...", " with one pale hand ...".
_PART_CLAUSE_RE = re.compile(r"[;,:]\s*|\s+(?=(?:and|with)\s+(?:only\s+)?(?:one|a|an|the|two|both)\s)", re.I)
# ... also after a phrase between them ("in the dark hallway", "the corridor silent", "watching him"); after a phrase
# whose subject is a person who may own that part ("Riya stands at the door", "the protagonist at the door", "he steps
# back") the part is unclear.
_PART_OTHER_OWNER_RE = re.compile(
    r"\s*(?:(?:and|while|as|but|yet|then|where)\s+)?(?:(?:he|they|someone|somebody|everyone)\b|"
    r"(?:(?:the|a|an|his|her|their|our|my|this|that)\s+(?:[\w'’-]+\s+){0,2}?)?(?:protagonist|hero|heroine|man|men|"
    r"woman|women|boy|girl|child|children|kid|people|person|family|couple|friend|roommate|student|guard|warden|"
    r"driver|caretaker|watchman|doctor|nurse|mother|father|brother|sister|son|daughter|husband|wife|grandfather|"
    r"grandmother|uncle|aunt|neighbou?r|stranger|villager|priest|monk|officer|servant|maid|teacher|passenger)s?\b"
    r"(?!['’]s)|(?-i:(?!(?:The|A|An|Then|Now|Only|Outside|Inside|Here|There|Just|Still|Behind|Beside|In|On|At)\b)"
    r"[A-Z][a-z]+)\b(?!['’]s))", re.I)


def _ownerless_part(tail, following):
    """V11.22: a part without an owner right after the absence clause or opening the next sentence ("stands a step
    off-screen, one pale hand gripping the door frame", ". One pale hand grips the door frame."). -> (match, 'hers')
    for a supernatural part (GHOSTLY_PART_RE, a claw, or her shadow / silhouette / reflection), (match, 'unclear')
    for a part that may be anybody's ("one long grey hand reaching out from under the bed", or any part after another
    person: "is off-screen, Riya stands at the door, one pale hand gripping the door frame"), or None (none, or
    somebody else's: "a trembling hand", "the hand gripping the handle is Riya's")."""
    texts = [tail[sep.end():] for sep in list(_PART_CLAUSE_RE.finditer(tail))[:4]]
    # "off-screen, Riya stands at the door, one pale hand ...": after another person the part may be hers or Riya's
    other_at = next((i for i, text in enumerate(texts)
                     if not OWNERLESS_PART_RE.match(text) and _PART_OTHER_OWNER_RE.match(text)), len(texts))
    texts += [following] if following else []
    for i, text in enumerate(texts):
        loose = OWNERLESS_PART_RE.match(text)
        owner = PART_OWNER_RE.search(loose["rest"]) if loose else None
        if owner and GENERIC_GHOST_RE.search(loose["rest"][owner.start():owner.end() + 20]):
            owner = None                                   # "one pale hand, which is the ghost's own, gripping ..."
        if (not loose or not PART_ACTION_RE.match(re.sub(r"^\s*,\s*(?:which|that)\s+[^,]*,", "", loose["rest"])) or
                PART_NEGATED_RE.match(loose["rest"]) or HUMAN_PART_RE.search(loose["adj"]) or owner):
            continue
        part = loose["part"].lower()
        hers = GHOSTLY_PART_RE.search(loose["adj"]) or part.startswith("claw") or part in _SHAPE_PARTS
        return loose, ("hers" if hers and i <= other_at else "unclear")
    return None
PART_ACTION_RE = re.compile(
    r"^\s*,?\s*(?:[\w-]+\s+){0,1}?(?:gripping|clutching|curling|curled|reaching|pressing|pressed|resting|hanging|"
    r"emerging|"
    r"protruding|poking|stretching|stretched|clawing|wrapped|wrapping|touching|holding|visible|"
    r"showing|sliding|creeping|"
    r"tapping|scratching|knocking|pushing|pulling|grabbing|extending|extended|falling|spreading|glowing|peering|"
    r"staring|"
    # V11.22: or a finite verb ("; one pale hand grips the door frame")
    r"grips?|clutch(?:es)?|curls?|reach(?:es)?|press(?:es)?|rests?|hangs?|emerges?|protrudes?|pokes?|"
    r"stretch(?:es)?|claws?|wraps?|touch(?:es)?|slides?|creeps?|taps?|scratch(?:es)?|grabs?|extends?|glows?|"
    r"peers?|stares?|(?:is|are)\s+visible)\b", re.I)
CONTRAST_PART_RE = re.compile(
    r"\b(?:but|yet|though|although|however|except|save|while|whereas|only)\b,?\s+(?P<lead>(?:(?:visible|seen|shown)\s+)?"
    r"(?:only\s+)?(?:(?:as|through|in|via|by|for)\s+)?(?:(?:a|an|the|its|her|his|their)\s+|the\s+[\w'’-]+['’]s\s+)?"
    rf"(?:[\w'’-]+\s+){{0,3}}?)(?P<part>{_GHOST_PARTS})\b(?P<rest>[^.;]*)", re.I)
# "the mirror shows her reflection", "In the mirror, (however,) her reflection stares back".
MIRROR_SHOWS_REFLECTION_RE = re.compile(
    r"\b(?:mirror|window|glass|pane|water|puddle|screen)s?\b[^.;]{0,30}?\b(?:shows?|showing|reflects?|reflecting|holds?|"
    r"catch(?:es)?|catching)\s+(?P<owner>her|its|the\s+ghost['’]s)\s+(?:[\w'’-]+\s+){0,2}?reflection|"
    r"\b(?:in|on)\s+the\s+(?:mirror|window|glass|water)\b[^.;]{0,30}?\b(?P<owner2>her|its)\s+(?:[\w'’-]+\s+){0,2}?"
    r"reflection\b|"
    r"\b(?:mirror|window|glass|pane|water|puddle)s?\b[^.;]{0,20}?\b(?:reflects?|reflecting|shows?|showing)\s+"
    r"(?P<owner3>her|its)\b", re.I)
# A surface that shows her reflection: "but the mirror's reflection shows her".
REFLECTING_SURFACE_RE = re.compile(r"(?:mirror|window|glass|pane|water|puddle|screen|lake|pond|surface)s?", re.I)
# Frame-level statements: "Only the protagonist is visible.", "The frame shows only Riya.", "The protagonist is the
# only one visible.", "Riya is alone in the frame.", "No supernatural figure is present." A ghost named in such a
# frame is not in it, unless a part of it is explicitly shown.
_FRAME_ONLY_WHO = r"(?:the\s+)?(?:[\w'’-]+\s+){0,6}?[\w'’-]+"
# "visible in the mirror", "on the phone screen": what a reflection or a screen shows, not the frame.
_NOT_IN_A_SURFACE = (r"(?!\s+(?:in|at)\s+(?:the\s+)?(?:foreground|front|centre|center|focus|light|"
                     r"first\s+glance|first)\b)"
                     r"(?!\s+(?:in|on|through)\s+(?:the\s+|a\s+|his\s+|her\s+|its\s+|their\s+)?(?:[\w'’-]+\s+)?"
                     r"(?:mirror|reflection|glass|window|screen|photo|photograph|picture|painting|video|monitor|phone|"
                     r"tv|water|puddle)s?\b(?!-))")
FRAME_ONLY_RE = re.compile(
    rf"\bonly\s+(?P<a>{_FRAME_ONLY_WHO})\s+(?:is|are|remains|stays)\s+(?:(?:fully|clearly)\s+)?"
    r"(?:visible|shown|seen|on[\s-]?screen|in\s+view|in\s+(?:the\s+|this\s+)?(?:frame|shot|image|picture|scene))\b"
    rf"{_NOT_IN_A_SURFACE}|"
    rf"\bonly\s+(?P<b>{_FRAME_ONLY_WHO})\s+(?:appears?|can\s+be\s+seen)\b{_NOT_IN_A_SURFACE}|"
    r"\b(?:the\s+)?(?:frame|shot|image|picture|camera)\s+(?:shows|holds|contains|frames|features)\s+only\s+"
    r"(?P<c>[^.;:!?,]+)|"
    rf"(?:^|[.;:]\s*)\W*(?P<d>{_FRAME_ONLY_WHO})\s+(?:is|are|remains|stays)\s+the\s+only\s+(?:one|person|figure|"
    r"character|people)\s+(?:visible|shown|seen|present|on[\s-]?screen|in\s+(?:the\s+|this\s+)?"
    rf"(?:frame|shot|image|picture|scene))\b{_NOT_IN_A_SURFACE}|"
    rf"(?:^|[.;:]\s*)\W*(?P<e>{_FRAME_ONLY_WHO})\s+(?:is|are|stands|sits|remains|stays)\s+alone\s+in\s+"
    r"(?:the\s+|this\s+)?(?:frame|shot|image|picture)\b", re.I)
# "No ghost is seen by the guard" is the guard's view, not the image's; "no supernatural elements" is a look.
NO_SUPERNATURAL_RE = re.compile(
    r"\bno\s+(?:supernatural|ghostly|spectral|paranormal)\s+(?:figure|presence|being|entity|creature|apparition|form|"
    r"shape)s?\b|\bno\s+(?:ghost|spirit|apparition|phantom)s?\s+(?:is\s+|are\s+)?(?:present|visible|shown|seen|depicted|"
    rf"in\s+(?:the\s+|this\s+)?(?:frame|shot|image|scene|picture)|appears?)\b{_FOR_VIEWER}", re.I)
PERSON_PHRASE_RE = re.compile(
    r"\b(?:protagonist|hero|heroine|main character|lead|man|men|woman|women|boy|girl|child|children|kid|people|"
    r"person|family|couple|student|students|he|she|they|him|her|his|mother|father|son|daughter|husband|wife|"
    r"brother|sister|friend|caretaker|guard|driver)\b", re.I)
# "Only her eyes are visible", "only his face is visible": how much of somebody is shown, not who is in the frame.
FRAME_PART_HEAD_RE = re.compile(
    r"\b(?:face|faces|eyes?|mouth|teeth|lips|head|hair|hands?|fingers?|fingertips|arms?|legs?|feet|foot|toes|back|"
    r"shoulders?|silhouette|outline|shadow|reflection|profile|torso|nails|hem|knees?|ankles?|wrists?)$", re.I)
# Words after which a frame-level subject continues with a place or a description, not another person.
FRAME_SUBJECT_END_RE = re.compile(
    r"\s+(?:in|on|at|by|near|inside|outside|under|beneath|behind|beside|against|from|with|through|across|as|while|who|"
    r"which|that|lit|standing|sitting|walking|looking|staring)\b|,", re.I)
# "... but he can feel the ghost watching": felt or heard, not seen.
PERCEIVED_ONLY_RE = re.compile(
    r"\b(?:feels?|felt|feeling|senses?|sensed|sensing|hears?|heard|hearing|smells?|smelled|imagines?|imagined|knows?|"
    r"knew|remembers?|remembered|thinks?|thought|tells?|told|warns?|warned|belongs?\s+to|voice|whisper|sound|breath|"
    r"footsteps?|presence|scent|smell|chill|laughter|laugh|scream|song|humming)\b", re.I)
FRAME_TOGETHER_RE = re.compile(
    r"\b(?:but|yet|though|although|however|whereas|until|till)\b,?\s+(?:(?:then|suddenly|now)\s+)?|"
    r"\b(?:with|beside|alongside|next\s+to|together\s+with)\s+", re.I)


def _names_ghost(text, entity):
    return bool(GENERIC_GHOST_RE.search(text) or any(rx.search(text) for rx in entity.res))


def _seen_after_contrast(window, entity):
    """The ghost is named after a contrast or co-presence word and is seen there: not only felt, heard or inferred
    ("he can feel the ghost watching", "the cold air tells him the ghost is close", "the ghost's voice echoes")."""
    hits = [m for rx in [GENERIC_GHOST_RE, *entity.res] for m in rx.finditer(window)]
    if not hits:
        return False
    first = min(hits, key=lambda m: m.start())
    if PERCEIVED_ONLY_RE.search(window[:first.start()]):
        return False
    end = max(m.end() for m in hits if m.start() == first.start())
    return not re.match(r"['’]s\s+(?:voice|whisper\w*|laugh\w*|scream\w*|song|humming|breath\w*|footsteps?|presence|"
                        r"scent|smell|cry|cries)\b", window[end:], re.I)


def _part_level(m):
    part = m["part"].lower()
    if part.startswith("reflection") or REFLECTION_CUE_RE.search(m[0]):
        return "REFLECTION"
    if part.startswith(("shadow", "silhouette")) or part in ("outline", "shape", "glow", "figure", "form"):
        return "SHADOW"
    return "PARTIAL"


_ENV_PLURAL = ("shadows", "reflections", "silhouettes", "shapes", "figures", "forms", "glows")
# "her reflection is not visible", "her shadow is gone", "her reflection does not appear": the part is not shown.
PART_NEGATED_RE = re.compile(
    r"^[^.;]{0,60}?\b(?:not|never|no|n['’]t|nowhere|gone|vanished|missing|absent|empty|disappear\w*|hidden|invisible|"
    r"unseen|fad(?:e|es|ed|ing)\s+away)\b", re.I)


def _other_woman_after(text, ep, n):
    """A woman of the story is named in the rest of the clause, so 'her' before it is somebody else ('her reflection
    stares back at Riya')."""
    if ep is None:
        return False
    clause = re.split(r"[.;]", text, maxsplit=1)[0]
    return any(c.pattern.search(clause) for c in ep.characters.values()
               if not c.ghost and any(FEMALE_PERSON_RE.search(d) for d in c.descs))


def _her_is_ghost(ep, n, entity):
    """'her' in frame n can mean the ghost: no other woman or person of unknown gender is in the frame."""
    if ep is None or n is None or entity is None:
        return True
    prompt = _masked(ep.items[n])
    return _only_woman(ep, n, entity, [m for rx in entity.res for m in rx.finditer(prompt)])


# V11.22: a person word used for a place or a thing ("girls' hostel", "guard room", "the nurse's station") is nobody.
_PLACE_AFTER = (r"(?!(?:['’](?!s))?\s+(?:hostels?|rooms?|corridors?|wards?|booths?|houses?|quarters|blocks?|wings?|"
                r"dorms?|dormitor(?:y|ies)|bathrooms?|toilets?|washrooms?|schools?|colleges?|offices?|buildings?|"
                r"areas?|"
                r"camps?|posts?|cabins?|stations?|desks?|lounges?|canteens?|mess|kitchens?|beds?|sections?|floors?|"
                r"halls?|lobb(?:y|ies)|gates?|counters?|cells?|towers?|lodges?|barracks|uniforms?|caps?|badges?|"
                r"cards?|huts?|sheds?|bus|buses|cars?|vans?|seats?|lockers?|bunks?)\b(?!\s+(?:herself|himself|"
                r"themselves|down)\b))")
# V11.22: people of unknown gender, who may be the 'she' of a sentence ("the nurse", "his roommate", "a stranger").
NEUTRAL_PERSON_RE = re.compile(
    r"\b(?:friend|roommate|room-mate|flatmate|housemate|bunkmate|student|classmate|teacher|schoolteacher|tutor|"
    r"professor|lecturer|librarian|neighbou?r|guard|warden|driver|caretaker|housekeeper|babysitter|doctor|stranger|"
    r"child|kid|person|someone|somebody|colleague|coworker|co-worker|boss|manager|cousin|passenger|patient|visitor|"
    r"guest|owner|tenant|lodger|villager|teenager|servant|cook|cleaner|receptionist|clerk|officer|inspector|"
    r"journalist|reporter|shopkeeper|vendor|customer|client|tourist|traveller|traveler|worker|parent|spouse|"
    rf"partner|sibling|teen|youngster|survivor|victim|figure\s+in\s+the\s+crowd)s?\b{_PLACE_AFTER}", re.I)
# V11.22: words for a woman that FEMALE_PERSON_RE (V11.21) does not list, for the V11.22 pronoun rules only.
OTHER_FEMALE_RE = re.compile(
    r"\b(?:girlfriends?|step-?mothers?|step-?sisters?|step-?daughters?|granddaughters?|nieces?|fianc[eé]es?|"
    r"matrons?|midwi(?:fe|ves)|housewi(?:fe|ves)|housemaids?|maidservants?|bridesmaids?|nann(?:y|ies)|ayahs?|"
    r"governess(?:es)?|waitress(?:es)?|hostess(?:es)?|stewardess(?:es)?|priestess(?:es)?|heroines?|mistress(?:es)?|"
    r"duchess(?:es)?|empress(?:es)?|countess(?:es)?|spinsters?|(?:mother|sister|daughter)s?-in-law|grannies|mum|mom|"
    r"mummy|mommy|mama|bahu|beti|mami)\b", re.I)
_FEMALE_IN_FRAME_RE = re.compile(rf"(?:{FEMALE_PERSON_RE.pattern}|{OTHER_FEMALE_RE.pattern}){_PLACE_AFTER}", re.I)
# ... described as a man ("the old watchman, a bearded man"): not a 'she'.
_MALE_APPOSITIVE_RE = re.compile(rf"\s*,\s+(?:an?|the)\s+(?:[\w'’-]+\s+){{0,3}}?(?:{GHOST_MALE_RE.pattern})", re.I)
# V11.22: an unlearned name as the object of an action on a person, or right behind/beside it ("watches Riya",
# "behind Meera's bed"): a person who may be 'she'; not a place ("near Kisaragi station", "over Ranipokhari").
UNLEARNED_OBJECT_NAME_RE = re.compile(
    r"\b(?i:watch(?:es|ing)?|grabs?|grabbing|attacks?|follows?|stalks?|chases?|hugs?|holds?|seizes?|strangles?|"
    r"chokes?|touches?|(?:stares?|looks?|glares?|smiles?|lunges?|whispers?|calls?\s+out)\s+(?:at|to)|behind|beside|"
    r"next\s+to|in\s+front\s+of|over|toward|towards|near|with|and)\s+([A-Z][a-z]{2,})(?:['’]s)?\b"
    r"(?!\s+(?i:station|lake|temple|road|street|lane|village|town|city|fort|palace|haveli|market|bazaar|hills?|river|"
    r"bridge|park|garden|forest|mountain|beach|well|tower|mahal|ghat|junction|nagar|colony|hospital|school|college|"
    r"hostel|house|bhawan|bhavan|mandir|masjid|church)\b)")
# A name in a possessive ("Riya's room", "Meera's bed").
_POSSESSIVE_NAME_RE = re.compile(r"\b([A-Z][a-z]{2,})['’]s\b")
# Capitalised words that UNLEARNED_NAME_RE takes for a name in production prompts.
_NOT_A_PERSON = {"Nothing", "Number", "Dry", "Devanagari", "Everything", "Everyone", "Nobody", "None", "Nowhere",
                 "Lightning", "Thunder", "Rain", "Wind", "Fog", "Mist", "Smoke", "Darkness", "Silence", "Moonlight",
                 "Light", "Blood", "Water", "Fire", "Dust", "Snow", "Shadows", "Night", "Dawn", "Dusk", "Time",
                 "Midnight", "Footsteps", "Storm", "Hail", "Sunlight", "Candlelight", "Torchlight", "Lamplight",
                 "Diwali", "Holi", "Navratri", "Dussehra", "Eid", "Christmas", "Halloween", "Onam", "Pongal", "Lohri"}
# V11.22: "is described in the old letter as a pale bride", "appears as a young widow": her own description; not a time
# clause ("appears in the doorway as a little girl screams").
GHOST_AS_RE = re.compile(r"\b(?:described|depicted|shown|portrayed|remembered|known|pictured|imagined|drawn|painted|"
                         r"appears?|dressed|disguised)\b[^,;.]{0,40}?\bas\s+(?:an?|the)\s+[^,;.]*", re.I)
_TIME_AS_RE = re.compile(
    rf"\bas\s+(?:an?|the)\s+(?:[\w'’-]+\s+){{0,2}}?(?:{FEMALE_PERSON_RE.pattern}|{OTHER_FEMALE_RE.pattern}|"
    rf"{NEUTRAL_PERSON_RE.pattern}|\b(?:man|men|boy|boys|husband|father|son|brother|uncle)\b)\s+"
    r"(?:screams|cries|watches|enters|opens|walks|runs|looks|turns|stares|sleeps|sits|stands|waits|prays|sings|weeps|"
    r"wails|shouts|calls|knocks|leaves|arrives|passes|reads|writes|faints|falls|gasps|shrieks|steps|comes|goes|"
    r"smiles|laughs|whispers|sobs|freezes|flees|hides|peeks|points|climbs|kneels|plays|dances|drops|grabs|pulls|"
    r"pushes|reaches|rushes|wakes|jumps|trembles|shivers|sleepwalks|pauses|listens|backs|retreats)\b",
    re.I)
# The ghost's own appositive: its head up to the first preposition or relative word ("the WO GALI ghost, a pale bride
# in red"); "the ... " appositives only with a ghostly or female head ("the dead bride of the haveli"), never a list
# ("the WO GALI ghost, the protagonist and Riya").
_APPOSITIVE_END_RE = re.compile(r"\s+(?:in|of|with|from|who|whose|that|which|wearing|dressed|clad|holding|at|on|under|"
                                r"near|by|for|to|into|inside|beside|behind|and|while|as)\b|[,;.:]")
_GHOST_HEAD_RE = re.compile(r"\b(?:bride|widow|woman|lady|girl|spirit|ghost|nun|mother|wife|queen|princess|witch|"
                            r"demon|churel|chudail|daayan|dayan|bhootni|apparition|phantom|wraith|figure|entity|soul|"
                            r"banshee|maiden|daughter)s?\b", re.I)


def _without_ghost(ep, n, entity):
    """V11.22: the masked prompt of frame n with this ghost's mentions, the head of their appositive and an 'as a ...'
    description of her (GHOST_AS_RE, in her own clause, not a time clause) blanked, same length."""
    text = _masked(ep.items[n])
    spans = []
    for m in (m for rx in entity.res for m in rx.finditer(text)):
        # "the ghost woman", "the WO GALI ghost, a pale bride in red": her own words; not "the ghost watches Riya"
        own = re.match(rf"(?:['’]s)?(?:\s+(?={FEMALE_PERSON_RE.pattern})[\w'’-]+)?", text[m.end():], re.I)
        end = m.end() + own.end()
        of = re.match(rf"\s+of\s+(?:an?|the)\s+(?:[\w'’-]+\s+){{0,2}}?{_GHOST_HEAD_RE.pattern}", text[end:], re.I)
        if of:
            end += of.end()          # "the WO GALI ghost of a murdered bride"
        app = re.match(r"\s*,\s+(?:once\s+|formerly\s+|now\s+|still\s+)?(an?|the(?:\s+same)?)\s+", text[end:], re.I)
        if app:
            body = end + app.end()
            stop = _APPOSITIVE_END_RE.search(text, body)
            head_end = stop.start() if stop else len(text)
            if app[1].lower() != "the" or _GHOST_HEAD_RE.search(text[body:head_end]):
                end = head_end
        spans.append((m.start(), end))
        clause_end = m.end() + re.search(r"[;.]|$", text[m.end():]).start()
        spans += [(m.end() + d.start(), m.end() + d.end()) for d in GHOST_AS_RE.finditer(text[m.end():clause_end])
                  if not _TIME_AS_RE.search(d[0])]
    for a, b in spans:
        text = text[:a] + " " * (b - a) + text[b:]
    return text


def _others_in(ep, n, text):
    """V11.22: who else may be 'she' in text (a prompt or part of it without the ghost, _without_ghost).
    -> (women, names, anonymous): the story's women and characters of unknown gender named in it (also in a possessive:
    "calls Riya's name") or, with frame n, in that frame; unlearned names in it ("Meera enters", "watches Meera"); and
    whether a female word or a person of unknown gender without a name is left beside them ("the nurse")."""
    women = [c for c in ep.characters.values() if _maybe_woman(c) and
             ((n is not None and ep.mentions(n, c)) or c.pattern.search(text))]
    rest = text
    for c in women:
        for m in c.pattern.finditer(text):
            own = re.match(r"(?:['’]s)?(?:\s*,\s+(?:an?|the same)\s+[^,;.:]*)?", text[m.end():])
            rest = rest[:m.start()] + " " * (m.end() - m.start() + own.end()) + rest[m.end() + own.end():]
    known = {w for c in ep.characters.values() for w in c.key.split()}
    def male(x):                     # "the old watchman, a bearded man" (not "Meera hides under his bed")
        return bool(_MALE_APPOSITIVE_RE.match(rest, x.end()))

    names = list(dict.fromkeys(x[1] for rx in (UNLEARNED_NAME_RE, UNLEARNED_OBJECT_NAME_RE, _POSSESSIVE_NAME_RE)
                               for x in rx.finditer(rest)
                               if x[1] not in NAME_STOP and x[1] not in NOT_A_NAME and x[1] not in known and
                               x[1] not in _NOT_A_PERSON and not male(x)))
    anonymous = _FEMALE_IN_FRAME_RE.search(rest) or any(not male(x) for x in NEUTRAL_PERSON_RE.finditer(rest))
    return women, names, bool(anonymous)


def _pronoun_is_ghost(ep, n, entity):
    """V11.22: 'she'/'her' in frame n means this ghost for the V11.22 pronoun rules: she is a woman and nobody else in
    the frame may be 'she' (no woman or character of unknown gender of the story, also in a possessive, no female
    word outside her own description, no person of unknown gender such as "the nurse", no unlearned name, and no
    female protagonist whom the frame does not name: _lead_woman_unnamed)."""
    if ep is None or n is None or entity is None:
        return True
    if not (entity.approved or entity.kind == "FEMALE"):
        return False
    return not any(_others_in(ep, n, _without_ghost(ep, n, entity))) and not _lead_woman_unnamed(ep, n)


def _contrast_part(tail, following="", entity=None, ep=None, n=None):
    """The level of a ghost part that is still shown although the mention itself is not ('but its reflection is
    visible in the mirror'), or ''. tail: the rest of the mention's sentence; following: the next sentence.
    - After a contrast word in the sentence, the part has no owner, the ghost's ('its', 'her', 'the ghost's'; 'his' for
      an episode ghost) or a reflecting surface's reflection ('the mirror's reflection shows her'); 'the protagonist's
      face', 'Riya's hands', 'the candle's glow' or 'the doll's eyes' belong to somebody or something else. A glow,
      figure, form, shape or outline needs her as the owner.
    - Without a contrast word only her own part right after the absence statement counts: the clause after its first
      ';', ',' or ':' ('is off-screen; her shadow falls across the bed'), or the start of the next sentence ('is out of
      frame. Only her pale hand is visible'). 'Riya stands alone, her face pale' is somebody else."""
    male_ok = entity is not None and not entity.approved
    for m in CONTRAST_PART_RE.finditer(tail[:220]):
        if PART_NEGATED_RE.match(m["rest"]):
            continue
        lead, part = m["lead"], m["part"].lower()
        owners = re.findall(r"([\w-]+)['’]s\b", lead)
        ghost_owner = bool(re.search(r"\b(?:its|her)\b", lead, re.I) or (male_ok and re.search(r"\bhis\b", lead, re.I)))
        foreign = [o for o in owners if not GENERIC_GHOST_RE.search(o) and
                   not (entity is not None and any(rx.search(o) for rx in entity.res))]
        if any(not (REFLECTING_SURFACE_RE.fullmatch(o) and part.startswith("reflection")) for o in foreign):
            continue
        ghost_owner = ghost_owner or (bool(owners) and not foreign)
        if re.search(r"\btheir\b", lead, re.I) or (re.search(r"\bhis\b", lead, re.I) and not male_ok):
            continue
        of = re.match(r"\s+of\s+((?:the|a|an|his|her|their|its)\s+)?((?:[\w'’-]+\s+){0,2}?[\w'’-]+)", m["rest"], re.I)
        if of:
            det = of[1] or ""
            ghost_of = (re.match(r"(?:her|its)\s", det, re.I) or (male_ok and re.match(r"his\s", det, re.I)) or
                        GENERIC_GHOST_RE.search(of[2]) or
                        (entity is not None and any(rx.search(of[2]) for rx in entity.res)))
            if not ghost_of:
                continue                                   # "the hand of the young man", "the face of the old clock"
            ghost_owner = True
        if part in ("glow", "figure", "form", "shape", "outline") and not ghost_owner:
            continue
        if part in _ENV_PLURAL and not owners and not ghost_owner:
            continue                                       # "only shadows fill the corridor"
        return _part_level(m)
    for text in (tail, following):
        mirror = MIRROR_SHOWS_REFLECTION_RE.search(text or "")
        if mirror and not re.search(r"\b(?:not|never|no|doesn['’]t|don['’]t)\b", mirror[0], re.I) and \
                not PART_NEGATED_RE.match(text[mirror.end():]) and (
                (mirror["owner"] or mirror["owner2"] or mirror["owner3"] or "").lower() != "her" or
                _her_is_ghost(ep, n, entity) or _other_woman_after(text[mirror.end():], ep, n)):
            return "REFLECTION"
    first = re.search(r"[;,:]", tail)
    # V11.22: a supernatural part without an owner right after the absence clause (", one pale hand gripping the door
    # frame", "; one pale hand grips ...", ", with one pale hand ...") or opening the next sentence ("One pale hand
    # grips the door frame.") is hers; "a wet hand clutching the umbrella handle" or "a trembling hand" is somebody
    # else's.
    loose = _ownerless_part(tail, following)
    if loose is not None and loose[1] == "hers":
        return _part_level(loose[0])
    for text in ((tail[first.end():],) if first else ()) + ((following,) if following else ()):
        m = PRONOUN_PART_RE.match(text)
        if not m or PART_NEGATED_RE.match(m["rest"]):
            continue
        owner = m["owner"].lower()
        shown = re.search(r"\b(?:visible|appears?|can\s+be\s+seen|is\s+seen|emerges?|reach(?:es)?\s+(?:in|into)|curls?\s+"
                          r"around|presses?\s+against|stretch(?:es)?\s+(?:into|across))\b", m["rest"][:80], re.I)
        if (owner == "his" and not male_ok) or (owner == "her" and not shown and not _her_is_ghost(ep, n, entity)):
            continue                                       # "Her fingers tighten on the torch as Riya listens"
        return _part_level(m)
    return ""


def _sentence_span(ep, n, pos):
    return next(((a, b) for a, b, _ in ep.sentences[n] if a <= pos < b), (0, len(ep.items[n])))


def _part_window(ep, n, prompt, m):
    """(the rest of the mention's sentence, the next sentence): where a shown part of the ghost may follow."""
    a, b = _sentence_span(ep, n, m.start())
    nxt = next(((x, y) for x, y, _ in ep.sentences[n] if x >= b), None)
    return prompt[m.end():b], (prompt[nxt[0]:nxt[1]] if nxt else "")


# "does not appear in the mirror; she stands right behind the protagonist": absent from a mirror or to somebody,
# then placed in the frame by the next clause.
QUALIFIED_ABSENCE_THEN_PRESENT_RE = re.compile(
    r"^\W{0,3}(?:(?:does\s+not|doesn['’]t|never|did\s+not|didn['’]t)\s+(?:appear|appears|show\s+up|shows\s+up)|"
    r"(?:is|are)\s+not\s+(?:visible|shown|seen))\s+(?:in|to|on|during|before)\b[^.;]{0,40}?(?:[;,]|\bbut\b)\s*"
    r"(?:but\s+|yet\s+)?(?:she|it|he)\s+(?:is\s+|still\s+)?(?:stands?|standing|sits?|sitting|waits?|waiting|lurks?|"
    r"looms?|hovers?|crouch(?:es)?|leans?|right\s+behind|behind|watch(?:es)?|watching|reach(?:es)?|grabs?|lunges?)\b",
    re.I)
# V11.22: left one place and now present in the frame, with herself as the subject of the next verb: "has left the
# bathroom and stands right behind him in the hall", "has left the room and is now standing behind him"; not "has left
# the room, and the protagonist, still shaking, stands alone".
DEPARTED_THEN_PRESENT_RE = re.compile(
    r"^\W{0,3}(?:has|have|had)\s+(?:already\s+|just\s+|now\s+)?(?:left|exited|fled|departed\s+from)\b"
    r"(?:\s+[\w'’-]+){0,5}?\s*,?\s*(?:\band\b|\bthen\b|,)\s*(?:,\s*(?:[\w'’-]+\s+){0,3}?[\w'’-]+\s*,\s*)?"
    r"(?:(?:now|then|suddenly|already|silently|slowly)\s+)?(?:she\s+)?(?:(?:is|was)\s+)?(?:now\s+|then\s+|"
    r"suddenly\s+|already\s+|silently\s+|slowly\s+|right\s+)?(?:stands?|standing|crawls?|crawling|floats?|floating|"
    r"hovers?|hovering|lunges?|lunging|looms?|looming|leans?|leaning|crouch(?:es|ing)?|sits?|sitting|"
    r"waits?\s+(?:right\s+)?(?:behind|beside|in\s+front)|waiting\s+(?:right\s+)?(?:behind|beside|in\s+front)|"
    r"appears?|appearing|emerges?|emerging|reach(?:es|ing)?|grabs?|grabbing|watch(?:es|ing)?|glides?|gliding|"
    r"drifts?|drifting|steps?|stepping|walks?|walking|rises?|rising|peers?|peering|stares?|staring)\b", re.I)
# A relative clause about a habit, not this frame: "who never appears in daylight / in mirrors / to anyone but him".
HABIT_CLAUSE_RE = re.compile(
    r"^\W{0,3}(?:who|which|that)\s+(?:never|rarely|seldom|does\s+not|doesn['’]t)\s+(?:appears?|shows?\s+(?:up|herself)|"
    r"comes?\s+out)\s+(?!(?:in\s+(?:the\s+|this\s+)?(?:shot|frame|scene|image|picture|view)|on[\s-]?screen|here|at\s+all)"
    r"\b)(?:in|to|during|before|at|by|until|unless|except|when|on)\b", re.I)
# "not visible to Riya", "not shown to the guard": V11.20's negation, but only somebody in the story does not see it.
_AWARE_AFTER_NEGATION_RE = re.compile(rf"\s+(?:to|by)\s+(?!{_VIEWER}\b)", re.I)


def _present_after_scope(ep, n, prompt, m, entity=None, assume_her=False):
    """V11.22: a negation scoped to a picture inside the scene ('is not visible in the photo') followed by her
    presence in the room: the same sentence ('..., yet she stands behind him') or the next one ('She stands behind
    the protagonist.') when 'she' can only mean this ghost (assume_her: or another woman in the frame)."""
    a, b = _sentence_span(ep, n, m.start())
    tail = prompt[m.end():b]
    if QUALIFIED_ABSENCE_THEN_PRESENT_RE.match(tail):
        return True
    scope = SCOPED_NEGATION_RE.match(tail)
    if not scope or entity is None:
        return False
    room = re.search(rf"^[^.;]{{0,40}}?(?:[;,]|\bbut\b|\byet\b)\s*(?:but\s+|yet\s+)?she\s+{_IN_THE_ROOM}",
                     tail[scope.end():], re.I)
    if room and (_pronoun_is_ghost(ep, n, entity) or assume_her or
                 _she_beside_other(ep, n, entity, tail[scope.end() + room.end():])):
        return True                  # "does not appear in the photo; she is in the room, right behind the protagonist"
    nxt = next((sentence for x, y, sentence in ep.sentences[n] if x >= b), "")
    return bool(SHE_PRESENT_RE.match(nxt)) and (
        _pronoun_is_ghost(ep, n, entity) or _she_beside_other(ep, n, entity, nxt) or
        (assume_her and (entity.approved or entity.kind == "FEMALE")))


_PROTAGONIST_RE = re.compile(r"\bthe\s+(?:young\s+)?(?:protagonist|heroine|main\s+character)\b", re.I)


def _she_beside_other(ep, n, entity, clause):
    """V11.22: 'she' cannot be the women the clause places her next to: when every other person in frame n who may be
    'she' (the story's women and unlearned names; _others_in, with no female word or person of unknown gender left:
    "Riya's mother" is somebody else) is named right after the place or action, "She stands right behind Riya" (or
    "behind the protagonist and Riya"; "behind the protagonist" for a female protagonist the frame does not name)
    means the ghost."""
    if not (entity.approved or entity.kind == "FEMALE"):
        return False
    women, names, anonymous = _others_in(ep, n, _without_ghost(ep, n, entity))
    others = [c.pattern for c in women] + [re.compile(rf"\b{re.escape(name)}\b") for name in names]
    if _lead_woman_unnamed(ep, n):
        others.append(_PROTAGONIST_RE)       # a female protagonist the frame does not name: "behind the protagonist"
    if anonymous or not others:
        return False
    where = re.search(r"\b(?:behind|beside|over|above|next\s+to|in\s+front\s+of|close\s+to|toward|towards|near|at|onto|"
                      r"into|from|on|upon|against|around|grabs?|attacks?|chokes?|strangles?|seizes?|drags?|pulls?|"
                      r"pushes?|bites?|scratches?|claws?|touches?|follows?|stalks?|hunts?)\s+(.{0,40})", clause, re.I)
    return bool(where and all(o.search(where[1]) for o in others))


# V11.22: a body seen from behind or turned away ("she faces the wall", "she is turned away", "only her back is
# visible").
BACK_VIEW_RE = re.compile(
    r"\b(?:she|it)\s+(?:is\s+)?(?:still\s+)?(?:faces?|facing|turns?\s+away|turned\s+away|walks?\s+away|walking\s+away|"
    r"looks?\s+away)\b|\bher\s+back\s+(?:is\s+)?(?:turned|to|toward|towards|visible|shown)\b|\bonly\s+her\s+back\b",
    re.I)


# V11.22: her face is said not to be seen ("her face is not shown", "her face is never seen", ", her face never
# visible", "we never see her face").
HIDDEN_FACE_RE = re.compile(
    r"\b(?:her|its|the\s+ghost['’]s)\s+(?:[\w-]+\s+)?face\s+(?:(?:is|stays|remains|keeps)\s+)?(?:still\s+|completely\s+|"
    r"always\s+|fully\s+|entirely\s+)?"
    r"(?:not\s+(?:shown|visible|seen|revealed|in\s+(?:the\s+)?(?:frame|shot|view))|never\s+(?:shown|seen|visible|"
    r"revealed)|out\s+of\s+(?:frame|view|shot)|hidden|concealed|obscured|unseen|turned\s+away|averted|"
    r"in\s+(?:the\s+)?(?:dark|darkness|shadow|shadows)\b)|\b(?:her|its)\s+face\s+(?:cannot|can['’]t|could\s+not)\s+be\s+seen|"
    r"\b(?:we|you|the\s+(?:viewer|audience|camera))\s+(?:never|do\s+not|don['’]t|cannot|"
    r"can['’]t)\s+see\s+(?:her|its)\s+"
    r"face\b", re.I)
# V11.22: her body or her clothes are said not to be seen ("her clothes are not visible in the darkness", "her body is
# not shown, only her face"): that image shows no costume and never becomes the GHOST_COSTUME_ANCHOR.
_BODY_WORDS = (r"(?:body|clothes|clothing|garments?|dress|sar(?:ee|i)|outfit|attire|costume|robes?|gown|lehenga|"
               r"wardrobe)")
HIDDEN_BODY_RE = re.compile(
    rf"\b(?:her|its|the\s+ghost['’]s)\s+(?:[\w-]+\s+)?{_BODY_WORDS}(?:\s+(?:and|or)\s+(?:her\s+)?(?:[\w-]+\s+)?"
    rf"{_BODY_WORDS})?\s+(?:(?:is|are|stays?|remains?)\s+)?(?:still\s+|completely\s+|fully\s+|entirely\s+|always\s+)?"
    r"(?:not\s+(?:shown|visible|seen|revealed|in\s+(?:the\s+)?(?:frame|shot|view))|never\s+(?:shown|seen|visible|"
    r"revealed)|out\s+of\s+(?:frame|view|shot)|hidden|lost\s+in\s+(?:the\s+)?(?:darkness|dark|shadows?))", re.I)


def _hidden_part(ep, n, prompt, m):
    """V11.22: a part of the ghost named at m that is not shown while the same sentence, or the next one, places her in
    the frame ("The ghost's face is not shown; she stands with her back to the camera", "... as she floats toward
    him"): the PART_SUBJECT_NEGATED_RE match, or None. "The ghost's face is not shown." alone places nobody in the
    frame and reads as in V11.21."""
    a, b = _sentence_span(ep, n, m.start())
    tail = prompt[m.end():b]
    hit = PART_SUBJECT_NEGATED_RE.match(tail)
    if hit is None:
        return None
    rest = tail[hit.end():]
    if GHOST_BACK_RE.search(rest) or BACK_VIEW_RE.search(rest):
        return hit                                         # ", her back turned to the camera", "; she faces the wall"
    for she in re.finditer(r"\b(?:she|it)\b", rest, re.I):
        clause = re.split(r"[;,]", rest[she.end():], maxsplit=1)[0]
        if PRESENCE_RE.search(clause) and not NOT_NOW_RE.search(clause):
            return hit
    nxt = next((sentence for x, y, sentence in ep.sentences[n] if x >= b), "")
    return hit if SHE_PRESENT_RE.match(nxt) or BACK_VIEW_RE.match(nxt) else None


def _absent_mention(ep, n, prompt, m, declared_only=False, entity=None):
    """The ghost named at m is not in this image, read from its own clause (see GHOST_ABSENT_AFTER_RE).
    declared_only: only the explicit statements about the image (not V11.20's 'is gone', 'has vanished')."""
    a, b = _sentence_span(ep, n, m.start())
    tail, lead = prompt[m.end():b], prompt[a:m.start()]
    possessive = m[0][-2:] in ("'s", "’s") or tail[:2] in ("'s", "’s")
    departed = DEPARTED_THEN_PRESENT_RE.match(tail)
    if departed and re.search(r"\bshe\b", departed[0], re.I) and entity is not None and not _pronoun_is_ghost(
            ep, n, entity):
        departed = None                                    # "has left the room, and she stands alone": maybe Riya
    if HABIT_CLAUSE_RE.match(tail) or _present_after_scope(ep, n, prompt, m, entity) or departed:
        return False                                       # "who never appears in daylight, stands at the window"
    if possessive and _hidden_part(ep, n, prompt, m):
        return False                                       # "the ghost's face is not shown; she stands ...": a part
    if declared_only and SCOPED_NEGATION_RE.match(tail):
        return False                                       # "does not appear in the photo": not about this image
    if (GHOST_ABSENT_AFTER_RE.match(tail) or GHOST_ABSENT_BEFORE_RE.search(lead) or
            (not possessive and VIEWER_NEVER_SEES_RE.search(lead))):
        return True
    if declared_only:
        return False
    if TOLD_OF_RE.match(tail):
        return True                                        # "is mentioned in the dialogue" (V11.22)
    near = prompt[m.end():m.end() + 50]
    old = NEGATION_AFTER_RE.search(near)
    if old and re.search(r"\bnot\s+(?:visible|shown)$", old[0], re.I) and _AWARE_AFTER_NEGATION_RE.match(
            near[old.end():]):
        return False
    if old and re.match(r"(?:-|\s+near\b)", near[old.end():]) and re.search(r"\b(?:absent|nowhere)$", old[0], re.I):
        return False                                       # "absent-minded", "nowhere near the protagonist"
    if old and re.search(r"\b(?:shown|visible|present)$", old[0], re.I) and re.match(
            rf"\s+(?:as\s+{_AS_LOOK}|like\s+(?:a|an|the)\b)", prompt[m.end() + old.end():m.end() + old.end() + 80], re.I):
        return False                                       # "not shown as a skeleton / as human": how she looks
    if old and re.search(r"\b(?:frame|scene|shot|image|room)$", old[0], re.I) and re.match(r"['’]s\b|\s+of\b",
                                                                                           near[old.end():]):
        return False                                       # "not in the frame's center": a part of the image
    return bool(old)


def _declared_absent(ep, n, entity):
    """A mention of the ghost in frame n states that it is not in this image ('The WO GALI ghost is not in this
    shot'): then no other mention of it in the frame shows it, unless a part of it is explicitly shown."""
    return bool(_declared_absence(ep, n, entity))


# V11.22: "he says that she ...", "Riya fears that she ...": reported, believed or feared, not this frame ("realizes
# that she stands right behind him" is a fact of this frame).
_REPORTED_THAT_RE = re.compile(
    r"\b(?:says?|said|thinks?|thought|believes?|believed|claims?|claimed|insists?|insisted|knows?|knew|hopes?|hoped|"
    r"fears?|feared|swears?|swore|whispers?|whispered|warns?|warned|explains?|explained|tells?\s+\w+|told\s+\w+|"
    r"feels?|felt|is\s+sure|was\s+sure|dreams?|dreamt|dreamed|imagines?|imagined|remembers?|remembered|"
    r"learns?|learnt|learned|hears?|heard|reads?|adds?|added)\s+that\s*$", re.I)


def _she_subjects(ep, n, entity, prompt, assume_her=False):
    """V11.22: 'she' as the subject of a clause after a mention of this ghost in frame n, when 'she' can only mean the
    ghost (the only woman in the frame). With another woman in the frame nothing is resolved; assume_her lists the
    clauses anyway, to find the ones whose meaning depends on who 'she' is (see _unsure_pronoun)."""
    named = [m for rx in entity.res for m in rx.finditer(prompt) if not _policy_sentence(ep, n, m.start())]
    female = entity.approved or entity.kind == "FEMALE"
    if not named or not (_pronoun_is_ghost(ep, n, entity) or (assume_her and female)):
        return []
    first = min(m.start() for m in named)
    out = []
    for m in SHE_SUBJECT_RE.finditer(prompt, first):
        hit = re.compile(r"she\b", re.I).match(prompt, m.start("she"))
        if (hit is not None and not _policy_sentence(ep, n, hit.start()) and
                not _REPORTED_THAT_RE.search(prompt[max(0, hit.start() - 60):hit.start()])):
            out.append(hit)
    return out


# V11.22: a woman hidden before "no part of her is visible" ("Riya is completely hidden; no part of her ...").
_CONCEALED_RE = re.compile(r"\b(?:hides?|hiding|hidden|crouch(?:es|ing)?\s+(?:behind|under|beneath|inside)|"
                           r"sleeps?\s+under|lies\s+under|lying\s+under|curl(?:s|ed)?\s+up\s+(?:under|beneath|behind|"
                           r"inside)|covered|buried|wrapped|"
                           r"concealed|tucked|huddles?\s+(?:under|behind|beneath))\b", re.I)
# ... and a 'her' that somebody looks for ("Riya cannot see her", "Riya searches the room, but").
_SEES_HER_RE = re.compile(r"\b(?:see|sees|seeing|find|finds|notice|notices|spot|spots)\s+her\b|\b(?:stares?|staring|"
                          r"looks?|looking|searches|searching|search|peers?|peering|gazes?|scans?|checks?)\b[^;]*\b"
                          r"(?:yet|but|however|though)\b[\s,]*$", re.I)


def _to_a_person(ep, text):
    """V11.22: text opens with "to/by <a person>" ("visible to the guard", "by Riya"); not "to the naked eye" or "by
    the dim candlelight"."""
    m = re.match(rf"\s+(?:to|by)\s+(?!{_VIEWER}\b)((?:the\s+|his\s+|her\s+|their\s+|an?\s+)?(?:[\w'’-]+\s+){{0,3}}"
                 r"[\w'’-]+)", text, re.I)
    if not m:
        return False
    # the head of the phrase: "the light of his torch" is a light, "the protagonist's flashlight" a flashlight
    who = re.split(r"\s+(?:of|from|in|on|at|with|through|under|behind|near|and|as|while|who|which|that)\b", m[1],
                   maxsplit=1, flags=re.I)[0]
    who = re.sub(r"^.*['’]s\s+", "", who)
    if re.search(r"\b(?:light|lights|glow|gleam|beam|lamp|lamps|lantern|lanterns|torch|flashlight|candle|candles|"
                 r"candlelight|moonlight|torchlight|lamplight|eye|eyes|camera|lens|darkness|shadows?|mist|fog|"
                 r"smoke)\b", who, re.I):
        return False
    return bool(PERSON_PHRASE_RE.search(who) or NEUTRAL_PERSON_RE.search(who) or _FEMALE_IN_FRAME_RE.search(who) or
                GHOST_MALE_RE.search(who) or any(c.pattern.search(who) for c in ep.characters.values()) or
                GENERIC_GHOST_RE.search(who) or any(rx.search(who) for e in ep.ghosts for rx in e.res) or
                re.search(r"\b[A-Z][a-z]{2,}\b", who))


def _declared_absence(ep, n, entity, assume_her=False):
    """The words that state the ghost is not in this image, or ''. A mention ('The WO GALI ghost is not in this shot'),
    a clause whose subject 'she' can only mean her ('She remains off-screen.') or 'No part of her is visible' (V11.22).
    No other mention of her in the frame then shows her, unless a part of her is explicitly shown.
    assume_her: also read 'she' and 'her' after her first mention as her although another woman is in the frame."""
    prompt = _masked(ep.items[n])
    candidates = [m for rx in entity.res for m in rx.finditer(prompt)]
    sure = _pronoun_is_ghost(ep, n, entity)

    def somebody_else(pos):
        # assume_her: "Riya is completely hidden; no part of her is visible": a woman hidden in the sentence before the
        # pronoun, and no mention of the ghost there, makes the pronoun hers (not "Riya cannot see her; no part of
        # her").
        a, _ = _sentence_span(ep, n, pos)
        before = _without_ghost(ep, n, entity)[a:pos]
        return (not any(a <= m.start() < pos for m in candidates) and _CONCEALED_RE.search(before) is not None and
                not _SEES_HER_RE.search(before) and any(_others_in(ep, None, before)))

    def ghost_by_binding(pos):
        # "Riya cannot see her; no part of her is visible", "Riya searches the room, but no part of her is visible":
        # with Riya the only other 'she' in the frame, the 'her' Riya looks for is the ghost.
        a, _ = _sentence_span(ep, n, pos)
        women, names, anonymous = _others_in(ep, n, _without_ghost(ep, n, entity))
        return (not anonymous and len(women) + len(names) == 1 and
                _SEES_HER_RE.search(_without_ghost(ep, n, entity)[a:pos]) is not None)

    for m in candidates + _she_subjects(ep, n, entity, prompt, assume_her):
        if _policy_sentence(ep, n, m.start()):
            continue
        if not sure and m[0].lower() == "she" and somebody_else(m.start()):
            continue
        if (_absent_mention(ep, n, prompt, m, declared_only=True, entity=entity) and
                not _contrast_part(*_part_window(ep, n, prompt, m), entity=entity, ep=ep, n=n)):
            a, b = _sentence_span(ep, n, m.start())
            return " ".join(prompt[m.start():b].split())[:120]
    first = min((m.start() for m in candidates if not _policy_sentence(ep, n, m.start())), default=len(prompt))
    for a, b, sentence in ep.sentences[n]:
        if _policy_sentence(ep, n, a):
            continue
        for hit in NO_PART_RE.finditer(_masked(sentence)):
            if _to_a_person(ep, sentence[hit.end():]):
                continue                                   # "no part of her is visible to the guard": hidden from him
            who = hit["who"] or hit["who2"] or ""
            her = who.lower() == "her" and (sure or ghost_by_binding(a + hit.start()) or (
                assume_her and (entity.approved or entity.kind == "FEMALE") and a + hit.start() > first and
                not somebody_else(a + hit.start())))
            if her or _names_ghost(who, entity):
                clause = re.split(r"[;:]", sentence[hit.start():], maxsplit=1)[0]
                return " ".join(clause.split())[:120] if who.lower() == "her" else " ".join(sentence.split())[:120]
    return ""


def _frame_person(phrase, ep):
    """The phrase names a person (its head word), not a body part or an object of somebody ('the protagonist's phone
    screen', 'her eyes')."""
    phrase = FRAME_SUBJECT_END_RE.split(phrase, maxsplit=1)[0].strip(" '\"“”")
    words = re.findall(r"[\w'’-]+", phrase)
    if not words or FRAME_PART_HEAD_RE.search(words[-1]):
        return False
    if PERSON_PHRASE_RE.fullmatch(words[-1]):
        return True
    return any(not phrase[hit.end():].strip() for c in ep.characters.values() if not c.ghost
               for hit in c.pattern.finditer(phrase))


def _frame_excludes(ep, n, entity):
    """A sentence of frame n says that only somebody else is visible, or that no supernatural figure is present."""
    for a, b, sentence in ep.sentences[n]:
        if _policy_sentence(ep, n, a):
            continue
        if NO_SUPERNATURAL_RE.search(sentence):
            return True
        for m in FRAME_ONLY_RE.finditer(sentence):
            who = m["a"] or m["b"] or m["c"] or m["d"] or m["e"] or ""
            if _names_ghost(who, entity):
                continue                                   # the ghost is (one of) those visible
            rest = re.split(r"[.;!?]", sentence[m.end():], maxsplit=1)[0]
            # "... at first glance, but the ghost stands in the corner", "... in the frame with the ghost": the ghost
            # itself follows the contrast or co-presence word.
            if any(_seen_after_contrast(window, entity)
                   for t in FRAME_TOGETHER_RE.finditer(rest)
                   for window in [rest[t.end():] if t[0].strip(" ,").lower() not in (
                       "with", "beside", "alongside", "next to", "together with") else rest[t.end():t.end() + 30]]):
                continue
            # Each person named as the only one visible; a body part or an object of somebody ("only her fingers
            # are visible", "only the protagonist's phone screen is visible") does not say who else is in the frame.
            if any(_frame_person(p, ep) for p in re.split(r",|\band\b", who) if p.strip()):
                return True
    return False


def _lead_woman_unnamed(ep, n):
    """V11.22: the story's main character is a woman whom frame n does not name (a learned main character, or a woman
    described in IMG-01 unless IMG-01 names a learned woman whom frame n names too): its 'she' may be her."""
    women = [c for c in ep.characters.values() if not c.ghost and any(FEMALE_PERSON_RE.search(d) for d in c.descs)]
    if any(c.main and not ep.mentions(n, c) for c in women):
        return True
    if n == 1 or 1 not in ep.items or any(ep.mentions(1, c) and ep.mentions(n, c) for c in women):
        return False                 # IMG-01's woman is named in frame n too ("She stands right behind Riya")
    base = _masked(ep.items[1])
    for e in ep.ghosts:
        for rx in e.res:
            base = rx.sub(lambda x: " " * len(x[0]), base)
    return bool(_FEMALE_IN_FRAME_RE.search(base))


def _rescue(ep, n, entity, prompt, m):
    """V11.22: a mention of the ghost as a sound or a story ('The scream of the ghost fills the corridor') that the
    same sentence goes on to show ('; her furious face looms inches from his'). -> 'ghost' (a sighting), 'other' (the
    'she'/'her' is the woman named before it in the sentence: "Riya's mother talks about the ghost as she sits"),
    'unclear' (somebody else in the frame may be 'she': a diagnostic) or None (nothing shows her: "Only the sound of
    the ghost is heard as she ...", "as she wails", "as she walks across the floor above")."""
    a, b = _sentence_span(ep, n, m.start())
    rest = prompt[m.end():b]
    acts = SHE_ACTS_RE.search(rest)
    if acts is None:
        return None
    own = acts[0] + re.split(r"[;,.]|\b(?:while|and|but|as)\b", rest[acts.end():], maxsplit=1)[0]
    if OFFSTAGE_RE.search(own) and not _ENTRANCE_RE.search(own):
        return None                                        # "as she walks across the floor above"
    upto = m.end() + acts.start() + re.match(r"(?:[;,:]|\w+)\s*", acts[0]).end()
    if _REPORTED_THAT_RE.search(prompt[max(a, upto - 60):upto]):
        return None                                        # "his grandfather says that she stands at the well"
    after = rest[acts.start():]
    if NOT_NOW_RE.search(re.split(r"[;.]", after[1:], maxsplit=1)[0]) or REPORTED_SPEECH_RE.search(after):
        return None                                        # "as she walks the corridors every night"
    if re.match(r"\W*only\b", prompt[a:m.start()], re.I) and re.match(r"\W*(?:is|are)\s+(?:only\s+)?heard\b",
                                                                     rest, re.I):
        return "unclear"                                   # "Only the whisper of the ghost is heard as she stands ..."
    if acts[0].startswith(":") and SPEECH_BEFORE_COLON_RE.search(prompt[a:m.end() + acts.start() + 1]):
        return "unclear"                                   # "understands the warning about the ghost: she stands ..."
    if _pronoun_is_ghost(ep, n, entity) or _she_beside_other(ep, n, entity, after):
        return "ghost"
    pron = m.end() + acts.start() + re.search(r"\b(?:she|her)\b", acts[0], re.I).start()
    ghostly = _GHOSTLY_ACTION_RE.search(acts[0]) or GHOSTLY_PART_RE.search(acts[0])
    before = _without_ghost(ep, n, entity)[a:pron]
    women, names, anonymous = _others_in(ep, None, before)
    named_woman = any(re.search(rf"\b{re.escape(x)}\b[^.;:!?]{{0,30}}?\b(?:her|herself)\b", before) for x in names)
    if not ghostly and (women or named_woman or _FEMALE_IN_FRAME_RE.search(before)):
        return "other"               # a woman named before 'she' in the sentence: "Riya tells her roommate ... as she"
    return "unclear"


def _entity_mentions(ep, n, entity):
    """Visible-candidate mentions of one ghost in one prompt (policy lines, negations, memories and mentions the
    image does not show removed)."""
    prompt, found = _masked(ep.items[n]), []
    dropped = []                     # spans of negated or absent mentions: a word inside them ("ghost" in "the ghost
    for rx in entity.res:            # woman is off-screen") is no sighting of its own
        for m in rx.finditer(prompt):
            if _policy_sentence(ep, n, m.start()) or NEGATION_BEFORE_RE.search(prompt[max(0, m.start() - 40):m.start()]):
                dropped.append((m.start(), m.end()))
                continue
            if (NONVISUAL_LEAD_RE.search(prompt[max(0, m.start() - 60):m.start()]) and
                    _rescue(ep, n, entity, prompt, m) != "ghost"):
                dropped.append((m.start(), m.end()))       # "Only the sound of the ghost is heard" (V11.22)
                continue
            if (_absent_mention(ep, n, prompt, m, entity=entity) and
                    not _contrast_part(*_part_window(ep, n, prompt, m), entity=entity, ep=ep, n=n)):
                dropped.append((m.start(), m.end()))
                continue
            if rx is GENERIC_GHOST_RE:
                if _not_a_ghost(prompt, m) or any(rx2.search(prompt[max(0, m.start() - 40):m.end() + 40])
                                                  for rx2 in ep.alias_res if entity.key != "wo_gali"):
                    continue
                # V11.23 (Test C): "a second ghost", "another ghost" is by its own words not this ghost.
                if OTHER_GHOST_LEAD_RE.search(prompt[max(0, m.start() - 40):m.start()]):
                    continue
                # A generic word inside a named ghost's description ("the red bride, a tall female ghost in ...")
                # is part of that mention, whichever ghost it is.
                start = next((x for x, y, _ in ep.sentences[n] if x <= m.start() < y), 0)
                lead = prompt[max(start, m.start() - 160):m.start()]
                if any(e.char is not None and e.char.pattern.search(lead) for e in ep.ghosts):
                    continue
            if entity.char is not None and OWNER_OF_RE.search(prompt[max(0, m.start() - 40):m.start()]):
                continue
            found.append(m)
    found = [m for m in found if not any(a < m.end() and m.start() < b for a, b in dropped)]
    found.sort(key=lambda m: m.start())
    unique, last = [], -1
    for m in found:
        if m.start() < last:
            continue
        # "the ghost woman, an adult female ghost with ..." names one ghost once: a generic word inside the
        # description of a mention already kept in this sentence is not a second sighting.
        start = next((x for x, y, _ in ep.sentences[n] if x <= m.start() < y), 0)
        if unique and GENERIC_GHOST_RE.fullmatch(m[0]) and unique[-1].start() >= start and \
                m.start() - unique[-1].end() < 160:
            continue
        unique.append(m)
        last = m.end()
    return unique


def _entity_named(ep, n, entity):
    return bool(_entity_mentions(ep, n, entity))


DESCRIPTIVE_AFTER_RE = re.compile(
    r"^(?:\s+[\w'’-]+)?\s*(?:,\s+(?:an?|the same)\s|(?:\s+|,\s*)(?:with|in|wearing|dressed in|clad in)\s+(?:[\w'’-]+[ ,]+){4,})",
    re.I)


POSITIONAL_LEAD_RE = re.compile(r"\b(?:where|toward|towards|at|to|into|from|of)\s+(?:the\s+)?$", re.I)


def _descriptive(prompt, m):
    """The mention carries its own description: an appositive or a with/in/wearing phrase of five or more words."""
    return bool(DESCRIPTIVE_AFTER_RE.match(prompt[m.end():m.end() + 200]))


def _prominent(ep, n, m, level):
    """A mention that can make an image the ghost's anchor: it describes the ghost, frames its face, or is the
    subject of a sentence written only for this image (not a repeated layout line such as 'where X stands')."""
    prompt = ep.items[n]
    if level == "FACE" or _descriptive(prompt, m):
        return True
    a, b, sentence = next(((a, b, s) for a, b, s in ep.sentences[n] if a <= m.start() < b), (0, 0, ""))
    unique = ep.sentence_df[" ".join(sentence.split())] <= 1
    if level in ("PARTIAL", "SHADOW", "REFLECTION"):
        return unique              # "the pale hand of the ghost grips ..." is the subject of its own shot
    return unique and not POSITIONAL_LEAD_RE.search(prompt[max(a, m.start() - 25):m.start()])


def _possessive_evidence(tail):
    """The possessive phrase after "the ghost's" (tail): None (no evidence noun in it, or a part of her body shows),
    ('evidence' | 'trace' | 'unclear', what, words)."""
    only = FIGURE_IS_SHADOW_RE.match(tail)
    if only:
        return "evidence", only["what"].lower(), " ".join(tail[:only.end()].split())   # "figure is only a shadow"
    near = GHOST_EVIDENCE_NEAR_RE.match(tail)
    if near is None:
        return None
    words = near["words"]
    tokens = re.findall(r"[\w'’-]+", words)
    what = " ".join(near["what"].lower().split())
    text = " ".join(tail[:near.end() + 40].split())
    as_verb = EVIDENCE_AS_VERB_RE.match(tail[near.end():])
    body = [t for t in tokens if BODY_WORD_RE.fullmatch(t)]
    if body:
        if as_verb or not BODY_WORD_RE.fullmatch(tokens[-1]):
            return None                  # "the ghost's finger traces a symbol", "the ghost's feet leave wet prints"
        if (re.search(r"prints?$", what) and all(not BODY_WORD_RE.fullmatch(t) for t in tokens[:-1]) and
                all(not re.fullmatch(_NOT_A_MODIFIER, t, re.I) for t in tokens) and
                PRINTS_THEN_RE.match(tail[near.end():])):
            return "trace", what, text   # "the ghost's bloody thumb prints smear the mirror" (not "... prints words")
        return "unclear", what, text     # "the ghost's cold, bony thumbs trace circles", "bloody knee traces"
    clean = all(not re.fullmatch(_NOT_A_MODIFIER, t, re.I) for t in tokens)
    spaced = re.search(r"\s", what) is not None          # "finger prints": a noun only before PRINTS_THEN_RE
    if clean and not as_verb and len(tokens) <= 6 and (not spaced or PRINTS_THEN_RE.match(tail[near.end():])):
        return "evidence", what, text
    # "long and thin shadow", "presence casts shadows", "icy touch leaves a trace", "wail echoes through the shadows"
    return "unclear", what, text


def _evidence_reading(ep, n, m, entity):
    """V11.23 (Requirement 19): mention m names only the ghost's shadow, silhouette or outline ("the ghost's long
    shadow", "the silhouette of the ghost": SHADOW, no portraits and no anchor) or a trace of her ("the ghost's muddy
    footprints", "a handprint of the ghost": NONE). -> None when m names the ghost herself, else
    (level, reading, words, what). Nothing is guessed:
    - 'verb': the possessive phrase cannot be read as her shadow or trace for certain (_possessive_evidence).
    - 'unclear': a 'she' or 'her' in the frame may be her ("... as she steps inside", "She stands in the doorway",
      "... behind Riya as she sits frozen"); only a protagonist's possessive 'her' in a sentence that does not name a
      ghost is certainly somebody else (_somebody_else). The pronoun step applies to a female ghost only.
    - 'other': nothing in the frame may show more of her.
    ghost_sighting makes 'verb' and 'unclear' a BLOCK_FOR_REVIEW diagnostic when nothing else of her is visible
    (_unclear_evidence); naming her ("the WO GALI ghost steps inside") or a REF line decides."""
    prompt = _masked(ep.items[n])
    a, b = _sentence_span(ep, n, m.start())
    lead, tail = prompt[a:m.start()], prompt[m.end():b]
    possessive = m[0][-2:] in ("'s", "’s") or tail[:2] in ("'s", "’s")
    after = _possessive_evidence(tail) if possessive else None
    before = None if after else GHOST_EVIDENCE_BEFORE_RE.search(lead[-50:])
    if not (after or before) and possessive and re.match(r"(?:['’]s)?\s*[,)—–-]", tail):
        before = GHOST_EVIDENCE_APPOSITIVE_RE.search(lead[-50:])    # "A long shadow, the ghost's, falls ..."
    if before and before["what"].lower().startswith("trace") and possessive and TRACE_OF_HER_RE.match(tail):
        before = None                    # "a faint trace of the ghost's face appears in the mirror": her face
    if not (after or before):
        return None
    what = after[1] if after else " ".join(before["what"].lower().split())
    level = "SHADOW" if SHADOW_WORDS_RE.fullmatch(what) else "NONE"
    if after and after[0] == "unclear":
        return level, "verb", " ".join((m[0] + tail[:GHOST_EVIDENCE_NEAR_RE.match(tail).end() + 40]).split())[:120], what
    if entity is None or not (entity.approved or entity.kind == "FEMALE"):
        return level, "other", "", what
    who = re.match(r"\s*,?\s*(?:who|whose|whom)\b", tail) if before else None
    if who:
        return level, "unclear", " ".join(tail[who.start():].strip(" ,;:").split())[:120], what
    if after:
        phrase = FIGURE_IS_SHADOW_RE.match(tail) or GHOST_EVIDENCE_NEAR_RE.match(tail)
        own = (m.start(), m.end() + phrase.end())                 # the evidence phrase itself (R7-01)
    else:
        own = (m.start() - len(lead[-50:]) + before.start(), m.end())
    for pos, kind, words in _she_her_hits(ep, n, prompt, own):
        if not _somebody_else(ep, n, entity, prompt, pos, kind):
            return level, "unclear", words, what
    loose = _loose_figure(ep, n, entity, prompt, own)
    if loose:
        return level, "unclear", loose, what
    return level, "other", "", what


def _loose_figure(ep, n, entity, prompt, own):
    """Words in frame n (outside the evidence phrase own and policy lines) that may be the ghost herself after all: a
    part of a body nobody owns at the head of a clause, or a woman or person whom the story does not name ("A woman
    in a white sari stands behind Ravi"). -> those words, or ''."""
    clean = _without_ghost(ep, n, entity)
    for x in LOOSE_PART_RE.finditer(clean):
        start = x.start("part")
        if own[0] <= start < own[1] or _policy_sentence(ep, n, start):
            continue
        if re.search(r"['’]s\b|\b(?:his|her|their|its|my|your|our)\b", x["lead"], re.I):
            continue                         # "Ravi's hand trembles", "his eyes widen"
        known = {w.lower() for c in ep.characters.values() for w in c.key.split()}
        if any(re.fullmatch(_NOT_A_MODIFIER, t, re.I) or t.lower() in known
               for t in re.findall(r"[\w'’-]+", x["lead"])):
            continue                         # "Ravi raises a hand": somebody's own hand, not a loose part
        a, b = _sentence_span(ep, n, start)
        return " ".join(prompt[x.start("lead") if x["lead"] else start:b].strip(" ,;:").split())[:120]
    outside = clean[:own[0]] + " " * (own[1] - own[0]) + clean[own[1]:]
    for x in SOMETHING_RE.finditer(outside):
        if not _policy_sentence(ep, n, x.start()):
            a, b = _sentence_span(ep, n, x.start())
            return " ".join(prompt[x.start():b].strip(" ,;:").split())[:120]
    _, _, anonymous = _others_in(ep, None, outside)
    if anonymous:
        hit = _FEMALE_IN_FRAME_RE.search(outside) or NEUTRAL_PERSON_RE.search(outside)
        if hit is not None and not _policy_sentence(ep, n, hit.start()):
            a, b = _sentence_span(ep, n, hit.start())
            return " ".join(prompt[hit.start():b].strip(" ,;:").split())[:120]
    return ""


def _she_her_hits(ep, n, prompt, own):
    """(start, 'she' | 'her', words) of every 'she' and every 'her' in frame n outside the evidence phrase own
    (start, end) and outside policy lines (SHE_CLAUSE_RE, HER_WORD_RE)."""
    out = []
    read = set()
    for h in SHE_CLAUSE_RE.finditer(prompt):
        read.add(h.start())
        if own[0] <= h.start() < own[1] or _policy_sentence(ep, n, h.start()):
            continue
        a, b = _sentence_span(ep, n, h.start())
        gone = SHE_NOT_VISIBLE_RE.match(prompt[h.start():b])
        if gone and not CONTRAST_AFTER_RE.search(prompt[h.start() + gone.end():b]) and not (
                PRESENCE_RE.search(prompt[h.start() + gone.end():b]) or
                re.search(rf"\b{_SHOWN_ACTION_ING}\b", prompt[h.start() + gone.end():b], re.I)):
            continue                         # "she is not in the frame" (not "..., but stands behind", ", standing ...")
        if re.fullmatch(rf"{_SOUND_VERB}(?:s|es|ed|ing)?", h["verb"].lower()) and SOUND_ONLY_AFTER_RE.match(
                prompt[h.end():b]):
            continue                         # "while she screams", "she screams somewhere in the house"
        out.append((h.start(), "she", " ".join(prompt[h.start():b].strip(" ,;:").split())[:120]))
    for h in SHE_WORD_RE.finditer(prompt):       # "She — pale and dripping — stands", "She… stands"
        if h.start() in read or own[0] <= h.start() < own[1] or _policy_sentence(ep, n, h.start()):
            continue
        a, b = _sentence_span(ep, n, h.start())
        out.append((h.start(), "she", " ".join(prompt[h.start():b].strip(" ,;:").split())[:120]))
    for h in HER_WORD_RE.finditer(prompt):
        if own[0] <= h.start() < own[1] or _policy_sentence(ep, n, h.start()):
            continue
        a, b = _sentence_span(ep, n, h.start())
        out.append((h.start(), "her", " ".join(prompt[h.start():b].strip(" ,;:").split())[:120]))
    return sorted(out)


def _known_woman(ep, text):
    """A woman of the story (a character described as a woman) or a female person word is named in text (not "girls'
    hostel")."""
    return any(c.pattern.search(text) for c in ep.characters.values()
               if not c.ghost and any(FEMALE_PERSON_RE.search(d) for d in c.descs)) or \
        bool(_FEMALE_IN_FRAME_RE.search(text))


def _somebody_else(ep, n, entity, prompt, pos, kind):
    """The 'her' at pos is certainly somebody else's: it is a possessive right after "in", "with" or "wearing" (her
    clothes or things: "Riya, in her yellow kurta, sits on the bed") in a sentence that names no ghost and no 'she',
    has no other 'her' used as an object and no "hers", no ghostly word, and names a known woman before it.
    A 'she' is never resolved to somebody else here, and nothing is when nobody else in the frame can be 'she'."""
    if kind != "her" or _pronoun_is_ghost(ep, n, entity):
        return False
    a, b = _sentence_span(ep, n, pos)
    sentence = prompt[a:b]
    if any(rx.search(sentence) for e in ep.ghosts for rx in e.res) or any(rx.search(sentence) for rx in entity.res):
        return False                         # a sentence about a ghost (the evidence sentence included)
    if re.search(r"\bshe(?:['’](?:s|ll|d))?\b", sentence, re.I):
        return False
    for x in re.finditer(r"\bhers?\b", sentence, re.I):
        if x[0].lower() == "hers" or OBJECT_HER_AFTER_RE.match(sentence[x.end():]):
            return False                     # "Riya cannot take her eyes off her", "as Riya sees her standing"
    if not re.search(r"\b(?:in|with|wearing)\s+$", prompt[max(a, pos - 12):pos], re.I):
        return False                         # "Riya stares at her twisted face", "Riya screams as her fingers close ..."
    if (_GHOSTLY_ACTION_RE.search(sentence) or GHOSTLY_PART_RE.search(sentence) or GHOSTLY_PLACE_RE.search(sentence)):
        return False
    return _known_woman(ep, _without_ghost(ep, n, entity)[a:pos])


def _who_else(ep, n, entity):
    """Who else in frame n may be 'she' (for a diagnostic): the story's women or unlearned names in it, the female
    protagonist the frame does not name, or another person."""
    women, names, _ = _others_in(ep, n, _without_ghost(ep, n, entity))
    people = [c.label for c in women] + names
    return (" or ".join(people[:2]) if people else "the story's female protagonist" if _lead_woman_unnamed(ep, n) else
            "another person in the frame")


def _unclear_evidence(ep, n, entity, mentions):
    """V11.23: the mentions name only her shadow or a trace of her and a 'she'/'her' in the frame may show her herself
    or be somebody else ("The ghost's shadow falls across the bed while she watches the door in terror", "...'s
    silhouette fills the doorway as she watches Ravi"): a diagnostic, or ''."""
    for m in mentions:
        reading = _evidence_reading(ep, n, m, entity)
        if reading is not None and reading[1] == "verb":
            return (f'unclear ghost visibility: IMG-{n:02d}: in "{reading[2]}" the word "{reading[3]}" may be a trace '
                    f"or shadow of {entity.label} or what a part of it does (say whose part it is and what is visible)")
        if reading is not None and reading[1] == "unclear":
            other = "" if _pronoun_is_ghost(ep, n, entity) else f" or be about {_who_else(ep, n, entity)}"
            return (f'unclear ghost visibility: IMG-{n:02d} names only the {reading[3]} of {entity.label}, but '
                    f'"{reading[2]}" may show her herself{other}')
    return ""


def _mention_visibility(ep, n, m, res, entity=None):
    """(level, face hidden, face shown) for one mention, read from its own clause and the words just before it."""
    prompt = ep.items[n]
    a, b, sentence = next(((a, b, s) for a, b, s in ep.sentences[n] if a <= m.start() < b), (0, len(prompt), prompt))
    lead, tail = prompt[a:m.start()], prompt[m.end():b]
    clause_lead = re.split(r";|\b(?:while|whereas|but|as|when)\b", lead)[-1]
    own = _ghost_clauses(ep, prompt[m.start():b], res) or tail
    hidden_face = bool(GHOST_BACK_RE.search(own) or GHOST_BACK_RE.search(clause_lead[-120:]))
    possessive = m[0][-2:] in ("'s", "’s") or tail[:2] in ("'s", "’s")
    # V11.23: only her shadow or silhouette (SHADOW) or a trace of her (no sighting); a 'she' or 'her' in the frame
    # that may show her herself is a diagnostic in ghost_sighting (_unclear_evidence), never a sighting.
    reading = _evidence_reading(ep, n, m, entity)
    if reading is not None:
        return reading[0], False, False
    face = bool(GHOST_FACE_BEFORE_RE.search(lead[-30:]) or (possessive and GHOST_FACE_AFTER_RE.match(tail)) or
                re.match(r"\s+face\b", tail) or TURN_FACE_RE.match(tail))          # "a gaunt ghost face"
    # V11.22: a hidden part of a present ghost ("the ghost's face is not shown; she stands with her back to the
    # camera").
    hidden_part = _hidden_part(ep, n, _masked(prompt), m) if possessive else None
    if hidden_part and hidden_part["part"].lower() in _FACE_PARTS:
        return "BODY", True, False
    negated = PART_SUBJECT_NEGATED_RE.match(tail) if possessive else None
    if negated and negated["part"].lower() in _FACE_PARTS:
        face, hidden_face = False, True                    # V11.22: "the ghost's face is never shown": no face seen
    # V11.22: absent from a picture inside the scene, then present in the room: read the rest of the clause.
    present_in_room = _present_after_scope(ep, n, _masked(prompt), m, entity)
    # Not in the image itself, or behind a door or window, while a contrast clause shows one part of it: that part.
    absent = _absent_mention(ep, n, _masked(prompt), m, entity=entity)
    if absent or GHOST_BEYOND_AFTER_RE.match(tail):
        part = (_contrast_part(*_part_window(ep, n, _masked(prompt), m), entity=entity, ep=ep, n=n) if absent else
                _contrast_part(tail, entity=entity, ep=ep, n=n))
        if part:
            return part, False, False
        if absent:
            return "NONE", False, False
    if (GHOST_HIDDEN_AFTER_RE.match(tail) and not GHOST_BACK_RE.search(tail[:60]) and not hidden_part and
            not present_in_room):
        return "HIDDEN", hidden_face, False
    obj = GHOST_OBJECT_AFTER_RE.match(tail) if possessive else None
    if obj and not GHOST_PART_AFTER_RE.match(tail) and not GHOST_FACE_AFTER_RE.match(tail):
        rest = re.split(r"[;,]|\b(?:while|whereas|but|as|when|and)\b", tail[obj.end():])[0]
        if STATIC_OBJECT_RE.search(rest):
            return "NONE", hidden_face, False      # a belonging left somewhere; a worn one reads as a mention
    part = GHOST_PART_BEFORE_RE.search(lead[-40:])
    if part:
        word = part["part"].lower()
        level = ("SHADOW" if word in ("shadow", "silhouette", "shape", "outline", "blur") else
                 "REFLECTION" if word == "reflection" else "PARTIAL")
        return level, hidden_face, False
    if GHOST_PART_AFTER_RE.match(tail) and not GHOST_FACE_AFTER_RE.match(tail) and not hidden_part:
        return "PARTIAL", hidden_face, False
    if (REFLECTION_CUE_RE.search(lead) or REFLECTION_AFTER_RE.match(tail)) and not present_in_room:
        return "REFLECTION", hidden_face, face             # (V11.22: not the mirror she is absent from)
    near = clause_lead[-90:] + " " + tail[:90]
    if CLOSE_UP_RE.search(sentence):
        if BODY_PART_WORD_RE.search(near) and not face:
            return "PARTIAL", hidden_face, False
        if not hidden_face and (face or FACE_WORD_RE.search(own[:160])):
            return "FACE", False, True
    if face and not hidden_face:
        return "FACE", False, True
    if GHOST_DISTANT_RE.search(clause_lead[-110:]) or re.match(r"\s*,?\s*(?:small|tiny|far)\b", tail) or \
            DISTANT_TAIL_RE.search(own[:140]):
        return "DISTANT", hidden_face, False
    if hidden_face:
        return "BODY", True, False
    return "FULL", False, False


def ghost_sighting(ep, n, entity):
    """One ghost in one image: visibility (FULL, FACE, BODY, DISTANT, REFLECTION, PARTIAL, SHADOW, HIDDEN, NONE)
    and, when its face is seen, whether its own clauses describe a furious or a calm face."""
    mentions = _entity_mentions(ep, n, entity)
    if not mentions:
        # V11.22: named only as a memory, a sound or a story, then placed in the frame by a clause whose subject 'she'
        # can only mean her ("The protagonist remembers the ghost; she stands behind him now").
        mentions = _she_present(ep, n, entity)
        if not mentions:
            out = Sighting(entity)
            out.diagnostic = _unclear_part(ep, n, entity) or _unsure_pronoun(ep, n, entity, shown=False)
            return out
    found = [_mention_visibility(ep, n, m, entity.res, entity) for m in mentions]
    # A frame that shows only somebody else (or no supernatural figure), or that states the ghost is not in it, keeps
    # only explicitly shown parts of the ghost; a mention that says she is visible or (V11.22) places her right next to
    # somebody contradicts it (a diagnostic).
    excluded, declared, conflicts = None, "", []
    keep = []
    for i, (level, _, _) in enumerate(found):
        if level == "NONE":
            continue
        if level not in ("REFLECTION", "SHADOW", "PARTIAL", "HIDDEN"):
            if excluded is None:
                declared = _declared_absence(ep, n, entity)
                excluded = _frame_excludes(ep, n, entity) or bool(declared)
            if excluded:
                said = _explicitly_visible(ep, n, mentions[i])
                beside = "" if said else _placed_beside(ep, n, mentions[i])
                framed = "" if said or beside or not declared else _placed_in_frame(ep, n, mentions[i])
                if said or beside or framed:
                    conflicts.append((said, beside, framed))
                continue
        keep.append(i)
    diagnostic = ""
    if conflicts:
        why = f'"{declared}"' if declared else "only somebody else (or nothing supernatural) is in the frame"
        said, beside, framed = conflicts[0]
        what = (f'also that it is visible ("{said}")' if said else
                f'also places it right next to somebody in the image ("{beside}")' if beside else
                f'also places it in the picture ("{framed}")')
        diagnostic = (f"contradictory ghost visibility: IMG-{n:02d} says {entity.label} is not in the image ({why}) "
                      f"and {what}")
    elif any(found[i][0] not in ("REFLECTION", "SHADOW", "PARTIAL", "HIDDEN") for i in keep):
        diagnostic = _unsure_pronoun(ep, n, entity, shown=True)
    if not diagnostic and all(level in ("NONE", "SHADOW", "HIDDEN") for level, _, _ in found):
        diagnostic = _unclear_evidence(ep, n, entity, mentions)     # V11.23: "...'s shadow ... while she watches"
    if diagnostic or not keep:
        # Nothing is guessed: no ghost file and no anchor from an image whose ghost visibility is unclear.
        out = Sighting(entity)
        out.diagnostic = diagnostic
        return out
    mentions, found = [mentions[i] for i in keep], [found[i] for i in keep]
    levels = [level for level, _, _ in found]
    vis = max(levels, key=lambda v: VIS_RANK[v])
    described = [level for (level, _, _), m in zip(found, mentions) if _prominent(ep, n, m, level)]
    anchor = max(described, key=lambda v: VIS_RANK[v]) if described else "NONE"
    # The ghost's own text: sentences with a mention, the pronoun sentence right after each and, when she is
    # the only woman in the frame, every later sentence that opens with "she" or "her".
    sents = ep.sentences[n]
    hit = [i for i, (a, b, _) in enumerate(sents) if any(a <= m.start() < b for m in mentions)]
    sole = _only_woman(ep, n, entity, mentions)
    chunks, seen_chunks = [], []
    for i in hit:
        parts, sure = [sents[i][2]], [sents[i][2]]
        for j in range(i + 1, len(sents)):
            if j in hit:
                break
            if PRONOUN_HEAD_RE.match(sents[j][2]) and j == i + 1 or sole and SHE_HEAD_RE.match(sents[j][2]):
                parts.append(sents[j][2])
                if sole:
                    sure.append(sents[j][2])
            elif not sole:
                break
        chunks.append(" ".join(parts))
        seen_chunks.append(" ".join(sure))
    if entity.approved:
        for label, segment in ep.labeled(n):
            if re.fullmatch(r"ghost", label, re.I):
                chunks.append(segment)
                seen_chunks.append(segment)
    gtext = " ".join(_ghost_clauses(ep, chunk, entity.res, resume=sole) for chunk in chunks)
    # Visibility only from text that certainly describes her: her own sentences, and later "she" sentences only
    # when she is the only woman in the frame ("She presses her back to the wall" may be someone else).
    vtext = " ".join(_ghost_clauses(ep, chunk, entity.res, resume=sole) for chunk in seen_chunks)
    # The later cue wins: "her back to Ravi at first, then turns to face him" shows the face.
    back_at = max((m.end() for m in GHOST_BACK_RE.finditer(vtext)), default=-1)
    # V11.22: "...; her face is not shown", "We never see her face" in a sentence about her: no face anchor from it,
    # also when 'her' may be somebody else (a missed face anchor only adds G01 later; a wrong one copies a face).
    back_at = max([back_at] + [m.end() for m in HIDDEN_FACE_RE.finditer(" ".join(chunks))])
    face_at = max((m.end() for m in FACE_DESC_RE.finditer(vtext)), default=-1)
    back = back_at > face_at
    face_shown = "FACE" in levels or any(f for _, _, f in found) or face_at > back_at
    face_hidden = (any(h for _, h, _ in found) or back) and not face_shown
    if "FACE" in levels and "BODY" in levels or vis == "BODY" and face_shown:
        vis = "FULL"            # a back view, then the face ("... then turns to face him")
    elif vis == "FULL" and face_hidden:
        vis = "BODY"            # another sentence says the face stays hidden in this image
    if anchor == "FULL" and face_hidden:
        anchor = "BODY"
    elif anchor == "BODY" and face_shown:
        anchor = "FULL"
    # V11.22: "...; her clothes are not visible in the darkness", "her body is not shown, only her face": no body is
    # seen, so no costume anchor (a missed one only adds G03 later; a wrong one copies a garment nobody saw).
    if HIDDEN_BODY_RE.search(" ".join(chunks)):
        vis, anchor = ({"FULL": "FACE", "BODY": "PARTIAL"}.get(level, level) for level in (vis, anchor))
    furious_face, calm_face = _cue(FURIOUS_FACE_RE, gtext), _cue(CALM_FACE_RE, gtext)
    if furious_face or calm_face:
        furious, basis = furious_face and not calm_face, ("face described as furious" if furious_face else
                                                          "face described as calm")
    else:
        furious = _loud_attack(gtext)
        basis = ("attack action" if furious else "silent attack: no furious face cue" if _cue(ATTACK_RE, gtext)
                 else "no attack or fury cue")
    evidence = f"{entity.label}: {vis.lower()} ({', '.join(sorted(set(levels)))})"
    s = Sighting(entity, vis, furious, calm_face and furious_face, basis, evidence, anchor)
    s.face_shown = face_shown and vis in FACE_SEEN
    s.diagnostic = diagnostic
    return s



# Pictures, dreams and memories: a 'she' clause there shows nothing in the room.
SHE_ELSEWHERE_RE = re.compile(r"\b(?:photo|photograph|picture|painting|portrait|poster|mirror|screen|video|dream|"
                              r"dreams|"
                              r"memory|memories|flashback|imagination|story|letter|diary)s?\b", re.I)


def _she_present(ep, n, entity, assume_her=False):
    """V11.22: clauses whose subject 'she' means this ghost and that place her in the frame (an action or a position,
    not in a picture, dream or memory): she is the only woman in the frame, or the clause puts her next to the one
    other woman ('she stands right behind Riya'); assume_her: any 'she'. Used only when no mention of her by name can
    show her."""
    prompt = _masked(ep.items[n])
    sole = _pronoun_is_ghost(ep, n, entity)
    told = [x for rx in entity.res for x in rx.finditer(prompt)
            if NONVISUAL_LEAD_RE.search(prompt[max(0, x.start() - 60):x.start()])]
    out = []
    for m in _she_subjects(ep, n, entity, prompt, assume_her=True):
        a, b = _sentence_span(ep, n, m.start())
        if any(a <= x.start() < m.start() for x in told):
            continue                                       # "Only the whisper of the ghost is heard as she ..."
        clause = re.split(r"[;,]", prompt[m.end():b], maxsplit=1)[0]
        if (SPEECH_BEFORE_COLON_RE.search(prompt[a:m.start()]) or REPORTED_SPEECH_RE.search(prompt[m.end():b]) or
                STORY_FRAME_BEFORE_RE.search(re.split(r"[;:]", prompt[a:m.start()])[-1])):
            continue                                       # what somebody says ("warns him ...: she", "..., they say")
        if re.match(r"\s+(?:was|were|had|would|used\s+to)\b", prompt[m.end():b], re.I):
            continue                                       # "she was standing right behind him that night"
        if OFFSTAGE_RE.search(clause) and not _ENTRANCE_RE.search(clause):
            continue                                       # "She is behind the locked door."
        if not (sole or assume_her or _she_beside_other(ep, n, entity, clause)):
            continue                                       # "she" may be the other woman
        if (PRESENCE_RE.search(clause) and not SHE_ELSEWHERE_RE.search(clause) and not NOT_NOW_RE.search(clause) and
                not _absent_mention(ep, n, prompt, m, entity=entity)):
            out.append(m)
    return out


def _unclear_part(ep, n, entity):
    """V11.22: the frame says the ghost is not in it and goes on with a part that may be hers or anybody's ("The ghost
    is off-screen, one long grey hand reaching out from under the bed"): a diagnostic, or ''."""
    prompt = _masked(ep.items[n])
    for m in (m for rx in entity.res for m in rx.finditer(prompt)):
        if _policy_sentence(ep, n, m.start()) or not _absent_mention(ep, n, prompt, m, entity=entity):
            continue
        tail, following = _part_window(ep, n, prompt, m)
        loose = _ownerless_part(tail, following)
        if loose is not None and loose[1] == "unclear" and not _contrast_part(tail, following, entity, ep, n):
            words = " ".join(loose[0][0].strip(" ,;:").split())[:120]
            return (f'unclear ghost visibility: IMG-{n:02d} says {entity.label} is not in the image, but "{words}" may '
                    "be a part of it or of somebody else")
    return ""


def _maybe_woman(c):
    """A character of the story who may be 'she': a woman, or a character of unknown gender."""
    return not c.ghost and (not c.descs or any(FEMALE_PERSON_RE.search(d) for d in c.descs) or
                            not any(GHOST_MALE_RE.search(d) for d in c.descs))


def _unsure_pronoun(ep, n, entity, shown):
    """V11.22: a 'she' or 'her' statement that would decide this ghost's visibility in frame n if it meant her, while
    another woman (or a person of unknown gender) in the frame makes it ambiguous: a diagnostic, or ''. Nothing is
    guessed: the plan stops with the words to rewrite.
    shown: a mention of her by name shows her, and the statement would hide her ('No part of her is visible', 'She is
    not in this shot'). Otherwise the statement would place her in the frame after a mention that does not show her
    ('... is not visible in the mirror. She stands in the doorway.'); it counts only when her name is the subject of
    its clause and no other woman is named between her name and 'she' ("Riya talks about the ghost; she sits down"
    is Riya)."""
    prompt = _masked(ep.items[n])
    named = sorted((m for rx in entity.res for m in rx.finditer(prompt) if not _policy_sentence(ep, n, m.start())),
                   key=lambda m: m.start())
    if not named or not (entity.approved or entity.kind == "FEMALE"):
        return ""
    women, names, _ = _others_in(ep, n, _without_ghost(ep, n, entity))
    people = [c.label for c in women] + names
    who = (" or ".join(people[:2]) if people else "the story's female protagonist" if _lead_woman_unnamed(ep, n) else
           "another person in the frame")
    if not shown and not (_declared_absence(ep, n, entity) or _frame_excludes(ep, n, entity)):
        for m in named:              # "The scream of the ghost wakes the protagonist; her shadow falls across the bed"
            if (NONVISUAL_LEAD_RE.search(prompt[max(0, m.start() - 60):m.start()]) and
                    _rescue(ep, n, entity, prompt, m) == "unclear"):
                a, b = _sentence_span(ep, n, m.start())
                acts = SHE_ACTS_RE.search(prompt, m.end(), b)
                words = " ".join(prompt[acts.start():b].strip(" ,;:").split())[:120]
                return (f'unclear ghost visibility: IMG-{n:02d} names {entity.label} only as a sound or a story, but '
                        f'"{words}" may show it, be what somebody says, or be about {who}')
    if _pronoun_is_ghost(ep, n, entity):
        return ""
    if shown:
        words = _declared_absence(ep, n, entity, assume_her=True)
        return (f'unclear ghost visibility: IMG-{n:02d} shows {entity.label} by name, but "{words}" may be about '
                f"{who} instead") if words else ""
    if _declared_absence(ep, n, entity) or _frame_excludes(ep, n, entity):
        return ""                    # "is only heard. She stands ...": the statement hides her whoever 'she' is

    def woman_between(m, pos):
        return any(_others_in(ep, None, _without_ghost(ep, n, entity)[m.end():pos]))

    def subject(m):
        # The longest mention ending here ("The WO GALI ghost", not its last word "ghost") opens its clause.
        start = min(x.start() for x in named if x.end() == m.end())
        a, _ = _sentence_span(ep, n, start)
        lead = re.split(r"[;,:]|\b(?:and|but|while|as|when|then)\b", prompt[a:start])[-1]
        return re.fullmatch(r"\W*(?:(?:only|then|now|suddenly|meanwhile|later|still)\W+)*(?:the|a|an|this|that)?\s*",
                            lead, re.I) is not None

    clauses = []
    for m in named:                  # "... is not visible in the mirror." and then "She stands in the doorway."
        if (not _present_after_scope(ep, n, prompt, m, entity) and
                _present_after_scope(ep, n, prompt, m, entity, assume_her=True)):
            end = _sentence_span(ep, n, m.start())[1]
            same = re.search(r"\bshe\b", prompt[m.end():end], re.I)
            clauses.append((m, m.end() + same.start() if same else
                            next((x for x, y, _ in ep.sentences[n] if x >= end), None)))
    for s in _she_present(ep, n, entity, assume_her=True):      # "... is only heard. She stands in the doorway."
        clauses.append((max((m for m in named if m.end() <= s.start()), key=lambda m: m.end(), default=None),
                        s.start()))
    for m, pos in clauses:
        if m is None or pos is None or not subject(m) or woman_between(m, pos):
            continue
        a, b = _sentence_span(ep, n, pos)
        words = " ".join(prompt[pos:b].split())[:120]
        return (f'unclear ghost visibility: IMG-{n:02d} does not show {entity.label} where it is named, but "{words}" '
                f"may place it in the frame or be about {who}")
    return ""


def _explicitly_visible(ep, n, m):
    """V11.22: the clause of mention m says in so many words that the ghost is visible ('full body visible', 'is
    clearly visible'), or ''. Negated or partial wording ('not fully visible', 'half visible') does not count."""
    prompt = _masked(ep.items[n])
    a, b = _sentence_span(ep, n, m.start())
    if any(x.start() <= m.start() < x.end() for x in NO_PART_RE.finditer(prompt, a, b)):
        return ""                                          # "Nothing of the ghost is visible": an absence
    clause = re.split(r";", prompt[m.end():b], maxsplit=1)[0]
    for hit in EXPLICIT_VISIBLE_RE.finditer(clause):
        if not re.search(r"\b(?:not|never|no|nor|n['’]t|half|partly|partially|barely|hardly)\s+(?:\w+\s+)?$",
                         clause[:hit.start()], re.I):
            return " ".join((prompt[m.start():m.end()] + clause[:hit.end()]).split())[:120]
    return ""


# V11.22: right next to a person ("Behind him, the ghost ...", "... leans close to his ear", "stands right behind the
# protagonist"), and words that keep her unseen there ("hidden", "unseen", "in the shadows").
BESIDE_SOMEBODY_RE = re.compile(
    r"\b(?:behind|beside|next\s+to|close\s+to|over|inches\s+from|in\s+front\s+of|at)\s+(?:him|her|them|the\s+"
    r"protagonist|(?:his|her|their)\s+(?:ear|ears|neck|shoulders?|back|face|side|bed))\b", re.I)
UNSEEN_THERE_RE = re.compile(r"\b(?:hidden|unseen|invisible|concealed|somewhere|out\s+of\s+(?:sight|view|frame)|"
                             r"off[\s-]?(?:screen|camera)|in(?:to)?\s+(?:the\s+)?(?:[\w-]+\s+)?(?:shadows?|dark|"
                             r"darkness|gloom))\b", re.I)


def _placed_beside(ep, n, m):
    """V11.22: the sentence of mention m places the ghost right next to somebody with a verb of presence ("Only the
    protagonist is visible. Behind him, the ghost leans close to his ear."): its words, or ''. In a frame that shows
    only somebody else this contradicts the frame and is a diagnostic, never a silent absence."""
    prompt = _masked(ep.items[n])
    a, b = _sentence_span(ep, n, m.start())
    lead, clause = prompt[a:m.start()], re.split(r";", prompt[m.end():b], maxsplit=1)[0]
    if (PRESENCE_RE.search(clause) and (BESIDE_SOMEBODY_RE.search(lead) or BESIDE_SOMEBODY_RE.search(clause)) and
            not UNSEEN_THERE_RE.search(lead + clause) and not NOT_NOW_RE.search(lead + clause)):
        return " ".join((lead + prompt[m.start():m.end()] + clause).split())[:120]
    return ""


# A placement in the picture itself: "in the center of the frame", "in the foreground", "fills the frame".
FRAME_PLACE_RE = re.compile(
    r"\b(?:in|into|at|across|within)\s+(?:the\s+)?(?:(?:very\s+|exact\s+)?(?:center|centre|middle|left|right|front|"
    r"edge|corner|top|bottom)\s+of\s+the\s+)?(?:frame|shot|image|picture|foreground|composition)\b|"
    r"\bfills?\s+the\s+(?:frame|shot|image)\b|\bin\s+(?:full|plain)\s+(?:view|sight)\b|\bon[- ]screen\b|"
    r"\bcent(?:er|re)[- ]frame\b|\bfront\s+and\s+cent(?:er|re)\b", re.I)


def _placed_in_frame(ep, n, m):
    """V11.23 (Test E): after an explicit absence statement ("The ghost is absent."), another mention whose own clause
    places her in the picture with a verb of presence ("The ghost stands in the center of the frame.") contradicts it:
    its words, or ''. A place in the scene that is not visible ("stands in the far corner. No part of her is
    visible.") is no contradiction; neither is a habit, a memory, an offstage place or an unseen placement."""
    prompt = _masked(ep.items[n])
    a, b = _sentence_span(ep, n, m.start())
    clause = re.split(r";", prompt[m.end():b], maxsplit=1)[0]
    if (PRESENCE_RE.search(clause) and FRAME_PLACE_RE.search(clause) and not UNSEEN_THERE_RE.search(clause) and
            not NOT_NOW_RE.search(clause) and not OFFSTAGE_RE.search(clause) and
            not GHOST_ABSENT_AFTER_RE.match(clause)):
        return " ".join((prompt[m.start():m.end()] + clause).split())[:120]
    return ""


def _loud_attack(text):
    """An attack verb that is not negated and not qualified as silent in its own clause ('lunges silently')."""
    for m in ATTACK_RE.finditer(text):
        if CUE_NEGATION_RE.search(text[max(0, m.start() - 25):m.start()]):
            continue
        start = max(text.rfind(".", 0, m.start()), text.rfind(";", 0, m.start())) + 1
        ends = [i for i in (text.find(".", m.end()), text.find(";", m.end())) if i >= 0]
        clause = text[max(start, m.start() - 30):min(ends + [len(text)])][:m.end() - max(start, m.start() - 30) + 40]
        if not QUIET_RE.search(clause):
            return True
    return False


NOT_A_NAME = set("""The She He Her His It Its They Their A An Keep Make Use Show Draw Render Let Place Put Add Avoid
Two Three Four Five Both Each Every This That These Those Some Any No All Only Locked Flat Smooth Light Style""".split())
UNLEARNED_NAME_RE = re.compile(r"\b([A-Z][a-z]{2,})\s+(?:[a-z]+s|is|was|has)\b")


def _only_woman(ep, n, entity, mentions):
    """'she' and 'her' in frame n can only mean this female ghost: no other woman, no character of unknown
    gender and no unlearned name appears anywhere in the frame outside the ghost's own handle and description."""
    if not (entity.approved or entity.kind == "FEMALE"):
        return False
    for c in ep.characters.values():
        if c.ghost or not ep.mentions(n, c):
            continue
        if not c.descs or any(FEMALE_PERSON_RE.search(d) for d in c.descs) or \
                not any(GHOST_MALE_RE.search(d) for d in c.descs):
            return False                      # a woman, or a character of unknown gender, is in the frame
    text = _masked(ep.items[n])
    for m in sorted(mentions, key=lambda m: -m.start()):
        own = re.match(r"(?:['’]s)?(?:\s+[\w'’-]+)?(?:\s*,\s+(?:an?|the same)\s+[^,;.:]*)?", text[m.end():])
        text = text[:m.start()] + " " * (m.end() - m.start() + own.end()) + text[m.end() + own.end():]
    if FEMALE_PERSON_RE.search(text):
        return False                          # another woman ("right beside an old woman", "the old nani")
    known = {w for c in ep.characters.values() for w in c.key.split()}
    for m in UNLEARNED_NAME_RE.finditer(text):
        if m[1] not in NAME_STOP and m[1] not in NOT_A_NAME and m[1] not in known:
            return False                      # "Meera enters with a lamp": a person of unknown gender
    return True

CHARACTER_CONTINUITY = ("CHARACTER CONTINUITY: Preserve the established identities of all required characters. "
                        "Do not transfer facial characteristics between them.")
RULE2_INSTRUCTION = ("Preserve the established character identities, approved clothing, spatial continuity and flat 2D "
                     "dark horror webtoon style from the attached references. Follow the exact current scene. Do not "
                     "introduce any ghost or supernatural character absent from the current prompt.")
REGIONAL_LOCK = ("REGIONAL APPEARANCE LOCK: The permanent WO GALI ghost references control only the ghost's face, "
                 "facial anatomy, eyes, skin, body proportions, silhouette and hair length. The current prompt alone "
                 "decides her clothing, garment color, cultural styling and hairstyle; never replace them with the "
                 "black garment of the permanent references.")
RULE4_INSTRUCTION = ("Preserve the exact established episode ghost identity, regional attire, hairstyle and physical "
                     "continuity from the generated episode ghost anchor. Follow the current scene's required "
                     "expression, pose and action. Any additional permanent ghost reference controls only its "
                     "explicitly assigned facial expression or physical feature. Never replace the established "
                     "episode costume.")
EPISODE_GHOST_INSTRUCTION = ("Preserve the exact established appearance of this episode's ghost from its episode "
                             "reference. Follow the current scene's required expression, pose and action.")
POSTER_ISOLATION = ("Use the attached reference poster exclusively for its approved composition, framing, lighting, "
                    "scale contrast and visual hierarchy. Never copy its faces, characters or costumes, and ignore its "
                    "original movie titles, credits, release dates, studio logos, watermarks and unrelated "
                    "typography.")
POSTER_TEXT = "Render all text explicitly requested by the current WO GALI thumbnail prompt exactly as supplied."
POSTER_NO_TEXT = "The current WO GALI thumbnail prompt asks for no text, so render none."
THUMBNAIL_ONE_SHOT = ("THUMBNAIL ONE-SHOT: Render the complete finished thumbnail in this single image, including every "
                      "element and all text the prompt requests.")
CURRENT_SCENE = ("CURRENT SCENE PRIORITY: Follow the exact new scene, action, perspective, camera angle, lighting and "
                 "expression. Do not copy previous poses, unrelated objects or old camera compositions.")
CURRENT_SCENE_SAME_FRAMING = ("CURRENT SCENE PRIORITY: Follow the exact new scene, action, perspective, camera angle, "
                              "lighting and expression. Do not copy previous poses or unrelated objects; repeat a "
                              "framing only where the prompt asks for it.")
CHARACTER_CODES = {"PROTAGONIST_IDENTITY", "SUPPORTING_CHARACTER_IDENTITY", "CHARACTER_IDENTITY",
                   "EPISODE_GHOST_IDENTITY", "EPISODE_GHOST_WARDROBE", "OWNER_ASSIGNED", "PREVIOUS_SCENE_CONTINUITY"}


def _join_uses(uses):
    return uses[0] if len(uses) == 1 else "; ".join(uses[:-1]) + "; and " + uses[-1]


def reference_prefix(plan, prompt):
    """One line, numbered exactly in upload order. Only uploaded references are described."""
    refs, k = plan.refs, len(plan.refs)
    parts = [f"STRICT REFERENCE PRIORITY: {k} reference image{'s are' if k > 1 else ' is'} attached in this exact order."]
    start = 1
    if plan.numbered and plan.label_count:
        count = plan.label_count
        parts.append(f"REFERENCE IMAGE 1 to {count} are numbered exactly as in the original prompt below."
                     if count > 1 else "REFERENCE IMAGE 1 is numbered exactly as in the original prompt below.")
        start = count + 1
    for i, ref in enumerate(refs[start - 1:], start):
        uses = ref.uses or [f"continuity with {ref.key}"]
        parts.append(f"REFERENCE IMAGE {i}: Use exclusively for {_join_uses(uses)}.")
    codes = {role_code(role) for ref in refs for role in ref.roles}
    if codes & CHARACTER_CODES and "CHARACTER CONTINUITY" not in prompt:
        parts.append(CHARACTER_CONTINUITY)
    if plan.rule == "RULE 2" and not plan.thumbnail:
        parts.append(RULE2_INSTRUCTION)
    if any(ref.asset in GHOST_ASSETS for ref in refs) and plan.rule in ("RULE 3", "RULE 5") or \
            (plan.rule == "RULE 4" and any(ref.asset == "ghost_full_body" for ref in refs)):
        parts.append(REGIONAL_LOCK)
    if plan.rule == "RULE 4" or (plan.thumbnail and "EPISODE_GHOST_IDENTITY" in codes and
                                 plan.sighting is not None and plan.sighting.entity.approved):
        parts.append(RULE4_INSTRUCTION)
    elif "EPISODE_GHOST_IDENTITY" in codes:
        parts.append(EPISODE_GHOST_INSTRUCTION)
    if any(ref.asset in POSTER_ASSETS for ref in refs):
        parts.append(POSTER_ISOLATION + " " + (POSTER_NO_TEXT if plan.text_mode == "TEXT_FREE" else POSTER_TEXT))
    if plan.thumbnail and plan.text_mode != "TEXT_FREE":
        parts.append(THUMBNAIL_ONE_SHOT)
    if "CURRENT SCENE PRIORITY" not in prompt:
        parts.append(CURRENT_SCENE_SAME_FRAMING if SAME_FRAMING_RE.search(prompt) else CURRENT_SCENE)
    parts.append("ORIGINAL VERBATIM IMAGE PROMPT:")
    return " ".join(parts) + " "


def output_rule(count):
    guide = ("The attachment is a reference for this single output." if count == 1 else
             "Multiple attachments are references for this single output.")
    return ("STRICT OUTPUT RULE: Generate only ONE finished image according to the original approved output "
            f"specifications. {guide} No second variation, no comparison, no split-panel and no collage.")


RULE2_NO_REFS = ("Follow the exact current scene. Do not introduce any ghost or supernatural character absent from "
                 "the current prompt.")


def injected_prefix(plan, prompt):
    """The exact text placed before the verbatim prompt ('' when nothing is added). A ghost-free story frame
    without references still gets the Rule 2 ghost prohibition: its chat may already contain ghost images."""
    if plan is None:
        return ""
    if plan.refs:
        return reference_prefix(plan, prompt)
    if plan.n != 1 and plan.rule == "RULE 2" and not plan.thumbnail and not plan.has_visible_ghost:
        return RULE2_NO_REFS + " ORIGINAL VERBATIM IMAGE PROMPT: "
    return ""


def message(n, prompt, plan=None):
    """Zero references: the verbatim prompt plus RULE, as before (a ghost-free story frame after IMG-01 is
    preceded by the reference-free Rule 2 line). Otherwise prefix + verbatim prompt + single-output rule."""
    if plan is None or not plan.refs:
        return injected_prefix(plan, prompt) + prompt + " " + RULE
    return reference_prefix(plan, prompt) + prompt + " " + output_rule(len(plan.refs))


# ── V11.23: writer intent (wg.intent/1) and the routing manifest (wg.routing/1) ───────────────────────────────────
# The writer describes each image in structured form (who is visible and how, wardrobe, setting, props, evidence, the
# continuity roles it needs and the traits it will show); Agent 2 derives the rule, the dependencies and the ordered
# attachments itself. An approved manifest (its digest recorded in the state database, never trusted from the
# editable file) is followed exactly: no prose is read to change its decisions, and nothing it names is replaced.
INTENT_VERSION, MANIFEST_VERSION = "wg.intent/1", "wg.routing/1"
MANIFEST_SUFFIX, INTENT_SUFFIX = ".routing.json", ".intent.json"
STANDARD_IMAGES = 19
ACTOR_KINDS = ("PROTAGONIST", "SUPPORT", "CANONICAL", "LOCAL_GHOST", "DOUBLE")
VIEWS = ("DIRECT", "REFLECTION", "PARTIAL", "REAR", "DISTANT", "DISGUISED", "SILHOUETTE", "SHADOW", "HIDDEN", "VOICE",
         "ABSENT", "MENTION", "NEGATED")
PARTS = ("FACE", "BODY", "HAND", "WRIST", "FEET", "HAIR", "EYES", "CLOTHING")
FACES, EXPRESSIONS, SIDES = ("CLEAR", "OBSCURED", "NONE"), ("QUIET", "ATTACK", "OTHER", "NONE"), ("LEFT", "RIGHT",
                                                                                                     "BOTH", "NA")
TRAITS = ("face", "body", "wardrobe", "expression", "partial", "hair", "layout", "prop", "style", "composition",
          "disguise")
RULES = ("1", "2", "3", "4", "3-E", "4-E", "5")
SOURCES = ("PHASE", "POSTER", "EPISODE")
HASH_PATTERN, IMG_PATTERN, EPISODE_PATTERN = r"^[0-9a-f]{64}$", r"^IMG-(0[1-9]|1[0-9])$", r"^[1-9][0-9]*$"
PHASE_PATTERN = r"^P[0-9]{2,}$"
ROLE_PATTERN = rf"^[A-Za-z][A-Za-z0-9_.-]*/(?:{'|'.join(TRAITS)})$"
SLUG_PATTERN = r"^[^\\/:*?\"<>|\x00-\x1f]+$"
# A canonical ghost is in the picture (Rule 3/4) in these views; a shadow, a voice, a mention or a hidden or absent
# figure never is. A disguised figure gets only the guidance of its disguise, never the ghost portraits.
SHOWN_VIEWS = ("DIRECT", "REFLECTION", "PARTIAL", "REAR", "DISTANT", "SILHOUETTE")
NOT_SHOWN_VIEWS = ("SHADOW", "HIDDEN", "VOICE", "ABSENT", "MENTION", "NEGATED")
PARTIAL_PARTS = ("HAND", "WRIST", "FEET", "HAIR")


def _id_schema():
    return {"type": "string", "pattern": "^" + ID_PATTERN + "$"}


def _object(props, required=None):
    return {"type": "object", "additionalProperties": False, "required": sorted(required or props),
            "properties": props}


def routing_schema(kind="manifest"):
    """The JSON Schema (Draft 2020-12) of the routing manifest, or of the writer intent (kind='intent')."""
    ID = _id_schema()
    HASH = {"type": "string", "pattern": HASH_PATTERN}
    ROLE = {"type": "string", "pattern": ROLE_PATTERN}
    IMG = {"type": "string", "pattern": IMG_PATTERN}
    size = _object({"w": {"type": "integer", "minimum": 1}, "h": {"type": "integer", "minimum": 1}})
    geometry = _object({"ratios": {"type": "array", "items": size}, "sizes": {"type": "array", "items": size},
                        "exact": {"type": "array", "items": size}, "forbid": {"type": "array", "items": size}})
    entity = _object({
        "entity": ID, "view": {"enum": list(VIEWS)},
        "parts": {"type": "array", "uniqueItems": True, "items": {"enum": list(PARTS)}},
        "face": {"enum": list(FACES)}, "expression": {"enum": list(EXPRESSIONS)},
        "wardrobe": {"oneOf": [ID, {"type": "null"}]}, "side": {"enum": list(SIDES)}, "mirrored": {"type": "boolean"}})
    attachment = _object({"slot": {"type": "integer", "minimum": 1}, "source": {"enum": list(SOURCES)}, "key": ID,
                          "roles": {"type": "array", "minItems": 1, "uniqueItems": True, "items": ROLE},
                          "sha256": {"oneOf": [HASH, {"type": "null"}]}})
    image_props = {"img": IMG, "prompt_sha256": HASH, "rule": {"enum": list(RULES)},
                   "entities": {"type": "array", "items": entity}, "setting": ID,
                   "props": {"type": "array", "items": ID}, "evidence": {"type": "array", "items": ID},
                   "required": {"type": "array", "items": ROLE}, "optional": {"type": "array", "items": ROLE},
                   "offers": {"type": "array", "items": ROLE}, "depends": {"type": "array", "items": IMG},
                   "ordered": {"type": "array", "items": attachment}, "geometry": geometry}
    if kind == "intent":
        for key in ("rule", "depends", "ordered"):
            image_props.pop(key)
    actor = _object({"id": ID, "kind": {"enum": list(ACTOR_KINDS)}, "identity": ID})
    root = {"version": {"const": INTENT_VERSION if kind == "intent" else MANIFEST_VERSION},
            "story_uid": ID, "artwork_uid": ID, "revision": {"type": "integer", "minimum": 1},
            "episode": {"type": "string", "pattern": EPISODE_PATTERN},
            "slug": {"type": "string", "minLength": 1, "pattern": SLUG_PATTERN},
            "language": ID, "md_sha256": HASH, "metadata_sha256": HASH, "reservation": ID,
            "catalog_revision": {"type": "integer", "minimum": 1}, "selection_sha256": HASH,
            "phase": {"oneOf": [{"type": "string", "pattern": PHASE_PATTERN}, {"type": "null"}]},
            "identity": {"oneOf": [ID, {"type": "null"}]}, "poster": ID,
            "phase_mode": {"enum": ["OWNER", "AUTO", "NONE"]}, "poster_mode": {"enum": ["OWNER", "AUTO"]},
            "forbidden_posters": {"type": "array", "items": ID}, "actors": {"type": "array", "items": actor},
            "images": {"type": "array", "minItems": STANDARD_IMAGES, "maxItems": STANDARD_IMAGES,
                       "items": _object(image_props)}}
    if kind == "intent":
        root.pop("metadata_sha256")
    schema = _object(root)
    schema.update({"$schema": "https://json-schema.org/draft/2020-12/schema",
                   "$id": f"https://wo-gali.local/schema/{'intent' if kind == 'intent' else 'routing'}/1",
                   "title": "WO GALI Agent 2 " + ("writer intent" if kind == "intent" else "routing manifest")})
    return schema


def schema_errors(value, schema, where="$"):
    """A strict validator for the subset of JSON Schema 2020-12 that routing_schema() uses. No coercion: a boolean
    is never an integer, a float is never an integer, unknown fields are errors."""
    errors = []
    if "const" in schema and value != schema["const"]:
        return [f"{where}: must be {schema['const']!r}"]
    if "enum" in schema:
        return [] if value in schema["enum"] and type(value) is type(schema["enum"][0]) or value in schema["enum"] \
            and not isinstance(value, bool) else [f"{where}: must be one of {schema['enum']}"]
    if "oneOf" in schema:
        ok = [s for s in schema["oneOf"] if not schema_errors(value, s, where)]
        return [] if len(ok) == 1 else [f"{where}: must match exactly one of its allowed forms"]
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{where}: must be an object"]
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{where}: missing field {key!r}")
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errors.append(f"{where}: unknown field {key!r}")
        for key, sub in props.items():
            if key in value:
                errors += schema_errors(value[key], sub, f"{where}.{key}")
        return errors
    if kind == "array":
        if not isinstance(value, list):
            return [f"{where}: must be an array"]
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            errors.append(f"{where}: must have {schema.get('minItems')}..{schema.get('maxItems', 'n')} items")
        if schema.get("uniqueItems") and len({json.dumps(v, sort_keys=True) for v in value}) != len(value):
            errors.append(f"{where}: items must be unique")
        for i, item in enumerate(value):
            errors += schema_errors(item, schema.get("items", {}), f"{where}[{i}]")
        return errors
    if kind == "string":
        if not isinstance(value, str):
            return [f"{where}: must be a string"]
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{where}: must not be empty")
        pattern = schema.get("pattern")
        if pattern and not re.search(pattern[:-1] + r"\Z" if pattern.endswith("$") else pattern, value):
            errors.append(f"{where}: {value!r} does not match {schema['pattern']}")
        return errors
    if kind == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            return [f"{where}: must be an integer"]
        if value < schema.get("minimum", value):
            errors.append(f"{where}: must be at least {schema['minimum']}")
        return errors
    if kind == "boolean":
        return [] if isinstance(value, bool) else [f"{where}: must be true or false"]
    if kind == "null":
        return [] if value is None else [f"{where}: must be null"]
    return errors


def prompt_sha256(prompt):
    """The exact approved prompt payload Agent 2 sends verbatim (UTF-8 of the backtick content)."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def intent_template(path, raw, items, identity, handoff, geometries):
    """A complete writer-intent skeleton for one story: every binding filled in, the scene intent left empty."""
    images = []
    for n in sorted(items):
        g = geometries[n]
        images.append({"img": f"IMG-{n:02d}", "prompt_sha256": prompt_sha256(items[n]), "entities": [],
                       "setting": "SETTING_TBD", "props": [], "evidence": [], "required": [], "optional": [],
                       "offers": [], "geometry": geometry_record(g)})
    return {"version": INTENT_VERSION, "story_uid": identity.story_uid, "artwork_uid": identity.artwork_uid,
            "revision": identity.revision, "episode": str(identity.episode or 1), "slug": identity.slug,
            "language": identity.language, "md_sha256": hashlib.sha256(raw).hexdigest(),
            "reservation": handoff["reservation_id"], "catalog_revision": handoff["registry_revision"],
            "selection_sha256": handoff["selection_sha256"], "phase": handoff["selected_phase"],
            "identity": handoff["selected_identity"], "poster": handoff["selected_thumbnail_design"],
            "phase_mode": handoff["phase_mode"], "poster_mode": handoff["design_mode"],
            "forbidden_posters": list(handoff["excluded_designs"]), "actors": [], "images": images}


def geometry_record(g):
    """The intent/manifest form of a prompt's output geometry: allowed ratios, approved sizes, mandatory exact sizes
    and prohibited sizes."""
    return {"ratios": [{"w": w, "h": h} for w, h in g.ratios], "sizes": [{"w": w, "h": h} for w, h in g.sizes],
            "exact": [{"w": w, "h": h} for w, h in g.exact], "forbid": [{"w": w, "h": h} for w, h in g.prohibited]}


class ManifestError(ValueError):
    """The writer intent or the routing manifest is invalid, stale, unbound or unsupported. Never a silent fallback."""


# Episode reference priority (Rule 3 slots 4+, Rules 2, 4 and 5 after their leading roles): protagonist identity,
# supporting or local identity, the episode ghost's wardrobe and visible traits, props, environment, style.
_ROLE_RANK = {("PROTAGONIST", "face"): 0, ("PROTAGONIST", "wardrobe"): 1, ("PROTAGONIST", "body"): 1,
              ("PROTAGONIST", "hair"): 1, ("SUPPORT", "face"): 2, ("SUPPORT", "wardrobe"): 3, ("SUPPORT", "body"): 3,
              ("DOUBLE", "face"): 2, ("LOCAL_GHOST", "face"): 2, ("LOCAL_GHOST", "body"): 3,
              ("LOCAL_GHOST", "wardrobe"): 3, ("LOCAL_GHOST", "partial"): 3, ("CANONICAL", "wardrobe"): 4,
              ("CANONICAL", "body"): 4, ("CANONICAL", "partial"): 4, ("CANONICAL", "hair"): 4,
              ("CANONICAL", "disguise"): 4}
_GHOST_FIRST_RANK = {"face": 0, "body": 1, "wardrobe": 2, "partial": 3, "hair": 3, "expression": 4}


def _role_parts(role):
    subject, _, trait = role.partition("/")
    return subject, trait


class _Derivation:
    """Deterministic derivation of rule, dependencies and ordered attachments from a validated writer intent."""

    def __init__(self, intent, registry, capacity, design_key_ok=True):
        self.intent, self.registry, self.capacity = intent, registry, capacity
        self.actors = {a["id"]: a for a in intent["actors"]}
        self.rows = {int(r["img"][4:]): r for r in intent["images"]}
        self.errors: List[str] = []
        self.blocks: Dict[int, List[str]] = collections.defaultdict(list)
        self.canonical = [a for a in intent["actors"] if a["kind"] == "CANONICAL"]

    # entities of one image
    def entity(self, n, actor_id):
        return next((e for e in self.rows[n]["entities"] if e["entity"] == actor_id), None)

    def eligible_offer(self, n, role):
        """Whether image n can legitimately offer role (Requirement 17: never a face from feet, hands, wrists,
        silhouettes, shadows, rear views, concealed faces, distant figures or unverified reflections)."""
        subject, trait = _role_parts(role)
        row = self.rows[n]
        if trait == "layout":
            return row["setting"] == subject
        if trait == "prop":
            return subject in row["props"]
        if trait == "style":
            return True
        if trait == "composition":
            return False                                     # only the poster offers a composition
        e = self.entity(n, subject)
        if e is None or e["view"] in NOT_SHOWN_VIEWS:
            return False
        parts = set(e["parts"])
        if trait == "face":
            return e["view"] == "DIRECT" and e["face"] == "CLEAR" and "FACE" in parts and not e["mirrored"]
        if trait == "expression":
            return e["view"] == "DIRECT" and e["face"] == "CLEAR" and e["expression"] == "ATTACK"
        if trait == "body":
            return "BODY" in parts and e["view"] in ("DIRECT", "REAR", "PARTIAL", "SILHOUETTE")
        if trait == "wardrobe":
            return "CLOTHING" in parts and e["wardrobe"] is not None and e["view"] in ("DIRECT", "REAR", "PARTIAL")
        if trait == "partial":
            return bool(parts & set(PARTIAL_PARTS)) and e["view"] in ("DIRECT", "PARTIAL", "REAR")
        if trait == "hair":
            return "HAIR" in parts and e["view"] in ("DIRECT", "PARTIAL", "REAR", "SILHOUETTE")
        if trait == "disguise":
            return e["view"] == "DISGUISED"
        return False

    def validate(self):
        """Semantic checks of the intent itself (rows, actors, roles, visibility). Returns the list of errors."""
        intent, errors = self.intent, self.errors
        imgs = [r["img"] for r in intent["images"]]
        if imgs != [f"IMG-{n:02d}" for n in range(1, STANDARD_IMAGES + 1)]:
            errors.append("images must be exactly IMG-01 to IMG-19 in numerical order (standard production structure)")
        ids = [a["id"] for a in intent["actors"]]
        if len(set(ids)) != len(ids):
            errors.append("actors: duplicate actor id")
        identities = collections.defaultdict(set)
        for a in intent["actors"]:
            identities[a["identity"]].add(a["kind"])
        for ident, kinds in identities.items():
            if len(kinds) > 1:
                errors.append(f"actors: identity {ident} is used for different kinds {sorted(kinds)}; one identity is "
                              "one kind (a human double, a disguised entity and the ghost stay separate)")
        if len(self.canonical) > 1:
            errors.append("actors: more than one CANONICAL ghost; an episode has one canonical ghost identity")
        if self.canonical:
            if intent["phase"] is None:
                errors.append("actors: a CANONICAL ghost is declared but no ghost phase is reserved")
            elif self.canonical[0]["identity"] != intent["identity"]:
                errors.append(f"actors: the CANONICAL ghost's identity {self.canonical[0]['identity']} is not the "
                              f"reserved identity {intent['identity']}")
        settings = {r["setting"] for r in intent["images"]}
        for r in intent["images"]:
            n = int(r["img"][4:])
            seen = set()
            for e in r["entities"]:
                if e["entity"] not in self.actors:
                    errors.append(f"{r['img']}: unknown actor {e['entity']!r}")
                    continue
                if e["entity"] in seen:
                    errors.append(f"{r['img']}: actor {e['entity']} is listed twice")
                seen.add(e["entity"])
                errors += [f"{r['img']} {e['entity']}: {why}" for why in _visibility_conflicts(e)]
            for field in ("required", "optional", "offers"):
                for role in r[field]:
                    subject, trait = _role_parts(role)
                    if trait in ("layout",) and subject not in settings:
                        errors.append(f"{r['img']} {field}: {role} names no setting of this story")
                    elif trait == "prop" and not any(subject in x["props"] for x in intent["images"]):
                        errors.append(f"{r['img']} {field}: {role} names no prop of this story")
                    elif trait not in ("layout", "prop", "style", "composition") and subject not in self.actors:
                        errors.append(f"{r['img']} {field}: {role} names an unknown actor")
                    elif trait == "composition" and field != "required":
                        errors.append(f"{r['img']} {field}: only the final thumbnail requires a composition")
            for role in r["offers"]:
                if not self.eligible_offer(n, role):
                    errors.append(f"{r['img']} offers {role}, which this image does not establish (view, face, parts or "
                                  "wardrobe do not support it)")
            if set(r["required"]) & set(r["optional"]):
                errors.append(f"{r['img']}: a role is both required and optional")
        if intent["images"] and intent["images"][0]["required"]:
            errors.append("IMG-01 requires " + ", ".join(intent["images"][0]["required"]) + ", but Rule 1 generates "
                          "IMG-01 with zero references: remove the requirement or move it to a later image")
        return errors

    def implied(self, n, established):
        """Identity roles image n needs from what it shows: a face, an attack expression, a body; a wardrobe or a
        partial trait only once an earlier image established it."""
        roles = []
        for e in self.rows[n]["entities"]:
            actor = self.actors.get(e["entity"])
            if actor is None or e["view"] in NOT_SHOWN_VIEWS:
                continue
            subject, parts = e["entity"], set(e["parts"])
            if actor["kind"] == "CANONICAL" and e["view"] == "DISGUISED":
                if established.get(f"{subject}/disguise"):
                    roles.append(f"{subject}/disguise")
                continue
            if e["face"] == "CLEAR" and "FACE" in parts and e["view"] in ("DIRECT", "REFLECTION"):
                if actor["kind"] == "CANONICAL" or established.get(f"{subject}/face"):
                    roles.append(f"{subject}/face")
            if e["expression"] == "ATTACK" and e["face"] == "CLEAR" and actor["kind"] == "CANONICAL":
                roles.append(f"{subject}/expression")
            if "BODY" in parts and e["view"] != "DISTANT":
                if actor["kind"] == "CANONICAL" or established.get(f"{subject}/body"):
                    roles.append(f"{subject}/body")
            if "CLOTHING" in parts and e["wardrobe"] and established.get(f"{subject}/wardrobe", {}).get(e["wardrobe"]):
                roles.append(f"{subject}/wardrobe")
            # A partial trait (feet, wrist, hand, hair) is continuity only for a frame that shows her partially; a
            # direct or rear view is covered by her face, body and wardrobe roles.
            if e["view"] == "PARTIAL" and parts & set(PARTIAL_PARTS) and established.get(f"{subject}/partial"):
                roles.append(f"{subject}/partial")
        return list(dict.fromkeys(roles))

    def run(self, md_items):
        """-> {n: image row with rule, depends and ordered} (and self.blocks for capacity or coverage problems)."""
        out = {}
        canon = self.canonical[0]["id"] if self.canonical else None
        established: Dict[str, object] = {}                   # role -> image (wardrobe: {wardrobe id: image})
        offers_by_img: Dict[int, List[str]] = {}
        face_anchor = None
        shown_before = False
        local_shown = set()
        phase = self.intent["phase"]
        for n in sorted(self.rows):
            row = self.rows[n]
            thumb = n == STANDARD_IMAGES
            need = list(dict.fromkeys(self.implied(n, established) + row["required"]))
            ghost_row = self.entity(n, canon) if canon else None
            shown = ghost_row is not None and ghost_row["view"] in SHOWN_VIEWS
            # A clear face seen directly or in a mirror repeats Rule 3 while no trusted face anchor exists (a mirrored
            # face is still never offered as an anchor).
            clear_face = shown and ghost_row["view"] in ("DIRECT", "REFLECTION") and ghost_row["face"] == "CLEAR"
            local = [e for e in row["entities"] if self.actors.get(e["entity"], {}).get("kind") == "LOCAL_GHOST" and
                     e["view"] in SHOWN_VIEWS]
            phase_slots, rule = [], "2"
            if n == 1:
                rule = "1"
                need = []
            elif thumb:
                rule = "5"
            elif shown and (not shown_before or (clear_face and face_anchor is None)):
                rule = "3"
                phase_slots = [("G01", [f"{canon}/face"]), ("G02", [f"{canon}/expression"]),
                               ("G03", [f"{canon}/body", f"{canon}/hair"])]
            elif shown:
                rule = "4"
            elif local:
                rule = "4-E" if any(e["entity"] in local_shown for e in local) else "3-E"
            elif ghost_row is not None and ghost_row["view"] == "DISGUISED":
                rule = "2"
            covered_by_phase = {r for _, roles in phase_slots for r in roles}
            remaining = [r for r in need if r not in covered_by_phase]
            fixed = []                                          # PHASE and POSTER attachments that are not episode refs
            if thumb:
                design = self.intent["poster"]
                fixed.append(("POSTER", f"DESIGN.{design}",
                              [r for r in need if _role_parts(r)[1] == "composition"] or ["thumbnail/composition"]))
                remaining = [r for r in remaining if _role_parts(r)[1] != "composition"]
            if rule == "4" and canon:
                # the selected phase's G02 for a genuine attack expression without an episode expression anchor, G03 for
                # a body no episode image established yet
                if f"{canon}/expression" in remaining and not established.get(f"{canon}/expression"):
                    fixed.append(("PHASE", f"{phase}.G02", [f"{canon}/expression"]))
                    remaining.remove(f"{canon}/expression")
                if f"{canon}/body" in remaining and not established.get(f"{canon}/body"):
                    fixed.append(("PHASE", f"{phase}.G03", [f"{canon}/body"]))
                    remaining.remove(f"{canon}/body")
                if f"{canon}/face" in remaining and face_anchor is None:
                    self.blocks[n].append(f"{canon}/face is required but no earlier image established her face")
            if rule in ("2", "3-E", "4-E") and canon:
                bad = [r for r in remaining if _role_parts(r)[0] == canon and _role_parts(r)[1] not in ("disguise",)]
                if bad:
                    self.blocks[n].append(f"a frame without a visible canonical ghost requires {', '.join(bad)}; "
                                          "ghost portraits are never attached to it")
                    remaining = [r for r in remaining if r not in bad]
            candidates = []
            for m in sorted(offers_by_img):
                roles = [r for r in offers_by_img[m] if r in remaining or r in row["optional"]]
                if roles:
                    candidates.append((m, roles))
            slots_left = self.capacity - len(phase_slots) - len(fixed)
            chosen, missing = _min_cover(remaining, candidates, slots_left, n)
            if missing is not None:
                total = len(phase_slots) + len(fixed) + (missing["required"] or 0)
                why = ("STATUS: BLOCK_FOR_REVIEW / ERROR_CODE: CAPACITY_EXCEEDED / REQUIRED_REFERENCES: "
                       f"{total} / VERIFIED_CAPACITY: {self.capacity} / MISSING_ROLES: "
                       f"{', '.join(remaining) or 'none'} / ELIGIBLE_CANDIDATES: "
                       f"{', '.join(f'IMG-{m:02d}' for m, _ in candidates) or 'none'} / REMEDY: {CAPACITY_REMEDY}"
                       if missing["capacity"] else
                       "STATUS: BLOCK_FOR_REVIEW / ERROR_CODE: MISSING_EVIDENCE / no earlier image of this episode "
                       "offers " + ", ".join(missing["roles"]))
                self.blocks[n].append(why)
            # optional roles: only with spare capacity, best rank first, never at the cost of a required role
            spare = slots_left - len(chosen)
            if spare > 0 and row["optional"]:
                have = {r for m in chosen for r in offers_by_img[m]}
                for role in sorted((r for r in row["optional"] if r not in have and r not in covered_by_phase),
                                   key=lambda r: (self.rank(r), r)):
                    if spare <= 0:
                        break
                    for m in sorted(offers_by_img, reverse=True):
                        if m not in chosen and role in offers_by_img[m]:
                            chosen.append(m)
                            have |= set(offers_by_img[m])
                            spare -= 1
                            break
            episode_refs = []
            for m in chosen:
                roles = [r for r in offers_by_img[m] if r in need or r in row["optional"]]
                episode_refs.append(("EPISODE", f"IMG-{m:02d}", roles))
            ordered = self.order(rule, phase_slots, fixed, episode_refs, phase)
            row = dict(row, rule=rule, depends=sorted({k for s, k, _ in episode_refs}), ordered=ordered)
            out[n] = row
            # what this image establishes for later images (IMG-01 included: Rule 1 generates it without references,
            # it may still guide later frames; a thumbnail never does)
            offers_by_img[n] = [] if thumb else list(self.rows[n]["offers"])
            for role in self.rows[n]["offers"]:
                if thumb:
                    continue
                subject, trait = _role_parts(role)
                if trait == "wardrobe":
                    e = self.entity(n, subject)
                    established.setdefault(role, {}).setdefault(e["wardrobe"] if e else None, n)
                else:
                    established.setdefault(role, n)
                if canon and role == f"{canon}/face":
                    face_anchor = face_anchor or n
            if shown:
                shown_before = True
            local_shown |= {e["entity"] for e in local}
        return out

    def rank(self, role):
        subject, trait = _role_parts(role)
        kind = self.actors.get(subject, {}).get("kind")
        if trait == "prop":
            return 5
        if trait == "layout":
            return 6
        if trait == "style":
            return 7
        return _ROLE_RANK.get((kind, trait), 3 if kind else 6)

    def order(self, rule, phase_slots, fixed, episode_refs, phase):
        """Final slot order: Rule 3 G01, G02, G03 then episode references by priority; Rule 4 the episode ghost's
        traits first (face, body, wardrobe, partial, expression), then the others; Rule 5 the poster, the episode
        ghost identity, its wardrobe, the protagonist, supporting identities."""
        canon = self.canonical[0]["id"] if self.canonical else None

        def key(item):
            source, ref, roles = item
            best = min((self.rank(r) for r in roles), default=9)
            ghost = min((_GHOST_FIRST_RANK.get(_role_parts(r)[1], 9) for r in roles if _role_parts(r)[0] == canon),
                        default=None)
            img = int(ref[4:]) if source == "EPISODE" else 0
            if rule in ("4", "5") and ghost is not None:
                return (0, ghost, best, img)
            return (1, best, 0, img)
        rows = []
        if rule == "5":
            rows += [x for x in fixed if x[0] == "POSTER"]
            rest = sorted([x for x in fixed if x[0] != "POSTER"] + episode_refs, key=key)
        elif rule == "3":
            rows += [("PHASE", f"{phase}.{view}", roles) for view, roles in phase_slots]
            rest = sorted(episode_refs, key=key)
        else:
            rest = sorted(episode_refs + fixed, key=key)
        rows += rest
        return [{"slot": i, "source": s, "key": k, "roles": list(dict.fromkeys(r)), "sha256": None}
                for i, (s, k, r) in enumerate(rows, 1)]


def _visibility_conflicts(e):
    """Contradictions inside one visible-entity row (Requirement 29: conflicting visibility is rejected)."""
    out, parts = [], set(e["parts"])
    if e["view"] in NOT_SHOWN_VIEWS and (parts or e["face"] != "NONE" or e["expression"] != "NONE"):
        out.append(f"view {e['view']} shows nothing, but parts/face/expression are given")
    if e["face"] == "CLEAR" and "FACE" not in parts:
        out.append("face CLEAR needs FACE in parts")
    if "FACE" in parts and e["face"] == "NONE":
        out.append("FACE in parts needs face CLEAR or OBSCURED")
    if e["view"] == "REAR" and e["face"] == "CLEAR":
        out.append("a rear view cannot show the face clearly")
    if e["expression"] in ("ATTACK", "QUIET") and e["face"] == "NONE":
        out.append(f"expression {e['expression']} needs a visible face")
    if e["wardrobe"] is not None and "CLOTHING" not in parts:
        out.append("a wardrobe needs CLOTHING in parts")
    if e["view"] == "REFLECTION" and not e["mirrored"]:
        out.append("a REFLECTION row must set mirrored=true (anatomical left and right are swapped)")
    if e["mirrored"] and e["view"] not in ("REFLECTION",):
        out.append("mirrored=true is only valid for a REFLECTION")
    return out


def _min_cover(required, candidates, capacity, n):
    """Deterministic minimum-cardinality complete cover of the required roles by earlier images (exact search, not
    greedy). Ties: more roles per attachment, then the nearest images, then the lowest IMG numbers.
    -> (chosen images, None) or ([], problem)."""
    req = list(dict.fromkeys(required))
    if not req:
        return [], None
    useful = [(m, set(r) & set(req)) for m, r in candidates if set(r) & set(req)]
    coverable = set().union(*(r for _, r in useful)) if useful else set()
    uncovered = [r for r in req if r not in coverable]
    if uncovered:
        return [], {"roles": uncovered, "required": None, "capacity": False}
    for k in range(1, len(useful) + 1):
        best = None
        for combo in itertools.combinations(useful, k):
            if set().union(*(r for _, r in combo)) >= set(req):
                score = (-sum(len(r) for _, r in combo), -sum(m for m, _ in combo), [m for m, _ in combo])
                if best is None or score < best[0]:
                    best = (score, [m for m, _ in combo])
        if best is not None:
            if k > capacity:
                return [], {"roles": [], "required": k, "capacity": True}
            return sorted(best[1]), None
    return [], {"roles": req, "required": None, "capacity": False}


def build_manifest(intent_raw, md_raw, items, handoff, library, statuses, capacity, prompt_geometries):
    """Validate a writer intent against its story, its reservation and the registry, and derive the manifest.
    -> (manifest dict, {n: [blocking reasons]}). Raises ManifestError for anything that cannot be bound."""
    intent = strict_json_loads(intent_raw, "writer intent") if isinstance(intent_raw, (str, bytes)) else intent_raw
    errors = schema_errors(intent, routing_schema("intent"))
    if errors:
        raise ManifestError("writer intent does not match wg.intent/1:\n  " + "\n  ".join(errors[:40]))
    md_sha = hashlib.sha256(md_raw).hexdigest()
    problems = []
    if intent["md_sha256"] != md_sha:
        problems.append(f"md_sha256 {intent['md_sha256']} is not the SHA-256 of the story file ({md_sha}): the intent "
                        "is stale")
    if sorted(items) != list(range(1, STANDARD_IMAGES + 1)):
        problems.append(f"the story has images {sorted(items)}; the manifest workflow needs exactly IMG-01..IMG-19")
    for r in intent["images"]:
        n = int(r["img"][4:])
        if n in items and r["prompt_sha256"] != prompt_sha256(items[n]):
            problems.append(f"{r['img']}: prompt_sha256 does not match the approved prompt in the story file")
    expect = {"story_uid": handoff["story_uid"], "artwork_uid": handoff["artwork_uid"],
              "reservation": handoff["reservation_id"], "catalog_revision": handoff["registry_revision"],
              "selection_sha256": handoff["selection_sha256"], "phase": handoff["selected_phase"],
              "identity": handoff["selected_identity"], "poster": handoff["selected_thumbnail_design"],
              "phase_mode": handoff["phase_mode"], "poster_mode": handoff["design_mode"],
              "forbidden_posters": list(handoff["excluded_designs"])}
    for key, value in expect.items():
        if intent[key] != value:
            problems.append(f"{key} {intent[key]!r} does not match the reservation ({value!r})")
    if intent["poster"] in intent["forbidden_posters"]:
        problems.append(f"poster {intent['poster']} is forbidden by the same intent")
    if intent["phase"] is not None and intent["phase"] not in library.registry.phases:
        problems.append(f"phase {intent['phase']} is not registered")
    if intent["poster"] not in library.registry.designs:
        problems.append(f"poster {intent['poster']} is not a registered design")
    for r in intent["images"]:
        n = int(r["img"][4:])
        g = prompt_geometries.get(n)
        if g is not None:
            want = geometry_record(g)
            for key in ("ratios", "sizes", "exact", "forbid"):
                got = sorted((x["w"], x["h"]) for x in r["geometry"][key])
                if got != sorted((x["w"], x["h"]) for x in want[key]):
                    problems.append(f"{r['img']}: geometry {key} {got} differs from the prompt's output geometry "
                                    f"{sorted((x['w'], x['h']) for x in want[key])}")
    for key, value in (("episode", handoff.get("episode_number")), ("language", handoff.get("language")),
                       ("revision", handoff.get("story_revision")), ("slug", handoff.get("slug"))):
        if value not in (None, "") and intent[key] != value:
            problems.append(f"{key} {intent[key]!r} is not the story's {value!r}")
    d = _Derivation(intent, library.registry, capacity)
    problems += d.validate()
    if problems:
        raise ManifestError("writer intent cannot be bound:\n  " + "\n  ".join(problems[:60]))
    rows = d.run(items)
    for n, row in rows.items():
        for ref in row["ordered"]:
            if ref["source"] in ("PHASE", "POSTER"):
                s = statuses.get(ref["key"])
                if s is None or not s.ok:
                    d.blocks[n].append(f"{ref['key']} is not verified: {s.reason if s else 'not registered'}")
                else:
                    ref["sha256"] = s.sha256
    manifest = {"version": MANIFEST_VERSION, **{k: intent[k] for k in intent if k not in ("version", "images")},
                "metadata_sha256": canonical_sha256(intent),
                "images": [rows[n] for n in sorted(rows)]}
    order = ["version", "story_uid", "artwork_uid", "revision", "episode", "slug", "language", "md_sha256",
             "metadata_sha256", "reservation", "catalog_revision", "selection_sha256", "phase", "identity", "poster",
             "phase_mode", "poster_mode", "forbidden_posters", "actors", "images"]
    manifest = {k: manifest[k] for k in order}
    errors = schema_errors(manifest, routing_schema("manifest"))
    if errors:
        raise ManifestError("derived manifest does not match wg.routing/1 (internal error):\n  " + "\n  ".join(errors))
    return manifest, {n: why for n, why in d.blocks.items() if why}


def check_manifest(manifest_raw, intent_raw, md_raw, items, handoff, library, statuses, capacity, prompt_geometries,
                   approved_sha):
    """Load an existing manifest strictly: schema, approval digest from trusted state, and equality with Agent 2's own
    derivation from the bound intent (a manifest never authorizes its own content). -> (manifest, blocks)."""
    manifest = strict_json_loads(manifest_raw, "routing manifest")
    errors = schema_errors(manifest, routing_schema("manifest"))
    if errors:
        raise ManifestError("routing manifest does not match wg.routing/1:\n  " + "\n  ".join(errors[:40]))
    digest = hashlib.sha256(manifest_raw if isinstance(manifest_raw, bytes) else manifest_raw.encode()).hexdigest()
    if approved_sha is None:
        raise ManifestError("the routing manifest has no approval in the agent state; approve it with "
                            "--approve-manifest after reviewing the dry run")
    if digest != approved_sha:
        raise ManifestError(f"the routing manifest was changed after approval (sha256 {digest}, approved "
                            f"{approved_sha}); rebuild and approve it again")
    rebuilt, blocks = build_manifest(intent_raw, md_raw, items, handoff, library, statuses, capacity,
                                     prompt_geometries)
    if canonical_json(rebuilt) != canonical_json(manifest):
        raise ManifestError("the approved manifest no longer matches the bound intent, story, reservation or "
                            "registry (stale); rebuild and approve it again")
    for row in manifest["images"]:
        n = int(row["img"][4:])
        slots = [r["slot"] for r in row["ordered"]]
        if slots != list(range(1, len(slots) + 1)):
            blocks.setdefault(n, []).append("attachment slots are not contiguous from 1")
        deps = sorted(r["key"] for r in row["ordered"] if r["source"] == "EPISODE")
        if sorted(row["depends"]) != deps:
            blocks.setdefault(n, []).append("depends does not match the episode attachments")
        if any(int(k[4:]) >= n for k in deps):
            blocks.setdefault(n, []).append("a dependency is not an earlier image")
    return manifest, blocks


ROLE_WORDING = {
    "face": "the established facial identity of {who}", "body": "the body proportions and silhouette of {who}",
    "wardrobe": "the established wardrobe, garment colors and styling of {who}",
    "expression": "the required attack expression of {who} (teeth and facial tension only)",
    "partial": "the established partly visible traits of {who} (only the parts this scene shows)",
    "hair": "the hair of {who}", "layout": "the established environment and spatial continuity of {who}",
    "prop": "the established appearance of the prop {who}", "style": "the episode's art style only",
    "composition": "thumbnail composition, framing, lighting, scale contrast and visual hierarchy only",
    "disguise": "the approved disguised appearance of {who} (never the ghost portraits)"}


def manifest_plans(manifest, blocks, items, ep):
    """RefPlans that follow an approved manifest exactly (origin MANIFEST)."""
    actors = {a["id"]: a for a in manifest["actors"]}
    canon = next((a["id"] for a in manifest["actors"] if a["kind"] == "CANONICAL"), None)
    plans = {}
    rule_names = {"1": "RULE 1", "2": "RULE 2", "3": "RULE 3", "4": "RULE 4", "3-E": "RULE 3-E", "4-E": "RULE 4-E",
                  "5": "RULE 5"}
    first_ghost = next((int(r["img"][4:]) for r in manifest["images"] if r["rule"] == "3"), None)
    for row in manifest["images"]:
        n = int(row["img"][4:])
        plan = RefPlan(n, row["rule"] == "5")
        plan.origin = "MANIFEST"
        plan.rule = rule_names[row["rule"]]
        plan.category = {"1": "BASE", "2": "NORMAL", "3": "GHOST ESTABLISH", "4": "GHOST", "3-E": "EPISODE GHOST (FIRST)",
                         "4-E": "EPISODE GHOST", "5": "THUMBNAIL"}[row["rule"]]
        plan.is_first_ghost = n == first_ghost
        plan.has_visible_ghost = any(e["entity"] == canon and e["view"] in SHOWN_VIEWS for e in row["entities"])
        plan.furious = any(e["entity"] == canon and e["expression"] == "ATTACK" for e in row["entities"])
        plan.text_mode = text_mode(items[n]) if plan.thumbnail else "N/A"
        plan.manifest_row = row
        canon_entity = next((e for e in row["entities"] if e["entity"] == canon), None)
        for ref in row["ordered"]:
            if ref["source"] == "PHASE":
                key = VIEW_KEY[ref["key"].split(".")[1]]
                r = PlanRef(None, key)
            elif ref["source"] == "POSTER":
                r = PlanRef(None, LEGACY_DESIGN_KEYS.get(manifest["poster"], f"poster_design_{manifest['poster']}"))
            else:
                r = PlanRef(int(ref["key"][4:]), "")
            for role in ref["roles"]:
                subject, trait = _role_parts(role)
                who = (actors[subject]["identity"] if subject in actors else subject).replace("_", " ")
                if ref["source"] == "PHASE":
                    view = ref["key"].split(".")[1]
                    use = {"G01": _g01_use(None), "G02": _g02_use(None, plan.furious), "G03": G03_USE}[view]
                    use = f"{use} (selected phase {manifest['phase']}, identity {manifest['identity']})"
                    if view == "G01" and not any(e["entity"] == canon and e["face"] == "CLEAR" for e in row["entities"]):
                        use += "; her face stays exactly as hidden or distant as the prompt describes"
                    if view == "G01" and any(e["entity"] == canon and e["mirrored"] for e in row["entities"]):
                        use += MIRROR_CLAUSE
                    if view == "G01":
                        use += _side_clause(canon_entity)
                    r.add({"G01": "SILENT GHOST FACE", "G02": "ATTACK EXPRESSION" if plan.furious else
                           "FURIOUS GHOST FACE", "G03": "GHOST FULL BODY"}[view], use, f"manifest {role}")
                elif ref["source"] == "POSTER":
                    r.add(f"THUMBNAIL COMPOSITION (DESIGN {manifest['poster']})", POSTER_USE, f"manifest {role}")
                else:
                    label = ("EPISODE GHOST" if subject == canon else
                             "MAIN CHARACTER" if actors.get(subject, {}).get("kind") == "PROTAGONIST" else
                             "SUPPORTING CHARACTER" if subject in actors else "ENVIRONMENT" if trait == "layout"
                             else "CONTINUITY")
                    use = ROLE_WORDING[trait].format(who=who)
                    if subject == canon and trait == "face" and canon_entity is not None:
                        # F-24: the episode face anchor keeps her anatomical sides in this frame's view too.
                        use += (MIRROR_CLAUSE if canon_entity.get("mirrored") else "") + _side_clause(canon_entity)
                    r.add(f"{label} ({who}: {trait})", use, f"manifest {role}")
            plan.refs.append(r)
        if plan.thumbnail:
            plan.poster = plan.refs[0].asset if plan.refs and plan.refs[0].asset in POSTER_ASSETS else None
            plan.design = manifest["poster"] if plan.poster else None
            plan.design_reason = f"reserved {manifest['poster_mode']} selection (manifest {manifest['reservation']})"
        g = row["geometry"]
        plan.geometry = Geometry([(s["w"], s["h"]) for s in g["ratios"]] or [(9, 16)],
                                 [(s["w"], s["h"]) for s in g["sizes"]],
                                 [(s["w"], s["h"]) for s in g["exact"]], [(s["w"], s["h"]) for s in g["forbid"]])
        plan.blocked += blocks.get(n, [])
        plans[n] = plan
    geometries = {m: p.geometry for m, p in plans.items()}
    for plan in plans.values():
        plan.peer_geometry = geometries
    return plans


# ── V11.19 routing record (JSON schema) and pre-run manifest ─────────────
ROUTING_SCHEMA = """Routing record, one JSON object per image (dry run: --routing-json; live: _wg_routing_state.json):
  episode               int    episode number
  image_id              str    "IMG-09"
  category              str    BASE | NORMAL | SUPPORT | CHARACTER | ENVIRONMENT | STYLE | NO REFERENCES |
                               FIRST GHOST | GHOST ESTABLISH | GHOST | ATTACK (+ " (PARTIAL|SHADOW|REFLECTION|DISTANT)") |
                               EPISODE GHOST (FIRST) | EPISODE GHOST | THUMBNAIL
  rule                  int|str 1-5, or "3-E"/"4-E" for an episode-specific ghost (no permanent ghost references)
  has_visible_ghost     bool
  is_first_ghost        bool   first frame after IMG-01 that shows the episode's ghost
  is_furious_attack     bool   furious face or attack: GHOST_02 controls the expression
  is_thumbnail          bool
  thumbnail_design      str|null  the registered design id (A, B, ... J, K, AA) of the poster actually uploaded
  thumbnail_text_mode   str    "AS_PROMPTED" | "TEXT_FREE" | "N/A"
  folder_1_files        [str]  permanent library files actually uploaded (the approved WEBP/PNG/JPG/JPEG variant)
  folder_2_files        [str]  current-episode files actually uploaded
  ordered_references    [obj]  {order, source FOLDER_1|FOLDER_2, image|asset, file, role, roles}
  total_uploads         int
  expected_output_count int    always 1
  dependencies          [str]  earlier images this one needs
  status                str    READY | PENDING | COMPLETED | PROVISIONAL | KEPT | STALE | CORRUPT | DUPLICATE |
                               MISSING-REF | UNRESOLVED | BLOCKED
  blocked               [str]  reasons, when BLOCKED; also "needs IMG-NN, which is kept but not eligible as a
                               reference: ..." when no other validated image can serve its roles (V11.21)
  notes                 [str]  "alternative validated anchor: ..." when another validated image replaces one that
                               is kept but not eligible as a reference (V11.21)
  injected_prefix       str    the exact instruction text placed before the verbatim prompt
  decision_status       str    V11.23: PLANNED | WAITING_FOR_DEPENDENCY | VERIFIED_OFFLINE | BLOCK_FOR_REVIEW |
                               RECOVER_ONLY | APPROVED_EXISTING
  story_uid, artwork_uid str   the story's stable identity (writer metadata, else derived from its Story Name)
  reservation_id        str    the ACTIVE reservation, "SIMULATED" in a dry run without one, "NONE" when blocked
  selected_phase        str|null  the story's reserved ghost phase (P01, P02, ...); ghost_phase/ghost_identity: the
                               phase and identity this image's permanent ghost views come from (null without them)
  selected_thumbnail_design str|null  the story's reserved design id
  routing_source        str    LEGACY (prose routing) | MANIFEST (approved wg.routing/1 manifest) | MANIFEST (BLOCKED)
  plan_source           str    AUTO | REF directive | prompt REFERENCE IMAGE labels | MANIFEST
  attachment_capacity   int    the verified attachment capacity the plan was checked against (default 5)
  ordered_references[]  also kind PHASE | POSTER | EPISODE, and for permanent files asset_id (P03.G01, DESIGN.H) and
                               the sha256 of the verified file
Roles: PROTAGONIST_IDENTITY, SUPPORTING_CHARACTER_IDENTITY, CHARACTER_IDENTITY, EPISODE_GHOST_IDENTITY,
EPISODE_GHOST_WARDROBE, PARTIAL_GHOST_REFERENCE, CANONICAL_GHOST_IDENTITY, FURIOUS_ANATOMY_REFERENCE,
ATTACK_EXPRESSION_ONLY, GHOST_BODY_PROPORTIONS, ENVIRONMENT_CONTINUITY, PREVIOUS_SCENE_CONTINUITY,
EPISODE_STYLE_BASE, THUMBNAIL_COMPOSITION, OWNER_ASSIGNED.
The live state file also keeps, per image:
  completed[IMG-NN]     {file, sha256, size, dims, saved, baseline generated|adopted|owner, inputs:
                         {agent_version, scene_prompt, scene_prompt_sha256, message_sha256,
                          references [{id, sha256, asset}], ghost_phase, dependencies, thumbnail_design,
                          thumbnail_text_mode, thumbnail_text_sha256, geometry}}  compared before an existing image is
                         kept (V11.23: another approved variant of the same registry asset is no change; another
                         phase or design is);
                         approved (V11.21): when the owner approved the image as it is with --approve EP:IMG; it
                         holds only for the file whose sha256 the record carries (V11.22): a later replacement of
                         the wrong geometry needs its own --approve
  not_eligible_as_reference  {IMG-NN: reason} saved images kept on disk that never guide another image (V11.21):
                         kept with a mismatch to the current requirement (for example the output geometry) and not
                         approved by the owner. Replace, delete (generated again) or --approve EP:IMG them
  outdated[IMG-NN]      the record of an image that will be generated again (STALE, CORRUPT, ...); a record
                         without V11.20 inputs also keeps legacy_routing (its V11.19 routing record) and
                         stale_sha256 / stale_reasons (the verdict, valid while the file is unchanged)
  transactions[IMG-NN]  {state SUBMITTING|UNCERTAIN|ACKNOWLEDGED|RESULT_PENDING|RESULT_AVAILABLE|DOWNLOAD_PENDING|
                         UNRESOLVED|OUTPUT_REJECTED|REFUSED, submitted, updated, tab, detail, prior_sha256,
                         result_sha256}: an accepted prompt without a saved image (REFUSED: a refused thumbnail);
                         never sent again unless the owner runs --resubmit EP:IMG. prior_sha256 is the file that
                         was there before the Send ("none" if there was none); result_sha256 is the validated
                         download, written just before it is saved
  story_identity, selection, routing_source  V11.23: the story identity, the reserved ghost phase and thumbnail
                         design these outputs are made with (adopted by later runs instead of regenerating them) and
                         the routing source
A state file that exists but cannot be read or parsed stops the dry run, the preflight and the live run.
V11.23 agent state (_wg_agent2_state.sqlite3 beside the agent, never created by the dry run): reservations,
reservation_stories, usage_history (least-recently-used selection), story_aliases, asset_approvals (--approve-asset),
manifests and manifest_workflow (approved routing manifests), capabilities (attachment-capacity evidence) and
job_locks."""
FOLDER1_SHORT = {"ghost_silent": "G01", "ghost_furious": "G02", "ghost_full_body": "G03",
                 "poster_98": "DESIGN A", "poster_95": "DESIGN B", "poster_download_1": "DESIGN C"}


def episode_file(ep, m):
    stem = ep.slug or "EP"
    return f"IMG_{m:02d}_{stem}.png"


def asset_file(key, statuses=None):
    """The file of a plan key in this episode's phase: the verified file, else the bound phase's registered name."""
    status = (statuses or {}).get(key)
    return status.name if status is not None else REFERENCE_ASSETS[key]


def plan_status(plan, done, blocks, statuses=None, audit=None):
    """(status, missing permanent assets) for the manifest: COMPLETED (verified), PROVISIONAL (completed, deep
    validation unavailable), KEPT (kept unchanged although it differs from the current requirement), UNRESOLVED
    (earlier submission without a saved result), BLOCKED (routing problem or an unusable owner image), MISSING-REF
    (permanent reference unavailable), STALE / CORRUPT / DUPLICATE (the existing file will be generated again), READY
    (new, dependencies saved) or PENDING (waiting for dependencies)."""
    a = (audit or {}).get(plan.n)
    if a is not None and a.done:
        return a.state, []
    if a is None and plan.n in done:
        return "COMPLETED", []
    if a is not None and a.state in ("UNRESOLVED", "BLOCKED"):
        return a.state, []
    missing = [f"{asset_file(k, statuses)}: {statuses[k].reason}" for k in plan.assets
               if statuses is not None and k in statuses and not statuses[k].ok]
    if missing:
        return "MISSING-REF", missing
    if plan.n in blocks:
        return "BLOCKED", []
    if a is not None and a.state in ("STALE", "CORRUPT", "DUPLICATE"):
        return a.state, []
    if all(d in done for d in plan.deps):
        return "READY", []
    return "PENDING", []


DECISION_STATUS = {"COMPLETED": "APPROVED_EXISTING", "PROVISIONAL": "APPROVED_EXISTING", "KEPT": "APPROVED_EXISTING",
                   "UNRESOLVED": "RECOVER_ONLY", "BLOCKED": "BLOCK_FOR_REVIEW", "MISSING-REF": "BLOCK_FOR_REVIEW",
                   "PENDING": "WAITING_FOR_DEPENDENCY", "READY": "VERIFIED_OFFLINE", "STALE": "PLANNED",
                   "CORRUPT": "PLANNED", "DUPLICATE": "PLANNED"}


def decision_status(status):
    """Requirement 24 decision status of one image: PLANNED (to generate again), WAITING_FOR_DEPENDENCY, VERIFIED_OFFLINE
    (every reference verified now), BLOCK_FOR_REVIEW, RECOVER_ONLY (an accepted submission is only ever recovered) or
    APPROVED_EXISTING (an existing output is kept)."""
    return DECISION_STATUS.get(status, "PLANNED")


def routing_record(plan, ep, prompt, status="PENDING", statuses=None, blocked=None):
    """blocked: every reason the image cannot run yet (effective_blocks), default the plan's own reasons."""
    rule = plan.rule.replace("RULE ", "")
    refs = []
    for i, ref in enumerate(plan.refs, 1):
        row = {"order": i, "source": "FOLDER_2" if ref.image is not None else "FOLDER_1",
               "kind": "EPISODE" if ref.image is not None else "PHASE" if ref.asset in GHOST_ASSETS else "POSTER"}
        if ref.image is not None:
            row.update(image=f"IMG-{ref.image:02d}", file=episode_file(ep, ref.image))
        else:
            st = (statuses or {}).get(ref.asset)
            row.update(asset=ref.asset, file=asset_file(ref.asset, statuses),
                       asset_id=st.asset_id if st is not None and st.asset is not None else None,
                       sha256=st.sha256 if st is not None and st.ok else None)
        codes = list(dict.fromkeys(role_code(r) for r in ref.roles))
        row.update(role=codes[0] if codes else "OWNER_ASSIGNED", roles=codes)
        refs.append(row)
    prefix = injected_prefix(plan, prompt).strip()
    return {
        "episode": ep.episode, "image_id": f"IMG-{plan.n:02d}", "category": plan.category,
        "rule": int(rule) if rule.isdigit() else rule, "has_visible_ghost": plan.has_visible_ghost,
        "is_first_ghost": plan.is_first_ghost, "is_furious_attack": bool(plan.furious),
        "is_thumbnail": plan.thumbnail, "thumbnail_design": plan.design,
        "thumbnail_text_mode": plan.text_mode,
        "folder_1_files": [asset_file(r.asset, statuses) for r in plan.refs if r.asset],
        "folder_2_files": [episode_file(ep, r.image) for r in plan.refs if r.image is not None],
        "ordered_references": refs, "total_uploads": len(plan.refs), "expected_output_count": 1,
        "dependencies": [f"IMG-{d:02d}" for d in plan.deps], "status": status,
        "decision_status": decision_status(status),
        "blocked": list(plan.blocked if blocked is None else blocked), "notes": list(plan.notes),
        "injected_prefix": prefix, **selection_fields(ep, plan),
    }


def selection_fields(ep, plan):
    """V11.23 routing-record fields: story identity, reservation, phase, identity, design and routing source."""
    identity = getattr(ep, "identity", None)
    selection = getattr(ep, "selection", None) or {}
    ghost = any(r.asset in GHOST_ASSETS for r in plan.refs)
    return {"story_uid": identity.story_uid if identity else None,
            "artwork_uid": identity.artwork_uid if identity else None,
            "reservation_id": selection.get("reservation_id"),
            "ghost_phase": selection.get("phase") if ghost else None,
            "ghost_identity": selection.get("identity") if ghost else None,
            "selected_phase": selection.get("phase"), "selected_thumbnail_design": selection.get("design"),
            "routing_source": getattr(ep, "routing", "LEGACY"), "plan_source": plan.origin,
            "attachment_capacity": getattr(ep, "capacity", DEFAULT_ATTACHMENT_CAPACITY)}


def manifest_lines(ep, plans, done, blocks, statuses, folder=None, layout="", audit=None):
    """The readable pre-run routing table plus aliases, anchors, inventory findings and summary."""
    head = ("IMAGE ID", "SCENE CATEGORY", "FOLDER 1 FILES", "FOLDER 2 FILES", "TOTAL UPLOADS", "RULE TRIGGERED",
            "THUMBNAIL TEXT MODE", "STATUS")
    rows, missing_all, used_f1, f2_count = [], [], [], 0
    for n, plan in sorted(plans.items()):
        status, missing = plan_status(plan, done, blocks, statuses, audit)
        missing_all += [f"IMG-{n:02d}: {m}" for m in missing]
        f1 = [FOLDER1_SHORT[r.asset] for r in plan.refs if r.asset]
        used_f1 += [r.asset for r in plan.refs if r.asset]
        f2 = [f"IMG-{r.image:02d}" for r in plan.refs if r.image is not None]
        f2_count += len(f2)
        rows.append((f"IMG-{n:02d}", plan.category, ",".join(f1) or "NONE", ",".join(f2) or "NONE",
                     str(len(plan.refs)), plan.rule, plan.text_mode.replace("_", "-"), status))
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(head)]
    line = lambda cells: " | ".join(c.ljust(widths[i]) for i, c in enumerate(cells)).rstrip()
    out = [line(head), "-+-".join("-" * w for w in widths)] + [line(r) for r in rows]
    # Without a reserved ghost phase (a story without the WO GALI ghost) its views are not applicable.
    no_phase = {k for k in GHOST_ASSETS if statuses is not None and k in statuses and
                statuses[k].reason.startswith("NO GHOST PHASE RESERVED")}
    out.append("Folder 1 aliases: " + (" | ".join(f"{FOLDER1_SHORT[k]} = {asset_file(k, statuses)}"
                                                 for k in REFERENCE_ASSETS
                                                 if k in used_f1 or (k in GHOST_ASSETS and k not in no_phase))
                                       or "none (no ghost phase reserved and no poster planned)"))
    used_f2 = sorted({r.image for p in plans.values() for r in p.refs if r.image is not None})
    if used_f2:
        out.append("Folder 2 files: " + " | ".join(f"IMG-{m:02d} = {episode_file(ep, m)}" for m in used_f2))
    reg = ep.registry
    anchors = []
    # A kept image that is not eligible as a reference is marked: images after it use another anchor or block.
    unusable = {n for n, a in (audit or {}).items() if a.done and not a.reference_ok}
    tag = lambda m: " [kept, not eligible as a reference]" if m in unusable else ""          # noqa: E731
    if reg.protagonist is not None and reg.canonical(reg.protagonist):
        m = reg.canonical(reg.protagonist)
        anchors.append(f"IMG-P1 = IMG-{m:02d}{tag(m)} ({reg.protagonist.label})")
    for i, c in enumerate(reg.supporting, 1):
        anchors.append(f"IMG-S{i} = IMG-{reg.canonical(c):02d}{tag(reg.canonical(c))} ({c.label})")
    for e in ep.ghosts:
        st = reg.ghost[e.key]
        kind = "approved WO GALI ghost" if e.approved else f"episode-specific ghost: {e.reason}"
        ident = st.identity
        bits = [f"G1 {('IMG-%02d' % ident + tag(ident)) if ident else 'not established'}"]
        if ident == 1:
            bits.append("provisional: IMG-01 was generated without references")
        if st.g1 and st.g1 != ident:
            bits.append(f"IMG-{st.g1:02d}{' (provisional)' if st.g1 == 1 else ''} until IMG-{ident:02d} "
                        "established the face")
        if 1 in st.partials and not e.approved:
            bits.append("IMG-01 is a provisional partial reference (generated without references)")
        if st.first:
            bits.append(f"first appearance IMG-{st.first:02d}")
        if st.costume and st.costume != ident:
            bits.append(f"costume IMG-{st.costume:02d}")
        anchors.append(f"{e.label} ({kind}): " + ", ".join(bits))
    if anchors:
        out.append("Anchors: " + " | ".join(anchors))
    for n, a in sorted((audit or {}).items()):
        if a.state not in ("COMPLETED", "MISSING") or a.notes:
            out.append(f"Inventory IMG-{n:02d} {a.state}: " + "; ".join(a.reasons + a.notes))
    designs = [f"IMG-{n:02d} Design {p.design} = {asset_file(p.poster, statuses)} ({p.design_reason})"
               for n, p in sorted(plans.items()) if p.thumbnail and p.poster]
    # The phase's three views and every enabled design (registered but disabled designs are never used).
    keys = [k for k in REFERENCE_ASSETS if statuses is not None and k in statuses and k not in no_phase and
            (k in GHOST_ASSETS or REGISTRY.designs.get(POSTER_DESIGN.get(k)) is None or
             REGISTRY.designs[POSTER_DESIGN[k]].enabled)]
    ready = sum(1 for k in keys if statuses[k].ok)
    conflicts = [f"IMG-{n:02d}: {why}" for n, whys in sorted(blocks.items()) for why in whys]
    conflicts += [f"IMG-{n:02d}: {note}" for n, p in sorted(plans.items()) for note in p.notes
                  if note.startswith(("IMG-01 reference instruction", "exhaustive", "Design"))]
    out.append(f"Summary: {len(plans)} image items | permanent references "
               f"{ready if statuses is not None else '?'}/{len(keys) if statuses is not None else '?'} READY | "
               f"planned episode references {f2_count} | "
               f"thumbnail design {'; '.join(designs) or 'none'} | total planned attachments "
               f"{sum(len(p.refs) for p in plans.values())} | missing references: "
               f"{'; '.join(missing_all) or 'none'} | unresolved routing conflicts: {'; '.join(conflicts) or 'none'}")
    if folder is not None:
        out.insert(0, f"Folder 2 (current episode images): {folder} ({layout} layout)")
    return out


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


def decode(data):
    """Validate only. Never transform or re-save the downloaded file."""
    from PIL import Image
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        head = image_header(data)
        kind = f"{head[0]} data" if not isinstance(head, str) else "no PNG signature"
        raise ValueError(f"{kind}, expected an original PNG ({len(data)} bytes). No conversion performed.")
    with Image.open(io.BytesIO(data)) as im:
        if im.format != "PNG":
            raise ValueError(f"{im.format} data, expected an original PNG. No conversion performed.")
        if getattr(im, "n_frames", 1) != 1:
            raise ValueError("Multiple frames")
        if not data.endswith(b"\0\0\0\0IEND\xae\x42\x60\x82"):
            raise ValueError("Incomplete PNG")
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        w, h = im.size
        if min(w, h) < MIN_IMAGE_SIDE:
            raise ValueError(f"Expected a minimum side of {MIN_IMAGE_SIDE}, got {w}x{h}")
    if len(data) <= 50 * 1024:
        raise ValueError("PNG must exceed 50 KiB")
    # Technical validity only. Production geometry (9:16 by default) is checked by geometry_check().
    return data, w, h


# ── generated-output geometry (never applied to the Folder 1 permanent references) ─────────────
# Every size in a prompt is read in its own clause: a mandatory output size ("Output resolution: 1080x1920",
# "Generate at 1080x1920", "1080x1920 only"), an approved alternative ("1024x1792 or 1080x1920", "the 1024x1792
# generation option", a size in the heading), a prohibited size ("Do not use 768x1024") or a size of something else
# (a reference image, a source photo, an example, an earlier version, a resize). A ratio requirement is exact
# (integer cross-multiplication: 1080x1920 and 720x1280 are 9:16, 1080x1910 is not). GEOMETRY_TOLERANCE only names
# a near miss in the mismatch message.
GEOMETRY_TOLERANCE = 0.01
# A size may end a sentence ("one vertical 9:16 image at 1024x1792."); "1024x1792.5" is not a size.
SIZE_IN_PROMPT_RE = re.compile(r"(?<![\d.])([1-9][0-9]{2,3})\s*[x×]\s*([1-9][0-9]{2,3})(?!\d|\.\d)")
RATIO_IN_PROMPT_RE = re.compile(
    r"\b([1-9][0-9]?)\s*:\s*([1-9][0-9]?)\s+(?:true\s+)?(?:vertical|portrait)\b|"
    r"\b(?:vertical|portrait)\s+([1-9][0-9]?)\s*:\s*([1-9][0-9]?)\b", re.I)
KNOWN_RATIOS = ((9, 16), (4, 7), (3, 5), (5, 8), (2, 3), (3, 4), (4, 5), (1, 1), (5, 4), (4, 3), (3, 2), (16, 9))
# The clause a size belongs to: a sentence end (not the point of "V6.1" or "9.8"), ";", a heading separator.
CLAUSE_SPLIT_RE = re.compile(r"[;!?\n|·]|\.(?!\d)|(?<!\d)\.")
# The negation must govern the size: "Do not use 768x1024", "never 720x1280", "avoid outputs at 768x1024"; in "no
# watermark on the 1080x1920 poster" or "No text outside the 1080x1920 safe area" it governs another noun.
SIZE_PROHIBITED_BEFORE_RE = re.compile(
    r"\b(?:not|never|no|avoid\w*|without|instead\s+of|rather\s+than|except|forbid\w*|prohibit\w*|reject\w*|"
    r"exclud\w*|don['’]t|do\s+not|must\s+not|should\s+not|cannot|can['’]t|other\s+than)"
    r"(?:\s+(?:use|using|used|generate|generating|render|rendering|output|outputs|outputting|deliver|delivering|make|"
    r"making|create|creating|produce|producing|accept|allow|return|save|submit|be|is|at|in|as|a|an|the|any|size|sizes|"
    r"resolution|resolutions|dimensions?|format|formats|of|pixels?|px|images?|frames?|pictures?|it|this|that|these|"
    r"those|them|one|ones|version|versions|thumbnail|thumbnails|poster|posters|outputs?|anything|ever|again|first|"
    r"second|third|next|final|new|other|another|same|alternative|alternate|wide|square|landscape|horizontal|exactly|"
    r"precisely|strictly))*\s+$", re.I)
SIZE_DIRECT_PROHIBITION_RE = re.compile(
    r"\b(?:not|never|no|avoid\w*|without|instead\s+of|rather\s+than|except|forbid\w*|prohibit\w*|reject\w*|"
    r"exclud\w*|don['’]t|do\s+not|must\s+not|should\s+not|cannot|can['’]t|other\s+than)"
    r"(?:\s+(?:use|using|generate|render|output|deliver|make|create|produce|accept|allow|return|save|submit|be|at|in|"
    r"exactly|precisely|strictly))*\s+$", re.I)
# "The image does not have to be exactly 1080x1920": neither required nor excluded.
SIZE_NOT_REQUIRED_BEFORE_RE = re.compile(
    r"\bnot\s+(?:just|only|necessarily)\s+$|"
    r"\b(?:not|never|n['’]t)\s+(?:have|has|need|needs)\s+to\s+be\s+(?:(?:exactly|precisely|strictly)\s+)?$|"
    r"\b(?:need|needs|has|have)\s+not\s+be\s+(?:(?:exactly|precisely|strictly)\s+)?$", re.I)
# A double negation names the only allowed size: "Do not output anything other than 1080x1920", "Output nothing
# except 1080x1920", "No size other than 1080x1920 is accepted" ("Any vertical size except 768x1024" excludes it).
SIZE_ONLY_BEFORE_RE = re.compile(
    r"\b(?:nothing|no\s+(?:other\s+)?(?:size|sizes|resolution|resolutions|output|outputs|format|dimensions?|image|"
    r"images|picture|pictures|frame|frames)|"
    r"(?:not|never|don['’]t|do\s+not|does\s+not|must\s+not|should\s+not|cannot|can['’]t)\b[^.;:]{0,40}?"
    r"\b(?:anything|any\s+(?:other\s+)?(?:size|resolution|format|dimensions?|image|picture|output|frame)s?))\s*,?\s*"
    r"(?:other\s+than|except|but|"
    r"besides|apart\s+from|save)\s+(?:(?:a|an|the|this|one|exactly)\s+)?$", re.I)
SIZE_PROHIBITED_AFTER_RE = re.compile(
    r"^\s*(?:pixels?|px)?\s*(?:is|are)\s+(?:not\s+(?:allowed|accepted|acceptable|permitted|wanted|used)|forbidden|"
    r"prohibited|wrong|rejected|banned)\b|"
    # V11.22: "(720x1280 must be rejected)", "720x1280 must not be used"
    r"^\s*(?:pixels?|px)?\s*(?:must|should|will)\s+(?:(?:not|never)\s+be\s+(?:used|output|generated|accepted|allowed|"
    r"delivered)|be\s+(?:rejected|refused|avoided|excluded))\b", re.I)
# A size of something else: a reference, source, example, earlier version or resize ("Reference image is 768x1024")
SIZE_NOT_OUTPUT_BEFORE_RE = re.compile(
    r"\b(?:reference|ref|source|original|input|uploaded|upload|attached|attachment|example|e\.g|for\s+example|"
    r"for\s+instance|such\s+as|like|previous(?:ly)?|earlier|old|older|legacy|historical|used\s+to\s+be|was|were|"
    r"from|resiz\w*|rescal\w*|downscal\w*|upscal\w*|scal(?:e|ed|ing)|crop\w*|convert\w*)\b[^.;:,]{0,40}$|"
    # V11.22: a size the prompt says to ignore ("Ignore the 768x1024 size", "regardless of the 768x1024 input"); not
    # "Ignore any other size and output exactly 1080x1920"
    r"\b(?:ignor\w*|disregard\w*|discard\w*|regardless\s+of|irrespective\s+of)\s+(?:the\s+|its\s+|this\s+|that\s+|"
    r"an?\s+)?(?:(?:original|source|input|old|existing|current|uploaded|attached|reference)\s+)?$|"
    # V11.22: a label of the input ("Input: 768x1024", "Source image size: 768x1024")
    r"\b(?:input|source|reference|ref|original|uploaded|upload|attached|attachment)(?:\s+(?:image|photo|picture|file|"
    r"frame|size|resolution|dimensions?|format))*\s*[:=]\s*(?:(?:a|an|the)\s+)?$", re.I)
SIZE_NOT_OUTPUT_AFTER_RE = re.compile(
    r"^\s*(?:pixels?\s+|px\s+)?(?:reference|source|original|input)\b|"
    # V11.22: "768x1024 size of the original image", "768x1024 from the source photo"; not "exactly 1080x1920 pixels in
    # the original vertical format" (the format of the output)
    r"^\s*(?:pixels?\s+|px\s+)?(?:(?:size|resolution|dimensions?)\s+)?(?:of|from)\s+(?:the\s+|an?\s+|this\s+|that\s+|"
    r"its\s+|her\s+|his\s+)?(?:original|source|input|reference|uploaded|attached|old|older|previous|earlier|legacy|"
    r"existing)\s+(?:[\w-]+\s+)?(?:image|images|photo|photos|photograph|picture|file|frame|poster|scan|screenshot|"
    r"version|upload|reference|drawing)\b|"
    # V11.22: "at 768x1024 in the attached reference photo"
    r"^\s*(?:pixels?\s+|px\s+)?(?:in|on)\s+(?:the\s+|this\s+|that\s+)?(?:attached|uploaded|original|source|input|"
    r"reference)\s+(?:[\w-]+\s+)?(?:image|images|photo|photos|photograph|picture|file|scan|screenshot|reference)\b"
    r"(?!['’]s|\s+(?:style|lighting|colou?rs?|palette|look|mood|tone|aesthetic|feel)\b)",
    re.I)
# ... or of a device or picture inside the scene, right next to the size ("a phone screen showing a 1080x1920 video",
# "a 768x1024 photo"). A mandatory output size wins over these ("Final output: a video thumbnail at 1080x1920").
SIZE_DEVICE_BEFORE_RE = re.compile(
    r"(?<![\w-])(?:photo|photograph|screenshot|sensor|monitor|display|screen|phone|laptop|tablet|tv|television|camera)s?"
    r"\s+(?:(?:of|with|is|was|shows?|showing|displays?|displaying|plays?|playing|resolution|size)\s+)?"
    r"(?:(?:a|an|the)\s+)?$", re.I)
SIZE_DEVICE_AFTER_RE = re.compile(
    r"^\s*(?:pixels?\s+|px\s+)?(?:photo|photograph|screenshot|screen|display|monitor|phone|tv)\b(?!-)", re.I)
SIZE_DEVICE_RESOLUTION_RE = re.compile(
    r"\b(?:phone|smartphone|mobile|screen|monitor|display|tablet|laptop|tv|television|camera|cctv|computer|sensor|"
    r"projector)(?:['’]s)?\s+(?:(?:screen|native|display|camera|panel)\s+)?(?:with\s+(?:a|an|the)\s+)?"
    r"(?:(?:screen|native|display)\s+)?(?:resolution|dimensions?|size)\s*(?:(?:of|is|was|at)\s+)?[:=]?\s*$", re.I)
# A clause that opens with an output label makes its sizes mandatory: "Final output: a YouTube Shorts video
# thumbnail at 1080x1920", "Output resolution: 1080x1920".
SIZE_OUTPUT_LABEL_RE = re.compile(
    r"^\W*(?:the\s+)?(?:final\s+|required\s+)?(?:output|canvas|resolution|dimensions?|image\s+size)"
    r"(?:\s+(?:resolution|size|dimensions?|canvas|format))?(?:\s+(?:for|of)\s+(?:[\w-]+\s+){0,3}?[\w-]+)?\s*[:=]",
    re.I)
# A ratio after any negation in its clause is not approved ("Do not copy the 3:4 portrait framing").
RATIO_NEGATED_BEFORE_RE = re.compile(
    r"\b(?:not|never|no|avoid\w*|without|instead\s+of|rather\s+than|except|forbid\w*|prohibit\w*|reject\w*|"
    r"exclud\w*|don['’]t|do\s+not|must\s+not|should\s+not|cannot|can['’]t|other\s+than)\b(?:[^.;:,]|(?<=\d):(?=\d))"
    r"{0,40}$", re.I)
SIZE_MANDATORY_BEFORE_RE = re.compile(
    r"\b(?:output(?:\s+(?:resolution|size|dimensions?|canvas))?|final\s+(?:output|resolution|size|canvas|"
    r"image(?:\s+size)?)|canvas(?:\s+size)?|required\s+(?:output\s+)?(?:resolution|size|dimensions?)|resolution|"
    r"dimensions?|(?:generate[ds]?|generating|render(?:ed|s)?|rendering|create[ds]?|creating|produce[ds]?|producing|"
    r"deliver(?:ed|s)?|export(?:ed|s)?)\s+(?:(?:natively|directly|only|exactly|always)\s+)?"
    r"(?:(?:it|this|the|an?)\s+(?:image|thumbnail|poster|picture|frame)?\s*)?"
    r"(?:at|in)|exactly|precisely|must\s+be|has\s+to\s+be|strictly|only)\s*[:=]?\s*(?:(?:at|of|to|is|as)\s+)?"
    r"(?:the\s+)?(?:[\w:-]+\s+){0,2}?$", re.I)
# V11.22: "Generate exactly one 9:16 image at 1080x1920 pixels", "Make exactly one image in 9:16 at 1080x1920",
# "Generate exactly one 9:16 image of / sized / measuring 1080x1920 pixels": up to nine words of the clause between the
# verb and the size, without a hedge among them ("preferably", "about", "up to"); see _scene_size for the sizes of
# things in the scene and SIZE_HEDGE_AFTER_RE for "if possible".
_SIZE_INTRO = (r"(?:(?:at|in)\s+(?:(?:exactly|precisely|strictly|full|native)\s+){0,2}(?:(?:hd|fhd|uhd|qhd)\s+)?"
               r"(?:(?:a|the)\s+(?:resolution|size)\s+of\s+)?|of\s+(?:exactly\s+)?|sized\s+(?:at\s+)?|measuring\s+|"
               r"(?:that|which)\s+(?:is|are)\s+(?:exactly\s+)?|with\s+(?:a|the)\s+(?:size|resolution)\s+of\s+|"
               r"whose\s+(?:size|resolution)\s+is\s+|\(\s*)")
_SIZE_VERB = (r"(?:generate[ds]?|generating|render(?:ed|s)?|rendering|create[ds]?|creating|produce[ds]?|producing|"
              r"deliver(?:ed|s)?|export(?:ed|s)?|make|makes|making|draw|draws|drawing|paint|paints|illustrate[ds]?|"
              r"illustrating|design|designs|designing|output|outputs|outputting|provide[ds]?|providing|give|gives|"
              r"giving|return(?:s|ed)?|returning|prepare[ds]?|preparing|send|sends)")
_SIZE_FILLER_STOP = (r"(?!(?:with|showing|displaying|where|which|that|who|whose|while|and|but|or|then|after|before|"
                     r"when|"
                     r"preferably|ideally|possibly|optionally|roughly|approximately|around|about|nearly|almost|up|max|"
                     r"maximum|min|minimum|least|most|if)\b)")
SIZE_GENERATE_AT_RE = re.compile(rf"\b{_SIZE_VERB}\s+(?:{_SIZE_FILLER_STOP}[\w:'’-]+\s+){{0,12}}?{_SIZE_INTRO}$", re.I)
# ... across commas ("Generate one image of the protagonist, vertical 9:16, at 1080x1920"): only when the clause names
# the size's own ratio (see size_role).
SIZE_GENERATE_AT_COMMA_RE = re.compile(
    rf"\b{_SIZE_VERB}\s+(?:{_SIZE_FILLER_STOP}[\w:'’-]+,?\s+){{0,14}}?{_SIZE_INTRO}$", re.I)
# V11.22: "Generate exactly one 9:16 image, 1080x1920 pixels.": the size right after the image noun and a comma.
SIZE_GENERATE_COMMA_RE = re.compile(
    rf"\b{_SIZE_VERB}\s+(?:(?!(?:with|showing|displaying|where|"
    r"which|that|who|whose|while|and|but|or|then|after|before|when|of)\b)[\w:'’-]+\s+){0,8}?(?:image|picture|frame|"
    r"poster|thumbnail|illustration|artwork|output|portrait|wallpaper)\s*,\s*(?:(?:size|resolution|dimensions?)\s*"
    r"[:=]?\s*)?$", re.I)
# V11.22: words right after such a size that make it a preference or a bound, not a demand.
SIZE_HEDGE_AFTER_RE = re.compile(
    r"^\s*(?:pixels?|px)?\s*[,(]?\s*(?:if\s+(?:possible|available|supported|feasible|you\s+can|it\s+is\s+(?:possible|"
    r"available|supported)|you\s+are\s+able(?:\s+to)?|(?:the|your)\s+(?:tool|model|generator|app|system)\s+"
    r"(?:allows|supports|can|permits|offers\s+it))\b|or\s+something\s+close\b|give\s+or\s+take\b|"
    r"(?:though|although|but)\s+other\s+(?:[\w:]+\s+)?sizes?\s+(?:also\s+)?(?:work|are\s+(?:fine|ok|okay|"
    r"acceptable))\b|"
    r"unless\b|or\s+(?:any|another|other|a\s+(?:similar|different|smaller|larger|bigger|lower|higher|close|"
    r"comparable)|the\s+(?:closest|nearest)|similar|larger|bigger|higher|smaller|lower|so|more|less|close|near|"
    r"thereabouts|equivalent|comparable|whatever)\b|(?:where|when|whenever)\s+(?:possible|supported|available|"
    r"allowed|feasible|you\s+can)\b|(?:though|although|but)\s+(?:any|another|a\s+different)\b[^.;]{0,40}\b(?:works?|"
    r"is\s+(?:fine|ok|okay|acceptable)|will\s+do)\b|ideally\b|preferabl[ey]\b|preferred\b|optional(?:ly)?\b|"
    r"approximately\b|roughly\b|at\s+(?:least|most)\b|max(?:imum)?\b|min(?:imum)?\b)", re.I)
# V11.22: a later clause of the same sentence, or the next sentence's opening, that allows other sizes ("Generate one
# 9:16 image at 1080x1920; other 9:16 sizes are fine too", "... at 1080x1920. Other sizes are fine."); not "no other
# size is acceptable".
OTHER_SIZES_FINE_RE = re.compile(
    r"^(?:[^.!?]{0,80}?|[^.!?]{0,40}[.!?]\s+)(?<!\bno\s)(?<!\bnot\s)\b(?:other|any|different|alternative)\s+"
    r"(?:[\w:]+\s+){0,2}?(?:sizes?|resolutions?|dimensions?)\s+(?:(?:are|is|will\s+be|would\s+be)\s+)?"
    r"(?:also\s+|equally\s+)?(?:fine|ok|okay|acceptable|allowed|accepted|welcome|work|will\s+do)\b", re.I)
# V11.22: the depicted object of a generated image ("Generate an image of a phone screen at 1080x2400"): not the output.
DEPICTED_DEVICE_RE = re.compile(
    r"\bof\s+(?:a|an|the|his|her|their|its)?\s*(?:[\w-]+\s+){0,2}?(?:screen|phone|smartphone|monitor|tablet|tv|"
    r"television|laptop|display|photo|photograph)s?\s+(?:at|in)\s+(?:a\s+|the\s+)?(?:resolution\s+of\s+)?$", re.I)
# V11.22: a device or a picture in the scene right before "at/in WxH" ("... the protagonist holding a phone at
# 1080x2400", "... staring at a billboard at 1080x1920"); "for phone screens at 1024x1792" names the output's purpose
# instead, and "looking at the camera" is no device.
DEVICE_AT_RE = re.compile(
    r"(?<![\w-])(?:phone|smartphone|mobile|monitor|tablet|tv|television|laptop|computer|cctv|projector|display|"
    r"screen|video|clip|reel|footage|film|movie|stream|livestream|recording|broadcast|feed|screenshot|billboard|"
    r"hoarding|banner|flyer|poster|photo|photograph)s?"
    rf"(?:\s+(?:screen|display|monitor)s?)?\s+{_SIZE_INTRO}$", re.I)
RATIO_IN_TEXT_RE = re.compile(r"(?<![\d.])(\d{1,2})\s*:\s*(\d{1,2})(?![\d.])")


def _scene_size(span, w, h):
    """V11.22: in a 'Generate ... at WxH' clause the size belongs to something in the scene, not the output: a device
    or a video right before it ('... holding a phone at 1080x2400', '... watching a video in 1080x1920'), or a ratio
    named in the clause that the size does not have."""
    device = DEVICE_AT_RE.search(span)
    # The output noun itself ("Generate exactly one 9:16 video frame at ...") is no device in the scene; one after
    # "of", "showing", "holding", ... is.
    # "pinning a flyer sized at 1080x1920", "holding an old poster printed at 1080x1920": a size given to another noun
    # than the output's ("with a size of 1080x1920" is the output's own size).
    attach = re.search(r"\b([\w-]+)\s+(?:sized\s+(?:at\s+)?|measuring\s+|(?:that|which)\s+(?:is|are)\s+"
                       r"(?:sized\s+(?:at\s+)?)?|of\s+|(printed|framed|displayed|pinned|hung|hanging|mounted|posted|"
                       r"taped|projected)\s+(?:at|in)\s+)$", span, re.I)
    scene_verb = re.search(r"\b(?:holding|carrying|reading|watching|scrolling|clutching|gripping|pinning|hanging|"
                           r"showing|with)\b", span, re.I)
    if attach and not re.fullmatch(r"sizes?|resolutions?|dimensions?|formats?|ratios?|aspect|pixels?|canvas",
                                   attach[1], re.I):
        output_noun = re.fullmatch(r"image|images|picture|frame|poster|thumbnail|illustration|artwork|output|"
                                   r"portrait|wallpaper|version|render", attach[1], re.I)
        if (scene_verb and not output_noun or
                attach[2] and (not output_noun or scene_verb and scene_verb.start() < attach.start())):
            return True
    lead = span[:device.start()].split(None, 1)[-1] if device and " " in span[:device.start()] else ""
    inside = device and re.search(r"\b(?:of|with|showing|holding|looking|watching|scrolling|staring|reading|on|in|at|"
                                  r"from|beside|near|inside|carrying|filming|recording|using|playing)\b", lead, re.I)
    if device and re.match(r"(?:billboard|hoarding|banner|flyer|poster|photo|photograph)", device[0], re.I):
        # a picture can be the output too ("Generate one 9:16 poster at ...", "in 9:16 as a poster at ..."): only one
        # that the scene holds, shows or places counts ("staring at a billboard at ...", "of an old photo at ...")
        inside = re.search(r"\b(?:of|with|showing|holding|looking\s+at|watching|staring\s+at|gazing\s+at|reading|"
                           r"carrying|beside|near|next\s+to|under|behind|below|above|on|at|pinning|hanging|clutching|"
                           r"gripping|toward|towards|into)\s+(?:[\w'’-]+\s+){0,3}$", span[:device.start()], re.I)
    if inside and not re.search(r"\bfor\s+(?:(?:a|an|the|all|any)\s+)?(?:[\w-]+\s+)?$", span[:device.start()], re.I):
        return True
    return any(int(b) and h and abs(int(a) / int(b) - w / h) > 0.03 for a, b in RATIO_IN_TEXT_RE.findall(span))


SIZE_STRONG_BEFORE_RE = re.compile(r"\b(?:exactly|precisely|strictly|only)\s*[:=]?\s*(?:(?:at|of|to|is|as)\s+)?$|"
                                   # V11.23: "one true 1080x1920", "true vertical 1080x1920"
                                   r"\btrue\s+(?:(?:vertical|portrait|9:16)\s+){0,2}$", re.I)
# V11.23: "1080 pixels wide and 1920 pixels tall" is the size 1080x1920 (read like "1080x1920 pixels").
WIDE_TALL_RE = re.compile(r"(?<![\d.])([1-9][0-9]{2,3})\s*(?:pixels?|px)\s+wide\s*(?:,\s*)?(?:and|by|x|×)\s+"
                          r"([1-9][0-9]{2,3})\s*(?:pixels?|px)\s+(?:tall|high)\b", re.I)
SIZE_MANDATORY_AFTER_RE = re.compile(
    r"^\s*(?:pixels?|px)?\s*(?:only|exactly)\b|^\s*(?:pixels?\s+|px\s+)?(?:canvas|output)\b|"
    r"^\s*(?:pixels?\s+|px\s+)?(?:is|are)\s+(?:required|mandatory)\b", re.I)


def _clause_around(text, start, end):
    """(the words before a size in its clause, the words after it in its clause)."""
    before = CLAUSE_SPLIT_RE.split(text[max(0, start - 100):start])[-1]
    after = CLAUSE_SPLIT_RE.split(text[end:end + 80], maxsplit=1)[0]
    return before, after


def size_role(text, m):
    """'prohibited' | 'other' (not an output size) | 'mandatory' | 'approved' for the size matched at m. In order: a
    double negation naming the only size; a negation that governs the size; a reference, source, example or resize;
    a device or picture right next to it or a device's resolution; a mandatory output statement (a weak one only in a
    clause without a negation: "No text ... at operator-selected resolution 1024x1792" stays approved); otherwise an
    approved alternative. Failing towards "approved" never rejects a correct image."""
    before, after = _clause_around(text, m.start(), m.end())
    w, h = int(m[1]), int(m[2])
    if SIZE_NOT_REQUIRED_BEFORE_RE.search(before):
        return "approved"
    if SIZE_ONLY_BEFORE_RE.search(before):
        return "mandatory"
    if SIZE_PROHIBITED_BEFORE_RE.search(before) or SIZE_PROHIBITED_AFTER_RE.match(after):
        return "prohibited"
    not_output_after = SIZE_NOT_OUTPUT_AFTER_RE.match(after)
    output_ratio = h and (abs(w / h - 9 / 16) <= 0.03 or any(
        int(b) and abs(int(a) / int(b) - w / h) <= 0.03 for a, b in RATIO_IN_TEXT_RE.findall(text)))
    if (not_output_after and output_ratio and re.match(r"\s*(?:pixels?\s+|px\s+)?from\b", after, re.I) and
            (SIZE_GENERATE_AT_RE.search(before) or SIZE_STRONG_BEFORE_RE.search(before))):
        not_output_after = None      # V11.22: "Generate ... at 1080x1920 pixels from the attached reference photo"
    source = SIZE_NOT_OUTPUT_BEFORE_RE.search(before)
    demand = SIZE_GENERATE_AT_RE.search(before)
    if (source and demand and output_ratio and source.start() > demand.start() and
            re.match(r"(?:old|older|from|like|was|were|earlier|previous(?:ly)?)\b", source[0], re.I)):
        source = None                # V11.22: "Generate ... of the protagonist near the old well at 1080x1920 pixels"
    if source or not_output_after:
        return "other"
    output_verb = re.search(r"\b(?:render|generate|create|produce|output|export|deliver)\w*\s+"
                            r"(?:(?:it|this|the\s+image)\s+)?(?:at|in)\s+(?:[\w-]+\s+){0,3}$", before, re.I)
    if not output_verb and (SIZE_DEVICE_BEFORE_RE.search(before) or SIZE_DEVICE_AFTER_RE.match(after) or
                            SIZE_DEVICE_RESOLUTION_RE.search(before)):
        return "other"
    if SIZE_STRONG_BEFORE_RE.search(before) or SIZE_MANDATORY_AFTER_RE.match(after):
        return "mandatory"
    if DEPICTED_DEVICE_RE.search(before):
        return "other"
    # V11.22: "at 1080x1920 if possible", "...; other 9:16 sizes are fine too" prefer a size, never demand it
    hedged = SIZE_HEDGE_AFTER_RE.match(after) or OTHER_SIZES_FINE_RE.match(text[m.end():m.end() + 160])
    if not hedged and not RATIO_NEGATED_BEFORE_RE.search(before) and (SIZE_MANDATORY_BEFORE_RE.search(before) or
                                                                      SIZE_OUTPUT_LABEL_RE.match(before)):
        return "mandatory"
    if re.match(r"\s*(?:pixels?|px)?\s*(?:on|in|across)\s+(?:his|her|their|the|a|an|its)\s+(?:[\w-]+\s+)?(?:phone|"
                r"smartphone|screen|laptop|tablet|monitor|tv|television|computer|projector|wall|desk)\b"
                r"(?!\s+(?:screen\s+)?"
                r"(?:format|ratio|size|resolution|layout|aspect|style|orientation|shape|proportions?)\b)", after, re.I):
        return "approved"            # V11.22: "... a photo in 1080x1920 on his laptop": a size inside the scene
    verb = SIZE_GENERATE_AT_RE.search(before) or (
        SIZE_GENERATE_COMMA_RE.search(before) if re.match(r"\s*(?:pixels?|px)?\s*(?:$|,)", after, re.I) else None)
    if verb is None:
        wide = SIZE_GENERATE_AT_COMMA_RE.search(before)
        ratios = RATIO_IN_TEXT_RE.findall(before[wide.start():]) if wide else []
        if wide and h and "," in before[wide.start():] and any(
                int(b) and abs(int(a) / int(b) - w / h) <= 0.03 for a, b in ratios):
            verb = wide              # "Generate one image of the protagonist, vertical 9:16, at 1080x1920"
    if (verb and not hedged and not RATIO_NEGATED_BEFORE_RE.search(before) and
            not _scene_size(before[verb.start():], w, h)):
        return "mandatory"
    return "approved"


# V11.22: an explicit alternative next to a size ("1024x1792 or 1080x1920", "the 1024x1792 option", "also accepted").
ALTERNATIVE_CUE_RE = re.compile(
    r"\b(?:or|either|option|options|alternative(?:ly)?|also\s+(?:accept\w*|fine|ok|okay|allowed|approved)|acceptable|"
    r"accepted|operator[- ]selected|if\s+the\s+operator)\b", re.I)


def _own_size_cue(after):
    """The words right after a size give it its own role ("1080x1920 only", "768x1024 is wrong", "768x1024 reference
    image")."""
    return bool(SIZE_MANDATORY_AFTER_RE.match(after) or SIZE_PROHIBITED_AFTER_RE.match(after) or
                SIZE_NOT_OUTPUT_AFTER_RE.match(after) or SIZE_DEVICE_AFTER_RE.match(after) or
                re.match(r"\s*(?:pixels?\s+|px\s+)?(?:is|are)\s+(?:required|needed|mandatory|fine|ok|okay|allowed|"
                         r"accepted|acceptable|preferred)\b", after, re.I))


# A negation or a reference extends to further sizes of a list without a cue of their own: "Do not use 1024x1536
# or 768x1024", "Do not use 768x1024, 1024x1536 or 1024x1024"; never across a cue ("768x1024, 1080x1920 only").
SIZE_LIST_JOIN_RE = re.compile(r"\s*(?:pixels?\s+|px\s+)?(?:,\s*(?:or\s+|and\s+|nor\s+)?|(?:or|and|nor|/)\s*)$", re.I)
# A ratio named for something else: "The reference photo is a 3:4 portrait", "The old poster was a 2:3 portrait".
RATIO_NOT_OUTPUT_RE = re.compile(
    r"\b(?:reference|ref|source|input|uploaded|upload|attached|attachment|example|e\.g|for\s+example|"
    r"previous(?:ly)?|earlier|legacy|was|were|original\s+(?:photo|photograph|image|picture|poster|artwork|file|frame))"
    r"\b[^.;:,]{0,40}$", re.I)


class Geometry:
    """Approved geometry of one generated image: exact aspect ratios from the prompt (default vertical 9:16), the
    output sizes the prompt or heading approves, the exact sizes when the prompt makes an output size mandatory, the
    prohibited sizes, and the sizes it names for something else (kept for the report)."""

    def __init__(self, ratios, sizes, exact, prohibited=(), other=(), overridden=()):
        self.ratios, self.sizes, self.exact = list(ratios), list(sizes), list(exact)
        self.prohibited, self.other = list(prohibited), list(other)
        # V11.22: sizes of the heading, or of another sentence without an alternative cue, that the prompt's
        # mandatory output size overrides.
        self.overridden = list(overridden)

    @property
    def label(self):
        if self.exact:
            return "exactly " + " or ".join(f"{w}x{h}" for w, h in self.exact)
        text = "vertical " + " or ".join(f"{w}:{h}" for w, h in self.ratios)
        return text + (" (or " + ", ".join(f"{w}x{h}" for w, h in self.sizes) + ")" if self.sizes else "")

    def describe(self):
        """The label plus the sizes the prompt excludes or names for something other than the output."""
        text = self.label
        if self.prohibited:
            text += "; excluded by the prompt: " + ", ".join(f"{w}x{h}" for w, h in self.prohibited)
        if self.other:
            text += "; named for something else, not approved as output sizes: " + \
                    ", ".join(f"{w}x{h}" for w, h in self.other)
        if self.overridden:
            text += "; overridden by the prompt's mandatory output size: " + \
                    ", ".join(f"{w}x{h}" for w, h in self.overridden)
        return text


def output_geometry(prompt, header=""):
    """The approved geometry of one image. Sizes in its blueprint heading ('IMG-17 (... Thumbnail · 1024x1792 · ...)')
    count like sizes in the prompt; aspect ratios come from the prompt only."""
    unique = lambda sizes: list(dict.fromkeys(sizes))                                    # noqa: E731
    prompt = WIDE_TALL_RE.sub(lambda m: f"{m[1]}x{m[2]} pixels", prompt)
    header = WIDE_TALL_RE.sub(lambda m: f"{m[1]}x{m[2]} pixels", header or "")
    ratios = []
    for m in RATIO_IN_PROMPT_RE.finditer(prompt):
        w, h = int(m[1] or m[3]), int(m[2] or m[4])
        # Read in context: "The reference photo is a 3:4 portrait", "not 3:4" or "A 3:4 portrait is not allowed"
        # approves nothing.
        before, after = _clause_around(prompt, m.start(), m.end())
        if (h > w and not RATIO_NEGATED_BEFORE_RE.search(before) and not RATIO_NOT_OUTPUT_RE.search(before) and
                not SIZE_PROHIBITED_AFTER_RE.match(after)):
            ratios.append((w, h))
    ratios = unique(ratios) or [(9, 16)]
    found = {"mandatory": [], "approved": [], "prohibited": [], "other": []}
    placed = []                                       # (size, role, from the prompt, sentence start, alternative cue)
    sentence_of = lambda pos: next((a for a, b, _ in _sentences(prompt) if a <= pos < b), 0)     # noqa: E731
    for text in (prompt, header or ""):
        prev = None
        for m in SIZE_IN_PROMPT_RE.finditer(text):
            role = size_role(text, m)
            join = text[prev[0].end():m.start()] if prev is not None else ""
            before, after = _clause_around(text, m.start(), m.end())
            listed = SIZE_LIST_JOIN_RE.fullmatch(join) and (
                not re.fullmatch(r"\s*(?:pixels?\s+|px\s+)?,\s*", join) or
                re.match(r"\s*(?:pixels?\s+|px\s+)?,?\s*(?:or|and|nor)\s+\d{3,4}\s*[x×]", after, re.I))
            if (prev is not None and prev[1] in ("prohibited", "other") and role in ("approved", "other") and listed and
                    not _own_size_cue(after)):
                role = prev[1]
            elif (prev is not None and prev[1] == "prohibited" and role == "approved" and not after.strip() and
                  re.fullmatch(r"\s*(?:pixels?\s+|px\s+)?,\s*", join)):
                # "Do not use 768x1024, 1024x1536.": not approved; not excluded either ("Not 768x1024, 1080x1920.").
                role = "other"
            w, h = int(m[1]), int(m[2])
            if (role == "prohibited" and any(w * rh == h * rw for rw, rh in ratios) and not listed and
                    not SIZE_DIRECT_PROHIBITION_RE.search(before) and not SIZE_PROHIBITED_AFTER_RE.match(after)):
                role = "approved"        # "Do not generate a second image at 1080x1920" excludes no 9:16 size
            found[role].append((w, h))
            placed.append(((w, h), role, text is prompt, sentence_of(m.start()) if text is prompt else -1,
                           bool(ALTERNATIVE_CUE_RE.search(before[-60:] + " " + after[:60]))))
            prev = (m, role)
    # A size the prompt makes mandatory is never excluded by another mention of it.
    prohibited = [s for s in unique(found["prohibited"]) if s not in found["mandatory"]]
    portrait = lambda sizes: [s for s in unique(sizes) if s[1] > s[0] and s not in prohibited]   # noqa: E731
    mandatory, approved = portrait(found["mandatory"]), portrait(found["approved"])
    overridden = []
    prompt_mandatory = [size for size, role, own, _, _ in placed if own and role == "mandatory"]
    if prompt_mandatory:
        # V11.22: the prompt's mandatory output size controls the output. Alternatives count only when the same
        # instruction permits them: the same sentence ("operator-selected resolution of 1024x1792 or 1080x1920", "If
        # the operator selects the 1024x1792 option, plan ... the final 1080x1920 canvas") or an explicit alternative
        # cue. Sizes in the heading ("Thumbnail · 1024x1792") never widen it.
        sentences = {start for _, role, own, start, _ in placed if own and role == "mandatory"}
        allowed = [size for size, role, own, start, cue in placed
                   if own and role == "approved" and (start in sentences or cue)]
        mandatory = portrait(prompt_mandatory)
        overridden = [size for size in portrait(found["approved"]) if size not in allowed and size not in mandatory]
        approved = [size for size in portrait(allowed) if size not in mandatory]
    exact = unique(mandatory + approved) if mandatory else []
    return Geometry(ratios, [] if mandatory else approved, exact, prohibited,
                    [s for s in unique(found["other"]) if s not in mandatory + approved], overridden)


def ratio_name(w, h):
    """The exact ratio of w x h: a common name when it is exactly one ('2:3'), else the reduced fraction."""
    for rw, rh in KNOWN_RATIOS:
        if w * rh == h * rw:
            return f"{rw}:{rh}"
    g = math.gcd(w, h)
    return f"{w // g}:{h // g}"


def geometry_check(w, h, geo):
    """'' when a generated output of w x h meets the approved geometry, else the precise mismatch."""
    if (w, h) in geo.prohibited:
        return f"{w}x{h} is excluded by the prompt; a {geo.label} image is required"
    if geo.exact:
        return "" if (w, h) in geo.exact else f"{w}x{h} ({ratio_name(w, h)}) is not the required {geo.label}"
    if (w, h) in geo.sizes:
        return ""
    if h <= w:
        return (f"{w}x{h} is {'square' if w == h else 'landscape'} ({ratio_name(w, h)}); a {geo.label} image is "
                "required")
    if any(w * rh == h * rw for rw, rh in geo.ratios):
        return ""
    if any(abs((w / h) / (rw / rh) - 1) <= GEOMETRY_TOLERANCE for rw, rh in geo.ratios):
        return f"{w}x{h} is {ratio_name(w, h)}, close to but not exactly the required {geo.label}"
    return f"{w}x{h} is {ratio_name(w, h)}, not the required {geo.label}"


def plan_geometry(plan, prompt):
    """The geometry plan_episode() derived from the prompt and its heading; the prompt alone without a plan."""
    return getattr(plan, "geometry", None) or output_geometry(prompt)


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


IMAGE_SUBDIR = "images"
ROUTING_STATE_FILE = "_wg_routing_state.json"


def episode_stem(folder):
    """EP_NN_Slug for an image folder in either layout: EP_NN_Slug_IMAGES or EP_NN_Slug/images."""
    name = folder.name
    if name.casefold() == IMAGE_SUBDIR:
        return folder.parent.name
    return name[:-len("_IMAGES")] if name.casefold().endswith("_images") else name


def output(folder, n):
    return folder / f"IMG_{n:02d}_{episode_stem(folder)}.png"


def _entry(parent, name):
    """parent/name if it exists; on a case-sensitive filesystem also an entry that differs only in case."""
    path = parent / name
    if path.exists() or path.is_symlink():
        return path
    try:
        return next((e for e in parent.iterdir() if e.name.casefold() == name.casefold()), None)
    except OSError:
        return None


def _episode_pngs(folder):
    try:
        return sorted(f.name for f in folder.iterdir()
                      if f.is_file() and f.suffix.lower() == ".png" and re.match(r"IMG_[0-9]{2,}_", f.name, re.I))
    except OSError:
        return []


def resolve_episode_dir(base, path):
    """Folder 2 for one story, computed without creating anything: (folder, layout, notes, problem).
    An existing EP_NN_Slug_IMAGES folder (legacy layout) is resumed in place. A new episode uses
    EP_NN_Slug/images. Exactly one location is authoritative; production images in both is a conflict."""
    slug = build_ep_slug(path.stem)
    legacy = _entry(base, slug + "_IMAGES")
    parent = _entry(base, slug)
    modern = _entry(parent, IMAGE_SUBDIR) if parent is not None and parent.is_dir() else None
    notes, problem = [], ""
    found = [(f, layout) for f, layout in ((legacy, "legacy"), (modern, "episode")) if f is not None]
    for f, _ in found + ([(parent, "episode")] if parent is not None else []):
        if f.is_symlink() or f.is_junction() or not f.is_dir():
            problem = f"Refusing redirected or non-directory episode location {f}"
    filled = [(f, layout) for f, layout in found if _episode_pngs(f)]
    if len(filled) == 2:
        problem = (f"Two image locations for EP {slug}: {filled[0][0]} ({len(_episode_pngs(filled[0][0]))} images) and "
                   f"{filled[1][0]} ({len(_episode_pngs(filled[1][0]))} images). Keep one before running.")
    if filled:
        folder, layout = filled[0]
    elif found:
        folder, layout = found[0]
    else:
        folder, layout = base / slug / IMAGE_SUBDIR, "episode"
    if len(found) == 2 and len(filled) < 2:
        other = next(f for f, _ in found if f != folder)
        notes.append(f"Ignoring empty alternative image folder {other}; using {folder}")
    number = int(re.match(r"EP_([0-9]+)_", slug)[1])
    try:
        strangers = sorted(e.name for e in base.iterdir() if e.is_dir() and
                           re.match(fr"EP_0*{number}_", e.name) and e.name.casefold() not in
                           (slug.casefold(), (slug + "_IMAGES").casefold()))
    except OSError:
        strangers = []
    if strangers:
        notes.append(f"Other folders for episode {number} are never used as references: " + " | ".join(strangers))
    return folder, layout, notes, problem


def prepare(base, path, items):
    slug = build_ep_slug(path.stem)
    legacy = re.sub(r"[^A-Za-z0-9]+", "_", path.stem).strip("_")[:32]
    folder, layout, notes, problem = resolve_episode_dir(base, path)
    if problem:
        raise ValueError(problem)
    owner = folder.parent if layout == "episode" else folder
    for d in (owner, folder):
        if d.exists() and (d.is_symlink() or d.is_junction()):
            raise ValueError(f"Refusing redirected episode directory {d}")
    owner.mkdir(exist_ok=True)
    folder.mkdir(exist_ok=True)
    expected_parent = owner.resolve() if layout == "episode" else base.resolve()
    if owner.resolve().parent != base.resolve() or folder.resolve().parent != expected_parent or \
            folder.is_symlink() or folder.is_junction():
        raise ValueError(f"Refusing redirected episode directory {folder}")
    for note in notes:
        log(note)
    state = dict(story_md_path=str(path.resolve()), story_md_name=path.name,
                 story_topic=extract_story_topic_name(path), story_slug=slug, legacy_slug=legacy,
                 images_folder=str(folder.resolve()), videos_folder=str(base / "ALL STORY VID"),
                 image_layout=layout, episode_dir=str(owner.resolve()))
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
   // progress: the reply is still being produced - a progress element, a standalone status line ("Creating image",
   // "Thinking") or the singular label "creating image" / "generating image". Finished answers such as "I can't help
   // with creating images ..." or "You're generating images too quickly" are not progress.
   const statusLine=/^\W*(?:(?:creating|generating|making|rendering|drawing|editing|preparing)\s+(?:(?:an?|the|your|one)\s+)?(?:new\s+)?image|image creation in progress|thinking|working on (?:it|your (?:image|request))|getting started|almost (?:done|there))\W*$/im;
   const busyElement=replies.some(e=>e.matches(progress)||visible(progress,e).length);
   status.progress=busyElement||replies.some(e=>statusLine.test(e.innerText)||
      /\b(?:creating|generating) image\b|image creation in progress/i.test(e.innerText));
   // Image detection keeps its earlier condition; the flag above is only reported.
   if(stop||dialogs.length||busyElement||
      replies.some(e=>/creating image|generating image|image creation in progress/i.test(e.innerText)))return status;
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
 // Every attachment needs its own loaded preview image: an empty chip is no identity evidence.
 const loaded=attachments.every(u=>u.imgs.length>0&&u.imgs.every(i=>i.complete&&i.naturalWidth>0)&&
   !(u.el.matches(progress)||deep(progress,u.el).length));
 const fnv=t=>{let h=0x811c9dc5;for(let i=0;i<t.length;i++){h^=t.charCodeAt(i);h=Math.imul(h,16777619)>>>0}
   return t.length+':'+h.toString(16)};
 const srcKey=u=>u.imgs[0]&&src(u.imgs[0])?fnv(src(u.imgs[0])):'';
 const tagOf=u=>u.el.getAttribute('data-wg-ref-slot')||u.imgs[0]?.getAttribute('data-wg-ref-slot')||'';
 // Bindings recorded at verification: position i keeps its tag (when the node survived) and the same preview
 // source (when one was recorded). A replaced or reordered attachment fails one of the two.
 const bindings=Array.isArray(a.bindings)?a.bindings:null;
 const bindingOk=!a.ref||!bindings||(attachments.length===bindings.length&&attachments.every((u,i)=>{
   const b=bindings[i]||{},t=tagOf(u);
   return (!t||t===b.tag)&&(!b.key||srcKey(u)===b.key)&&!!(t||b.key);
 }));
 // Every verified node is still tagged at its own position: only a preview URL can have changed. Python then
 // re-hashes the previews and accepts nothing but the same bytes; the Send gate itself stays bindingOk.
 const bindingTagsOk=!!(a.ref&&bindings&&attachments.length===bindings.length&&attachments.every((u,i)=>{
   const t=tagOf(u);return !!t&&t===(bindings[i]||{}).tag;
 }));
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
 const canSend=!!(enabled(send)&&attached&&bindingOk&&!busy&&onScreen(send)&&hit(send));
 if(a.op==='refslots'){
   // Tag each verified attachment in document order. A tag from an earlier stage found at another
   // position proves the composer reordered attachments.
   const prefix=a.uploadId+':';
   const moved=!!a.uploadId&&attachments.some((u,i)=>tagOf(u).startsWith(prefix)&&tagOf(u)!==prefix+i);
   for(const el of deep('[data-wg-ref-slot]'))el.removeAttribute('data-wg-ref-slot');
   if(!a.uploadId||!a.ref||!attached)return {slots:null,count:attachments.length,moved};
   attachments.forEach((u,i)=>{u.el.setAttribute('data-wg-ref-slot',prefix+i);
     if(u.imgs[0])u.imgs[0].setAttribute('data-wg-ref-slot',prefix+i)});
   return {count:attachments.length,moved,slots:attachments.map((u,i)=>({i,img:!!u.imgs[0],w:u.imgs[0]?.naturalWidth||0,
     h:u.imgs[0]?.naturalHeight||0,scheme:(u.imgs[0]?src(u.imgs[0]):'').split(':')[0],tag:prefix+i,key:srcKey(u)}))};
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
 return {editor:true,editorTag:ed.tagName,editorId:ed.id,empty,ready:canSend,exact,attached,bindingOk,bindingTagsOk,busy,hasDraft,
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


class Refused(RuntimeError):
    """ChatGPT answered the turn with a refusal and no image: a clearly rejected request."""


class ChatError(RuntimeError):
    """ChatGPT showed an error notice. After a Send it is not proof of rejection: the turn is still awaited."""


class SubmittedUnresolved(RuntimeError):
    """The prompt was accepted, or may have been, and no validated image was saved. Never resent automatically."""


class OutputRejected(SubmittedUnresolved):
    """The downloaded image of an accepted prompt failed validation. Its bytes are kept; nothing is resent."""


# Generation transaction of one IMG item. Every state after NOT_SUBMITTED means ChatGPT may have accepted the
# prompt, so the agent may only recover that same turn; it never creates a second request for it. REFUSED is a
# thumbnail that ChatGPT refused: thumbnails are one-shot, so it waits for the owner as well.
TXN_STATES = ("NOT_SUBMITTED", "SUBMITTING", "UNCERTAIN", "ACKNOWLEDGED", "RESULT_PENDING", "RESULT_AVAILABLE",
              "DOWNLOAD_PENDING", "SAVED", "UNRESOLVED", "OUTPUT_REJECTED", "REFUSED")
SUBMITTED_STATES = ("SUBMITTING", "UNCERTAIN", "ACKNOWLEDGED", "RESULT_PENDING", "RESULT_AVAILABLE",
                    "DOWNLOAD_PENDING", "UNRESOLVED", "OUTPUT_REJECTED", "REFUSED")
RESULT_RECOVERY_ROUNDS = 2
RESULT_POLL_SEC = 1            # result inspection interval
RESULT_STABLE_SEC = 4          # a result card must stay the same this long before Download
REJECTION_STABLE_SEC = 15      # a finished turn must answer with only a refusal or limit this long to count as rejected
REJECTED_DIR = "_wg_rejected"


class GenerationLog:
    """Per-episode generation transactions, persisted in the routing state file at every transition so that a
    restart can never send an accepted prompt again. Resolved (saved or clearly rejected) items are removed."""

    def __init__(self, folder, existing=None, persist=True):
        self.folder, self.persist_enabled = folder, persist
        self.items: Dict[str, Dict] = {k: dict(v) for k, v in (existing or {}).items() if isinstance(v, dict)}
        # episode() sets writer(transactions) to write the complete state (records included) in one file write, so a
        # transaction is never removed without the completion record that replaces it.
        self.writer = None

    def state(self, n):
        return (self.items.get(f"IMG-{n:02d}") or {}).get("state", "NOT_SUBMITTED")

    def submitted(self, n):
        return self.state(n) in SUBMITTED_STATES

    def set(self, n, state, **info):
        """SUBMITTING is written to disk before memory changes: if that write fails the click never happens and the
        item stays unsubmitted. Every later transition changes memory first; a failed write is logged and the file
        keeps the earlier state, which is always at least as strict (it never allows a resend)."""
        key, now = f"IMG-{n:02d}", datetime.now().isoformat(timespec="seconds")
        items = {k: dict(v) for k, v in self.items.items()}
        if state in ("NOT_SUBMITTED", "SAVED"):
            if items.pop(key, None) is None and state == "NOT_SUBMITTED":
                return
        else:
            rec = items.setdefault(key, {})
            if state == "SUBMITTING":
                rec.clear()
                rec["submitted"] = now
            rec.update(state=state, updated=now, **{k: v for k, v in info.items() if v not in (None, "")})
        previous, self.items = self.items, items
        if state == "SUBMITTING":
            try:
                self.persist()
            except BaseException:
                self.items = previous
                raise
            return
        try:
            self.persist()
        except (OSError, ValueError) as exc:
            log(f"IMG-{n:02d}: generation state {state} not written to {ROUTING_STATE_FILE} ({short_err(exc)}); "
                "the file keeps the previous state, which never allows a resend")

    def note(self, n, **info):
        """Add facts to the open transaction of IMG-n without a state change (written like a transition)."""
        key = f"IMG-{n:02d}"
        if key not in self.items:
            return
        items = {k: dict(v) for k, v in self.items.items()}
        items[key].update({k: v for k, v in info.items() if v not in (None, "")})
        self.items = items
        try:
            self.persist()
        except (OSError, ValueError) as exc:
            log(f"IMG-{n:02d}: transaction details not written to {ROUTING_STATE_FILE} ({short_err(exc)})")

    def persist(self):
        if not self.persist_enabled or not self.folder.is_dir():
            return
        if self.writer is not None:
            self.writer(dict(self.items))
            return
        state = load_routing_state(self.folder) or {"version": VERSION}
        state["transactions"] = dict(self.items)
        state["updated"] = datetime.now().isoformat(timespec="seconds")
        atomic(self.folder / ROUTING_STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"))


def preserve_rejected(folder, n, data, reason):
    """Keep a rejected download unchanged in _wg_rejected/ (never under the output name, never deleted)."""
    target = folder / REJECTED_DIR
    target.mkdir(exist_ok=True)
    tag = re.sub(r"[^A-Za-z0-9]+", "_", reason)[:40].strip("_") or "rejected"
    path = target / f"{output(folder, n).stem}__{datetime.now().strftime('%Y%m%d_%H%M%S')}__{tag}.png"
    atomic(path, data, expected=None)
    return path


class ComposerError(RuntimeError):
    """The page script refused an operation before any click. Nothing was sent."""


class ReferenceRejected(RuntimeError):
    """ChatGPT refused the planned attachment count. Nothing was sent and no reference is dropped."""


class ComposerBlocked(ReferenceRejected):
    """V11.23: the composer is not provably empty, or holds text or attachments the agent did not create; nothing is
    deleted and nothing is sent (BLOCK_FOR_REVIEW)."""


# Openings of every message this agent writes (a composer draft that starts so is the agent's own leftover).
AGENT_TEXT_PREFIXES = ("STRICT REFERENCE PRIORITY", "Follow the exact current scene")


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
    """One validated reference image for a single upload. Read-only: never opened for writing. V11.23: it keeps the
    exact bytes it validated, and the upload sends those bytes (never a later re-read of the path); kind is its
    allowlist source: PHASE (a view of the episode's locked phase), POSTER (the reserved thumbnail design) or
    EPISODE (a strictly earlier verified image of this episode)."""

    def __init__(self, path, source, roles=(), *, kind=None, asset_id=None, image=None, expected_sha=None):
        self.path = Path(path)
        self.name = self.path.name
        self.source = source
        self.roles = list(roles)
        self.kind = kind or ("EPISODE" if source == "CURRENT EPISODE" else
                             "PHASE" if "GHOST" in str(source).upper() else "POSTER")
        self.asset_id, self.image = asset_id, image
        self.stamp = fingerprint(self.path)
        data = self.path.read_bytes()
        head = reference_header(data)
        if isinstance(head, str):
            raise ValueError(f"{self.name}: {head}")
        self.fmt, self.width, self.height, animated = head
        if animated:
            raise ValueError(f"{self.name}: animated images are never uploaded as references")
        self.size = len(data)
        self.data = bytes(data)
        self.sha256 = hashlib.sha256(data).hexdigest()
        if expected_sha and self.sha256 != expected_sha:
            raise ValueError(f"{self.name}: content differs from the verified file (sha256 {self.sha256}, verified "
                             f"{expected_sha})")
        ext = "." + self.name.rsplit(".", 1)[-1].lower()
        self.mime, self.ext = FORMAT_MIME[self.fmt], ext
        if fingerprint(self.path) != self.stamp:
            raise ValueError(f"{self.name} changed while it was being read")

    def unchanged(self):
        return fingerprint(self.path) == self.stamp

    def payload(self):
        """The Playwright file payload: the validated bytes under the file's own name."""
        return {"name": self.name, "mimeType": self.mime, "buffer": self.data}


class UploadPolicy:
    """Requirement 30: the hard allowlist of one generation request, built from trusted state only (never from the
    files about to be uploaded): Source A, the verified views of the episode's locked phase; Source B, the single
    reserved poster, only for the thumbnail; Source C, strictly earlier verified images of this episode, each with
    the SHA-256 it was verified with. Every other file is refused inside both upload paths."""

    def __init__(self, n, folder, *, thumbnail=False, phase=None, phase_assets=None, poster=None, earlier=None,
                 names=None, probe=frozenset()):
        self.n, self.folder, self.thumbnail, self.phase = n, Path(folder), thumbnail, phase
        self.probe = frozenset(probe)                   # --probe-capacity only: the in-memory probe images
        self.phase_assets = dict(phase_assets or {})   # asset_id -> (path, sha256) of the locked phase only
        self.poster = poster                            # (asset_id, path, sha256) of the reserved design, or None
        self.earlier = dict(earlier or {})              # image number -> sha256 of the verified earlier image
        self.names = dict(names or {})                  # image number -> expected file name in the episode folder

    def problem(self, ref):
        """'' when ref is allowed for this request, else the reason."""
        if hashlib.sha256(ref.data).hexdigest() != ref.sha256:
            return "its bytes changed in memory after validation"
        if ref.kind == "PROBE":
            # A capacity probe uploads only its own synthetic in-memory images, never a file, and never sends.
            return "" if ref.path is None and ref.sha256 in self.probe else "not a capacity-probe image of this probe"
        if ref.path is None:
            return "no file path"
        raw = Path(ref.path)
        if ".." in raw.parts:
            return "path traversal ('..') in the path"
        problem = unsafe_path_problem(raw, raw.parent)
        if problem:
            return problem
        try:
            siblings = [e for e in os.listdir(raw.parent) if _nfc(e).casefold() == _nfc(ref.name).casefold()]
        except OSError as exc:
            return f"its directory cannot be listed ({short_err(exc)})"
        if len(siblings) != 1:
            return "case or Unicode collision: " + " | ".join(map(repr, siblings or [ref.name]))
        if ref.kind == "PHASE":
            entry = self.phase_assets.get(ref.asset_id)
            if entry is None:
                return (f"{ref.asset_id or ref.name} is not a view of the locked phase {self.phase} (another phase, an "
                        "unregistered file or an unverified view)")
            path, sha = entry
            if raw.resolve() != Path(path).resolve() or ref.sha256 != sha:
                return f"it is not the verified file of {ref.asset_id} ({Path(path).name}, sha256 {sha[:12]}…)"
            return ""
        if ref.kind == "POSTER":
            if not self.thumbnail:
                return "a thumbnail poster is only ever attached to the final thumbnail"
            if self.poster is None or ref.asset_id != self.poster[0]:
                return f"{ref.asset_id or ref.name} is not the poster reserved for this story"
            if raw.resolve() != Path(self.poster[1]).resolve() or ref.sha256 != self.poster[2]:
                return f"it is not the verified file of the reserved poster {self.poster[0]}"
            return ""
        if ref.kind == "EPISODE":
            m = ref.image
            if not isinstance(m, int) or m >= self.n:
                return f"IMG-{m:02d} is not strictly earlier than IMG-{self.n:02d}" if isinstance(m, int) else \
                    "no image number"
            if raw.parent.resolve() != self.folder.resolve():
                return f"it is not in this episode's folder {self.folder}"
            if m not in self.earlier:
                return f"IMG-{m:02d} is not a verified earlier image of this episode"
            if self.names.get(m) and ref.name != self.names[m]:
                return f"{ref.name} is not this episode's IMG-{m:02d} file {self.names[m]}"
            if ref.sha256 != self.earlier[m]:
                return f"its content is not the verified IMG-{m:02d} (sha256 {self.earlier[m][:12]}…)"
            return ""
        return f"unknown reference source {ref.kind!r}"


class ProbeFile:
    """One synthetic in-memory image of the attachment-capacity probe (never written to disk, never a reference)."""

    def __init__(self, i):
        import zlib
        import struct
        w = h = 64
        color = bytes(((37 * i) % 256, (91 * i + 40) % 256, (53 * i + 90) % 256))
        rows = b"".join(b"\0" + color * w for _ in range(h))

        def chunk(tag, body):
            return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
        self.data = (PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                     chunk(b"tEXt", b"Comment\0WO GALI Agent 2 attachment capacity probe " + str(i + 1).encode()) +
                     chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
        self.name, self.path, self.source = f"wg_capacity_probe_{i + 1:02d}.png", None, "CAPACITY PROBE"
        self.roles, self.kind, self.asset_id, self.image = ["CAPACITY PROBE"], "PROBE", None, None
        self.fmt, self.width, self.height, self.size = "PNG", w, h, len(self.data)
        self.sha256 = hashlib.sha256(self.data).hexdigest()
        self.mime, self.ext = "image/png", ".png"

    def unchanged(self):
        return True

    def payload(self):
        return {"name": self.name, "mimeType": self.mime, "buffer": self.data}


def authorize_upload(policy, refs):
    """The single gate both upload paths pass (set_input_files and the file chooser). -> the file payloads of exactly
    these verified bytes; raises ReferenceRejected (nothing uploaded, nothing sent) for any file outside the
    allowlist."""
    if policy is None:
        raise ReferenceRejected("no upload allowlist for this request; nothing is uploaded or sent")
    payloads = []
    for ref in refs:
        problem = policy.problem(ref)
        if problem:
            raise ReferenceRejected(f"IMG-{policy.n:02d}: upload of {ref.name} refused ({ref.kind}): {problem}. "
                                    "Nothing uploaded or sent.")
        payloads.append(ref.payload())
    return payloads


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
        # Generation transaction hook: mark(state, detail="") records SUBMITTING right before the click,
        # ACKNOWLEDGED after it and every later state, so an accepted prompt is never sent twice.
        self.mark = lambda state, detail="": None
        # V11.23: the upload allowlist of the current request (UploadPolicy), the verified attachment capacity, and
        # a last check run right before SUBMITTING (revalidate() -> problem or '').
        self.policy: Optional[UploadPolicy] = None
        self.capacity = DEFAULT_ATTACHMENT_CAPACITY
        self.revalidate = None
        self.library_names = library_names()
        self.on_verified = None               # on_verified(count): ordered, byte-verified attachments (evidence)
        self.staged_here = 0                  # files this tab attached since its composer was last proven empty
        self.pasted: List[str] = []           # texts this tab pasted in this run (its own possible leftovers)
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
        self.ref_bindings: Optional[List[Dict[str, str]]] = None
        self.ref_digests: Optional[List[Optional[str]]] = None   # preview bytes per slot at verification
        self.ref = self.resync = self.preloaded = self.bound = False
        self.result_seen = False              # the current turn has shown its image: it can no longer be "rejected"
        self.candidate = ""
        self.candidate_since = 0.0

    def final_check(self):
        """Right before Send: the staged files are still exactly the authorized, verified bytes, unchanged on disk,
        and the request is still allowed (revalidate hook: reservation, approvals, eligibility)."""
        if self.refs:
            authorize_upload(self.policy, self.refs)
        for ref in self.refs:
            if not ref.unchanged():
                raise ReferenceRejected(f"{self.name}: {ref.name} changed on disk after it was verified and staged. "
                                        "Nothing sent.")
        if self.revalidate is not None:
            problem = self.revalidate()
            if problem:
                raise ReferenceRejected(f"{self.name}: {problem}. Nothing sent.")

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
                    bindings=self.ref_bindings,
                    types=[list(t) for t in self.ref_types], libraryNames=list(self.library_names),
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
        for text, rx in ((dialog_text, RATE_LIMIT_DIALOG_RE), (notice, RATE_LIMIT_RE)):
            if rx.search(text):
                exc = Limited(text)
                exc.state = state            # the turn may already show an image: never treat that as rejected
                raise exc
        if TOO_LONG_RE.search(notice) or TOO_LONG_RE.search(dialog_text):
            raise ConversationTooLong(snippet(notice or dialog_text))
        # A refusal or error notice beside an image of the bound turn is not a failed turn, and reply text of a turn
        # still in progress ("I can't create the blood ..., here is a toned-down version - creating image") is not
        # a refusal yet.
        if not (after and state.get("images")):
            if REFUSAL_RE.search(notice) and not (after and (state.get("stop") or state.get("progress") or
                                                             busy_status(notice))):
                exc = Refused(snippet(notice))
                exc.state = state
                raise exc
            if ERROR_RE.search(notice):
                exc = ChatError(snippet(notice))
                exc.state = state
                raise exc
        return state

    async def fresh(self):
        if self.cid or self.count:
            raise RuntimeError(f"{self.name}: refusing to replace an established chat")
        await self.page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
        self.preloaded = True

    async def upload(self, refs):
        """Attach every planned reference to one unsent composer, in plan order, before any text."""
        self.upload_id = uuid.uuid4().hex
        self.ref_bindings = self.ref_digests = None
        names, sizes = [r.name for r in refs], [r.size for r in refs]
        if not refs or len({n.casefold() for n in names}) != len(names):
            raise ValueError("Reference plan is empty or repeats a file name; identity cannot be verified")
        if len(refs) > self.capacity:
            raise ReferenceRejected(f"{self.name}: {len(refs)} references exceed the verified attachment capacity "
                                    f"{self.capacity}. Nothing uploaded or sent; no reference was dropped.")
        # V11.23: the complete set passes the allowlist before the first file is attached (each stage is checked
        # again at its own upload call).
        authorize_upload(self.policy, refs)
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
                await page.locator('[data-wg-file=yes]').set_input_files(authorize_upload(self.policy, batch),
                                                                         timeout=12000)
            elif state.get("plus") or state.get("shortcut"):
                batch = await self._choose_files(page, state, refs, stage, single, row, dismiss_menu, PlaywrightTimeout)
            else:
                raise RuntimeError("Upload unavailable")
            stage += len(batch)
            self.staged_here += len(batch)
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
            await chooser.set_files(authorize_upload(self.policy, batch), timeout=10000)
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
        """Identity and order of every attachment before any text is pasted. V11.23: the only evidence is HASH,
        the preview bytes of position i equal the verified bytes of planned file i. A missing, transformed or
        unreadable preview blocks the request (no one-file-selection, name or size evidence any more)."""
        self.ref_bindings = self.ref_digests = None
        tags = await self.inspect("refslots")
        for _ in range(3):
            if not tags.get("background"):
                break
            await self.foreground(bound)
            tags = await self.inspect("refslots")
        if tags.get("moved"):
            self.force_incremental = True
            raise ReferenceMismatch(f"{self.name}: attachments changed position after verification. Nothing sent.")
        slots = tags.get("slots")
        if slots is None or tags.get("count") != len(refs):
            raise ReferenceMismatch(f"{self.name}: attachment previews changed before verification "
                                    f"({tags.get('count')} shown, {len(refs)} planned). Nothing sent.")
        empty = [str(row.get("i", 0) + 1) for row in slots if not row.get("img") or not row.get("w")]
        if empty:
            raise ReferenceMismatch(f"{self.name}: attachment(s) {', '.join(empty)} show no loaded preview image, so "
                                    "their identity cannot be verified. Nothing sent.")
        rows = await asyncio.wait_for(bound.evaluate(PREVIEW_HASH_JS, self.upload_id), 20)
        found = {r.get("i"): r for r in rows}
        index = {r.sha256: i for i, r in enumerate(refs)}
        hashes, evidence = set(), []
        for i, ref in enumerate(refs):
            row = found.get(i) or {}
            digest = row.get("hash")
            if digest and digest in hashes:
                raise ReferenceMismatch(f"{self.name}: duplicate attachment preview at position {i + 1}. Nothing sent.")
            if digest:
                hashes.add(digest)
            if digest == ref.sha256:
                evidence.append(f"{i + 1}:HASH")
                continue
            if digest in index:
                # Adding one file per selection fixes the order by construction; the bytes still prove each file.
                self.force_incremental = True
                raise OrderUnproven(f"{self.name}: attachment order mismatch, position {i + 1} shows "
                                    f"{refs[index[digest]].name} instead of {ref.name}. Nothing sent.")
            # V11.23 (Requirement 22): a file name, an upload event, a one-file selection or matching dimensions are
            # no identity evidence. A preview that is not byte-identical to the verified file (re-encoded, resized or
            # unreadable) blocks the request.
            raise ReferenceMismatch(f"{self.name}: attachment {i + 1} ({ref.name}) shows a preview that is not "
                                    f"byte-identical to the verified file ({row.get('why') or 'transformed preview'}), "
                                    "so its identity and order cannot be verified. BLOCK_FOR_REVIEW: nothing sent.")
        # Bound now; the page script re-checks these bindings inside the Send click itself.
        self.ref_bindings = [{"tag": row.get("tag", ""), "key": row.get("key", "")} for row in
                             sorted(slots, key=lambda r: r.get("i", 0))]
        self.ref_digests = [(found.get(i) or {}).get("hash") for i in range(len(refs))]
        log(f"{self.name}: attachment identity {' '.join(evidence)}: {len(refs)}/{len(refs)} by preview bytes, in "
            "plan order")
        return len(refs)

    async def rebind_previews(self, bound):
        """The composer gave the verified previews new URLs while every tagged attachment stayed at its position
        (a re-render). Accept only the same preview bytes under the new URLs; anything else fails closed."""
        moved = ReferenceMismatch(f"{self.name}: an attachment changed or moved after verification. Nothing sent.")
        digests = list(self.ref_digests or [])
        if len(digests) != len(self.refs) or not all(digests):
            raise moved                    # some preview was never byte-comparable: no safe re-check exists
        self.ref_bindings = self.ref_digests = None
        for _ in range(6):
            tags = await self.inspect("refslots")
            if tags.get("slots") is not None or tags.get("moved"):
                break
            await asyncio.sleep(0.5)       # a re-rendered preview may still be loading
        slots = tags.get("slots")
        if tags.get("moved") or slots is None or tags.get("count") != len(self.refs):
            raise moved
        rows = await asyncio.wait_for(bound.evaluate(PREVIEW_HASH_JS, self.upload_id), 20)
        found = {r.get("i"): r for r in rows}
        for i, old in enumerate(digests):
            new = (found.get(i) or {}).get("hash")
            if new != old:
                raise ReferenceMismatch(f"{self.name}: attachment {i + 1} changed or moved after verification (its "
                                        f"preview now shows {'different bytes' if new else 'no comparable bytes'}). "
                                        "Nothing sent.")
        self.ref_bindings = [{"tag": row.get("tag", ""), "key": row.get("key", "")} for row in
                             sorted(slots, key=lambda r: r.get("i", 0))]
        self.ref_digests = digests
        log(f"{self.name}: attachment preview URLs changed with every attachment in place; identical preview bytes "
            "re-verified and bindings refreshed")

    async def probe(self, count, record):
        """--probe-capacity: attach `count` distinct synthetic probe images to this tab's empty composer through the
        normal upload path, verify every preview by its bytes and in order, record the evidence (record(count)), then
        clear the composer. No text is typed and nothing is ever sent. Returns the verified count."""
        refs = [ProbeFile(i) for i in range(count)]
        self.policy = UploadPolicy(0, Path("."), probe={r.sha256 for r in refs})
        self.capacity = count
        epoch = self.switches
        async with self.transaction(epoch):
            self.refs, self.ref = list(refs), True
            self.ref_names, self.ref_sizes, self.ref_types = [], [], []
            self.ref_bindings = self.ref_digests = None
            self.text = ""
            await self.restore()
            bound = self.page
            await self.foreground(bound)
            if not self.cid:
                await self.clean_start()
            await self.empty_composer(bound)
            try:
                await self.upload(refs)
                await self.wait_attached(bound, len(refs))
                verified = await self.verify_previews(bound, refs)
                if verified != count:
                    raise ReferenceMismatch(f"{self.name}: {verified}/{count} probe previews verified")
                record(count)
                log(f"{self.name}: attachment capacity {count} verified: {count} distinct files attached in order and "
                    "proven by their preview bytes; nothing was sent")
                return count
            finally:
                with suppress(Exception):
                    await self.clear_composer(bound)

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
        # Let hydration finish (a restored draft appears late) before the empty-composer guard decides anything.
        await self.foreground(self.page)
        stable = 0
        for _ in range(32):
            await asyncio.sleep(0.25)
            state = await self.inspect()
            stable = stable + 1 if state.get("editor") and not state.get("busy") else 0
            if stable >= 6 or state.get("dialogText"):
                return

    def _agent_text(self, preview):
        """Composer text this agent wrote: one of its own message openings, or the start of a message this tab pasted
        in this run. Anything else may be the owner's draft."""
        p = (preview or "").strip()
        if not p:
            return True
        if p.startswith(AGENT_TEXT_PREFIXES):
            return True
        # A start of a message this tab pasted, long enough to be no coincidence (a short owner draft is never ours).
        return len(p) >= 12 and any(t.strip().startswith(p) for t in list(self.pasted) + [self.text or ""]
                                    if t and t.strip())

    async def empty_composer(self, bound, st=None):
        """Requirement 30: before every request (IMG-01 included) the composer holds no attachment, chip, preview,
        pending upload or residual text, it is this tab's conversation and no dialog covers it. Only leftovers the
        agent can prove are its own are cleared (its own conversation, text it wrote, files it attached in this tab);
        anything else is never deleted: BLOCK_FOR_REVIEW, nothing sent. An unknown attachment count blocks."""
        st = st or await self.inspect()
        if not st.get("editor"):
            raise ComposerBlocked(f"{self.name}: no composer editor found. BLOCK_FOR_REVIEW: nothing sent.")
        units = st.get("units")
        if not isinstance(units, int) or isinstance(units, bool) or units < 0:
            raise ComposerBlocked(f"{self.name}: the composer's attachment count is unknown. BLOCK_FOR_REVIEW: "
                                  "nothing sent.")
        url = str(getattr(getattr(self, "page", None), "url", "") or "")
        shown = st.get("cid") or (re.split(r"[/?#]", url.split("/c/", 1)[1], maxsplit=1)[0] if "/c/" in url else "")
        if self.cid and shown != self.cid:
            raise ComposerBlocked(f"{self.name}: the composer belongs to conversation {shown or 'a new chat'}, not this "
                                  f"tab's {self.cid}. BLOCK_FOR_REVIEW: nothing sent.")
        files, text = units > 0 or not st.get("empty"), bool(st.get("hasDraft"))
        if files or text:
            # Only what this tab itself pasted or attached is its own (also in its own conversation).
            text_ok = not text or self._agent_text(st.get("draftPreview", ""))
            files_ok = not files or 0 < units <= self.staged_here
            if not (text_ok and files_ok):
                what = " and ".join(x for x, bad in (("text", not text_ok), (f"{units} attachment(s)", not files_ok))
                                    if bad)
                raise ComposerBlocked(f"{self.name}: the composer already holds {what} that this agent did not "
                                      f"create ({st.get('draftPreview', '')!r}). It is never deleted: send or clear it "
                                      "yourself in Brave, then run again. BLOCK_FOR_REVIEW: nothing sent.")
            log(f"{self.name}: clearing this agent's own leftover " +
                " and ".join(x for x, on in (("text", text), (f"{units} attachment(s)", files)) if on))
            await self.clear_composer(bound)
            st = await self.inspect()
        if not st.get("editor") or not st.get("empty") or st.get("hasDraft") or st.get("busy") or st.get("units"):
            raise ComposerBlocked(f"{self.name}: the composer is not empty before this request (attachments="
                                  f"{st.get('units')}, text={bool(st.get('hasDraft'))}, busy={bool(st.get('busy'))}). "
                                  "BLOCK_FOR_REVIEW: nothing sent.")
        self.staged_here = 0
        return st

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
            self.pasted.append(self.text)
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
            self.ref_bindings = self.ref_digests = None
            self.upload_id = ""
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
            # V11.23: the empty-composer guard (never deletes what the agent did not create).
            st = await self.empty_composer(bound, st)
            if self.refs:
                for again in range(2):
                    await self.upload(self.refs)
                    await self.wait_attached(bound, len(self.refs))
                    try:
                        await self.verify_previews(bound, self.refs)
                        if self.on_verified is not None:
                            self.on_verified(len(self.refs))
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
                rebound = False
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
                    if self.ref_bindings and st.get("editor") and st.get("bindingOk") is False:
                        if st.get("bindingTagsOk") and not rebound:
                            # Same nodes at the same positions, new preview URLs: re-hash once per paste.
                            rebound = True
                            await self.rebind_previews(bound)
                            stable = 0
                            continue
                        raise ReferenceMismatch(f"{self.name}: an attachment changed or moved after verification. "
                                                "Nothing sent.")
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
                        # V11.23: the request is revalidated immediately before Send (allowlist, unchanged files,
                        # reservation and approvals); a failure here sends nothing.
                        await asyncio.to_thread(self.final_check)
                        # Persisted before the click: if anything stops now, a restart never resends blindly.
                        self.mark("SUBMITTING")
                        try:
                            check = await self.inspect("send", **binding)
                            if check.get("locatorSend"):
                                await self.click_primary(bound, binding["pasteId"])
                                check = {"clicked": True}
                        except (Limited, ConversationTooLong, SameChat, Paused, ReferenceRejected):
                            self.mark("NOT_SUBMITTED")          # raised by the check before any click
                            raise
                        except ComposerError as exc:
                            # Returned by the page script before its click: certainly not sent.
                            self.mark("NOT_SUBMITTED")
                            raise RuntimeError(f"{self.name}: Send refused before clicking, nothing sent. {exc}") from exc
                        except Exception as exc:
                            self.mark("UNCERTAIN", f"no Send acknowledgement: {short_err(exc)}")
                            raise UncertainSend(f"{self.name}: no Send acknowledgement. {exc}") from exc
                        if not check.get("clicked"):
                            self.mark("NOT_SUBMITTED")
                        if check.get("clicked"):
                            self.count += 1
                            self.turn = binding["pasteId"]
                            self.bound, self.user_id = False, ""
                            self.mark("ACKNOWLEDGED")
                            log(f"{self.name}: sent once, verified {len(self.text)} characters via {st['source']}")
                            # The first user bubble and conversation must agree before
                            # the other tab can acquire this conversation id.
                            if not self.cid:
                                until = time.monotonic() + 12
                                while time.monotonic() < until and not self.cid:
                                    try:
                                        await self.inspect(after=True)
                                    except (Limited, Refused, ChatError):
                                        # The answer is judged by collect(); only the conversation id is awaited
                                        # here (inspect locks it before it reports the notice).
                                        pass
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
                # Reacquire the current card after other-tab activity or virtualization. A notice beside the
                # finished image (for example a limit banner) does not stop the download of that image.
                try:
                    current = await self.inspect(after=True)
                except (Limited, Refused, ChatError) as exc:
                    current = getattr(exc, "state", None) or {}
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
        self.result_seen = False
        await self.send(refs, epoch)
        self.assert_epoch(epoch)
        return await self.collect(n, folder, epoch)

    async def recover(self, n, folder, epoch=None):
        """Return to the conversation of the already submitted turn and collect its result. Never sends."""
        if epoch is None:
            epoch = self.switches
        if not self.count:
            raise SubmittedUnresolved(f"{self.name}: this tab holds no submitted turn to recover (restarted chat or "
                                      "ChatGPT ID switch)")
        if self.cid:
            async with self.transaction(epoch):
                self.resync = True
                await self.restore()
        elif self.page.is_closed():
            raise SubmittedUnresolved(f"{self.name}: the tab closed before the first conversation of the submitted "
                                      "turn was confirmed")
        # Without a locked conversation id (a fast answer to the first turn of a new chat) the same tab is read in
        # place: collect() locks the id from the matched turn exactly as after the Send.
        return await self.collect(n, folder, epoch)

    async def collect(self, n, folder, epoch=None):
        """Wait for and download the result of the turn this tab already submitted. Never sends. Only a finished,
        matched turn that never showed an image and keeps answering with a refusal or a rate limit is a rejected
        request (REFUSED / NOT_SUBMITTED, exc.rejected_turn); anything else leaves the transaction submitted, so the
        caller may only recover this same turn."""
        if epoch is None:
            epoch = self.switches
        self.mark("RESULT_AVAILABLE" if self.result_seen else "RESULT_PENDING")
        try:
            return await self._collect(n, folder, epoch)
        except (Limited, Refused) as exc:
            if getattr(exc, "rejected_turn", False) and not self.result_seen:
                self.mark("REFUSED" if isinstance(exc, Refused) else "NOT_SUBMITTED", snippet(str(exc), 120))
            else:
                exc.rejected_turn = False
            raise

    async def _collect(self, n, folder, epoch):
        deadline = time.monotonic() + float(self.cfg["generation_timeout_sec"])
        next_log = time.monotonic() + 20
        next_foreground = time.monotonic() + 45
        key, since = None, 0.0
        stalled_since = rejected_since = None
        reloads = transient = retries = 0
        while time.monotonic() < deadline:
            await asyncio.sleep(RESULT_POLL_SEC)
            paused = time.monotonic()
            await self.cooldown.resumed.wait()
            deadline += time.monotonic() - paused
            self.assert_epoch(epoch)
            try:
                result = await self.inspect(after=True)
                transient = 0
                rejected_since = None
            except (Limited, Refused) as exc:
                # A rejection only when this very turn, finished and matched, answers with it and has never shown an
                # image, in every snapshot for REJECTION_STABLE_SEC. A toast, an unmatched snapshot, a reply still in
                # progress or a turn that already showed its image keeps the wait on the same turn.
                shown = getattr(exc, "state", None) or {}
                if shown.get("matched") and shown.get("images") and shown.get("key"):
                    # The finished image of this turn with a notice beside it: the notice does not stop its download.
                    result = shown
                    rejected_since = None
                elif (self.result_seen or shown.get("images") or not shown.get("matched") or shown.get("stop") or
                        shown.get("progress") or busy_status(shown.get("notice") or "")):
                    rejected_since = key = None
                    if time.monotonic() >= next_log:
                        log(f"{self.name} IMG-{n:02}: ChatGPT notice while the turn is not finished or already shows "
                            f"its image ({snippet(str(exc), 80)}); still waiting on the same turn")
                        next_log = time.monotonic() + 20
                    continue
                else:
                    rejected_since = rejected_since or time.monotonic()
                    if time.monotonic() - rejected_since >= REJECTION_STABLE_SEC:
                        exc.rejected_turn = True
                        raise
                    key = None
                    continue
            except ChatError as exc:
                # After Send an error notice proves nothing: keep waiting on the same turn until the deadline.
                if time.monotonic() >= next_log:
                    log(f"{self.name} IMG-{n:02}: ChatGPT notice after Send ({exc}); still waiting on the same turn")
                    next_log = time.monotonic() + 20
                key = None
                continue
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
                        try:
                            check = await self.inspect(after=True)
                        except (Limited, Refused, ChatError):
                            check = {}                 # judged by the next regular snapshot, never by this one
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
            if result.get("images") and result.get("matched"):
                self.result_seen = True
            if key != result.get("key"):
                key, since = result.get("key"), now
                if key:
                    self.result_seen = True
                    self.mark("RESULT_AVAILABLE")
            if key and self.bound and self.cid and now - since >= RESULT_STABLE_SEC:
                try:
                    self.mark("DOWNLOAD_PENDING")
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
            self.mark("UNCERTAIN", "the submitted turn could not be confirmed")
            raise UncertainSend(f"{self.name}: could not confirm the submitted turn. No automatic resend.")
        raise TimeoutError(f"{self.name}: no stable result for turn {self.count} in {self.cid}")


def transient_navigation(exc):
    return any(s in str(exc) for s in ("Execution context was destroyed", "because of a navigation"))


SWITCH_PROMPT = (
    "RATE LIMIT HIT on current ChatGPT ID. To switch account now: log out & log into another ChatGPT ID "
    "in Brave, then type 's' + ENTER to resume immediately in fresh chats. "
    "Or press ENTER alone to wait out the cooldown."
)


class ReferenceIneligible(ValueError):
    """V11.22: an episode reference changed on disk during the run and is no longer eligible. Nothing is sent."""


def _changed_reference_problem(plan, m, path):
    """V11.22: the geometry of an episode reference that changed on disk, checked against its own image's required
    geometry ('' when it meets it). A changed file has no approval: an approval holds only for the file it was given
    for."""
    geometry = plan.peer_geometry.get(m)
    if geometry is None:
        return ""
    try:
        _, w, h = decode(path.read_bytes())
    except Exception as exc:
        return f"cannot be decoded ({type(exc).__name__}: {short_err(exc)})"
    problem = geometry_check(w, h, geometry)
    return f"is now {w}x{h}: {problem}" if problem else ""


def episode_library(ep, library):
    """The library bound to the story's locked ghost phase (route_story sets ep.library; a plan made without it uses
    its selection's phase)."""
    lib = getattr(ep, "library", None)
    if lib is not None:
        return lib
    phase = (getattr(ep, "selection", None) or {}).get("phase")
    return library.for_phase(phase) if library is not None else None


def upload_policy(n, plan, folder, library, ep, earlier):
    """The exact allowlist of one request from trusted state: the verified views of the locked phase that the plan
    attaches, the reserved poster (thumbnail only) and the plan's verified earlier images with their SHA-256."""
    phase = library.phase
    phase_assets = {}
    for key in plan.assets:
        if key not in GHOST_ASSETS:
            continue
        st = library.verified_status(key)
        if st is not None and st.ok and st.asset.phase == phase:
            phase_assets[st.asset_id] = (st.path, st.sha256)
    poster = None
    reserved = (getattr(ep, "selection", None) or {}).get("design")
    if plan.thumbnail and plan.poster:
        st = library.verified_status(plan.poster)
        if st is not None and st.ok and st.asset.design == reserved:
            poster = (st.asset_id, st.path, st.sha256)
    return UploadPolicy(n, folder, thumbnail=plan.thumbnail, phase=phase, phase_assets=phase_assets, poster=poster,
                        earlier=earlier, names={m: output(folder, m).name for m in earlier})


def request_problem(plan, refs, library, seen, shas):
    """Revalidation right before Send: every episode reference is still a verified earlier image with exactly these
    bytes, every permanent reference still the verified file of the locked phase or the reserved poster."""
    if len(refs) != len(plan.refs):
        return f"{len(refs)} files resolved for {len(plan.refs)} planned references"
    for ref, f in zip(plan.refs, refs):
        if ref.image is not None:
            if ref.image not in seen or shas.get(ref.image) != f.sha256:
                return f"IMG-{ref.image:02d} is no longer the verified earlier image that was staged"
        else:
            st = library.verified_status(ref.asset)
            if st is None or st.sha256 != f.sha256 or fingerprint(Path(st.path)) != st.stamp:
                return f"{f.name} is no longer the verified permanent reference {ref.asset} of phase {library.phase}"
    return ""


def submission_facts(ep, plan, refs, slot, prior):
    """What a SUBMITTING record binds (Requirement 23): story and artwork identity, reservation, phase, poster, the
    exact ordered attachments and the conversation of the request."""
    identity = getattr(ep, "identity", None)
    selection = getattr(ep, "selection", None) or {}
    return {"prior_sha256": prior, "story_uid": identity.story_uid if identity else None,
            "artwork_uid": identity.artwork_uid if identity else None,
            "reservation_id": selection.get("reservation_id"), "phase": selection.get("phase"),
            "poster": plan.design if plan.thumbnail else None,
            "attachments": [{"slot": i, "kind": f.kind, "key": r.key, "asset": f.asset_id, "sha256": f.sha256}
                            for i, (r, f) in enumerate(zip(plan.refs, refs), 1)],
            "conversation": slot.cid or "new", "account_epoch": slot.switches}


def resolve_references(plan, folder, library, seen, stamps, ineligible=None, revalidate=None, shas=None):
    """Validated files for one plan, aligned 1:1 with plan.refs. Episode files come only from this folder, and only
    images eligible as references (seen); ineligible: {image: reason} for images kept without that eligibility.
    revalidate(m, path) -> problem or '': the full eligibility check of an episode image that changed on disk since
    it was validated (V11.22: geometry, approval of this exact content, duplicates), not only PNG validity.
    V11.23: library is the episode's phase-bound library; every file is read once and kept as the exact verified bytes
    (shas: {image: sha256} of the validated episode images), typed PHASE, POSTER or EPISODE for the upload allowlist."""
    refs, digests = [], {}
    banned = [r for r in plan.refs if (("image", r.image) if r.image is not None else ("asset", r.asset))
              in getattr(plan, "exclusions", [])]
    if banned:
        raise ValueError(f"IMG-{plan.n:02d}: {banned[0].key} is excluded by the blueprint. Nothing sent.")
    for ref in plan.refs:
        if ref.image is not None:
            m = ref.image
            if ineligible and m in ineligible:
                raise ValueError(f"IMG-{plan.n:02d} would use IMG-{m:02d}, which is kept but not eligible as a "
                                 f"reference: {ineligible[m]}. Nothing sent.")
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
                problem = revalidate(m, path) if revalidate is not None else _changed_reference_problem(plan, m, path)
                if problem:
                    raise ReferenceIneligible(
                        f"IMG-{plan.n:02d}: its reference IMG-{m:02d} changed on disk since it was checked and "
                        f"{problem}, so it is not eligible as a reference. Nothing sent. {path.name} is kept "
                        "unchanged; replace it with a correct image, delete it to have it generated again, or approve "
                        "this exact file with --approve EP:IMG on the next run.")
                log(f"IMG-{m:02d} changed on disk since validation; re-validated before use")
                stamps[m] = stamp
            item = RefFile(path, "CURRENT EPISODE", ref.roles, kind="EPISODE", image=m,
                           expected_sha=(shas or {}).get(m))
        else:
            status = library.verified.get(ref.asset)
            if status is None:
                raise RuntimeError(f"Permanent reference {ref.asset} of phase {getattr(library, 'phase', '?')} was not "
                                   "verified before startup")
            if fingerprint(status.path) != status.stamp:
                raise ValueError(f"Permanent reference changed during the run: {status.path}")
            item = RefFile(status.path, ref.source, ref.roles, kind="PHASE" if ref.asset in GHOST_ASSETS else "POSTER",
                           asset_id=status.asset_id, expected_sha=status.sha256)
        if item.sha256 in digests:
            raise ValueError(f"IMG-{plan.n:02d}: {item.name} is byte-identical to {digests[item.sha256]}; "
                             "the same picture would be attached twice")
        digests[item.sha256] = item.name
        refs.append(item)
    return refs


async def episode(context, cfg, folder, items, cooldown, pages, preloaded=False, scan=None, plans=None, library=None,
                  ep=None, story=None, resubmit=(), approve=(), capacity=None, on_verified=None, alive=None):
    if len(pages) != 2 or pages[0] is pages[1] or any(p.context is not context for p in pages):
        raise RuntimeError("Two distinct Brave pages in the same profile are required")
    if plans is None or ep is None:
        raise RuntimeError(f"{folder.name}: no reference plans")
    library = library or ReferenceLibrary(folder.parent.parent if folder.name.casefold() == IMAGE_SUBDIR else folder.parent)
    # V11.23: the library bound to this story's locked ghost phase; no other phase can be resolved, cached or uploaded.
    library = episode_library(ep, library)
    capacity = getattr(ep, "capacity", None) if capacity is None else capacity
    capacity = DEFAULT_ATTACHMENT_CAPACITY if capacity is None else capacity
    ep_no = ep.episode or 0
    # Every permanent file, not only those this run uploads: kept images record and compare all their references.
    statuses = await asyncio.to_thread(library.statuses)
    # The same audit as the dry run and the preflight: a fully populated folder is still checked against the
    # current prompts, references, design and geometry before anything is skipped.
    audit = scan if isinstance(scan, dict) else await asyncio.to_thread(
        audit_outputs, folder, ep, plans, items, statuses, deep=True, resubmit=resubmit, approve=approve)
    report_audit(folder, audit)
    stop = [f"IMG-{n:02d} {a.state}: " + "; ".join(a.reasons) for n, a in sorted(audit.items())
            if a.state in ("UNRESOLVED", "BLOCKED")]
    if stop:
        raise SubmittedUnresolved(f"{folder.name}: nothing sent, earlier work needs the owner first:\n" + "\n".join(stop))
    # Kept images that may not guide other images; plans with an alternative validated anchor where one exists.
    base_plans = plans
    plans, ineligible = eligible_plans(ep, plans, audit)
    done = {n for n, a in audit.items() if a.done}
    seen = {n: a.dh for n, a in audit.items() if a.reference_ok}        # usable as references
    known = {n: a.dh for n, a in audit.items() if a.done}               # compared for duplicates
    shas = {n: a.sha for n, a in audit.items() if a.done}
    pending = {n: a.stamp for n, a in sorted(audit.items()) if a.redo}
    # Transactions of saved images (also of the agent's own interrupted saves, even when now stale) are resolved.
    resolved = {f"IMG-{m:02d}" for m in list(resubmit) + list(done) + [m for m, a in audit.items() if a.resolved_txn]}
    gen = GenerationLog(folder, {k: v for k, v in ((load_routing_state(folder) or {}).get("transactions") or {}).items()
                                 if k not in resolved})
    kept = {n for n, a in audit.items() if a.state == "KEPT"}
    completed, outdated = await asyncio.to_thread(settle_records, folder, ep, story, plans, items, audit,
                                                  statuses, gen.items)
    gen.writer = lambda txns: write_routing_state(folder, ep, story, plans, completed, statuses, txns, outdated, kept,
                                                  ineligible)
    if not pending:
        return
    blocks = effective_blocks(plans, done, ineligible)
    blocked = [f"IMG-{n:02d}: " + "; ".join(blocks[n]) for n in sorted(pending) if n in blocks]
    # V11.23: an image still to generate never needs more attachments than the verified capacity (finished images
    # are kept as they are).
    blocked += [f"IMG-{n:02d}: {capacity_block(plans[n], capacity)}" for n in sorted(pending)
                if len(plans[n].refs) > capacity and n not in blocks]
    if blocked:
        raise ValueError(f"{folder.name}: reference plan blocked, nothing sent:\n" + "\n".join(blocked))
    needed = sorted({k for n in pending for k in plans[n].assets} - set(library.verified))
    if needed:
        problem = library.directory_problem()
        problems = [problem] if problem else await asyncio.to_thread(library.verify, needed)
        if problems:
            raise ValueError(f"{folder.name}: permanent references unavailable, nothing sent:\n" + "\n".join(problems))
    stamps = {n: fingerprint(output(folder, n)) for n in seen}

    def revalidate(m, path):
        """V11.22: an episode reference that changed on disk after the audit (the owner's file): the verdict
        audit_outputs gives that file on the next run. Integrity, the current geometry of image m, approval of exactly
        this content, and no exact copy of an earlier image; a near-identical picture is kept as the owner's image
        there and stays eligible (a copy of a later image makes that later image the duplicate). Updates the
        fingerprints."""
        try:
            data = path.read_bytes()
            _, w, h = decode(data)
        except Exception as exc:
            return f"cannot be decoded ({type(exc).__name__}: {short_err(exc)})"
        digest = sha256_bytes(data)
        approved = audit.get(m) is not None and audit[m].approved and audit[m].sha == digest
        problem = geometry_check(w, h, plan_geometry(plans.get(m), items[m])) if m in items else ""
        if problem and not approved:
            return f"is now {w}x{h}: {problem}"         # an approval holds only for the file it was given for
        same = next((k for k, other in sorted(shas.items()) if k < m and other == digest), None)
        if same is not None:
            return f"is now a byte-identical copy of IMG-{same:02d}"
        dh = dhash_bits(data)
        if dh is None:
            return "cannot be hashed"
        seen[m], known[m], shas[m] = dh, dh, digest
        return ""

    ui = asyncio.Lock()
    save = asyncio.Lock()
    episode_cids: Dict[str, str] = {}
    slots = [Slot(p, i, cfg, ui, cooldown, episode_cids) for i, p in enumerate(pages, 1)]
    names = library_names(library)
    for slot in slots:
        slot.preloaded = preloaded
        slot.capacity, slot.library_names, slot.on_verified = capacity, names, on_verified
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

    def unresolved(n, cause):
        if gen.state(n) not in ("UNCERTAIN", "OUTPUT_REJECTED", "REFUSED"):
            gen.set(n, "UNRESOLVED", detail=short_err(cause) if cause else "")
        return SubmittedUnresolved(unresolved_message(folder, ep_no, n, gen.items.get(f"IMG-{n:02d}", {}),
                                                      plans[n].thumbnail))

    async def produce(slot, n):
        dst = output(folder, n)
        plan = plans[n]
        waits = recoveries = 0
        last: Optional[BaseException] = None
        missing = [d for d in plan.deps if d not in seen]
        if missing:
            raise RuntimeError(f"IMG-{n:02} needs " + ", ".join(f"IMG-{d:02d}" for d in missing) +
                               ", which are not saved yet. Nothing sent.")
        prior = (audit[n].sha if n in audit else "") or "none"
        refs = []
        # The file that is there before the Send (a stale or duplicate image, or "none") is recorded, so a later
        # audit can tell it apart from an image the owner saves from this submission's conversation. V11.23: the
        # SUBMITTING record also binds the story, phase, poster, exact attachments and conversation of the request.
        slot.mark = lambda state, detail="": gen.set(n, state, tab=slot.name, detail=detail,
                                                     **(submission_facts(ep, plan, refs, slot, prior)
                                                        if state == "SUBMITTING" else {}))
        while True:
            epoch, observed = slot.switches, revision
            if gen.submitted(n) and recoveries >= RESULT_RECOVERY_ROUNDS:
                raise unresolved(n, last)
            try:
                if gen.submitted(n):
                    # The prompt of IMG-n was accepted (or may have been): only its existing turn may deliver the
                    # image. Recovery never sends; a rejection it finds comes back here like any other answer.
                    recoveries += 1
                    slot.result_seen = slot.result_seen or gen.state(n) in ("RESULT_AVAILABLE", "DOWNLOAD_PENDING")
                    log(f"{slot.name}: IMG-{n:02} was already submitted ({gen.state(n)}); recovering the same turn "
                        f"({recoveries}/{RESULT_RECOVERY_ROUNDS}) after {type(last).__name__}: {short_err(last)}. "
                        "No new Send.")
                    data = await slot.recover(n, folder)
                else:
                    # Re-resolved for every attempt: a retry rebuilds and re-verifies the complete set.
                    refs[:] = await asyncio.to_thread(resolve_references, plan, folder, library, seen, stamps,
                                                      ineligible, revalidate, shas)
                    recoveries = 0
                    # V11.23: the request's upload allowlist (trusted state only) and its last check before Send.
                    slot.policy = upload_policy(n, plan, folder, library, ep,
                                                {m: shas[m] for m in plan.deps if m in seen and m in shas})
                    slot.revalidate = lambda: (request_problem(plan, refs, library, seen, shas) or
                                               ("" if alive is None or alive() else
                                                "this process no longer holds the episode job lock (another Agent 2 "
                                                "process took it over)"))
                    data = await slot.generate(n, items[n], folder, plan, refs)
                slot.assert_epoch(epoch)
                break
            except SubmittedUnresolved as exc:
                if gen.submitted(n):
                    raise unresolved(n, exc) from exc
                raise
            except (SameChat, ConversationTooLong, ViewerStuck, UncertainSend, ReferenceRejected,
                    ReferenceIneligible) as exc:
                if gen.submitted(n):
                    unresolved(n, exc)
                raise
            except Paused as exc:
                if gen.submitted(n):
                    last = exc
                    continue
                await cooldown.resumed.wait()
                continue
            except Refused as exc:
                if gen.state(n) == "REFUSED":
                    if plan.thumbnail:
                        # Thumbnails are one-shot: a refused thumbnail waits for the owner instead of a new request.
                        raise SubmittedUnresolved(unresolved_message(folder, ep_no, n, gen.items[f"IMG-{n:02d}"],
                                                                     True)) \
                            from exc
                    gen.set(n, "NOT_SUBMITTED")            # a clearly refused request: bounded retry as before
                    raise
                if gen.submitted(n):
                    last = exc
                    continue
                raise
            except Limited as exc:
                if gen.submitted(n):
                    last = exc                             # not a rejection of this turn: recover it
                    continue
                # Rejected before or by this turn (a rate-limit answer without any image): the shared cooldown and
                # the account-switch prompt run first, then the item may be sent again.
                if epoch != slot.switches:
                    continue
                slot.resync = True
                await offer_switch(slot, exc, epoch, observed)
                if epoch == slot.switches:
                    waits += 1
                    if waits > MAX_RATE_LIMIT_WAITS_PER_ITEM:
                        raise
            except Exception as exc:
                if gen.submitted(n):
                    # Timeout, unstable result, navigation, viewer change or download failure after an accepted
                    # Send: recover that same turn. A fresh generation request is never created for it.
                    last = exc
                    continue
                if epoch == slot.switches:
                    raise
                log(f"{slot.name}: IMG-{n:02} restarting after the ChatGPT ID switch")
        async with save:
            try:
                dims = light_check(data)
                if isinstance(dims, str):
                    raise OutputRejected(f"invalid PNG: {dims}")
                problem = geometry_check(dims[0], dims[1], plan_geometry(plan, items[n]))
                if problem:
                    raise OutputRejected(f"geometry mismatch: {problem}")
                digest = sha256_bytes(data)
                same = next((m for m, other in shas.items() if other == digest), None)
                if same is not None:
                    exc = OutputRejected(f"identical bytes to IMG-{same:02}")
                    exc.acceptable = False
                    raise exc
                dh = await asyncio.to_thread(dhash_bits, data)
                if dh is None:
                    raise OutputRejected("cannot hash the downloaded image")
                for prev, other in known.items():
                    if other is not None and hamming(dh, other) <= DHASH_DUP_MAX_BITS:
                        raise OutputRejected(f"possible duplicate of IMG-{prev:02}")
                for key in plan.assets:
                    other = library.dhashes.get(key)
                    if other is not None and hamming(dh, other) <= DHASH_DUP_MAX_BITS:
                        name = library.verified[key].name if key in library.verified else REFERENCE_ASSETS[key]
                        raise OutputRejected(f"near copy of reference {name}")
            except OutputRejected as exc:
                kept = await asyncio.to_thread(preserve_rejected, folder, n, data, str(exc))
                gen.set(n, "OUTPUT_REJECTED", tab=slot.name, detail=f"{exc}; download kept as {REJECTED_DIR}/{kept.name}")
                if getattr(exc, "acceptable", True):
                    choice = (f"move that file to {dst} to keep it as the owner's image (the mismatch is then "
                              f"reported, not corrected; to let it guide later images too, approve it with --approve "
                              f"{ep_no}:{n}), or run with --resubmit {ep_no}:{n} to allow one new generation.")
                else:
                    choice = (f"an exact copy cannot be accepted as a second image of the episode; run with "
                              f"--resubmit {ep_no}:{n} to allow one new generation.")
                raise OutputRejected(f"IMG-{n:02}: downloaded image rejected ({exc}). The download is kept unchanged "
                                     f"as {kept}. It is not generated again automatically: {choice}") from None
            # Recorded before the file is written: if the bookkeeping below is interrupted, the next audit knows this
            # file is the agent's own validated download (and the inputs it was made from), not an owner image.
            ref_shas = ({ref.key: f.sha256 for ref, f in zip(plan.refs, refs)} if len(refs) == len(plan.refs)
                        else current_ref_shas(folder, plan, statuses))
            inputs = expected_inputs(n, plan, items[n], ref_shas,
                                     {r.key: f.asset_id for r, f in zip(plan.refs, refs) if f.asset_id}
                                     if len(refs) == len(plan.refs) else ref_asset_ids(plan, statuses))
            # Made from an alternative validated anchor: the kept images it replaces are recorded with it.
            alternative_for = ([f"IMG-{d:02d}" for d in base_plans[n].deps if d in (ineligible or {})]
                               if plan is not base_plans.get(n) else [])
            gen.note(n, result_sha256=digest, result_inputs=inputs, alternative_for=alternative_for or None)
            try:
                await asyncio.to_thread(atomic, dst, data, expected=pending[n])
                if not await asyncio.to_thread(valid, dst):
                    raise OSError(f"Saved PNG validation failed: {dst}")
            except Exception as exc:
                kept = None
                with suppress(Exception):
                    kept = await asyncio.to_thread(preserve_rejected, folder, n, data, "save failed")
                gen.set(n, "OUTPUT_REJECTED", tab=slot.name, detail=f"save failed: {short_err(exc)}"
                        + (f"; download kept as {REJECTED_DIR}/{kept.name}" if kept else ""))
                raise SaveFailed(f"Cannot safely save {dst}: {exc}") from exc
            # Saved and validated: from here on nothing may lead to another request for IMG-n.
            seen[n], known[n], shas[n] = dh, dh, digest
            pending.pop(n, None)
            try:
                stamps[n] = fingerprint(dst)
                completed[n] = completion_record(dst.name, data, dims, "generated", inputs)
                if alternative_for:
                    completed[n]["alternative_for"] = alternative_for
                outdated.pop(f"IMG-{n:02d}", None)
            except Exception as exc:
                # The transaction stays (with this file's fingerprint and inputs): the next audit accepts the file
                # as the agent's own image and builds its record then.
                log(f"{slot.name}: IMG-{n:02} saved, but its completion record could not be built "
                    f"({short_err(exc)}); its transaction keeps the saved image's fingerprint")
                raise
            # One state write adds the completion record and removes the transaction; a failed write is logged and
            # the transaction (with this file's fingerprint) stays on disk.
            gen.set(n, "SAVED")
            log(f"{slot.name}: SAVED {dst.name}")
            if n == 1:
                log(f"Master verified: {dst.name}. TAB-1 odd / TAB-2 even, strict sequential order.")

    if 1 in seen:
        log(f"Master verified: {output(folder, 1).name}. TAB-1 odd / TAB-2 even, strict sequential order.")
    order = [n for n in sorted(items) if n in pending]
    log(f"{folder.name}: strict sequential order " + ", ".join(f"IMG-{n:02d}" for n in order))
    try:
        for n in order:
            if alive is not None and not alive():
                raise RuntimeError(f"{folder.name}: another Agent 2 process took over this episode's job lock; "
                                   f"stopped before IMG-{n:02d}, nothing more is sent")
            slot = slots[0] if n % 2 else slots[1]
            plan = plans[n]
            log(f"IMG-{n:02} routing: {plan.rule} {plan.category} | Folder 1: "
                f"{', '.join(library.verified[k].name if k in library.verified else REFERENCE_ASSETS[k] for k in plan.assets) or 'none'} | Folder 2: "
                f"{', '.join(f'IMG-{d:02d}' for d in plan.deps) or 'none'} | {len(plan.refs)} upload(s)")
            for attempt in range(1, 4):
                try:
                    await produce(slot, n)
                    break
                except (SameChat, ConversationTooLong, ViewerStuck, UncertainSend, SaveFailed, ReferenceRejected,
                        SubmittedUnresolved, ReferenceIneligible):
                    # A third chat, an unconfirmed or unresolved submission or a rejected reference set stops the
                    # episode here. A rate limit that outlasts its waits costs one try, as in V11.18.
                    raise
                except Exception as exc:
                    if n in known:
                        # Saved and validated before the failure: never another request for this image.
                        log(f"{slot.name}: IMG-{n:02} is saved; a later bookkeeping step failed "
                            f"({type(exc).__name__}: {short_err(exc)}). Continuing with the next image.")
                        break
                    if gen.submitted(n):
                        # Safety net: whatever happened, an accepted prompt is never sent a second time.
                        raise unresolved(n, exc) from exc
                    slot.resync = True
                    reason = " ".join(str(exc).split()) or "Timed out waiting for the composer, upload or result"
                    where = ("was rejected by ChatGPT without an image" if getattr(exc, "rejected_turn", False)
                             else "failed before submission")
                    log(f"{slot.name}: IMG-{n:02} try {attempt}/3 {where} ({type(exc).__name__}) {reason}")
                    if attempt == 3:
                        later = [f"IMG-{m:02d}" for m in order if m > n]
                        raise RuntimeError(f"{folder.name}: IMG-{n:02} failed 3 tries. Strict sequential order stops "
                                           f"here" + (f"; not started: {', '.join(later)}" if later else "")) from exc
    finally:
        pages[:] = [slot.page for slot in slots]
    # The audit the next run makes (from the original plans): anything it would generate again is reported now.
    final = await asyncio.to_thread(audit_outputs, folder, ep, base_plans, items, statuses, deep=True)
    bad = {f"IMG-{n:02d}": a.state for n, a in sorted(final.items()) if not a.done}
    if bad:
        raise ValueError(f"Incomplete, duplicate or out-of-date episode outputs in {folder}: {bad}")


class StateFileError(ValueError):
    """The episode state file exists but cannot be read. It may hold unresolved submissions, so nothing may run
    as if it were empty, and it is never rewritten from a partial read."""


def load_routing_state(folder):
    """The episode state, or None only when there is no state file. A file that exists but cannot be read or
    parsed raises StateFileError (a short lock is retried first)."""
    path = folder / ROUTING_STATE_FILE
    for attempt in range(5):
        try:
            raw = path.read_bytes()
            break
        except FileNotFoundError:
            return None
        except OSError as exc:
            if attempt == 4:
                raise StateFileError(f"{path} exists but cannot be read ({short_err(exc)}). It may record "
                                     "unresolved submissions, so nothing is sent until it is readable.") from exc
            time.sleep(0.2)
    try:
        data = json.loads(raw.decode("utf-8"))            # UTF-16 (PowerShell 5 '>' / Out-File) is damage too
    except ValueError as exc:
        raise StateFileError(f"{path} is damaged ({short_err(exc)}). It may record unresolved submissions, so "
                             "nothing is sent until it is repaired or restored. Moving it away forgets every record "
                             "in it, including unresolved submissions.") from exc
    if not isinstance(data, dict):
        raise StateFileError(f"{path} does not hold a state record; restore it or move it away.")
    return data


def write_routing_state(folder, ep, story, plans, completed, statuses=None, transactions=None, outdated=None,
                        kept=(), ineligible=None):
    """Episode-local routing state. No conversation ids, URLs, cookies or credentials are stored.
    statuses name the permanent file variant actually uploaded; completed records carry the input fingerprints that
    later runs compare; transactions keep unresolved submissions across restarts; kept images are reported KEPT;
    images depending on a kept image that is not eligible as a reference are BLOCKED."""
    done = set(completed)
    blocks = effective_blocks(plans, done, ineligible)
    records = [routing_record(plan, ep, ep.items[n], "KEPT" if n in kept and n in done else
                              plan_status(plan, done, blocks)[0], statuses, blocks.get(n))
               for n, plan in sorted(plans.items())]
    designs = {f"IMG-{n:02d}": {"design": p.design, "file": asset_file(p.poster, statuses) if p.poster else None,
                                "reason": p.design_reason} for n, p in sorted(plans.items()) if p.thumbnail}
    state = {
        "version": VERSION, "updated": datetime.now().isoformat(timespec="seconds"),
        "episode": ep.episode, "story_md_name": (story or {}).get("story_md_name"),
        "story_topic": (story or {}).get("story_topic"), "story_slug": ep.slug,
        "images_folder": str(folder.resolve()), "image_layout": "episode" if folder.name.casefold() == IMAGE_SUBDIR
        else "legacy",
        "completed": {f"IMG-{n:02d}": completed[n] for n in sorted(completed)},
        "anchors": ep.registry.snapshot(), "thumbnail_design": designs,
        "pending_dependencies": {f"IMG-{n:02d}": [f"IMG-{d:02d}" for d in p.deps if d not in done]
                                 for n, p in sorted(plans.items()) if n not in done},
        "routing": records,
        # Unresolved generation transactions survive restarts so an accepted prompt is never sent twice.
        "transactions": dict(transactions if transactions is not None else
                             (load_routing_state(folder) or {}).get("transactions") or {}),
        # Records of outputs that will be generated again: kept until replaced, so staleness is never forgotten.
        "outdated": dict(outdated or {}),
        # Saved images kept on disk that never guide another image (V11.21), with the reason and the owner's choices.
        "not_eligible_as_reference": {f"IMG-{n:02d}": why for n, why in sorted((ineligible or {}).items())},
    }
    identity, selection = getattr(ep, "identity", None), getattr(ep, "selection", None) or {}
    # V11.23: the story identity and the reserved selection these outputs are made with (adopted by later runs).
    state["story_identity"] = identity.as_dict() if identity is not None else None
    state["selection"] = {k: selection.get(k) for k in ("phase", "identity", "phase_mode", "design", "design_mode",
                                                        "excluded_designs", "reservation_id")} if selection else None
    state["routing_source"] = getattr(ep, "routing", "LEGACY")
    atomic(folder / ROUTING_STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"))


class SaveFailed(RuntimeError):
    """Do not spend further generations when the file cannot be safely committed."""


# ── V11.20 output audit: one inventory decision for the dry run, the preflight and the live run ─────────────
def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_text(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def pillow_available():
    try:
        import importlib.util as util
        return util.find_spec("PIL") is not None
    except (ImportError, ValueError):
        return False


def text_instructions(prompt):
    """The sentences that ask for rendered text (title, banner, lettering): the thumbnail typography."""
    return " ".join(s for _, _, s in _sentences(prompt) if TEXT_REQUEST_RE.search(s) or STRONG_TEXT_REQUEST_RE.search(s))


def ref_asset_ids(plan, statuses):
    """{plan key: registry asset id} of the permanent references of a plan that resolve now (V11.23)."""
    out = {}
    for key in plan.assets:
        status = (statuses or {}).get(key)
        if status is not None and status.asset is not None:
            out[key] = status.asset_id
    return out


LEGACY_ASSET_IDS = {"ghost_silent": "P01.G01", "ghost_furious": "P01.G02", "ghost_full_body": "P01.G03",
                    "poster_98": "DESIGN.A", "poster_95": "DESIGN.B", "poster_download_1": "DESIGN.C"}


def expected_inputs(n, plan, prompt, ref_shas, assets=None):
    """Everything that decides what image n must look like: the verbatim scene prompt, the exact message sent,
    the ordered references with their content fingerprints, the thumbnail design and text, and the geometry.
    V11.23: each permanent reference also names its registry asset (P03.G01, DESIGN.H), and the ghost phase is
    recorded, so a change of phase or design is a change of inputs while another approved variant of the same asset
    is not."""
    assets = assets or {}
    phases = sorted({assets[k].split(".")[0] for k in plan.assets if k in GHOST_ASSETS and k in assets})
    return {
        "agent_version": VERSION,
        "scene_prompt": prompt, "scene_prompt_sha256": sha256_text(prompt),
        "message_sha256": sha256_text(message(n, prompt, plan)),
        "references": [{"id": ref.key, "sha256": ref_shas.get(ref.key),
                        **({"asset": assets[ref.key]} if ref.key in assets else {})} for ref in plan.refs],
        "ghost_phase": phases[0] if len(phases) == 1 else None,
        "dependencies": [f"IMG-{d:02d}" for d in plan.deps],
        "thumbnail_design": plan.design if plan.thumbnail else None,
        "thumbnail_text_mode": plan.text_mode,
        "thumbnail_text_sha256": sha256_text(text_instructions(prompt)) if plan.thumbnail else None,
        "geometry": plan_geometry(plan, prompt).label,
    }


def _first_difference(old, new, width=70):
    import difflib
    a, b = (old or "").split(), (new or "").split()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            before = " ".join(a[max(0, i1 - 3):i2 + 3])[:width]
            after = " ".join(b[max(0, j1 - 3):j2 + 3])[:width]
            return f"'{before}' -> '{after}'"
    return ""


def input_differences(old, new):
    """(invalidating reasons, informational notes) between a completion record's inputs and the current ones."""
    reasons, notes = [], []
    if old.get("scene_prompt_sha256") != new["scene_prompt_sha256"]:
        diff = _first_difference(old.get("scene_prompt"), new["scene_prompt"])
        what = ("thumbnail text changed" if old.get("thumbnail_text_sha256") not in (None, new["thumbnail_text_sha256"])
                else "scene prompt changed")
        reasons.append(what + (f": {diff}" if diff else ""))
    if old.get("thumbnail_design") != new["thumbnail_design"]:
        reasons.append(f"thumbnail design changed {old.get('thumbnail_design') or 'none'} -> "
                       f"{new['thumbnail_design'] or 'none'}")
    old_ids = [r.get("id") for r in old.get("references") or []]
    new_ids = [r["id"] for r in new["references"]]
    if old_ids != new_ids:
        what = "attachment order changed" if sorted(old_ids) == sorted(new_ids) else "references changed"
        reasons.append(f"{what}: {', '.join(old_ids) or 'none'} -> {', '.join(new_ids) or 'none'}")
    else:
        for o, c in zip(old.get("references") or [], new["references"]):
            # V11.22 records name no asset: their permanent keys were Phase 01 and Designs A, B and C.
            o_asset = o.get("asset") or LEGACY_ASSET_IDS.get(o.get("id"))
            c_asset = c.get("asset")
            if o_asset and c_asset and o_asset != c_asset:
                reasons.append(f"reference {c['id']} is now {c_asset} (it was {o_asset}): another ghost phase or "
                               "design")
            elif o.get("sha256") and c["sha256"] and o["sha256"] != c["sha256"]:
                if c_asset and o_asset == c_asset and o.get("asset"):
                    notes.append(f"reference {c['id']} is now another approved variant of {c_asset} (same registered "
                                 "asset); the image is kept")
                elif c_asset and o_asset == c_asset:
                    notes.append(f"reference {c['id']}: the V11.22 file it was made with is now the approved content "
                                 f"of the same registry asset {c_asset} (migration); the image is kept")
                else:
                    reasons.append(f"reference {c['id']} changed since this image was generated")
    if not reasons and old.get("message_sha256") != new["message_sha256"]:
        if old.get("agent_version") == new["agent_version"]:
            reasons.append("generation instructions changed")
        else:
            notes.append(f"instruction wording differs from {old.get('agent_version') or 'an older version'}; "
                         "the scene, references and design are unchanged, so the image is kept")
    return reasons, notes


class OutputAudit:
    """Inventory verdict for one expected output: COMPLETED (fully verified), PROVISIONAL (deep validation
    unavailable), KEPT (a valid image kept unchanged although it differs from the current requirement: a geometry
    mismatch, or changed inputs of an owner-approved image; never generated again automatically), MISSING / CORRUPT /
    DUPLICATE / STALE (to generate), UNRESOLVED (an earlier submission has no saved result: never resent
    automatically) or BLOCKED (an owner image that cannot be used). owner: the owner provided or approved the file."""
    DONE = ("COMPLETED", "PROVISIONAL", "KEPT")
    REDO = ("MISSING", "CORRUPT", "DUPLICATE", "STALE")

    def __init__(self, n, state, reasons=(), *, sha="", size=None, dh=None, stamp=None, record=None, notes=(),
                 owner=False):
        self.n, self.state, self.reasons, self.notes = n, state, list(reasons), list(notes)
        self.sha, self.size, self.dh, self.stamp, self.record = sha, size, dh, stamp, record
        self.owner = owner
        # The file is the agent's own saved download of an open transaction (bookkeeping interrupted): that
        # transaction is resolved, and agent_inputs are the inputs the image was made from.
        self.resolved_txn, self.agent_inputs = False, None
        self.approved_now = False             # approved as it is in this run (--approve EP:IMG)
        # V11.22: owner (the owner provided this file: never overwritten) is not approval of a mismatch. approved: an
        # explicit --approve of exactly this content (now, or recorded with this file's SHA-256).
        self.approved = False
        self.geometry_problem = ""
        # The plan the saved image was made from when that was an alternative validated anchor (V11.21): an earlier
        # image it would normally use is kept but not eligible as a reference. alternative_for: those images.
        self.used_plan = None
        self.alternative_for = []

    @property
    def done(self):
        return self.state in self.DONE

    @property
    def redo(self):
        return self.state in self.REDO

    @property
    def reference_ok(self):
        """Eligible for automatic reference use: technically valid and either meeting the current requirement or
        explicitly approved by the owner. A KEPT image of an older run (for example of the wrong geometry) is preserved
        on disk but never guides another image (V11.21). V11.22: a file of the wrong geometry is eligible only with an
        explicit --approve of exactly its content; replacing a file is no approval of its geometry."""
        return (self.done and (self.state != "KEPT" or self.owner) and
                (not self.geometry_problem or self.approved))


def current_ref_shas(folder, plan, statuses):
    """Content fingerprints of the files plan would upload now (Folder 2 images and resolved Folder 1 variants)."""
    out = {}
    for ref in plan.refs:
        if ref.image is not None:
            path = output(folder, ref.image)
        else:
            status = (statuses or {}).get(ref.asset)
            path = Path(status.path) if status is not None and status.ok else None
        if path is not None:
            with suppress(OSError):
                out[ref.key] = sha256_bytes(path.read_bytes())
    return out


def completion_record(name, data, dims, baseline, inputs):
    """baseline: generated (by this agent, inputs exact), adopted (an older image; current inputs adopted) or owner
    (an owner replacement; current inputs adopted)."""
    w, h = dims if isinstance(dims, tuple) else (0, 0)
    return {"file": name, "sha256": sha256_bytes(data), "size": len(data), "dims": f"{w}x{h}" if w else None,
            "saved": datetime.now().isoformat(timespec="seconds"), "baseline": baseline, "inputs": inputs}


def settle_records(folder, ep, story, plans, items, audit, statuses, transactions):
    """Write the routing state before generation: verified images keep their record; images without V11.20 input
    fingerprints get the current inputs as baseline (later changes are then detected). Records of outputs that
    will be generated again are kept as 'outdated', so an interrupted run never forgets that they are stale.
    Returns (completed, outdated)."""
    state = load_routing_state(folder) or {}
    if state.get("episode") not in (None, ep.episode):
        state = {}
    old = {k: v for k, v in {**(state.get("outdated") or {}), **(state.get("completed") or {})}.items()
           if isinstance(v, dict)}
    old_routing = {r.get("image_id"): r for r in state.get("routing") or [] if isinstance(r, dict)}
    completed, outdated = {}, {}
    for n, a in sorted(audit.items()):
        key, path = f"IMG-{n:02d}", output(folder, n)
        rec = old.get(key)
        if a.resolved_txn and a.agent_inputs is not None:
            # The agent's own image whose bookkeeping was interrupted: recorded with the inputs it was made from.
            record = completion_record(path.name, path.read_bytes(), a.size, "generated", a.agent_inputs)
            if a.alternative_for:
                record["alternative_for"] = list(a.alternative_for)
            if a.done:
                completed[n] = record
            else:
                outdated[key] = record
            continue
        if not a.done:
            legacy = rec is None or not isinstance(rec.get("inputs"), dict)
            if rec is not None or (legacy and a.state == "STALE"):
                rec = dict(rec or {})
                if legacy and not rec.get("legacy_routing") and key in old_routing:
                    # A V11.19 record: its routing is rewritten below, so keep it here. Staleness found through it
                    # then survives an interrupted run.
                    rec["legacy_routing"] = old_routing[key]
                if legacy and a.state == "STALE" and a.sha and rec.get("stale_sha256") != a.sha:
                    # Without V11.20 fingerprints nothing could find this again once its cause is gone (for example
                    # the earlier image it was made from has been generated again): the verdict stays with this
                    # exact file until the image is generated again.
                    rec["stale_sha256"], rec["stale_reasons"] = a.sha, list(a.reasons)
                outdated[key] = rec
            continue
        if rec is not None and rec.get("sha256") == a.sha and isinstance(rec.get("inputs"), dict) and not a.approved_now:
            completed[n] = rec
            continue
        data = path.read_bytes()
        baseline = "owner" if a.owner else "adopted"
        completed[n] = completion_record(path.name, data, a.size, baseline,
                                         expected_inputs(n, plans[n], items[n], current_ref_shas(folder, plans[n], statuses),
                                                         ref_asset_ids(plans[n], statuses)))
        if rec is not None and rec.get("saved"):
            completed[n]["first_saved"] = rec["saved"]
        if a.approved_now:
            completed[n]["approved"] = completed[n]["saved"]          # --approve: kept and usable as it is
    write_routing_state(folder, ep, story, plans, completed, statuses, transactions, outdated,
                        {n for n, a in audit.items() if a.state == "KEPT"}, ineligible_references(audit, ep))
    for n, a in sorted(audit.items()):
        if a.approved_now and n in completed and completed[n].get("approved"):
            log(f"IMG-{n:02d}: approval recorded in {ROUTING_STATE_FILE} (--approve); it stays usable as a reference")
    return completed, outdated


def ineligible_references(audit, ep=None):
    """{image: reason} for existing images that stay on disk but may not guide other images (V11.21): kept with a
    mismatch to the current requirement (for example the geometry) and never approved by the owner."""
    ep_no = getattr(ep, "episode", None) or 0
    return {n: ("; ".join(a.reasons) or a.state) + f". Replace IMG-{n:02d} with a correct image, delete it to have it "
               f"generated again, or approve it as it is with --approve {ep_no}:{n}"
            for n, a in sorted(audit.items()) if a.done and not a.reference_ok}


def _role_keys(ref):
    """The roles one planned reference serves. A previous-scene continuity role keeps its image number: no other image
    is the previous scene."""
    return set(ref.roles)


def substitute_plan(ep, plan, ineligible, cache=None):
    """The plan of image plan.n without the kept images that are not eligible as references (ineligible: image
    numbers), or None (V11.21). The planner is asked again without those images; its plan is accepted only when other
    validated earlier images (or the permanent library) serve every role the ineligible images served for this image:
    the same people and the same ghost. The live run, the dry run and the audit of a later run all use this one
    decision, so an image made from an alternative anchor is recognised as up to date afterwards.
    cache: {frozenset of images: plans}, shared by the calls of one audit."""
    bad = [d for d in plan.deps if d in ineligible]
    if not bad or getattr(ep, "source", None) is None:
        return None
    key = frozenset(d for d in ineligible if d < plan.n)       # plans use earlier images only
    cache = {} if cache is None else cache
    if key not in cache:
        items, details, cfg, episode, slug, selection = ep.source
        cache[key] = plan_episode(items, details, cfg, episode=episode, slug=slug, unavailable=key,
                                  selection=selection)[0]
    candidate = cache[key].get(plan.n)
    if candidate is None or candidate.blocked or set(candidate.deps) & set(ineligible):
        return None
    needed = set().union(*(_role_keys(r) for r in plan.refs if r.image in bad))
    served = {}
    for r in candidate.refs:
        for role in _role_keys(r):
            served.setdefault(role, r)
    if needed - set(served):
        return None
    names = ", ".join(f"IMG-{d:02d}" for d in bad)
    note = ("alternative validated anchor: " + "; ".join(f"{role} from {served[role].key}" for role in sorted(needed)) +
            f" ({names} {'is' if len(bad) == 1 else 'are'} kept but not eligible as a reference)")
    if note not in candidate.notes:
        candidate.notes.append(note)
    return candidate


def eligible_plans(ep, plans, audit):
    """(plans, ineligible) for the images still to generate (V11.21). An existing image that is kept but not eligible
    as a reference never guides another image. An image that depends on one gets the alternative of substitute_plan()
    when there is one; otherwise the original plan stays and its dependency blocks (effective_blocks). Images that
    are already done keep their own plans: the alternative plan they were made from, or the original plan."""
    ineligible = ineligible_references(audit, ep)
    out = dict(plans)
    for n, a in audit.items():
        if a.done and a.used_plan is not None and n in out:
            out[n] = a.used_plan
    if not ineligible:
        return out, ineligible
    cache = {}
    for n, plan in sorted(plans.items()):
        if (n in audit and audit[n].done) or not set(plan.deps) & set(ineligible):
            continue
        candidate = substitute_plan(ep, plan, ineligible, cache)
        if candidate is not None:
            out[n] = candidate
    return out, ineligible


def report_audit(folder, audit, sink=None):
    sink = sink or log
    grouped = collections.defaultdict(list)
    for n, a in sorted(audit.items()):
        if (not a.done and a.state != "MISSING") or a.state == "KEPT":
            sink(f"IMG-{n:02d} {a.state}: " + "; ".join(a.reasons))
        for note in a.notes:
            grouped[note].append(f"IMG-{n:02d}")
    for note, names in grouped.items():
        sink(f"{', '.join(names)}: {note}")
    done = [f"IMG-{n:02d}" for n, a in sorted(audit.items()) if a.done and a.state != "KEPT"]
    if done:
        sink(f"{folder.name}: verified against the current inputs, kept: " + ", ".join(done))
    kept = [f"IMG-{n:02d}" for n, a in sorted(audit.items()) if a.state == "KEPT"]
    if kept:
        sink(f"{folder.name}: kept unchanged although they differ from the current requirement (reported above, "
             "never generated again automatically): " + ", ".join(kept))


def approval_line(n, a, audit, ep_no, live=True):
    """What --approve EP:IMG does for image n in this run (the live run and the dry run say the same)."""
    stops = [f"IMG-{m:02d} {b.state}" for m, b in sorted(audit.items()) if b.state in ("UNRESOLVED", "BLOCKED")]
    if a is not None and a.approved_now and a.done and a.reference_ok:
        if stops:
            return (f"--approve applies, but it is not recorded in this run: the episode stops first ({', '.join(stops)})"
                    f". Give --approve {ep_no}:{n} again once that is resolved")
        return ("--approve accepted: kept as it is and usable as a reference; " +
                (f"it is recorded in {ROUTING_STATE_FILE} when this episode is processed" if live else
                 "the live run records the approval"))
    if a is not None and a.approved_now:
        return f"--approve not applied ({a.state}: " + "; ".join(a.reasons) + ")"
    return (f"--approve ignored ({a.state if a is not None else 'not an image of this episode'}: only a valid saved "
            "image without an unresolved submission can be approved)")


def unresolved_message(folder, ep_no, n, txn, thumbnail=True):
    when = f"{txn.get('tab') or 'tab unknown'}, {txn.get('updated') or 'time unknown'}"
    if txn.get("state") == "REFUSED":
        why = ("Thumbnails are one-shot, so it is not sent again automatically" if thumbnail else
               "The run stopped before its retry, so it is not sent again automatically after a restart")
        return (f"ChatGPT refused the {'thumbnail ' if thumbnail else ''}prompt of IMG-{n:02d} without an image "
                f"({when})" + (f": {txn['detail']}" if txn.get("detail") else "") +
                f". {why}. Adjust the prompt if needed, then run with --resubmit {ep_no}:{n} to allow one new "
                "generation.")
    return (f"IMG-{n:02d} was submitted to ChatGPT ({txn.get('state')}, {when}) and no validated image was saved"
            + (f": {txn['detail']}" if txn.get("detail") else "") +
            f". It is not sent again automatically. Save that image from its ChatGPT conversation as "
            f"{output(folder, n).name} in {folder}, or run with --resubmit {ep_no}:{n} to allow one new generation.")


def audit_outputs(folder, ep, plans, items, statuses=None, *, deep=None, resubmit=(), approve=()):
    """One read-only inventory decision per expected output, shared by the dry run, the preflight and the live run.
    deep=True (Pillow): full PNG decode and near-duplicate dHash, as the live run; deep=False (standard library):
    header checks and exact duplicates only, so a passing image is PROVISIONAL, never guaranteed.
    approve: images the owner approves as they are in this run (--approve EP:IMG); the live run records them."""
    if deep is None:
        deep = pillow_available()
    state = load_routing_state(folder) if folder.is_dir() else None
    if state and state.get("episode") not in (None, ep.episode):
        state = None                                          # another episode's state file
    state = state or {}
    records = {k: v for k, v in {**(state.get("outdated") or {}), **(state.get("completed") or {})}.items()
               if isinstance(v, dict)}
    old_routing = {r.get("image_id"): r for r in state.get("routing") or [] if isinstance(r, dict)}
    txns = {k: v for k, v in (state.get("transactions") or {}).items()
            if isinstance(v, dict) and k not in {f"IMG-{m:02d}" for m in resubmit}}
    ep_no = ep.episode or 0
    out, shas, lib_shas, alternatives = {}, {}, {}, {}

    def compare(n, plan, recorded):
        """(reasons, notes) between the recorded inputs of image n and the inputs plan would use now."""
        ref_shas = {}
        for ref in plan.refs:
            if ref.image is not None:
                ref_shas[ref.key] = shas.get(f"IMG-{ref.image:02d}")
            elif statuses and statuses.get(ref.asset) is not None and statuses[ref.asset].ok:
                path = statuses[ref.asset].path
                if path not in lib_shas:
                    with suppress(OSError):
                        lib_shas[path] = sha256_bytes(Path(path).read_bytes())
                ref_shas[ref.key] = lib_shas.get(path)
        return input_differences(recorded, expected_inputs(n, plan, items[n], ref_shas, ref_asset_ids(plan, statuses)))

    for n in sorted(items):
        key, dst = f"IMG-{n:02d}", output(folder, n)
        txn = txns.get(key) if (txns.get(key) or {}).get("state") in SUBMITTED_STATES else None
        thumb = bool(getattr(plans.get(n), "thumbnail", False))
        stamp = fingerprint(dst) if folder.is_dir() else None
        if stamp is None:
            out[n] = (OutputAudit(n, "UNRESOLVED", [unresolved_message(folder, ep_no, n, txn, thumb)]) if txn else
                      OutputAudit(n, "MISSING"))
            continue
        data = dst.read_bytes()
        sha = sha256_bytes(data)
        rec = records.get(key)
        saved_by_agent, agent_inputs, alternative_for = False, None, []
        if txn is not None:
            prior = txn.get("prior_sha256")
            if sha == txn.get("result_sha256"):
                # The agent's own validated download of that submission; only the bookkeeping after it was lost.
                saved_by_agent, txn = True, None
                agent_inputs = txns[key].get("result_inputs") if isinstance(txns[key].get("result_inputs"), dict) \
                    else None
                alternative_for = list(txns[key].get("alternative_for") or [])
            elif (sha == prior) if prior else (rec is not None and rec.get("sha256") == sha):
                # The file is the one that was there before this submission (a stale or duplicate image being
                # generated again): the submission itself is unresolved.
                out[n] = OutputAudit(n, "UNRESOLVED", [unresolved_message(folder, ep_no, n, txn, thumb),
                                                       f"{dst.name} is still the image from before that submission"],
                                     sha=sha, stamp=stamp, record=rec)
                continue
        # Owner files: the result of an unresolved submission saved by the owner, a replacement of a recorded image,
        # or an image accepted that way earlier. They are never overwritten or generated again automatically.
        saved_by_owner = txn is not None
        replaced = rec is not None and rec.get("sha256") not in (None, sha) and not saved_by_agent
        approved = rec is not None and rec.get("sha256") == sha and rec.get("baseline") == "owner"
        # The image here is the owner's (an open transaction at this point means the owner saved its result): it can be
        # approved; an image whose submission is still unresolved never reaches this line.
        approved_now = n in approve
        owner = saved_by_owner or replaced or approved or approved_now
        # V11.22: an explicit approval holds for the exact file it was given for (its record carries that SHA-256).
        explicit = approved_now or (rec is not None and rec.get("sha256") == sha and bool(rec.get("approved")))
        if deep:
            try:
                _, w, h = decode(data)
                size = (w, h)
            except Exception as exc:
                size = f"{type(exc).__name__}: {exc}"
        else:
            size = light_check(data)
        if isinstance(size, str):
            # An owner's replacement in another image format (a JPEG or WebP saved as .png), or a complete PNG below
            # the technical minimum, is kept and stops the run; a damaged PNG, of the agent or of an older run, is
            # generated again (atomic() keeps a .bak).
            head = image_header(data)
            small = (not isinstance(head, str) and head[0] == "PNG" and
                     (min(head[1], head[2]) < MIN_IMAGE_SIDE or len(data) <= 50 * 1024))
            foreign = foreign_image_format(data)
            state = "UNRESOLVED" if txn else "BLOCKED" if replaced and (foreign or small) else "CORRUPT"
            advice = ("convert it to PNG" if foreign else
                      f"replace it with a PNG of at least {MIN_IMAGE_SIDE} px per side and over 50 KiB")
            out[n] = OutputAudit(n, state, ([unresolved_message(folder, ep_no, n, txn, thumb)] if txn else []) +
                                 [f"invalid PNG: {size}"] +
                                 ([f"the owner's replacement is kept: {advice}, or delete {dst.name} to have it "
                                   "generated again"] if state == "BLOCKED" else []),
                                 sha=sha, stamp=stamp, record=rec, owner=replaced)
            continue
        shas[key] = sha
        a = OutputAudit(n, "COMPLETED" if deep else "PROVISIONAL", sha=sha, size=size, stamp=stamp, record=rec,
                        owner=owner)
        a.resolved_txn, a.agent_inputs = saved_by_agent, agent_inputs
        if not deep:
            a.notes.append("standard-library check only (no Pillow): pixel data and near duplicates not verified")
        if saved_by_agent:
            a.notes.append("saved and validated by the agent; the state update after saving was interrupted")
        elif saved_by_owner:
            a.notes.append(f"saved by the owner after the unresolved submission ({txn.get('state')}); accepted as "
                           "its result")
        elif replaced:
            a.notes.append(f"replaced since it was saved on {rec.get('saved', '?')}: kept as the owner-approved image")
        elif approved_now:
            a.notes.append("approved by the owner as it is (--approve)")
        elif approved:
            a.notes.append("owner-approved image: kept as it is")
        a.approved_now = approved_now
        same = next((m for m, other in out.items() if other.done and other.sha == sha), None)
        if same is not None:
            if owner:
                a.state, a.reasons = "BLOCKED", [
                    f"identical bytes to IMG-{same:02d}: one picture cannot be two images of the episode. Replace or "
                    f"remove {dst.name}" + (f", then run with --resubmit {ep_no}:{n} to allow one new generation"
                                            if saved_by_owner else "")]
            else:
                a.state, a.reasons = "DUPLICATE", [f"duplicate of IMG-{same:02d} (identical bytes)"]
            out[n] = a
            continue
        if deep:
            a.dh = dhash_bits(dst)
            if a.dh is None:
                a.state, a.reasons = "CORRUPT", ["cannot compute the image hash"]
                out[n] = a
                continue
            near = next((m for m, other in out.items() if other.done and other.dh is not None and
                         hamming(a.dh, other.dh) <= DHASH_DUP_MAX_BITS), None)
            if near is not None:
                if not owner:
                    a.state, a.reasons = "DUPLICATE", [f"duplicate of IMG-{near:02d} (near-identical picture)"]
                    out[n] = a
                    continue
                # Never "fully verified" beside the image it repeats; kept because the owner provided it.
                a.state, a.reasons = "KEPT", [f"near-identical to IMG-{near:02d}"]
                a.notes.append("owner-provided near-duplicate kept unchanged; replace or delete it to have it "
                               "generated again")
        plan = plans.get(n)
        # Geometry is reported, never a reason to generate an existing image again (nothing is cropped or resent).
        problem = geometry_check(size[0], size[1], plan_geometry(plan, items[n]))
        a.approved = explicit
        if problem:
            a.state, a.reasons = "KEPT", a.reasons + [f"geometry mismatch: {problem}"]
            a.geometry_problem = problem
            why = ("approved by the owner with --approve" if explicit else
                   "provided by the owner" if owner else
                   "saved before the V11.20 geometry check" if not isinstance((rec or {}).get("inputs"), dict) else
                   "saved under an earlier geometry requirement")
            a.notes.append(f"wrong-geometry image kept unchanged ({why}); delete it to have it generated again")
            if not explicit:
                a.notes.append(f"not eligible as a reference for other images: replace it with a correct image, delete "
                               f"it to have it generated again, or approve this exact file as it is with --approve "
                               f"{ep_no}:{n}" + (" (replacing a file is no approval of its geometry)" if owner else ""))
        if plan is None:
            out[n] = a
            continue
        recorded = (rec["inputs"] if rec is not None and rec.get("sha256") == sha and isinstance(rec.get("inputs"), dict)
                    else agent_inputs)
        if recorded is not None and recorded is not agent_inputs:
            alternative_for = list(rec.get("alternative_for") or [])
        if approved_now:
            pass                                   # approved for the current inputs: nothing to compare
        elif recorded is not None:
            reasons, notes = compare(n, plan, recorded)
            # An image made from an alternative validated anchor (an earlier image it would normally use is kept but
            # not eligible as a reference) is compared with that alternative plan: the same decision as the run that
            # generated it, so it is not seen as out of date and generated again on every run. That stays true after
            # the owner approves or replaces the kept image (alternative_for, recorded with the image).
            unusable = {m for m, other in out.items() if other.done and not other.reference_ok}
            unusable |= {int(k[4:]) for k in alternative_for if re.fullmatch(r"IMG-\d+", str(k)) and int(k[4:]) < n}
            alt = substitute_plan(ep, plan, unusable, alternatives) if reasons and unusable else None
            if alt is not None:
                reasons, notes = compare(n, alt, recorded)
                if not reasons:
                    a.used_plan, a.alternative_for = alt, [f"IMG-{d:02d}" for d in plan.deps if d in unusable]
                    a.notes.append("generated from an alternative validated anchor instead of " +
                                   ", ".join(a.alternative_for) + ": " +
                                   ", ".join(r.key for r in alt.refs if r.image is not None))
            a.notes += notes
            if reasons and owner:
                a.state = "KEPT"
                a.reasons += [f"changed since the owner approved it: {r}" for r in reasons]
                a.notes.append("owner-approved image kept unchanged; delete it to have it generated again")
            elif reasons:
                a.state, a.reasons = "STALE", reasons + a.reasons
        elif saved_by_agent:
            pass                                   # no inputs recorded with it: the current plan becomes its baseline
        elif not owner and rec is not None and rec.get("stale_sha256") == sha and rec.get("stale_reasons"):
            a.state, a.reasons = "STALE", [f"{r} (found by an earlier run)" for r in rec["stale_reasons"]] + a.reasons
        elif not owner:
            old = (rec or {}).get("legacy_routing") or old_routing.get(key)
            if old is not None:
                # V11.19 kept the routing record of each image: references and design are still comparable.
                old_ids = [r.get("image") or r.get("asset") for r in old.get("ordered_references") or []]
                new_ids = [r.key for r in plan.refs]
                if old_ids != new_ids:
                    a.state, a.reasons = "STALE", [f"references changed: {', '.join(old_ids) or 'none'} -> "
                                                   f"{', '.join(new_ids) or 'none'} (V11.19 record)"] + a.reasons
                elif plan.thumbnail and old.get("thumbnail_design") != plan.design:
                    a.state, a.reasons = "STALE", [f"thumbnail design changed {old.get('thumbnail_design') or 'none'}"
                                                   f" -> {plan.design or 'none'} (V11.19 record)"] + a.reasons
            if a.done:
                a.notes.append("no V11.20 input record (older run or saved by the owner): scene text could not be "
                               "compared; the current inputs become its baseline on the next live run")
        out[n] = a
    # An image generated from a dependency that will be generated again is out of date too (owner files are kept).
    for n in sorted(items):
        a, plan = out[n], out[n].used_plan or plans.get(n)
        if a.done and plan is not None:
            redo = [d for d in plan.deps if d in out and (out[d].redo or out[d].state == "UNRESOLVED")]
            if redo and a.owner:
                a.notes.append("depends on " + ", ".join(f"IMG-{d:02d}" for d in redo) + ", which will be generated "
                               "again; kept because the owner provided it")
            elif redo:
                a.state = "STALE"
                a.reasons.append("depends on " + ", ".join(f"IMG-{d:02d}" for d in redo) +
                                 ", which will be generated again")
    return out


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
    return resolve_episode_dir(base, path)[0]


def foreign_image_format(data):
    """The name of a non-PNG image format recognised from its signature (JPEG, WebP, GIF, BMP, AVIF/HEIC), else ''."""
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WebP"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    if data[:2] == b"BM" and len(data) > 26:
        return "BMP"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis", b"heic", b"heix", b"mif1", b"msf1"):
        return "AVIF/HEIC"
    return ""


def light_check(data):
    """Standard-library mirror of decode(): (w, h) for a technically acceptable PNG, else the reason as str.
    Checks signature, header, end-of-file trailer, minimum side and size; pixel data is not decoded."""
    head = image_header(data)
    if isinstance(head, str):
        return head
    if head[0] != "PNG":
        return f"{head[0]} data, expected PNG"
    _, w, h = head
    if not data.endswith(PNG_TRAILER):
        return "incomplete PNG (no IEND trailer)"
    if min(w, h) < MIN_IMAGE_SIDE:
        return f"minimum side {MIN_IMAGE_SIDE}, got {w}x{h}"
    if len(data) <= 50 * 1024:
        return "PNG must exceed 50 KiB"
    return w, h


def light_png_ok(path):
    """Standard-library technical check of one output file (no geometry, no pixel decoding)."""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    return not isinstance(light_check(data), str)


def validate_reference_config(cfg):
    aliases = cfg.get("wo_gali_ghost_aliases", [])
    if not isinstance(aliases, list) or not all(isinstance(a, str) and a.strip() for a in aliases):
        raise ValueError("config.json: wo_gali_ghost_aliases must be a list of non-empty phrases")
    design = cfg.get("thumbnail_design_map", {})
    if not isinstance(design, dict):
        raise ValueError("config.json: thumbnail_design_map must map a design id to a registered poster")
    for letter, target in design.items():
        kind, value = resolve_token(str(target))
        if not DESIGN_ID_RE.fullmatch(str(letter).strip().upper()) or kind != "asset" or value not in POSTER_ASSETS:
            raise ValueError(f"config.json: thumbnail_design_map {letter!r}: {target!r} is not a registered poster")
    cap = cfg.get("max_attachments", REGISTRY.default_max_attachments)
    if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= 8:
        raise ValueError("config.json: max_attachments must be an integer from 1 to 8 (above the default it applies "
                         "only with recorded verification evidence)")


def plan_story(path, cfg, selection=None):
    """Parse and route one story: (items, plans, ep)."""
    details = {}
    items = parse(path, details=details)
    plans, ep = plan_episode(items, details, cfg, episode=extract_episode_number(path.stem),
                             slug=build_ep_slug(path.stem), selection=selection)
    return items, plans, ep


# ── V11.23: per-story selection, reservation, capacity and routing source ──────────────────────────────────────────
CAPACITY_REMEDY = "Verified higher capacity or explicitly approved revised continuity plan"


def capacity_block(plan, capacity):
    """Requirement 31: the exact CAPACITY_EXCEEDED diagnostic of a plan that needs more attachments than the verified
    capacity, or ''. Nothing is ever truncated, dropped, substituted or split."""
    if len(plan.refs) <= capacity:
        return ""
    over = plan.refs[capacity:]
    roles = [f"{r.key}: {'; '.join(r.roles) or 'continuity'}" for r in over]
    return ("STATUS: BLOCK_FOR_REVIEW / ERROR_CODE: CAPACITY_EXCEEDED / REQUIRED_REFERENCES: "
            f"{len(plan.refs)} / VERIFIED_CAPACITY: {capacity} / MISSING_ROLES: {' | '.join(roles)} / "
            f"ELIGIBLE_CANDIDATES: {', '.join(r.key for r in plan.refs)} / REMEDY: {CAPACITY_REMEDY}")


def attachment_capacity(cfg, db=None, context=None, registry=None):
    """(effective attachment capacity, explanation). The default is the registry's default_max_attachments (5). A
    configured higher max_attachments (6, 7 or 8) applies only where the agent state holds verification evidence for
    this exact context (browser, profile, account, interface, model, upload method) with at least that count and the
    current verification revision; otherwise the default applies."""
    reg = registry or REGISTRY
    default = min(reg.default_max_attachments, DEFAULT_ATTACHMENT_CAPACITY)
    configured = cfg.get("max_attachments", default)
    if configured <= default:
        return configured, (f"{configured} (registry default)" if "max_attachments" not in cfg else
                            f"{configured} (config.json max_attachments)")
    record = db.capability(context, configured) if db is not None and context is not None else None
    if record is not None:
        return configured, (f"{configured} (verified {record['verified_at']} with {record['tested_count']} ordered, "
                            f"hash-verified attachments; revision {record['verification_revision']})")
    return default, (f"{default} (config.json asks for {configured}, but no verification evidence exists for this "
                     "browser, profile, account, interface, model and upload method at the current verification "
                     f"revision {CAPABILITY_REVISION}; the default applies)")


def recorded_selection(base, path, with_problem=False):
    """(phase, design) the existing outputs of this story were made with, from its episode state: an approved
    selection is adopted instead of regenerating finished images. V11.22 records name no phase: their ghost
    references were the only ghost set, Phase 01. with_problem: also the reason they cannot be read (an unreadable
    state file or two image folders), so nothing is reserved without them."""
    folder, _, _, problem = resolve_episode_dir(base, path)
    if problem or not folder.is_dir():
        return (None, None, problem or "") if with_problem else (None, None)
    try:
        state = load_routing_state(folder) or {}
    except StateFileError as exc:
        return (None, None, f"the existing outputs' state cannot be read ({short_err(exc)})") if with_problem \
            else (None, None)
    selection = state.get("selection") if isinstance(state.get("selection"), dict) else {}
    phase, design = selection.get("phase"), None
    for record in (state.get("completed") or {}).values():
        if not isinstance(record, dict) or not (folder / Path(str(record.get("file", ""))).name).is_file():
            continue
        inputs = record.get("inputs") if isinstance(record.get("inputs"), dict) else {}
        if inputs.get("thumbnail_design"):
            design = str(inputs["thumbnail_design"])
        if phase is None and any(isinstance(r, dict) and r.get("id") in GHOST_ASSETS
                                 for r in inputs.get("references") or []):
            phase = inputs.get("ghost_phase") or "P01"
    return (phase, design, "") if with_problem else (phase, design)


def selection_of(handoff):
    """The planner's selection dict from a reservation handoff (or a simulated one)."""
    return {"phase": handoff["selected_phase"], "identity": handoff["selected_identity"],
            "phase_mode": handoff["phase_mode"], "design": handoff["selected_thumbnail_design"],
            "design_mode": handoff["design_mode"], "excluded_designs": list(handoff["excluded_designs"]),
            "reservation_id": handoff["reservation_id"], "reasons": dict(handoff.get("selection_reasons") or {}),
            "status": handoff.get("status", "")}


def _story_requests(meta, ep0, cli_phase=None, cli_design=None):
    """(phase request, design request, excluded designs, problems) of one story: the command line, the owner's
    metadata lines, then the thumbnail prompt's own explicit design request and prohibitions."""
    problems = []
    phase = cli_phase or meta.get("ghost_phase") or None
    if phase is not None and not PHASE_ID_RE.fullmatch(phase):
        problems.append(f"Ghost Phase {phase!r} is not a phase identifier such as P03")
    requested, prohibited = story_design_requests(ep0)
    design = cli_design or meta.get("thumbnail_design") or None
    if design is not None and requested and requested != [design]:
        problems.append(f"the story metadata reserves Thumbnail Design {design}, but the thumbnail prompt asks for "
                        f"{', '.join(requested)}")
    if design is None and len(requested) == 1:
        design = requested[0]
    return phase, design, prohibited, problems


def route_story(base, path, cfg, library, db, *, reserve_now=False, phase_request=None, design_request=None,
                revise=False, history=None, capacity=None, routing=None, exclude=()):
    """Parse, select and plan one story: (items, plans, ep). The ghost phase and thumbnail design come from the story's
    ACTIVE reservation; without one the dry run simulates the least-recently-used choice (nothing is written) and the
    live run reserves it atomically before the first image (reserve_now). ep.identity, ep.handoff, ep.selection,
    ep.library (bound to the story's phase) and ep.selection_problem are set. A selection problem blocks every image
    that needs a ghost view or a poster, with the exact diagnostic; nothing is substituted. history (dry run of a
    batch): the usage history the simulation reads and extends, so a batch is simulated the way the live run reserves
    it, one story after another."""
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    details = {}
    items = parse(path, details=details)
    episode, slug = extract_episode_number(path.stem), build_ep_slug(path.stem)
    identity = story_identity(path, raw)
    meta = story_metadata(text)
    plans0, ep0 = plan_episode(items, details, cfg, episode, slug)       # what the story itself asks for
    phase_req, design_req, excluded, problems = _story_requests(meta, ep0, phase_request, design_request)
    excluded = list(dict.fromkeys(list(excluded) + [str(d).strip().upper() for d in exclude]))
    ghost_needed = any(set(p.assets) & set(GHOST_ASSETS) for p in plans0.values())
    thumbnail_needed = bool(ep0.thumbs)
    existing_phase, existing_design, unreadable = recorded_selection(base, path, with_problem=True)
    if unreadable and reserve_now:
        problems.append(f"nothing is reserved while {unreadable}; repair it first (existing approved outputs keep the "
                        "phase and design they were made with)")
    statuses = library.all_statuses()
    kwargs = dict(phase_request=phase_req, design_request=design_req, excluded=excluded, ghost_needed=ghost_needed,
                  thumbnail_needed=thumbnail_needed, existing_phase=None if phase_req else existing_phase,
                  existing_design=None if design_req else existing_design)
    handoff = None
    # F-20: only the reservation of the story's current Artwork UID applies, in the dry run and in the live run alike;
    # an earlier reservation of this story under another Artwork UID is reported, never used.
    previous = db.story_reservation(identity.story_uid)
    notes = [f"the Artwork UID of this story changed from {previous['artwork_uid']} (reservation "
             f"{previous['reservation_id']}) to {identity.artwork_uid}: only the selection of {identity.artwork_uid} "
             "applies (its active reservation, or a new one reserved before the first image)"
             for _ in [0] if previous is not None and previous["artwork_uid"] != identity.artwork_uid]
    if not problems:
        try:
            if reserve_now:
                handoff = reserve(db, library, identity, statuses, revise=revise, **kwargs)
            else:
                row = db.active_reservation(identity.artwork_uid)
                if row is not None:
                    handoff = reservation_handoff(row, identity=identity)
                    problems += reservation_conflicts(handoff, library, statuses, kwargs)
                else:
                    handoff, chosen = simulate_selection(library, identity, statuses,
                                                         db.history() if history is None else history, **kwargs)
                    if history is not None:
                        seq = max((r["seq"] for r in history), default=0)
                        for kind, value in (("PHASE", chosen["phase"]), ("DESIGN", chosen["design"])):
                            if value:
                                seq += 1
                                history.append({"kind": kind, "asset": value, "reservation_id": "SIMULATED",
                                                "seq": seq})
            if reserve_now:
                problems += reservation_conflicts(handoff, library, statuses, kwargs)
            # F-05: an automatic reservation never overrides what existing approved outputs were made with.
            if handoff is not None and not str(handoff.get("status", "")).startswith("SIMULATED"):
                problems += [why for want, got, mode, what in (
                    (existing_design, handoff["selected_thumbnail_design"], handoff["design_mode"], "Design"),
                    (existing_phase, handoff["selected_phase"], handoff["phase_mode"], "Ghost Phase"))
                    if want and got and want != got and mode == "AUTO"
                    for why in [f"existing approved outputs were made with {what} {want}, but the automatic "
                                f"reservation {handoff['reservation_id']} holds {what} {got}; nothing is regenerated "
                                "silently: revise the reservation explicitly (--reserve --revise)"]]
        except SelectionError as exc:
            problems.append(str(exc))
    named = meta.get("reservation_id")
    if handoff is not None and named and named != handoff["reservation_id"]:
        problems.append(f"the story names Reservation ID {named}, but the active reservation of {identity.artwork_uid} "
                        f"is {handoff['reservation_id']}")
    if problems or handoff is None:
        selection = {"phase": None, "identity": None, "phase_mode": "NONE", "design": None, "design_mode": "AUTO",
                     "excluded_designs": excluded, "reservation_id": "NONE", "reasons": {}, "status": "BLOCKED"}
    else:
        selection = selection_of(handoff)
    plans, ep = plan_episode(items, details, cfg, episode, slug, selection=selection)
    ep.identity, ep.handoff, ep.selection_problem = identity, handoff, "; ".join(problems)
    ep.selection_notes = notes
    ep.library = library.for_phase(selection["phase"])
    ep.raw = raw
    ep.routing, ep.manifest = "LEGACY", None
    capacity = DEFAULT_ATTACHMENT_CAPACITY if capacity is None else capacity
    ep.capacity = capacity
    for plan in plans.values():
        if ep.selection_problem and (set(plan.assets) & set(GHOST_ASSETS) or plan.thumbnail):
            plan.blocked.append(f"ghost phase / thumbnail design selection: {ep.selection_problem}")
        elif not ep.selection_problem and selection["phase"] is None and set(plan.assets) & set(GHOST_ASSETS):
            plan.blocked.append(f"this image needs the WO GALI ghost views, but reservation "
                                f"{selection['reservation_id']} holds no ghost phase; nothing is substituted: revise "
                                "the reservation explicitly (--reserve --revise)")
    intent_path, manifest_path = story_sidecars(path)
    if routing != "legacy" and (intent_path.exists() or manifest_path.exists() or meta.get("reservation_id") or
                                db.in_manifest_workflow(identity.story_uid)):
        # Requirement 29: a story in the manifest workflow is routed by its approved manifest or not at all; a
        # missing, broken, stale or unapproved manifest never falls back to reading the prose.
        geometries = {n: p.geometry for n, p in plans.items()}
        try:
            if handoff is None or ep.selection_problem:
                raise ManifestError(f"no usable reservation: {ep.selection_problem or 'none'}")
            approval = db.manifest_approval(identity.story_uid, identity.revision)
            manifest, blocks = check_manifest(read_regular(manifest_path), read_regular(intent_path), raw, items,
                                              handoff, ep.library, ep.library.usable_statuses(), capacity, geometries,
                                              approval["manifest_sha256"] if approval else None)
            legacy_plans = plans
            plans = manifest_plans(manifest, blocks, items, ep)
            ep.routing, ep.manifest = "MANIFEST", manifest
            for n, plan in plans.items():
                excluded = set(getattr(legacy_plans.get(n), "exclusions", []) or [])
                for ref in plan.refs:
                    ident = ("image", ref.image) if ref.image is not None else ("asset", ref.asset)
                    if ident in excluded:
                        plan.blocked.append(f"the manifest attaches {ref.key}, which the story's REF/EXCLUDE lines "
                                            "exclude for this image; correct the intent or the story")
        except (ManifestError, OSError, ValueError) as exc:
            ep.routing = "MANIFEST (BLOCKED)"
            blocked = {}
            for n, old in plans.items():
                plan = RefPlan(n, old.thumbnail)
                plan.rule, plan.category, plan.origin = old.rule, "BLOCK_FOR_REVIEW", "MANIFEST"
                plan.geometry, plan.peer_geometry, plan.text_mode = old.geometry, old.peer_geometry, old.text_mode
                plan.blocked.append(f"routing manifest: {exc}")
                blocked[n] = plan
            plans = blocked
    for plan in plans.values():
        why = capacity_block(plan, capacity)
        if why:
            plan.blocked.append(why)
    return items, plans, ep


def story_sidecars(path):
    """(writer intent file, routing manifest file) beside a story: STORY_41_Slug.intent.json and .routing.json."""
    path = Path(path)
    return path.with_name(path.stem + INTENT_SUFFIX), path.with_name(path.stem + MANIFEST_SUFFIX)


def read_regular(path):
    """The bytes of a plain regular file (no link, junction, alternate stream or directory)."""
    path = Path(path)
    if not path.exists():
        raise ManifestError(f"{path.name} is missing")
    problem = unsafe_path_problem(path, path.parent)
    if problem:
        raise ManifestError(f"{path.name}: {problem}")
    return path.read_bytes()


def reservation_conflicts(handoff, library, statuses, request):
    """Why an existing reservation cannot serve the story as it is now (dry run; the live run's reserve() raises the
    same conflicts): an owner request that differs, a now-prohibited design, an asset that is no longer usable."""
    out = []
    if request["phase_request"] and request["phase_request"] != handoff["selected_phase"]:
        out.append(f"the story asks for Ghost Phase {request['phase_request']}, but reservation "
                   f"{handoff['reservation_id']} holds {handoff['selected_phase']}; revise it explicitly "
                   "(--reserve --revise)")
    if request["design_request"] and request["design_request"] != handoff["selected_thumbnail_design"]:
        out.append(f"the story asks for Thumbnail Design {request['design_request']}, but reservation "
                   f"{handoff['reservation_id']} holds {handoff['selected_thumbnail_design']}; revise it explicitly "
                   "(--reserve --revise)")
    if handoff["selected_thumbnail_design"] in request["excluded"]:
        out.append(f"reserved Design {handoff['selected_thumbnail_design']} is now prohibited by the story; another "
                   "design is never substituted: revise the reservation explicitly (--reserve --revise)")
    # A reserved phase or design that is not usable now (a missing or unapproved file) is reported per image as a
    # missing permanent reference; it is never replaced.
    return out


def report_plans(base, path, items, plans, ep, statuses, routing_json=False, resubmit=(), approve=()):
    """Print the routing manifest and every ordered plan. Returns problems that would stop a live run."""
    ep_no = extract_episode_number(path.stem) or 0
    folder, layout, notes, dir_problem = resolve_episode_dir(base, path)
    print(f"  FOLDER 2 - EPISODE OUTPUT FOLDER: {folder} ({layout} layout, "
          f"{'exists' if folder.is_dir() else 'created on the live run'})")
    for note in notes:
        print(f"  Note: {note}")
    problems = [f"EP {ep_no}: {dir_problem}"] if dir_problem else []
    for line in selection_lines(ep):
        print("  " + line)
    # The same inventory decision as the live run (read-only). Without Pillow only standard-library checks run,
    # so a passing image is PROVISIONAL instead of guaranteed.
    deep = pillow_available()
    try:
        audit = (audit_outputs(folder, ep, plans, items, statuses, deep=deep, resubmit=resubmit, approve=approve)
                 if folder.is_dir() and not dir_problem else {n: OutputAudit(n, "MISSING") for n in items})
    except StateFileError as exc:
        problems.append(f"EP {ep_no}: {exc}")
        audit = {n: OutputAudit(n, "BLOCKED", ["the episode state file cannot be read"]) for n in items}
    # The same reference eligibility as the live run: kept images that may not guide others, alternative anchors.
    plans, ineligible = eligible_plans(ep, plans, audit)
    done = {n for n, a in audit.items() if a.done}
    blocks = effective_blocks(plans, done, ineligible)
    for n in sorted(approve):
        print(f"  IMG-{n:02d}: " + approval_line(n, audit.get(n), audit, ep_no, live=False))
    print("  Inventory check: " + ("full, the same as the live run (PNG decode, geometry, near-duplicate dHash, "
                                   "input fingerprints)" if deep else
                                   "standard library only (Pillow not installed): geometry, exact duplicates and "
                                   "input fingerprints are checked; pixel data and near duplicates are not, so "
                                   "passing images are PROVISIONAL"))
    print(f"\n  EP-{ep_no:02d} ROUTING MANIFEST")
    for line in manifest_lines(ep, plans, done, blocks, statuses, audit=audit):
        print("  " + line)
    for n in sorted(items):
        plan = plans[n]
        status, missing = plan_status(plan, done, blocks, statuses, audit)
        a = audit[n]
        print(f"\n  EP-{ep_no:02d} | IMG-{n:02d}" + (" | THUMBNAIL" if plan.thumbnail else "") +
              f" | {plan.rule} | {plan.category} | plan source: {plan.origin}")
        verdicts = {"COMPLETED": ("COMPLETED (owner-approved image, kept as it is)" if a.owner else
                                  "COMPLETED (verified against the current inputs; resume keeps it)"),
                    "PROVISIONAL": "PROVISIONAL (standard-library checks passed; deep validation unavailable)",
                    "KEPT": "KEPT (kept unchanged, never generated again automatically): " + "; ".join(a.reasons),
                    "MISSING": "TO GENERATE"}
        print(f"    Output: {output(folder, n).name} - " + verdicts.get(a.state, f"{a.state}: " + "; ".join(a.reasons)))
        print(f"    Required geometry: {plan_geometry(plan, items[n]).describe()}")
        if plan.thumbnail:
            print(f"    Thumbnail design: {plan.design or 'none'} ({plan.design_reason or 'no poster'}) | "
                  f"text mode: {plan.text_mode}")
        for i, ref in enumerate(plan.refs, 1):
            if ref.image is not None:
                name = output(folder, ref.image).name
                state = (f"NOT ELIGIBLE (kept, not usable as a reference: {ineligible[ref.image]})"
                         if ref.image in ineligible else
                         f"READY ({audit[ref.image].state.lower()})" if ref.image in done else
                         f"PENDING (generated in this run before IMG-{n:02d})" if ref.image in items else
                         "BLOCKED (not generated in this episode)")
            else:
                asset = statuses[ref.asset]
                name = asset.name
                state = ("READY (permanent asset)" if asset.ok else
                         f"BLOCKED: MISSING OR INVALID PERMANENT ASSET - {asset.reason}")
            print(f"    REF-{i:02d}:")
            print(f"      Source: {'FOLDER 2 - CURRENT EPISODE' if ref.image is not None else 'FOLDER 1 - ' + ref.source}")
            print(f"      Role: {'; '.join(ref.roles)} [{', '.join(dict.fromkeys(role_code(r) for r in ref.roles))}]")
            print(f"      File: {name}")
            print(f"      Status: {state}")
            if ref.evidence:
                print(f"      Evidence: {' | '.join(ref.evidence)}")
        print(f"    Total References: {len(plan.refs)}")
        print(f"    Dependency Status: {status}")
        print(f"    Decision: {decision_status(status)}")
        for note in plan.notes:
            print(f"    Note: {note}")
        for why in (blocks.get(n, []) if n not in done else plan.blocked):
            print(f"    BLOCKED: {why}")
        print("    Expected Generated Images: 1")
        if n not in done and status in ("BLOCKED", "MISSING-REF", "UNRESOLVED"):
            problems += [f"EP {ep_no} IMG-{n:02d}: {why}" for why in blocks.get(n, []) + missing +
                         (a.reasons if a.state in ("BLOCKED", "UNRESOLVED") else [])]
    if routing_json:
        print(f"\n  EP-{ep_no:02d} ROUTING JSON")
        for n in sorted(items):
            status = plan_status(plans[n], done, blocks, statuses, audit)[0]
            print(json.dumps(routing_record(plans[n], ep, items[n], status, statuses, blocks.get(n)),
                             ensure_ascii=False))
    return problems


def selection_lines(ep):
    """The story identity, reservation and selection lines of the dry-run report (Requirements 12, 13, 24)."""
    identity = getattr(ep, "identity", None)
    selection = getattr(ep, "selection", None) or {}
    if identity is None:
        return []
    reasons = selection.get("reasons") or {}
    out = [f"STORY IDENTITY: story_uid {identity.story_uid} | artwork_uid {identity.artwork_uid} | revision "
           f"{identity.revision} | language {identity.language} ({identity.source})",
           f"SELECTION ({selection.get('status') or 'NONE'}, reservation {selection.get('reservation_id')}): ghost phase "
           f"{selection.get('phase') or 'none'} ({selection.get('phase_mode')}" +
           (f", {reasons['phase']}" if reasons.get("phase") else "") + f") identity {selection.get('identity') or '-'} | "
           f"thumbnail design {selection.get('design') or 'none'} ({selection.get('design_mode')}" +
           (f", {reasons['design']}" if reasons.get("design") else "") + ") | excluded designs "
           f"{', '.join(selection.get('excluded_designs') or []) or 'none'}",
           f"ROUTING SOURCE: {getattr(ep, 'routing', 'LEGACY')} | attachment capacity "
           f"{getattr(ep, 'capacity', DEFAULT_ATTACHMENT_CAPACITY)}"]
    out += [f"SELECTION NOTE: {note}" for note in getattr(ep, "selection_notes", None) or []]
    if getattr(ep, "selection_problem", ""):
        out.append(f"SELECTION BLOCKED (BLOCK_FOR_REVIEW): {ep.selection_problem}")
    return out


def clear_transactions(folder, images):
    """--resubmit: the owner allows one new generation for these images; forget their unresolved submissions."""
    state = load_routing_state(folder)
    if not state or not state.get("transactions"):
        return []
    keys = [f"IMG-{n:02d}" for n in sorted(images) if f"IMG-{n:02d}" in state["transactions"]]
    for key in keys:
        del state["transactions"][key]
    if keys:
        atomic(folder / ROUTING_STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8"))
    return keys


def preflight(base, batch, library, resubmit=None, approve=None):
    """Show every routing manifest, then stop before browser startup on any unresolvable reference, any earlier
    submission without a saved result, any owner image that cannot be used, or any image that would need a kept
    image that is not eligible as a reference."""
    problems, audits, used, needs = [], {}, {}, {}
    for path, items, plans, ep in batch:
        lib = episode_library(ep, library)
        statuses = lib.statuses()
        needed = set()
        folder, layout, notes, dir_problem = resolve_episode_dir(base, path)
        ep_no = extract_episode_number(path.stem)
        if dir_problem:
            problems.append(f"EP {ep_no}: {dir_problem}")
        # The same audit as the run itself: invalid, duplicate and stale files are generated again.
        try:
            audit = (audit_outputs(folder, ep, plans, items, statuses, deep=True,
                                   resubmit=(resubmit or {}).get(ep_no, ()), approve=(approve or {}).get(ep_no, ()))
                     if folder.is_dir() and not dir_problem else {n: OutputAudit(n, "MISSING") for n in items})
        except StateFileError as exc:
            problems.append(f"EP {ep_no}: {exc}")
            audit = {n: OutputAudit(n, "BLOCKED", ["the episode state file cannot be read"]) for n in items}
        audits[path] = audit
        plans, ineligible = eligible_plans(ep, plans, audit)
        used[path] = (plans, ineligible)
        done = {n for n, a in audit.items() if a.done}
        blocks = effective_blocks(plans, done, ineligible)
        for n in sorted(set(items) - done):
            problems += [f"EP {ep_no} IMG-{n:02d}: {why}" for why in blocks.get(n, [])]
            if audit[n].state in ("UNRESOLVED", "BLOCKED"):
                problems += [f"EP {ep_no} IMG-{n:02d} {audit[n].state}: {why}" for why in audit[n].reasons]
            needed.update(plans[n].assets)
        if needed:
            problem = lib.directory_problem()
            problems += [problem] if problem else [f"EP {ep_no}: {p}" for p in lib.verify(sorted(needed))]
        needs[path] = (lib, needed)
    for path, items, _, ep in batch:
        lib, needed = needs[path]
        statuses = lib.statuses()
        folder, layout, _, _ = resolve_episode_dir(base, path)
        audit = audits[path]
        plans, ineligible = used[path]
        done = {n for n, a in audit.items() if a.done}
        log(f"EP-{extract_episode_number(path.stem):02d} ROUTING MANIFEST")
        for line in manifest_lines(ep, plans, done, effective_blocks(plans, done, ineligible), statuses, folder, layout,
                                   audit):
            log("  " + line)
    if problems:
        raise ValueError("Batch stopped before browser startup. Reference problems:\n" + "\n".join(problems))
    for path, (lib, needed) in needs.items():
        if needed:
            log(f"EP {extract_episode_number(path.stem)} permanent references verified (phase {lib.phase}, "
                f"{len(needed)}): " + ", ".join(lib.verified[k].name for k in sorted(needed)))


def _state_write(base, method, *args):
    """F-21: one state write on its own connection, for a worker thread (asyncio.to_thread): a busy database (up to its
    30 s timeout) never stalls the event loop and both tabs, and no sqlite connection is shared between threads."""
    db = StateDB(base)
    try:
        return getattr(db, method)(*args)
    finally:
        db.close()


async def _heartbeat(db, job, owner, lock):
    while True:
        await asyncio.sleep(60)
        try:
            if not await asyncio.to_thread(_state_write, db.path.parent, "heartbeat", job, owner):
                lock["lost"] = True
                log(f"{job}: the job lock was taken over by another Agent 2 process; nothing more is sent")
        except Exception as exc:                       # a busy database is retried at the next beat
            log(f"{job}: job lock heartbeat failed ({short_err(exc)})")


async def live(base, plans, profile=None, library=None, resubmit=None, approve=None, db=None, capacity=None):
    cfg, default_profile, selected = resolve_profile_cfg(base, load_config(base / "config.json"), profile)
    for field in ("composer_wait_sec", "generation_timeout_sec"):
        if not 0 < float(cfg[field]) < float("inf"):
            raise ValueError(f"Invalid {field}")
    library = library or ReferenceLibrary(base)
    summary = ", ".join(f"EP{extract_episode_number(path.stem):02d} ({len(items)})" for path, items, _, _ in plans)
    log(f"AGENT 2 {VERSION} — CHATGPT DUAL-TAB IMAGE GENERATOR (strict sequential order)")
    log(f"Episodes: {summary}")
    log(f"Profile: {selected.resolve()}")
    log(f"Folder 1 permanent reference library: {library.root}")
    pages = []
    cooldown = Cooldown()
    context_facts = capability_context(cfg)
    async with AsyncExitStack() as stack:
        context = None
        for path, items, refplans, ep in plans:
            folder = prepare(base, path, items)
            log(f"Folder 2 current episode images: {folder}")
            story = dict(story_md_name=path.name, story_topic=extract_story_topic_name(path))
            ep_no = extract_episode_number(path.stem)
            # V11.23: the episode job lock is held before its transactions are cleared, its outputs are audited or
            # anything is sent; a lock taken over as stale is reported and never authorizes a resend, and a process
            # whose lock was taken over stops before its next Send.
            job, owner, lock = f"EPISODE:{folder.resolve()}", uuid.uuid4().hex, {"lost": False}
            if db is not None and db.acquire_job(job, owner):
                log(f"{folder.name}: took over a stale job lock (no heartbeat for {JOB_LOCK_STALE_SEC} s); its "
                    "transactions still decide what may be sent, nothing is resent")
            beat = asyncio.create_task(_heartbeat(db, job, owner, lock)) if db is not None else None
            try:
                again = (resubmit or {}).get(ep_no, ())
                for key in await asyncio.to_thread(clear_transactions, folder, again):
                    log(f"{key}: --resubmit given; its unresolved earlier submission is cleared and one new "
                        "generation is allowed")
                # No early return before the input check: a fully populated folder is still audited.
                lib = episode_library(ep, library)
                statuses = await asyncio.to_thread(lib.statuses)
                approved = (approve or {}).get(ep_no, ())
                scan = await asyncio.to_thread(audit_outputs, folder, ep, refplans, items, statuses, deep=True,
                                               approve=approved)
                for n in sorted(approved):
                    log(f"IMG-{n:02d}: " + approval_line(n, scan.get(n), scan, ep_no))
                if all(a.done for a in scan.values()):
                    report_audit(folder, scan)
                    # Every image is saved and verified, so no submission of this episode is unresolved any more.
                    # Images made from an alternative validated anchor are recorded with the plan they were made from.
                    await asyncio.to_thread(settle_records, folder, ep, story, eligible_plans(ep, refplans, scan)[0],
                                            items, scan, statuses, {})
                    kept = sum(1 for a in scan.values() if a.state == "KEPT")
                    log(f"{folder.name}: all {len(items)} present and checked against the current inputs"
                        + (f" ({kept} kept unchanged with the differences reported above)" if kept else "") +
                        ", skipped")
                    continue
                if context is None:
                    from playwright.async_api import async_playwright
                    p = await stack.enter_async_context(async_playwright())
                    context = await connect(p, cfg, default_profile, bool(profile))
                    first = await context.new_page()
                    await first.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                    await asyncio.to_thread(input, "TAB-1: verify Brave profile and ChatGPT login, then press ENTER "
                                                   "here. ")
                    pages = [first, await context.new_page()]
                for i, page in enumerate(pages):
                    if page.is_closed():
                        pages[i] = await context.new_page()
                await asyncio.gather(*(page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                                       for page in pages))
                await pages[0].bring_to_front()
                log("TAB-1 and TAB-2 opened in the same Brave context.")

                def evidence(k, folder=folder):
                    # Attachment-capacity evidence after byte-verified ordered previews; never fatal for the request.
                    # F-21: written in a worker thread on its own connection (awaited before the episode ends).
                    def write():
                        try:
                            _state_write(db.path.parent, "record_capability", context_facts, k,
                                         f"{k} ordered attachments verified by preview bytes in {folder.name}")
                        except Exception as exc:
                            log(f"capacity evidence not recorded ({short_err(exc)})")
                    writes.append(asyncio.get_running_loop().run_in_executor(None, write))
                writes = []
                try:
                    await episode(context, cfg, folder, items, cooldown, pages, preloaded=True, scan=scan,
                                  plans=refplans, library=lib, ep=ep, story=story, resubmit=again, approve=approved,
                                  capacity=capacity, on_verified=evidence if db is not None else None,
                                  alive=lambda lock=lock: not lock["lost"])
                finally:
                    if writes:
                        await asyncio.gather(*writes, return_exceptions=True)
                log(f"Complete: {folder.name} ({len(items)} saved and checked)")
            finally:
                if beat is not None:
                    beat.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await beat
                if db is not None:
                    with suppress(Exception):
                        db.release_job(job, owner)


REGISTRY = None
install_registry(Registry(DEFAULT_REGISTRY))
EP_IMG_RE = re.compile(r"\s*0*([0-9]+)\s*:\s*(?:IMG[-_]?)?0*([0-9]+)\s*", re.I)


def parse_ep_img(item):
    """'40:19', '1000:IMG-19', '10000:7' -> (episode, image) or None. Any episode number (no fixed width)."""
    m = EP_IMG_RE.fullmatch(item)
    if not m or not m[1] or not m[2] or int(m[1]) < 1 or not 1 <= int(m[2]) <= 99:
        return None
    return int(m[1]), int(m[2])


def resolve_profile_cfg(base, cfg, profile=None):
    """cfg with brave_chatgpt_profile_dir resolved exactly as the live run uses it (a named profile included), so
    capacity evidence is recorded and looked up under one context."""
    cfg = dict(cfg)
    default_profile = (Path(base) / cfg["brave_chatgpt_profile_dir"]).resolve()
    selected = Path(base) / "brave_profiles" / profile if profile else default_profile
    if profile and (selected.is_symlink() or selected.is_junction()):
        raise ValueError("Named Brave profile must be a distinct directory")
    cfg["brave_chatgpt_profile_dir"] = str(selected.resolve())
    return cfg, default_profile, selected


def capability_context(cfg):
    """The context attachment-capacity evidence is valid for (Requirement 20)."""
    return {"browser": Path(str(cfg.get("brave_executable_path", "brave"))).name.casefold(),
            "profile": str(cfg.get("brave_chatgpt_profile_dir", "")), "account": str(cfg.get("chatgpt_account",
                                                                                              "unspecified")),
            "interface": urlsplit(str(cfg.get("chatgpt_url", HOME))).netloc or "chatgpt.com",
            "model": str(cfg.get("chatgpt_model", "unspecified")),
            "upload_method": "playwright file payloads (scoped input or file chooser), byte-verified previews",
            "verification_revision": CAPABILITY_REVISION}


def report_inventory(library, out=print):
    """Requirement 27 inventory: every registered phase view and design with its registered, approved, verified and
    enabled state, the files found for it, Phase 01's V11.22 aliases, and unregistered images in Folder 1 (never
    used)."""
    reg = library.registry
    every = library.all_statuses()
    out(f"\nFOLDER 1 - PERMANENT REFERENCE REGISTRY {reg.source} (schema {REGISTRY_SCHEMA_VERSION}, revision "
        f"{reg.revision}): {library.root}")
    problem = library.directory_problem()
    out("  Directory: " + (problem or "FOUND (read-only; never created, renamed or modified)"))
    claimed = set()
    for pid, p in reg.phases.items():
        active, problems = library.phase_state(pid, every)
        out(f"  PHASE {pid} identity {p['identity']}: registered, {'enabled' if p['enabled'] else 'not enabled'}, "
            f"{'ACTIVE' if active else 'NOT ACTIVE'}" + ("" if active or not p["enabled"] else
                                                           f" ({'; '.join(problems)})"))
        for view in GHOST_VIEWS:
            a = p["views"][view]
            s = every[a.asset_id]
            claimed.update(e for e, _ in library.candidates(a))
            approved = "approved" if library.approved_variants(a) else "no approved variant"
            out(f"    {a.asset_id:<9} {VIEW_TITLE[view]:<15} {a.file!r} aliases {a.aliases or '-'} | {approved} | "
                f"{s.state}: {s.describe() if s.ok else s.reason}")
    for d, a in reg.designs.items():
        s = every[a.asset_id]
        ok, problems = library.design_state(d, every)
        claimed.update(e for e, _ in library.candidates(a))
        approved = "approved" if library.approved_variants(a) else "no approved variant"
        out(f"  DESIGN {d:<3} rating {a.rating or '-':<4} {a.file!r} | {'enabled' if a.enabled else 'not enabled'}, "
            f"{approved} | {'USABLE' if ok else 'NOT USABLE'} | {s.state}: {s.describe() if s.ok else s.reason}")
    listing = library.listing(library.root)
    if listing is not None:
        loose = sorted(e for e in listing[0] if _stem_ext(e)[1] in REGISTRY_FORMATS and e not in claimed)
        if loose:
            out("  Unregistered images in Folder 1 (never uploaded): " + " | ".join(loose))
    return every


def report_library(library):
    """The dry run's Folder 1 report: the full registry inventory, then the plan keys of the default phase."""
    report_inventory(library)
    return library.statuses()


def _story_for(base, value):
    found = discover(base, value)
    if len(found) != 1:
        raise ValueError(f"{value!r} selects {len(found)} stories; name exactly one episode")
    return found[0]


def cmd_reserve(base, cfg, opt, library):
    """--reserve: reserve (or reuse) the ghost phase and thumbnail design before the writer writes the prompts, and
    print the machine-readable writer handoff (Requirement 13)."""
    db = StateDB(base)
    try:
        statuses = library.all_statuses()
        if opt.selector:
            handoffs = []
            for path in discover(base, opt.selector):
                _, _, ep = route_story(base, path, cfg, library, db, reserve_now=True, phase_request=opt.phase,
                                       design_request=opt.design, revise=opt.revise, exclude=opt.exclude_design,
                                       routing="legacy")
                if ep.selection_problem:
                    raise SelectionError(f"{path.name}: {ep.selection_problem}")
                handoffs.append(ep.handoff)
            # one story: its handoff object; several: one JSON array of handoffs
            print(json.dumps(handoffs[0] if len(handoffs) == 1 else handoffs, ensure_ascii=False, indent=2,
                             sort_keys=True))
            return
        if not opt.story_uid or not opt.episode or not opt.language:
            raise ValueError("--reserve without a story selector needs --story-uid, --episode and --language")
        identity = StoryIdentity(opt.story_uid, opt.artwork_uid or opt.story_uid, opt.revision, opt.language,
                                 "writer", opt.episode, "", "")
        for what, value in (("--story-uid", identity.story_uid), ("--artwork-uid", identity.artwork_uid),
                            ("--language", identity.language)):
            if not ID_RE.fullmatch(value):
                raise ValueError(f"{what} {value!r} is not a valid identifier ({ID_PATTERN})")
        if not re.fullmatch(r"[1-9][0-9]*", str(opt.episode)):
            raise ValueError("--episode must be a positive decimal number")
        handoff = reserve(db, library, identity, statuses, phase_request=opt.phase, design_request=opt.design,
                          excluded=opt.exclude_design, ghost_needed=not opt.no_ghost_phase, thumbnail_needed=True,
                          revise=opt.revise)
        print(json.dumps(handoff, ensure_ascii=False, indent=2, sort_keys=True))
    finally:
        db.close()


def cmd_approve_asset(base, opt, library):
    """--approve-asset ASSET_ID: the owner approves the exact content of one local file for one registry asset (for
    example a PNG export of an approved WEBP). The file is fully decoded first; only its SHA-256, format and size are
    recorded. Nothing is renamed, moved, converted or rewritten."""
    asset = library.registry.assets.get(opt.approve_asset)
    if asset is None:
        raise ValueError(f"--approve-asset {opt.approve_asset!r}: not a registry asset id (for example P01.G01 or "
                         f"DESIGN.A): {', '.join(library.registry.assets)}")
    found = [e for e, _ in library.candidates(asset)]
    if opt.asset_file:
        found = [e for e in found if e == opt.asset_file]
    if len(found) != 1:
        raise ValueError(f"--approve-asset {asset.asset_id}: {len(found)} candidate files "
                         f"({', '.join(found) or 'none'}); name exactly one with --asset-file")
    path = library.asset_dir(asset) / found[0]
    problem = unsafe_path_problem(path, library.asset_dir(asset))
    data = path.read_bytes()
    bad, head = ReferenceLibrary.integrity_problem(found[0], data)
    problem = problem or bad or decode_reference(data, head[0], head[1], head[2])
    if problem:
        raise ValueError(f"--approve-asset {asset.asset_id}: {found[0]} cannot be approved: {problem}")
    sha = hashlib.sha256(data).hexdigest()
    db = StateDB(base)
    try:
        db.approve_asset(asset.asset_id, sha, head[1], head[2], head[0],
                         f"owner --approve-asset {asset.asset_id} {found[0]} ({_now()})")
    finally:
        db.close()
    print(f"APPROVED {asset.asset_id}: {found[0]} {head[0]} {head[1]}x{head[2]} sha256 {sha}")


async def run_probe(base, count, profile=None):
    """--probe-capacity N: verify on the owner's Brave profile and ChatGPT account that one composer accepts N
    ordered attachments (byte-verified previews), record that evidence for this exact context, and send nothing."""
    cfg, default_profile, selected = resolve_profile_cfg(base, load_config(base / "config.json"), profile)
    context_facts = capability_context(cfg)
    db = StateDB(base)
    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            context = await connect(p, cfg, default_profile, bool(profile))
            page = await context.new_page()
            await page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
            await asyncio.to_thread(input, "TAB-1: verify Brave profile and ChatGPT login, then press ENTER here. ")
            slot = Slot(page, 1, cfg, asyncio.Lock(), Cooldown())
            slot.preloaded = True
            await slot.probe(count, lambda k: db.record_capability(
                context_facts, k, f"--probe-capacity {k}: {k} probe images attached in order, previews verified by "
                                  "their bytes, composer cleared, nothing sent"))
            with suppress(Exception):
                await page.close()
        print(f"ATTACHMENT CAPACITY {count} VERIFIED for {canonical_json(context_facts).decode('utf-8')}")
    finally:
        db.close()


def cmd_manifest(base, cfg, opt, library):
    """--intent-template / --build-manifest / --approve-manifest for one story (Requirements 14 and 29)."""
    path = _story_for(base, opt.intent_template or opt.build_manifest or opt.approve_manifest)
    db = StateDB(base, readonly=bool(opt.intent_template))
    try:
        # The manifest commands never reserve: the intent binds the reservation the prompts were written for.
        items, plans, ep = route_story(base, path, cfg, library, db, routing="legacy")
        if ep.selection_problem:
            raise SelectionError(f"{path.name}: {ep.selection_problem}")
        if ep.handoff is None or ep.handoff.get("status") != "ACTIVE":
            raise SelectionError(f"{path.name}: no ACTIVE reservation yet; run --reserve first (the intent binds the "
                                 "reservation the prompts were written for)")
        geometries = {n: p.geometry for n, p in plans.items()}
        if opt.intent_template:
            print(json.dumps(intent_template(path, ep.raw, items, ep.identity, ep.handoff, geometries),
                             ensure_ascii=False, indent=2))
            return
        intent_path, manifest_path = story_sidecars(path)
        capacity = attachment_capacity(cfg, db, capability_context(resolve_profile_cfg(base, cfg, opt.profile)[0]))[0]
        manifest, blocks = build_manifest(intent_path.read_bytes(), ep.raw, items, ep.handoff, ep.library,
                                          ep.library.usable_statuses(), capacity, geometries)
        data = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if opt.build_manifest:
            if manifest_path.exists() and manifest_path.read_bytes() != data:
                # F-19: an existing (possibly approved) manifest is kept as a timestamped copy before it is replaced.
                old = manifest_path.read_bytes()
                keep = manifest_path.with_name(f"{manifest_path.name}.{time.strftime('%Y%m%d-%H%M%S')}."
                                               f"{hashlib.sha256(old).hexdigest()[:8]}.bak")
                atomic(keep, old)
                print(f"KEPT the previous manifest as {keep.name}")
            atomic(manifest_path, data)
            print(f"WROTE {manifest_path} sha256 {hashlib.sha256(data).hexdigest()}" +
                  (f"; BLOCK_FOR_REVIEW images: {', '.join(f'IMG-{n:02d}' for n in sorted(blocks))}" if blocks else ""))
            return
        current = manifest_path.read_bytes()
        if canonical_json(strict_json_loads(current, manifest_path.name)) != canonical_json(manifest):
            raise ManifestError(f"{manifest_path.name} differs from Agent 2's own derivation; rebuild it with "
                                "--build-manifest and review the dry run before approving")
        if blocks:
            raise ManifestError("the manifest still blocks " + ", ".join(f"IMG-{n:02d}" for n in sorted(blocks)) +
                                "; it cannot be approved")
        db.approve_manifest(ep.identity.story_uid, ep.identity.revision, hashlib.sha256(current).hexdigest(),
                            manifest["md_sha256"], manifest["metadata_sha256"])
        print(f"APPROVED MANIFEST {manifest_path.name} sha256 {hashlib.sha256(current).hexdigest()} for "
              f"{ep.identity.story_uid} revision {ep.identity.revision}")
    finally:
        db.close()


def main():
    setup_console()
    parser = argparse.ArgumentParser(description="WO GALI Agent 2 " + VERSION, allow_abbrev=False)
    parser.add_argument("selector", nargs="?", help="43 | 41-45 | 41,43,45")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--routing-json", action="store_true",
                        help="with --dry-run: also print one routing JSON record per image")
    parser.add_argument("--profile", metavar="NAME",
                        help="use ./brave_profiles/NAME on its own CDP port (default: config.json profile)")
    parser.add_argument("--resubmit", metavar="EP:IMG", action="append", default=[],
                        help="allow ONE new generation for an image whose earlier submission is unresolved, "
                             "e.g. 40:19 (repeatable). Without it such an image is never sent again.")
    parser.add_argument("--approve", metavar="EP:IMG", action="append", default=[],
                        help="approve an existing image as it is, e.g. 40:1 (repeatable): a kept image that differs "
                             "from the current requirement (such as its geometry) then counts as owner-approved and "
                             "may guide later images. The image itself is never changed; only its record is.")
    group = parser.add_argument_group("V11.23 selection, reservation and registry")
    group.add_argument("--reserve", action="store_true",
                       help="reserve the ghost phase and thumbnail design (before the prompts are written) and print "
                            "the writer handoff JSON; with a selector for existing stories, else with --story-uid")
    group.add_argument("--phase", metavar="PNN", help="OWNER ghost phase for --reserve, e.g. P03")
    group.add_argument("--design", metavar="ID", help="OWNER thumbnail design for --reserve, e.g. H")
    group.add_argument("--exclude-design", metavar="ID", action="append", default=[],
                       help="a design the story prohibits (repeatable)")
    group.add_argument("--no-ghost-phase", action="store_true", help="--reserve: the story has no canonical ghost")
    group.add_argument("--revise", action="store_true",
                       help="--reserve: explicitly supersede the story's existing reservation")
    group.add_argument("--story-uid", metavar="UID")
    group.add_argument("--artwork-uid", metavar="UID", help="shared by the Hindi and English versions of one story")
    group.add_argument("--episode", metavar="N")
    group.add_argument("--language", metavar="CODE")
    group.add_argument("--revision", metavar="N", type=int, default=1)
    group.add_argument("--approve-asset", metavar="ASSET_ID",
                       help="approve the exact content of one local Folder 1 file for a registry asset (P01.G01, "
                            "DESIGN.A, ...)")
    group.add_argument("--asset-file", metavar="NAME", help="with --approve-asset: the exact file to approve")
    group.add_argument("--inventory", action="store_true", help="print the registry inventory and stop")
    group.add_argument("--probe-capacity", metavar="N", type=int,
                       help="live: verify that one ChatGPT composer accepts N ordered attachments (byte-verified "
                            "previews) on this profile and account, record the evidence, send nothing")
    group.add_argument("--intent-template", metavar="EP", help="print the writer intent skeleton of one story")
    group.add_argument("--build-manifest", metavar="EP", help="derive STORY_..routing.json from its intent file")
    group.add_argument("--approve-manifest", metavar="EP", help="approve the derived routing manifest of one story")
    opt = parser.parse_args()
    resubmit: Dict[int, set] = {}
    approve: Dict[int, set] = {}
    for flag, items_, target in (("--resubmit", opt.resubmit, resubmit), ("--approve", opt.approve, approve)):
        for item in items_:
            pair = parse_ep_img(item)
            if pair is None:
                parser.error(f"{flag} {item!r}: use EPISODE:IMAGE, for example 40:19 or 1000:19")
            target.setdefault(pair[0], set()).add(pair[1])
    both = sorted(f"{e}:{n}" for e in resubmit for n in resubmit[e] & approve.get(e, set()))
    if both:
        parser.error(f"--resubmit and --approve name the same image ({', '.join(both)}); choose one")
    if opt.profile is not None and (not PROFILE_NAME_RE.fullmatch(opt.profile) or opt.profile.endswith(".") or os.path.isreserved(opt.profile)):
        parser.error("--profile NAME: letters, digits, '_', '.', '-' only (no paths)")
    if opt.routing_json and not opt.dry_run:
        parser.error("--routing-json is a dry-run report; the live run stores the same records in "
                     + ROUTING_STATE_FILE)
    commands = [opt.reserve, bool(opt.approve_asset), opt.inventory, bool(opt.intent_template),
                bool(opt.build_manifest), bool(opt.approve_manifest), opt.probe_capacity is not None]
    if sum(commands) > 1 or (any(commands) and opt.dry_run):
        parser.error("--reserve, --approve-asset, --inventory, --intent-template, --build-manifest, "
                     "--approve-manifest and --probe-capacity are separate commands (and never part of --dry-run)")
    if opt.probe_capacity is not None and not 1 <= opt.probe_capacity <= 8:
        parser.error("--probe-capacity N: N from 1 to 8")
    if opt.revision < 1:
        parser.error("--revision N: a positive story revision")
    if not any(commands) and not opt.selector:
        parser.error("a story selector is required (43 | 41-45 | 41,43,45)")
    base = Path(__file__).resolve().parent
    cfg = load_config(base / "config.json")
    install_registry(load_registry(base))
    validate_reference_config(cfg)
    library = ReferenceLibrary(base)
    if opt.inventory:
        report_inventory(library)
        return
    if opt.probe_capacity is not None:
        asyncio.run(run_probe(base, opt.probe_capacity, opt.profile))
        return
    if opt.approve_asset:
        cmd_approve_asset(base, opt, library)
        return
    if opt.reserve:
        cmd_reserve(base, cfg, opt, library)
        return
    if opt.intent_template or opt.build_manifest or opt.approve_manifest:
        cmd_manifest(base, cfg, opt, library)
        return
    plans, problems = [], []
    found = discover(base, opt.selector)
    selected = {extract_episode_number(path.stem) for path in found}
    for flag, target in (("--resubmit", resubmit), ("--approve", approve)):
        for ep_no in sorted(set(target) - selected):
            log(f"{flag} " + ", ".join(f"{ep_no}:{n}" for n in sorted(target[ep_no])) +
                f" ignored: EP {ep_no} is not in the selection {opt.selector}")
    if opt.dry_run:
        print(f"{VERSION} AUTOMATION ROOT: {base}" +
              ("" if base.name == "WO_GALI_AUTOMATION" else "  (note: folder is not named WO_GALI_AUTOMATION)"))
        report_library(library)
        db = StateDB(base, readonly=True)          # never created or written by the dry run
        history = db.history()
        capacity, why = attachment_capacity(cfg, db, capability_context(resolve_profile_cfg(base, cfg, opt.profile)[0]))
        print(f"  Attachment capacity: {why}")
        try:
            for path in found:
                print(f"\n{VERSION} {path}")
                parse(path, dry_run=True)
                items, refplans, ep = route_story(base, path, cfg, library, db, history=history, capacity=capacity)
                plans.append((path, items, refplans, ep))
                for n in (1, 2):
                    if n not in items:
                        print(f"  FINAL IMG-{n:02d} skipped or absent")
                        continue
                    composed = message(n, items[n], refplans[n])
                    print(f"  FINAL IMG-{n:02d} chars={len(composed)} "
                          f"first160={composed[:160]!r} last140={composed[-140:]!r}")
                problems += report_plans(base, path, items, refplans, ep, ep.library.statuses(), opt.routing_json,
                                         resubmit.get(extract_episode_number(path.stem), ()),
                                         approve.get(extract_episode_number(path.stem), ()))
        finally:
            db.close()
        total = sum(len(p) for _, p, _, _ in plans)
        refs = sum(len(rp[n].refs) for _, _, rp, _ in plans for n in rp)
        if problems:
            print("\nDRY RUN FOUND REFERENCE PROBLEMS (a live run stops before browser startup):")
            for problem in problems:
                print("  " + problem)
            raise ValueError(f"{len(problems)} reference problem(s) in {len(plans)} stories; nothing was changed")
        print(f"DRY RUN OK: {len(plans)} stories, {total} prompts, {refs} planned reference attachments, "
              "strict sequential order")
        return
    db = StateDB(base)
    try:
        capacity, why = attachment_capacity(cfg, db, capability_context(resolve_profile_cfg(base, cfg, opt.profile)[0]))
        log(f"Attachment capacity: {why}")
        for path in found:
            # The ghost phase and thumbnail design are reserved atomically before the first image of the story.
            items, refplans, ep = route_story(base, path, cfg, library, db, reserve_now=True, capacity=capacity)
            plans.append((path, items, refplans, ep))
        preflight(base, plans, library, resubmit, approve)
        prevent_windows_sleep(True)
        try:
            asyncio.run(live(base, plans, opt.profile, library, resubmit, approve, db=db, capacity=capacity))
        finally:
            prevent_windows_sleep(False)
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        sys.exit(f"STOPPED: {type(exc).__name__}: {exc}")
