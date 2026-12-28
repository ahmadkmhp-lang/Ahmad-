"""WO GALI Agent 2 V11.17 | Python 3.13 | Brave CDP.
Run in the automation directory. Dry run uses the standard library only.
Live dependencies: Pillow and playwright. Existing Brave windows stay open.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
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
from typing import Dict, Optional, Tuple
from urllib.parse import urlsplit


VERSION = "V11.17"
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
REFERENCE = (
    "Match ONLY the exact character faces (main and supporting), hair, outfits, and 2D webtoon art style "
    "from the attached reference image(s). Do NOT copy the old pose or camera angle. "
    "Draw the exact new verbatim scene: "
)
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


def parse(path, *, dry_run=False):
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
        if dry_run:
            print(f"  IMG-{n:02} chars={len(prompt)} first60={prompt[:60]!r} last60={prompt[-60:]!r}")
    if 1 not in items:
        raise ValueError(f"{path.name}: missing IMG-01 master anchor")
    return items


def message(n, prompt):
    return (REFERENCE if n > 1 else "") + prompt + " " + RULE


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
 const fields=chips.map(e=>e.textContent||'').concat(
    deep('[title],[aria-label],[data-filename],[data-file-name],img',root)
     .filter(e=>!within(ed,e)&&!inUploadPopup(e)&&rendered(e))
     .map(e=>['title','aria-label','data-filename','data-file-name','alt'].map(k=>e.getAttribute(k)||'').join(' ')));
 const files=fields.join(' ').match(/IMG_(?:[0-9]{2,})_[\p{L}\p{N}\p{M}_]+\.png\b|IMG[-_]\d+\.png\b/giu)||[];
 const upload=window.__wgUpload;
 const identity=!!(a.uploadId&&upload?.token===a.uploadId&&upload.names?.length===1&&
   upload.names[0]===a.anchorName&&files.every(f=>f===a.anchorName));
 const preview=(thumbs.length===1?thumbs[0].complete&&thumbs[0].naturalWidth>0:chips.length===1)&&
    thumbs.length<=1&&chips.length<=1&&remove.length<=1;
 const attached=a.ref?preview&&!busy&&identity:empty;
 if(a.uploadId&&a.op!=='cleanup'&&/upload failed|failed to upload|could not upload|error uploading/i.test(alerts+' '+root.innerText))
   return fail('Reference upload failed');
 if(a.op!=='cleanup'&&a.uploadId&&a.ref&&upload?.token===a.uploadId&&upload.names&&!identity)
   return fail('Reference upload identity mismatch');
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
   if(!empty||busy)return fail('Composer not clear before upload');
   for(const el of deep('[data-wg-file],[data-wg-plus]')){
      el.removeAttribute('data-wg-file');el.removeAttribute('data-wg-plus');
   }
   const request={token:a.uploadId,names:null};
   window.__wgUpload=request;
   window.__wgWatchInput=(field,id)=>{
     if(!id||id!==request.token||window.__wgUpload!==request||!field.matches('input[type=file]')||
         !enabled(field)||field.hasAttribute('capture'))return false;
     const remember=()=>{
       if(window.__wgUpload===request&&!request.names)
         request.names=Array.from(field.files||[],f=>f.name);
     };
     field.addEventListener('input',remember,{capture:true,once:true});
     field.addEventListener('change',remember,{capture:true,once:true});
     return true;
   };
   const inputs=deep('input[type=file]').filter(e=>enabled(e)&&clean(e)&&!e.hasAttribute('capture')&&
     (!e.accept||/(?:^|,)\s*(?:image\/(?:\*|png)|\.png|\*\/\*)\s*(?:,|$)/i.test(e.accept)));
   const local=inputs.filter(e=>within(root,e));
   const marked=local.filter(e=>/upload|attach|composer|photos/i.test(e.id+' '+label(e)));
   const target=local.length===1?local[0]:marked.length===1?marked[0]:null;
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
        self.text = self.anchor_name = ""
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
                    uploadId=self.upload_id, anchorName=self.anchor_name, **kwargs)
        state = await asyncio.wait_for(page.evaluate(DOM, args), 12)
        self.assert_epoch(epoch)
        if self.page is not page:
            raise RuntimeError(f"{self.name}: bound page changed")
        cid = state.get("cid") or state.get("chat", "")
        owner = self.other_chat(cid)
        if owner:
            raise SameChat(f"{self.name} landed on {owner}'s conversation {cid}")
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

    async def upload(self, anchor):
        self.upload_id = uuid.uuid4().hex
        if not self.ref or anchor.name != self.anchor_name or not valid(anchor):
            raise ValueError("Missing or invalid master reference")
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
        state = await self.inspect("input")
        if state.get("input"):
            await page.locator('[data-wg-file=yes]').set_input_files(str(anchor), timeout=12000)
            return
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
            await chooser.set_files(str(anchor), timeout=10000)
        finally:
            with suppress(Exception):
                await dismiss_menu()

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

    async def send(self, anchor, epoch=None):
        if epoch is None:
            epoch = self.switches
        async with self.transaction(epoch, sending=True):
            self.anchor_name = anchor.name if self.ref else ""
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
            if self.ref:
                await self.upload(anchor)
                async with asyncio.timeout(90):
                    while True:
                        st = await self.inspect()
                        if st.get("background"):
                            await self.foreground(bound)
                        if st.get("attached") and not st.get("busy"):
                            break
                        await asyncio.sleep(0.25)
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
                                       f"anchor={self.anchor_name or '-'} verified={st.get('attached')} "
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

    async def generate(self, n, prompt, folder):
        if (n % 2 == 1) != (self.number == 1):
            raise RuntimeError(f"Wrong slot for IMG-{n:02}")
        epoch = self.switches
        self.text, self.ref = message(n, prompt), n > 1
        log(f"{self.name}: IMG-{n:02} generating")
        await self.send(output(folder, 1), epoch)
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


async def episode(context, cfg, folder, items, cooldown, pages, preloaded=False, scan=None):
    if len(pages) != 2 or pages[0] is pages[1] or any(p.context is not context for p in pages):
        raise RuntimeError("Two distinct Brave pages in the same profile are required")
    seen, pending = scan if scan is not None else await asyncio.to_thread(inventory, folder, items, report=True)
    if not pending:
        return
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
        waits = 0
        while True:
            epoch, observed = slot.switches, revision
            try:
                data = await slot.generate(n, items[n], folder)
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

    async def worker(slot, numbers, retry):
        for n in numbers:
            try:
                await produce(slot, n, retry)
            except (SameChat, ConversationTooLong, ViewerStuck, UncertainSend, SaveFailed):
                # A third chat or an unconfirmed resend would violate the episode contract.
                raise
            except Exception as exc:
                slot.resync = True
                reason = " ".join(str(exc).split()) or "Timed out waiting for the composer, upload or result"
                log(f"{slot.name}: IMG-{n:02} failed ({type(exc).__name__}) {reason}")

    async def complete(numbers):
        for retry in range(3):
            missing = [n for n in numbers if n in pending]
            if not missing:
                return
            if retry:
                log(f"Catch-up {retry}/2: " + ", ".join(f"IMG-{n:02}" for n in missing))
            workers = [asyncio.create_task(worker(slots[i], [n for n in missing if n % 2 == 1-i], retry))
                       for i in range(2)]
            try:
                await asyncio.gather(*workers)
            finally:
                for task in workers:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                pages[:] = [slot.page for slot in slots]
        missing = [n for n in numbers if n in pending]
        if missing:
            labels = ", ".join(f"IMG-{n:02}" for n in missing)
            raise RuntimeError(f"{folder.name}: still missing after 2 catch-up retries: {labels}")

    await complete([1])
    if not valid(output(folder, 1)):
        raise ValueError("Cannot continue without IMG-01")
    log(f"Master verified: {output(folder, 1).name}. TAB-1 odd / TAB-2 even.")
    await complete([n for n in items if n > 1])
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


async def live(base, plans, profile=None):
    cfg = load_config(base / "config.json")
    default_profile = (base / cfg["brave_chatgpt_profile_dir"]).resolve()
    selected = base / "brave_profiles" / profile if profile else default_profile
    if profile and (selected.is_symlink() or selected.is_junction()):
        raise ValueError("Named Brave profile must be a distinct directory")
    cfg["brave_chatgpt_profile_dir"] = str(selected.resolve())
    for field in ("composer_wait_sec", "generation_timeout_sec"):
        if not 0 < float(cfg[field]) < float("inf"):
            raise ValueError(f"Invalid {field}")
    summary = ", ".join(f"EP{extract_episode_number(path.stem):02d} ({len(items)})" for path, items in plans)
    log(f"AGENT 2 {VERSION} — CHATGPT DUAL-TAB IMAGE GENERATOR")
    log(f"Episodes: {summary}")
    log(f"Profile: {selected.resolve()}")
    pages = []
    cooldown = Cooldown()
    async with AsyncExitStack() as stack:
        context = None
        for path, items in plans:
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
            await episode(context, cfg, folder, items, cooldown, pages, preloaded=True, scan=scan)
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
    plans = []
    for path in discover(base, opt.selector):
        if opt.dry_run:
            print(f"\n{VERSION} {path}")
        items = parse(path, dry_run=opt.dry_run)
        plans.append((path, items))
        if opt.dry_run:
            for n in (1, 2):
                if n not in items:
                    print(f"  FINAL IMG-{n:02d} skipped or absent")
                    continue
                composed = message(n, items[n])
                print(f"  FINAL IMG-{n:02d} chars={len(composed)} "
                      f"first160={composed[:160]!r} last140={composed[-140:]!r}")
    if opt.dry_run:
        print(f"DRY RUN OK: {len(plans)} stories, {sum(len(p) for _, p in plans)} prompts")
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
