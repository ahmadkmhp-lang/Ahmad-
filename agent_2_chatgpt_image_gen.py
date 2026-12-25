"""WO GALI Agent 2 V11.16 | Python 3.13 | Brave CDP.
Run in the automation directory. Dry run uses the standard library only.
Live dependencies: Pillow and playwright. Existing Brave windows stay open.
"""
from __future__ import annotations

import argparse
import tempfile
from contextlib import suppress
import asyncio
import ctypes
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple


VERSION = "V11.16"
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
        if c and os.path.exists(c):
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
        if self.remaining() <= 0:
            return
        log(f"  ⏳ [{who}] Waiting for shared cooldown ({fmt_secs(self.remaining())} left)")
        last_note = time.monotonic()
        while self.remaining() > 0:
            await asyncio.sleep(min(15.0, max(0.5, self.remaining())))
            if self.remaining() > 0 and time.monotonic() - last_note >= 300:
                log(f"  ⏳ [{who}] Still cooling down — {fmt_secs(self.remaining())} left")
                last_note = time.monotonic()


_UI_WORDS_RE = re.compile(r"^(?:(?:edit message|edit|copy|share|you said:?|chatgpt said:?)\s*)+", re.I)


def snippet(text: str, limit: int = 160) -> str:
    """Last part of a reply for the log, without leading button labels such as 'Edit'/'Copy'."""
    s = _UI_WORDS_RE.sub("", (text or "").strip())
    return s if len(s) <= limit else "…" + s[-limit:]


def cdp_endpoint_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as resp:
            return resp.status == 200
    except Exception:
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
    starts = re.findall(r"^[ \t]*[-*][ \t]+\*\*(?:IMG-|REUSE\b)", body, re.M | re.I)
    if len(starts) != len(rows):
        raise ValueError(f"{path.name}: malformed Section B image heading")
    items = {}
    last = 0
    for i, m in enumerate(rows):
        block = body[m.end():rows[i + 1].start() if i + 1 < len(rows) else len(body)]
        header = m[1] + " " + block.partition("`")[0].split("\n")[0]
        if not m[2]:
            if not REUSE.search(header):
                raise ValueError(f"{path.name}: malformed reuse header {header}")
            if dry_run:
                print("  SKIP", m[1])
            continue
        n = int(m[2])
        if n <= last:
            raise ValueError(f"{path.name}: duplicate or out-of-order IMG-{n:02}")
        last = n
        if REUSE.search(m[1]) or REUSE.search(block.partition("`")[0]):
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


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_bytes(data)
        for i in range(8):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if i == 7:
                    raise
                time.sleep(0.2 * (i + 1))
    finally:
        tmp.unlink(missing_ok=True)


def decode(data):
    """Validate only. Never transform or re-save the downloaded file."""
    from PIL import Image, ImageOps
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
        w, h = ImageOps.exif_transpose(im).size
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
    folder.mkdir(exist_ok=True)
    state = dict(story_md_path=str(path.resolve()), story_md_name=path.name,
                 story_topic=extract_story_topic_name(path), story_slug=slug, legacy_slug=legacy,
                 images_folder=str(folder.resolve()), videos_folder=str(base / "ALL STORY VID"))
    atomic(base / STATE_FILE, json.dumps(state, ensure_ascii=False, indent=2).encode())
    return folder


# All state used to authorize a click is recomputed in that same JS task.
DOM = r"""function inspectComposer(a) {
 const all=(s,r=document)=>Array.from(r.querySelectorAll(s));
 const shown=e=>!!e && e.getClientRects().length && getComputedStyle(e).visibility!=='hidden'
     && !e.closest('[hidden],[aria-hidden=true]') && e.getBoundingClientRect().width>1;
 const visible=(s,r)=>all(s,r).filter(shown);
 const label=e=>['aria-label','title','data-testid','data-test-id'].map(k=>e.getAttribute(k)||'')
     .concat(e.innerText||'').join(' ').trim().toLowerCase();
 const buttons='button,[role=button],a[download]';
 const enabled=e=>e && !e.matches(':disabled,[aria-disabled=true]') && !e.closest('[inert]');
 const clean=e=>!e.closest('aside,nav,[role=navigation],[role=dialog],[data-testid*=sidebar]');
 const main=document.querySelector('main')||document;
 const units=s=>{const es=all(s,main).filter(e=>clean(e)&&shown(e));return es.filter(e=>!es.some(p=>p!==e&&p.contains(e)))};
 const userSelector='[data-turn=user],[data-message-author-role=user],[data-user-message-bubble=true],[data-content-search-unit-key$=":user"],[data-chatgpt-search-unit-key$=":user"]';
 const users=units(userSelector);
 const answers=units('[data-turn=assistant],[data-turn=tool],[data-message-author-role=assistant],[data-message-author-role=tool],[data-markdown-text-style="assistant-message"],[data-content-search-unit-key$=":assistant"],[data-chatgpt-search-unit-key$=":assistant"]');
 const fail=error=>({error});
 const urlFail=reason=>fail(`${reason}: ${location.href} (expected cid=${a.id})`);
 if(location.origin!=='https://chatgpt.com') return urlFail('Unexpected origin');
 const cid=location.pathname.match(/^\/c\/([a-z0-9-]+)/i)?.[1]||'';
 if(a.op==='sync')
   return {cid,users:users.length,href:location.href};
 if(a.after){
   // Turn 1 may replace ChatGPT's temporary redirect UUID with the server UUID.
   // Later turns stay locked to the established conversation.
   if(!cid||(a.count>1&&a.id&&cid!==a.id))return {waiting:true,users:users.length,chat:cid,href:location.href};
 }else if(a.id ? cid!==a.id : location.pathname!=='/'){
   return urlFail('Unexpected conversation URL');
 }
 if(users.length>a.count || (!a.after && (a.id ? users.length<1 : users.length!==a.count)))
     return fail(`Unexpected user turn count (users=${users.length}, expected=${a.count}, path=${location.pathname}, cid=${cid||'-'}, first=${users[0]?users[0].tagName+'['+(users[0].getAttribute('data-testid')||users[0].getAttribute('data-turn')||users[0].getAttribute('data-message-author-role')||'')+']':'-'})`);
 if(!a.after && !users.length && (answers.length || visible('[data-testid^=conversation-turn-]',main).length))
     return fail('Stale chat history');
 const progress='[aria-busy=true],[role=progressbar],progress,[data-state=uploading],[data-state=loading],[data-is-streaming=true],[data-testid*=loading i],[aria-label*=uploading i],[class*=animate-spin],[class*=animate-pulse],[class*=shimmer]';
 const stop=visible(buttons).some(b=>clean(b)&&/stop-button|stop generating|stop streaming|stop response|^stop$|रोकें/.test(label(b)));
 const modalSelector='[role=dialog],[role=alertdialog],dialog[open],[aria-modal=true]';
 const dialogs=visible(modalSelector);
 const dialogText=dialogs.map(e=>e.innerText).join('\n');
 const alerts=visible('[role=alert],[data-sonner-toast],[data-testid*=toast]')
    .filter(e=>!e.closest(modalSelector)&&!e.querySelector(modalSelector))
    .map(e=>e.innerText).join('\n');
 const waiting={notice:alerts,dialogText};
 if(a.after){
   const excludedResult=userSelector+',button[aria-label*=avatar i],aside,nav,[role=navigation],'+
       '[data-testid*=sidebar i],form,[role=form],[contenteditable=true],#prompt-textarea,'+
       '#composer,[data-testid*=composer i],[id^=composer-],[class~="composer"]';
   const large=im=>im.naturalWidth>=256||/generated image/i.test(im.alt);
   const ready=im=>im.complete&&Math.min(im.naturalWidth,im.naturalHeight)>=256;
   const clearImage=(im,root)=>{
     for(let e=im;e&&e!==root;e=e.parentElement){
       const css=getComputedStyle(e);
       if(/blur\((?!0px)/.test(css.filter)||Number(css.opacity)<0.95||e.matches(progress))return false;
     }
     return true;
   };
   // Only explicit image Download actions. Never infer an action from screen position.
   const controlSelector='button,[role=button],a[download],a[aria-label],a[title]';
   const refText=(b,k)=>(b.getAttribute(k)||'').split(/\s+/).filter(Boolean)
       .map(id=>((b.getRootNode().getElementById?.(id))||document.getElementById(id))?.textContent||'').join(' ');
   // An <a download> also counts when it points at the result image, a blob or oaiusercontent.
   const fileLink=(b,im)=>{
     if(b.tagName!=='A'||!b.hasAttribute('download'))return false;
     const href=String(b.href||'');
     return /^blob:/i.test(href)||/oaiusercontent\./i.test(href)||(!!im&&!!href&&href===(im.currentSrc||im.src));
   };
   const downloads=(r,im)=>visible(controlSelector,r).filter(b=>{
     const info=[label(b),b.id,b.getAttribute('data-tooltip'),b.getAttribute('data-action'),
       b.getAttribute('data-tooltip-content'),b.getAttribute('aria-description'),
       refText(b,'aria-labelledby'),refText(b,'aria-describedby'),
       b.tagName==='A'?b.getAttribute('download')||'':'']
       .concat(all('svg title,svg[aria-label],use',b).map(e=>e.textContent||e.getAttribute('aria-label')||e.getAttribute('href')))
       .join(' ').toLowerCase();
     return enabled(b)&&(/(?:^|[^a-z])(?:download|save image|save to device|save photo)(?:$|[^a-z])|डाउनलोड/.test(info)||fileLink(b,im))&&
       !/download[-_ ]all|download[-_ ]app|save to library|save reference|share|copy|preview|thumbnail|low[-_ ]res|edit|comment|shop/.test(info)
       && !b.closest(excludedResult);
   });
   // Compact list of visible control labels for the "no Download button" error.
   const labelsIn=roots=>{
     const names=[];
     for(const r of roots)for(const b of visible(controlSelector,r)){
       const name=String(b.getAttribute('aria-label')||refText(b,'aria-labelledby')||b.getAttribute('title')||b.innerText||
           b.getAttribute('data-testid')||b.getAttribute('download')||'').replace(/\s+/g,' ').trim().slice(0,28);
       const entry=(b.tagName==='A'?'a:':'')+(name||'?');
       if(!names.includes(entry))names.push(entry);
     }
     return names.slice(0,14).join(' | ')+(names.length>14?' | +'+(names.length-14)+' more':'');
   };
   const mark=b=>{
     for(const old of all('[data-wg-download]'))old.removeAttribute('data-wg-download');
     b.setAttribute('data-wg-download','active');
     return {button:true};
   };
   // A modal can hide, detach, or make the original chat inert. Require the same
   // conversation and a newly visible viewer opened from the verified result.
   if(a.op==='viewer'){
     const session=window.__wgViewer;
     if(!session||session.key!==a.key||session.cid!==cid||session.turn!==a.count)
       return fail('Image viewer is not bound to this result');
     const seen=new Set();
     // Carousel/filmstrip thumbnails can also pass `large` via naturalWidth.
     // Only the dominant rendered full-size image is the downloadable result.
     // 9:16 results in the compact viewer can be narrower than 220px. Thumbnails stay excluded.
     const fullSize=im=>{
       const box=im.getBoundingClientRect();
       return Math.max(box.width,box.height)>=220&&Math.min(box.width,box.height)>=110&&ready(im)&&!session.previous.has(im);
     };
     const overlaySelector=modalSelector+',[data-testid*=lightbox i],[data-testid*=image-viewer i],'+
         '[class*=lightbox i],[class*=image-viewer i],[data-radix-portal],[popover]';
     const isOverlay=r=>{
       if(r.matches(overlaySelector))return true;
       const box=r.getBoundingClientRect();
       return getComputedStyle(r).position==='fixed'&&box.width>=innerWidth*0.55&&box.height>=innerHeight*0.55;
     };
     // Only the image itself must be clear. A shimmer elsewhere in the viewer does not block it.
     const hostOf=im=>{
       for(let r=im.parentElement;r&&r!==document.body&&!r.matches('main');r=r.parentElement)
         if(isOverlay(r)&&clearImage(im,r))return r;
       return null;
     };
     for(const im of visible('img').filter(fullSize)){
       for(let r=im.parentElement;r&&r!==document.body&&!r.matches('main');r=r.parentElement){
         if(!isOverlay(r)||!clearImage(im,r))continue;
         const controls=downloads(r,im);
         if(!controls.length)continue;
         // A blurred or faded backdrop copy of the image is never a second result.
         if(visible('img',r).filter(x=>fullSize(x)&&clearImage(x,r)).length!==1||controls.length!==1)
           return fail('Ambiguous image viewer or Download action');
         seen.add(controls[0]);
         break;
       }
     }
     if(seen.size>1)return fail('Multiple image viewers');
     if(seen.size===1)return mark(Array.from(seen)[0]);
     // The Download action can sit in a separate viewer toolbar (another portal or overlay).
     // Accept it only while exactly one full-size result is visible inside a viewer, and
     // only controls that appeared after the viewer opened.
     const found=Array.from(new Set(visible(overlaySelector).concat(
         Array.from(document.body.children).filter(e=>shown(e)&&isOverlay(e))))).filter(r=>!r.contains(main));
     const roots=found.filter(r=>!found.some(o=>o!==r&&o.contains(r)));
     const big=visible('img').filter(x=>fullSize(x)&&clearImage(x,document.body));
     if(big.length===1&&hostOf(big[0])){
       const controls=Array.from(new Set(roots.flatMap(r=>downloads(r,big[0]))))
           .filter(b=>!(session.controls&&session.controls.has(b)));
       if(controls.length>1)return fail('Ambiguous image viewer or Download action');
       if(controls.length===1)return mark(controls[0]);
     }
     return Object.assign({viewerLabels:labelsIn(roots)},waiting);
   }
   const user=users.at(-1);
   const replies=user?answers.filter(e=>user.compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING):[];
   // Finished image cards can replace the assistant node entirely.
   const afterUser=e=>user && (user.compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING)
      && clean(e) && !e.closest(excludedResult);
   const images=user && main!==document ? visible('img',main).filter(im=>large(im)&&afterUser(im)) : [];
   const status={users:users.length,replies:replies.length,images:images.length,stop,chat:cid,
                 matched:false,notice:alerts,dialogText};
   status.cid=cid;
   if(!user||users.length>a.count)return status;
   const compact=s=>String(s||'').replace(/[\u200b\ufeff]/g,'').replace(/\s+/gu,' ').trim();
   const expected=compact(a.text);
   const head=Array.from(expected).slice(0,100).join('');
   const core=Array.from(expected).slice(180,280).join('');
   const tail=Array.from(expected).slice(-60).join('');
   let starts=false;
   const matches=text=>{
     const s=compact(text);
     if(s.includes(expected))return true;
     const first=s.indexOf(head);
     const coreAt=core?s.indexOf(core):-1;
     const tailAt=tail?s.indexOf(tail):-1;
     if(first<0&&coreAt<0&&tailAt<0)return false;
     starts=true;
     const end=s.lastIndexOf(tail);
     return (first>=0&&end>=first+head.length)||(coreAt>=0&&end>=coreAt+core.length);
   };
   const bubbles=[user].concat(all('[data-user-message-bubble],.whitespace-pre-wrap',user));
   const matched=bubbles.some(e=>{
     const copy=e.cloneNode(true);
     for(const el of all('button,[role=button],svg,script,style',copy))el.remove();
     for(const br of all('br',copy))br.replaceWith(' ');
     return matches(copy.textContent)||matches(e.textContent)||matches(e.innerText);
   });
   if(!matched){
     // A background/hydration click can be lost. Retry expansion every 3 seconds.
     const now=Date.now(), last=Number(user.dataset?.wgExpandAt||0);
     if(a.op==='state'&&(!last||now-last>=3000)){
       const more=visible('button,[role=button]',user).find(b=>
         enabled(b)&&/^show more\b/i.test(compact(b.innerText||b.getAttribute('aria-label'))));
       if(more){
         user.setAttribute('data-wg-expand-at',String(now));
         more.click();
       }
     }
     // With a verified prompt anchor, a ready image can still authorize this
     // turn even if ChatGPT keeps the user bubble truncated in the DOM.
     if(!starts)return status;
   }
   status.matched=matched;
   status.notice=alerts+'\n'+replies.map(e=>e.innerText).join('\n');
   if(!cid||stop||replies.some(e=>e.matches(progress)||visible(progress,e).length||
       /creating image|generating image|image creation in progress/i.test(e.innerText)))return status;
   if(replies.some(e=>e.matches('[data-testid*=multigen i],[data-testid*=paragen i]')||
      visible('[data-testid*=multigen i],[data-testid*=paragen i]',e).length))
      return fail('Multiple variations offered');
   if(images.length>1)return fail('Multiple result images');
   if(!images.length)return status;
   const im=images[0];
   if(!ready(im)||!clearImage(im,main)||visible(progress,main).some(afterUser))return status;
   if(im.closest('[data-testid*=multigen i],[data-testid*=paragen i]'))
       return fail('Multiple variations offered');
   // Prefix-only matches reach here only for the expected turn with one ready result.
   status.matched=true;
   // A load event or a replacement element restarts the stability timer.
   if(!im.__wgResultId){
     im.__wgResultId=crypto.randomUUID();
     im.addEventListener('load',()=>{delete im.__wgResultId},{once:true});
   }
   const key=im.__wgResultId+'|'+im.naturalWidth+'x'+im.naturalHeight;
   if(a.op==='download'||a.op==='openViewer'){
     if(key!==a.key||dialogs.length)return fail('Image or page changed before Download');
     // The image card that holds this result's actions: walk up from the image inside main,
     // stopping before an ancestor that contains the user turn or a second large image.
     const cardOf=e=>{
       let card=null;
       for(let n=e.parentElement;n&&n!==main&&main.contains(n);n=n.parentElement){
         if(n.contains(user)||visible('img',n).filter(large).length>1)break;
         card=n;
         if(downloads(n,e).length)break;
       }
       return card||e.parentElement||main;
     };
     const owner=(replies.length&&im.closest('article, [data-testid^="conversation-turn-"], section'))||cardOf(im);
     const buttonsHere=downloads(owner,im).filter(b=>main.contains(b)&&afterUser(b));
     if(buttonsHere.length>1)return fail('Ambiguous Download buttons');
     if(buttonsHere.length===1)return mark(buttonsHere[0]);
     const ownerLabels=labelsIn([owner]);
     if(a.op==='download')return {button:false,ownerLabels};
     window.__wgViewer={cid,key,turn:a.count,previous:new Set(visible('img').filter(large)),
                        controls:new Set(visible(controlSelector))};
     return {viewer:true,ownerLabels};
   }
   for(const el of all('[data-wg-result=active]'))if(el!==im)el.removeAttribute('data-wg-result');
   im.setAttribute('data-wg-result','active');
   status.key=key;status.w=im.naturalWidth;status.h=im.naturalHeight;
   return status;
 }
 if(dialogs.length || visible('[data-testid=login-button],#challenge-form').length || stop) return waiting;
 // A CDP page is fixed for the whole send transaction. A reload must
 // invalidate the paste even if it restores identical draft text.
 if(a.pasteId && window.__wgPasteId!==a.pasteId)return fail('Composer document changed after paste');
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
 const scoped=(selector)=>deep(selector,root).filter(shown);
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
   if(a.before&&signature(b)!==a.before)
     return blue||(filled&&rect(b).width<=72)||b.matches('[data-variant=primary],[class*=primary i]');
   // A restored draft can start with an anonymous blue arrow already present.
   // Require a centered tip, broad shoulders and a narrow vertical stem.
   if(!blue)return false;
   const paths=all('svg path,svg polyline,svg line',b);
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
 const thumbs=scoped('img').filter(i=>i.width>=24&&i.height>=24);
 const remove=bs.filter(b=>/remove|discard|delete attachment|हटाएं/.test(label(b)));
 const chips=scoped('[data-testid="attachment"],[data-testid^="attachment-preview"],[data-testid="file-preview"],[data-file-id]').filter(e=>!e.matches(buttons));
 const busy=root.matches(progress)||scoped(progress).length;
 // Some builds clear the native input and expose only a nameless preview.
 // Detached choosers may expose no filename and Remove can be hover-only.
 const fields=chips.map(e=>e.textContent||'').concat(
   deep('[title],[aria-label],[data-filename],[data-file-name],img',root)
    .filter(e=>!ed.contains(e))
    .map(e=>['title','aria-label','data-filename','data-file-name','alt']
        .map(k=>e.getAttribute(k)||'').join(' ')));
 const files=fields.join(' ').match(/IMG_(?:[0-9]{2,})_[\p{L}\p{N}\p{M}_]+\.png\b|IMG[-_]\d+\.png\b/giu)||[];
 const empty=!remove.length&&!thumbs.length&&!chips.length;
 const nativeNames=window.__wgUploadNames||[];
 const names=files.concat(nativeNames);
 const identity=!names.length || names.every(f=>f===a.anchorName);
 const preview=(thumbs.length===1 && thumbs[0].complete && thumbs[0].naturalWidth>0) ||
     chips.length>=1;
 const attached=a.ref ? preview && !busy && identity : empty;
 const read=node=>{
   if(node.nodeType===3)return node.data;
   if(node.nodeName==='BR')return node.classList.contains('ProseMirror-trailingBreak')||node.parentNode.childNodes.length===1?'':'\n';
   let s='',prev=false;
   for(const child of node.childNodes){
     const block=/^(P|DIV|LI)$/.test(child.nodeName);
     if(child.previousSibling&&(block||prev))s+='\n';
     s+=read(child); prev=block;
   }
   return s;
 };
 // Read every representation, not just the node that originally received focus.
 const normalize=s=>String(s||'').replace(/[\u200b\u200c\u200d\ufeff]/g,'').replace(/\u00a0/g,' ').replace(/\r\n?/g,'\n');
 const cleanLines=s=>normalize(s).replace(/\n+$/,'');
 const expected=cleanLines(a.text);
 const tail=normalize(a.tail);
 const matches=s=>s.length>=0.99*expected.length&&s.includes(tail)&&s===expected;
 const tag=e=>e.tagName+'#'+(e.id||'(no id)');
 const area=ed.tagName==='TEXTAREA';
 const pool=new Set([ed].concat(deep(holders,root)));
 if(focus&&within(root,focus)&&(focus.isContentEditable||focus.matches(holders)))pool.add(focus);
 const entries=[];
 const add=(e,kind,raw,usable=true)=>{
   const value=cleanLines(raw);
   entries.push({e,kind,value,usable,match:usable&&matches(value)});
 };
 for(const e of pool){
   const live=rendered(e)&&!e.closest('button,[role=button],[data-message-author-role]');
   if(e.tagName==='TEXTAREA'){
     add(e,'value',e.value,live&&interactive(e));
   }else{
     add(e,'tree',read(e),live);
     add(e,'innerText',e.innerText,live);
     add(e,'textContent',e.textContent,live);
     if(e.editContext)add(e,'editContext',e.editContext.text,live);
   }
 }
 // Strip controls from the fallback, retaining the original draft's internal spacing.
 const omit='button,[role=button],svg,script,style,[role=menu],[role=toolbar],'+
     '[aria-hidden=true],[hidden],[data-file-id],[data-testid^=attachment],[data-testid=file-preview]';
 const labels=new Set(bs.concat(chips).map(e=>(e.innerText||'').trim()).filter(Boolean));
 const stripLabels=raw=>{
   const lines=normalize(raw).split('\n');
   while(lines.length&&(!lines[0]||labels.has(lines[0].trim())))lines.shift();
   while(lines.length&&(!lines.at(-1)||labels.has(lines.at(-1).trim())))lines.pop();
   return lines.join('\n');
 };
 const draftText=n=>{
   if(n.nodeType===3)return n.data;
   if(n.nodeType===1){
     if(n.matches(omit)||n.tagName==='TEXTAREA')return '';
     const css=getComputedStyle(n);
     if(css.display==='none'||css.visibility==='hidden'||Number(css.opacity)===0)return '';
     if(n.nodeName==='BR')return n.classList.contains('ProseMirror-trailingBreak')?'':'\n';
   }
   const container=n.shadowRoot||n;
   let text='',block=false;
   for(const child of container.childNodes){
     const part=draftText(child);
     if(!part)continue;
     const current=/^(P|DIV|LI)$/.test(child.nodeName);
     if(text&&(block||current)&&!text.endsWith('\n'))text+='\n';
     text+=part;block=current;
   }
   return text;
 };
 add(root,'root-tree',draftText(root));
 add(root,'root-innerText',stripLabels(root.innerText));
 const best=entries.filter(r=>r.usable).sort((x,y)=>Number(y.match)-Number(x.match)||y.value.length-x.value.length)[0];
 const value=best?.value||'';
 const exact=!!best?.match;
 const editorTag=(best?.e||ed).tagName, editorId=(best?.e||ed).id||'(no id)';
 const source=best?tag(best.e)+'/'+best.kind:'none';
 const sizes=entries.map(r=>tag(r.e)+'/'+r.kind+'='+r.value.length+(r.usable?'':'(hidden)')).join(', ');
 const editable=focus&&within(root,focus)&&interactive(focus)?focus:ed;
 const sends=bs.filter(explicit);
 const send=sends.length===1?sends[0]:
     (!sends.length&&exact&&value.trim()&&primary(rightmost)?rightmost:null);
 const ready=!!(enabled(send)&&attached&&!busy&&!/upload failed|failed to upload|could not upload|error uploading/i.test(alerts+' '+root.innerText));
 if(a.op==='input'){
   if(!empty||busy)return fail('Composer not clear before upload');
   for(const el of deep('[data-wg-file],[data-wg-plus]')){
      el.removeAttribute('data-wg-file');el.removeAttribute('data-wg-plus');
   }
   window.__wgUploadNames=[];
   if(window.__wgWatchFile)document.removeEventListener('change',window.__wgWatchFile,true);
   window.__wgWatchFile=event=>{
     const field=event.target;
     if(!field.matches('input[type=file]'))return;
     window.__wgUploadNames=Array.from(field.files||[],f=>f.name);
     document.removeEventListener('change',window.__wgWatchFile,true);
   };
   document.addEventListener('change',window.__wgWatchFile,true);
   const inputs=deep('input[type=file]').filter(e=>enabled(e)&&clean(e)&&!e.hasAttribute('capture')&&
     (!e.accept||/(?:^|,)\s*(?:image\/(?:\*|png)|\.png|\*\/\*)\s*(?:,|$)/i.test(e.accept)));
   const local=inputs.filter(e=>within(root,e));
   const marked=local.filter(e=>/upload|attach|composer|photos/i.test(e.id+' '+label(e)));
   const target=local.length===1?local[0]:marked.length===1?marked[0]:null;
   const useInput=e=>{e.setAttribute('data-wg-file','yes');return {input:true}};
   if(target){
     const tree=target.getRootNode?.();
     if(tree&&tree!==document)tree.addEventListener('change',window.__wgWatchFile,{capture:true,once:true});
     return useInput(target);
   }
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
   return {focused:!!(document.hasFocus()&&live&&within(root,live)&&interactive(live))};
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
   const good=live&&within(root,live)&&interactive(live);
   return {focused:!!good,source:good?tag(live):'none'};
 }
 if(a.op==='clearDraft'){
   // clear_draft() fallback. Scoped to the primary editor, never the page.
   ed.focus({preventScroll:true});
   if(area){
     const set=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set;
     set.call(ed,'');
     ed.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'deleteContentBackward'}));
     return {cleared:true};
   }
   const live=active();
   if(!live||!within(ed,live))return {cleared:false};
   document.execCommand('selectAll',false);
   document.execCommand('delete',false);
   return {cleared:true};
 }
 if(a.op==='paste'){
   const before=signature(rightmost);
   try{
     ed.focus();
     const actual=active();
     if(actual&&!within(root,actual))return {retryNative:true};
     if(area){
       const set=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set;
       set.call(ed,''); set.call(ed,a.text);
       ed.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertFromPaste',data:a.text}));
     }else{
       const select=()=>{const range=document.createRange();range.selectNodeContents(ed);
         const sel=getSelection();sel.removeAllRanges();sel.addRange(range)};
       select();document.execCommand('delete',false);select();
       const dt=new DataTransfer();dt.setData('text/plain',a.text);
       const event=new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true});
       if(ed.dispatchEvent(event)&&!document.execCommand('insertText',false,a.text))return {retryNative:true};
     }
   }catch(err){return {retryNative:true}}
   const pasteId=crypto.randomUUID();
   window.__wgPasteId=pasteId;
   const current=active()||ed;
   return {pasted:true,before,pasteId,editorTag:current.tagName,editorId:current.id||'(no id)'};
 }
 const safe=ready&&exact&&!alerts.match(/upload failed|failed to upload|too many requests|rate limit/i);
 if(a.op==='guard')return {allow:!!safe&&send===a.target};
 if(a.op==='send'&&safe){
   if(!a.pasteId||a.pasteId!==window.__wgPasteId)return fail('Missing or stale paste identity');
   if(sends.length===1){
     delete window.__wgPasteId;
     send.click();
     return {clicked:true};
   }
   // Playwright performs the pointer click on an unlabeled primary arrow.
   // Re-run the gate at click time in case the component changed during hover.
   send.setAttribute('data-wg-submit',a.pasteId);
   window.__wgClickResult=null;
   const guard=event=>{
     if(!event.composedPath().includes(send))return;
     window.removeEventListener('click',guard,true);
     let allow=false;
     try{
       const args=Object.assign({},a,{op:'guard',target:send});
       allow=window.__wgPasteId===a.pasteId&&inspectComposer(args).allow===true;
     }catch(err){allow=false}
     if(!allow){event.preventDefault();event.stopImmediatePropagation()}
     window.__wgClickResult=allow?a.pasteId:'blocked';
     delete window.__wgPasteId;
     send.removeAttribute('data-wg-submit');
   };
   window.addEventListener('click',guard,true);
   setTimeout(()=>window.removeEventListener('click',guard,true),10000);
   return {locatorSend:true};
 }
 // A draft is only text the user can edit in the primary editor. Placeholder and
 // aria-hidden nodes, and text in wrapper holders, never count.
 const typed=e=>{
   if(e.tagName==='TEXTAREA')return e.value;
   const copy=e.cloneNode(true);
   for(const n of all('[aria-hidden=true],.placeholder,[data-placeholder]',copy)){
     const hint=(n.getAttribute('data-placeholder')||'').trim(), text=(n.textContent||'').trim();
     if(n.matches('[aria-hidden=true],.placeholder')||!text||text===hint)n.remove();
   }
   return read(copy);
 };
 const draft=cleanLines(typed(ed));
 const hasDraft=!!draft.trim();
 const draftSource=tag(ed)+(area?'/value':'/tree');
 const draftPreview=draft.replace(/[\u0000-\u001f\u007f]/g,' ').replace(/\s+/g,' ').trim().slice(0,40);
 let removable=remove;
 if(a.op==='cleanup'){
   for(const el of deep('[data-wg-remove]'))el.removeAttribute('data-wg-remove');
   removable=deep(buttons,root).filter(b=>/remove|discard|delete attachment|हटाएं/i.test(describe(b)));
   for(const b of removable)b.setAttribute('data-wg-remove','yes');
 }
 return {editor:true,editorTag,editorId,empty,ready,exact,attached,busy,hasDraft,notice:alerts,dialogText,
         length:value.length,source,sizes,remove:removable.length,draftSource,draftPreview};
}"""


class ConversationTooLong(RuntimeError):
    """ChatGPT explicitly reported a conversation length limit."""


class Limited(Exception):
    """Explicit rate-limit response."""


class SameChat(RuntimeError):
    """This tab landed on the conversation the other tab owns."""


class AccountSwitched(RuntimeError):
    """The user switched ChatGPT ID while this tab was working."""


class Slot:
    def __init__(self, page, number, cfg, lock, cooldown, episode_cids=None):
        self.page = page
        self.name = f"TAB-{number}"
        self.cfg = cfg
        self.lock = lock
        self.cooldown = cooldown
        # Shared by both tabs of one episode: slot.name -> that tab's own chat id.
        self.episode_cids: Dict[str, str] = {} if episode_cids is None else episode_cids
        self.announced = ""
        self.switches = 0
        self.cid = ""
        self.count = 0
        self.anchor_name = ""
        self.text, self.tail, self.ref = "", "", False
        self.preloaded = False
        self.resync = False

    def other_chat(self, cid):
        """Name of the other tab when cid is its active chat, else ''."""
        return next((name for name, other in self.episode_cids.items()
                     if cid and name != self.name and other == cid), "")

    def announce(self):
        if self.cid and self.cid != self.announced:
            self.announced = self.cid
            log(f"{self.name}: own chat locked cid={self.cid}")

    async def inspect(self, op="state", after=False, **kwargs):
        args = dict(op=op, id=self.cid, count=self.count, after=after,
                    text=self.text, tail=self.tail, ref=self.ref, anchorName=self.anchor_name, **kwargs)
        state = await asyncio.wait_for(self.page.evaluate(DOM, args), 12)
        if state.get("error"):
            raise RuntimeError(state["error"])
        if after and state.get("cid") and (state.get("matched") is True or op == "sync"):
            owner = self.other_chat(state["cid"])
            if owner:
                raise SameChat(f"{self.name}: landed on {owner}'s chat cid={state['cid']}")
            self.cid = state["cid"]
            self.episode_cids[self.name] = self.cid
            if state.get("matched") is True and self.count == 1:
                self.announce()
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
        self.cid, self.count = "", 0
        self.episode_cids.pop(self.name, None)
        await self.page.goto(HOME, wait_until="domcontentloaded", timeout=60000)

    async def upload(self, anchor):
        if not valid(anchor):
            raise ValueError("Missing or invalid master reference")
        from playwright.async_api import TimeoutError as PlaywrightTimeout

        page = self.page
        option = page.get_by_text(re.compile(
            r"^\s*(?:add photos\s*(?:&|and)\s*files|upload from computer)", re.I
        )).filter(visible=True).first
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
            if await expanded.is_visible() or await option.is_visible() or await row.is_visible():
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
                            item = option if await option.is_visible() else row
                            if await item.is_visible() and not info.is_done():
                                await item.click(timeout=1800)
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
            await (await info.value).set_files(str(anchor), timeout=10000)
        finally:
            with suppress(Exception):
                await dismiss_menu()

    async def foreground(self, bound):
        if self.page is not bound or bound.is_closed():
            raise RuntimeError(f"{self.name}: bound tab changed or closed. Nothing sent.")
        await self.page.bring_to_front()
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
        for _ in range(20):
            state = await self.inspect("cleanup")
            if state.get("busy"):
                await asyncio.sleep(0.25)
                continue
            if state.get("remove"):
                controls = self.page.locator('[data-wg-remove=yes]')
                if await controls.count():
                    with suppress(Exception):
                        await controls.evaluate_all("(els) => els.forEach(el => el.click())")
                    await asyncio.sleep(0.25)
                    continue
            if state.get("hasDraft"):
                await self.clear_draft(bound)
                continue
            if state.get("editor") and state.get("empty"):
                return
            await asyncio.sleep(0.25)
        raise RuntimeError(f"{self.name}: composer did not clear")

    async def clean_start(self):
        await self.foreground(self.page)
        # Hydration can restore a saved draft after the first empty render.
        empty_samples = 0
        for _ in range(32):
            await asyncio.sleep(0.25)
            state = await self.inspect()
            if state.get("dialogText"):
                return
            if not state.get("editor") or state.get("busy"):
                empty_samples = 0
                continue
            if state.get("hasDraft"):
                await self.clear_draft(self.page)
                empty_samples = 0
                continue
            empty_samples += 1
            if empty_samples >= 6:
                return
        # Login may still be pending. send() rechecks the editor before upload.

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
        button = self.page.locator(f'[data-wg-submit="{token}"]')
        await button.click(timeout=5000)
        confirmed = await self.page.evaluate("id => window.__wgClickResult === id", token)
        if not confirmed:
            raise RuntimeError(f"{self.name}: primary click unconfirmed. Inspect the tab before resuming.")

    async def send(self, anchor):
        self.anchor_name = anchor.name if self.ref else ""
        # Never retry a click, including when its acknowledgement is lost.
        async with self.lock:
            recovering = self.resync
            await self.cooldown.wait(self.name)
            if self.page.is_closed():
                self.page = await self.page.context.new_page()
                self.preloaded = False
                if self.cid:
                    await self.page.goto(HOME + "c/" + self.cid, wait_until="domcontentloaded", timeout=60000)
                    self.resync = True
            bound = self.page
            if self.resync and (self.cid or self.count):
                # Only reconcile on the bound conversation, never on an empty loading page.
                await self.foreground(bound)
                if self.cid:
                    with suppress(Exception):
                        await bound.wait_for_load_state("domcontentloaded", timeout=5000)
                transient_until = 0.0
                for _ in range(40):
                    try:
                        current = await self.inspect("sync", after=True)
                        transient_until = 0.0
                    except SameChat as exc:
                        # Never compose in the other tab's chat. The fresh path below opens this tab's own chat.
                        log(f"{exc}. Opening its own chat.")
                        self.cid, self.count, self.resync, self.preloaded = "", 0, False, False
                        break
                    except Exception as exc:
                        err_msg = str(exc)
                        if "Execution context was destroyed" in err_msg or "navigation" in err_msg:
                            if not transient_until:
                                transient_until = time.monotonic() + 5
                            if time.monotonic() < transient_until:
                                await asyncio.sleep(0.25)
                                continue
                        raise
                    if current.get("cid"):
                        self.cid = current["cid"]
                        self.count = max(self.count, current.get("users", 0))
                        self.resync = False
                        break
                    href = (current.get("href") or "").split("?", 1)[0].rstrip("/")
                    if href == HOME.rstrip("/"):
                        self.cid, self.count, self.resync = "", 0, False
                        break
                    await asyncio.sleep(0.25)
                else:
                    raise RuntimeError(f"{self.name}: could not restore the episode conversation")
            owner = self.other_chat(self.cid)
            if owner:
                log(f"{self.name}: cid={self.cid} is {owner}'s chat. Opening its own chat.")
                self.cid, self.count, self.preloaded = "", 0, False
            if not self.cid and not self.count and not self.preloaded:
                await self.fresh()
                await self.clean_start()
            self.preloaded = False
            await self.foreground(bound)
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
            if recovering or not st["empty"] or st.get("hasDraft"):
                await self.clear_composer(bound)
                st = await self.inspect()
            if not st["empty"]:
                raise RuntimeError("Unexpected attachment before composing")
            if self.ref and st.get("hasDraft"):
                await self.clear_draft(bound)
            if self.ref:
                await self.upload(anchor)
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
                            f"source={st.get('source', '-')} candidates={st.get('sizes', '-')}")
                        break
                    misses = 0
                    if (attempt < 3 and time.monotonic() - start > 6 and
                            st.get("attached") and not st.get("busy") and not st.get("ready")):
                        log(f"{self.name}: text matched but Send is inactive. Retrying native input.")
                        break
                    stable = stable + 1 if st.get("ready") else 0
                    if stable >= 3:
                        await self.cooldown.wait(self.name)
                        await self.foreground(bound)
                        check = await self.inspect("send", **binding)
                        if check.get("locatorSend"):
                            await self.click_primary(bound, binding["pasteId"])
                            check = {"clicked": True}
                        if check.get("clicked"):
                            self.count += 1
                            log(f"{self.name}: sent once, verified {len(self.text)} characters "
                                f"via {st.get('source', 'editor')}")
                            if self.count == 1:
                                # Hold the UI lock until the turn-1 redirect UUID settles.
                                settle_deadline = time.monotonic() + 8
                                settled_cid = ""
                                stable_since = 0.0
                                while time.monotonic() < settle_deadline:
                                    current = await self.inspect("sync", after=True)
                                    cid = current.get("cid") or ""
                                    users = current.get("users", 0)
                                    if cid and users >= 1:
                                        if cid != settled_cid:
                                            settled_cid = cid
                                            stable_since = time.monotonic()
                                        elif time.monotonic() - stable_since >= 1.0:
                                            self.cid = cid
                                            self.count = max(self.count, users)
                                            self.announce()
                                            break
                                    else:
                                        settled_cid = ""
                                        stable_since = 0.0
                                    await asyncio.sleep(0.25)
                            return
                        # An explicit no-click result may be a transient DOM change.
                        # A lost acknowledgement raises instead of submitting again.
                        stable = 0
                else:
                    raise TimeoutError(f"Upload or Send not ready, nothing sent. "
                                       f"anchor={self.anchor_name or '-'} verified={st.get('attached')} "
                                       f"busy={st.get('busy')} live={st.get('editorTag')}#{st.get('editorId')} "
                                       f"UTF-16 units={st.get('length')}")
            raise ValueError("Integrity gate failed after 3 attempts, nothing sent")

    async def download(self, result, folder):
        async with self.lock:
            await self.page.bring_to_front()
            target = self.page.locator('[data-wg-result=active]')
            # Tall 9:16 results can start below the fold. Their action bar mounts on hover.
            await target.scroll_into_view_if_needed(timeout=6000)
            await target.hover(timeout=6000)
            key = result["key"]
            viewer = False
            owner_labels = ""
            try:
                for _ in range(6):
                    await asyncio.sleep(0.25)
                    action = await self.inspect("download", True, key=key)
                    if action.get("button"):
                        break
                    owner_labels = action.get("ownerLabels", owner_labels)
                else:
                    action = await self.inspect("openViewer", True, key=key)
                    owner_labels = action.get("ownerLabels", owner_labels)
                    if action.get("viewer"):
                        await target.click(timeout=5000)
                        viewer = True
                        for _ in range(24):
                            await asyncio.sleep(0.5)
                            action = await self.inspect("viewer", True, key=key)
                            if action.get("button"):
                                break
                if not action.get("button"):
                    raise RuntimeError("No confirmed official Download button for this image. Nothing saved. "
                                       f"Visible controls: owner=[{owner_labels or '-'}] "
                                       f"viewer=[{action.get('viewerLabels') or '-'}]")
                control = self.page.locator('[data-wg-download=active]')
                log(f"{self.name}: clicking official Download ({'viewer' if viewer else 'hover'})")
                async with self.page.expect_download(timeout=30000) as event:
                    await control.click(timeout=5000)
                download = await event.value
            finally:
                if viewer:
                    with suppress(Exception):
                        await self.page.keyboard.press("Escape")
                    await asyncio.sleep(0.2)
                    # The new viewer can ignore Escape. Left open, it stops the next image
                    # with "Image or page changed before Download".
                    with suppress(Exception):
                        close_button = self.page.locator(
                            'button[aria-label="Close viewer"]:visible, '
                            '[role=dialog] button[aria-label*="close" i]:visible').first
                        if await close_button.is_visible():
                            await close_button.click(timeout=3000)
                            await asyncio.sleep(0.2)
        with tempfile.TemporaryDirectory(dir=folder) as work:
            tmp = Path(work) / "image.part"
            try:
                await asyncio.wait_for(download.save_as(str(tmp)), 300)
                return tmp.read_bytes()
            except BaseException:
                with suppress(Exception):
                    await asyncio.wait_for(download.cancel(), 5)
                raise

    async def generate(self, n, prompt, folder):
        self.text, self.tail, self.ref = message(n, prompt), prompt[-40:], n > 1
        log(f"{self.name}: IMG-{n:02} generating")
        await self.send(output(folder, 1))
        switches = self.switches
        deadline = time.monotonic() + float(self.cfg["generation_timeout_sec"])
        next_log = time.monotonic() + 20
        next_foreground = time.monotonic() + 45
        key, since = None, 0
        stalled_since: Optional[float] = None
        reloads = 0
        transient = 0
        while time.monotonic() < deadline:
            await asyncio.sleep(1)
            if self.switches != switches:
                raise AccountSwitched(f"{self.name}: ChatGPT ID switched during IMG-{n:02}")
            try:
                result = await self.inspect(after=True)
                transient = 0
            except Exception as exc:
                err_msg = str(exc)
                if "Execution context was destroyed" in err_msg or "navigation" in err_msg:
                    transient += 1
                    if transient <= 3:
                        if transient == 1:
                            log(f"{self.name} IMG-{n:02}: transient navigation during poll; retrying")
                        await asyncio.sleep(1.5)
                        continue
                raise
            now = time.monotonic()
            if (result.get("images", 0) == 0 and not result.get("stop", False)
                    and result.get("matched", False) and result.get("chat")):
                if stalled_since is None:
                    stalled_since = now
                elif now - stalled_since >= 30 and reloads < 2:
                    log(f"{self.name} IMG-{n:02}: finished (stop=False) with images=0 for 30s — reloading same chat ({reloads + 1}/2)")
                    async with self.lock:
                        await self.page.reload(wait_until="domcontentloaded", timeout=60000)
                    await asyncio.sleep(2)
                    reloads += 1
                    stalled_since = None
                    key = None
                    since = 0
                    continue
            else:
                stalled_since = None
            if now >= next_foreground:
                if result.get("images", 0) == 0 and (not result.get("stop", False) or not result.get("matched", False)):
                    async with self.lock:
                        await self.page.bring_to_front()
                next_foreground = now + 45
            if now >= next_log:
                log(f"{self.name} IMG-{n:02} waiting: users={result.get('users', 0)} "
                    f"replies={result.get('replies', 0)} images={result.get('images', 0)} "
                    f"stop={result.get('stop', False)} cid={result.get('chat') or '-'} "
                    f"matched={result.get('matched', False)}")
                next_log = now + 20
            if key != result.get("key"):
                key, since = result.get("key"), time.monotonic()
            if key and time.monotonic() - since >= 4:
                raw = await self.download(result, folder)
                png, w, h = await asyncio.to_thread(decode, raw)
                if w < result["w"] or h < result["h"]:
                    raise ValueError("Download smaller than rendered source")
                return png
        raise TimeoutError("No stable result tied to the submitted turn. Inspect tab before resuming.")


SWITCH_PROMPT = (
    "RATE LIMIT HIT on current ChatGPT ID. To switch account now: log out & log into another ChatGPT ID "
    "in Brave, then type 's' + ENTER to resume immediately in fresh chats. "
    "Or press ENTER alone to wait out the cooldown."
)


async def episode(context, cfg, folder, items, cooldown, pages, preloaded=False):
    pending = [n for n in items if not valid(output(folder, n))]
    if not pending:
        log(f"{folder.name}: all {len(items)} verified, skipped")
        return
    ui = asyncio.Lock()
    save = asyncio.Lock()
    seen = {n: dhash_bits(output(folder, n)) for n in items if n not in pending}
    if len(pages) != 2 or pages[0] is pages[1]:
        raise RuntimeError("TAB-1 and TAB-2 must be distinct Brave pages")
    # One map for both tabs keeps cid_1 != cid_2 for the whole episode.
    episode_cids: Dict[str, str] = {}
    slots = [Slot(p, i, cfg, ui, cooldown, episode_cids) for i, p in enumerate(pages, 1)]
    # Only one tab asks about a rate limit. The answer applies to both tabs.
    switch_lock = asyncio.Lock()
    prompts = {"answered": 0, "switched": False}

    for slot in slots:
        slot.preloaded = preloaded

    def reset(slot):
        # The next send navigates to HOME under the shared UI lock.
        slot.cid, slot.count, slot.preloaded, slot.resync = "", 0, False, False

    async def switch_account():
        # Each tab's next send() still opens HOME and uploads IMG_01 for IMG-02..IMG-N.
        for s in slots:
            s.switches += 1
            s.cid, s.count, s.resync, s.preloaded = "", 0, False, False
        episode_cids.clear()
        left = sum(not valid(output(folder, n)) for n in items)
        log(f"Switching ChatGPT ID: TAB-1 and TAB-2 restart in fresh chats ({left} unsaved image(s) left)")
        limits = []
        for s in slots:
            if s.page.is_closed():
                continue  # send() opens a replacement tab
            try:
                await s.fresh()
                await s.clean_start()
            except Limited as exc:
                limits.append((str(exc), s.name))
            except Exception as exc:
                # send() rechecks the composer before any upload or Send.
                log(f"{s.name}: fresh chat check deferred ({snippet(' '.join(str(exc).split()))})")
        # Cleared last: a tab parked in the cooldown wait resumes only after both tabs are reset.
        cooldown.until = 0.0
        for text, who in limits:
            cooldown.mark(text, who)

    async def offer_switch(answered):
        async with switch_lock:
            if prompts["answered"] != answered:
                return prompts["switched"]  # the other tab already asked about this rate limit
            try:
                reply = await asyncio.to_thread(input, f"\n{SWITCH_PROMPT}\n> ")
            except EOFError:
                reply = ""
            except asyncio.CancelledError:
                # Ctrl+C: the input() thread only ends when a line arrives.
                log("Stopping. Press ENTER once to close the prompt.")
                raise
            switched = reply.strip().lower() == "s"
            if switched:
                await switch_account()
            else:
                log("Waiting out the shared cooldown on the current ChatGPT ID.")
            prompts["answered"] += 1
            prompts["switched"] = switched
            return switched

    async def produce(slot, n, retry):
        dst = output(folder, n)
        if valid(dst):
            return
        # Preserve shared rate-limit handling. Each catch-up gets one generation.
        # An account switch restarts the image without using one of those attempts.
        waits = 0 if retry else MAX_RATE_LIMIT_WAITS_PER_ITEM
        attempt = 0
        while True:
            switches = slot.switches
            try:
                data = await slot.generate(n, items[n], folder)
                break
            except Limited as exc:
                if slot.switches != switches:
                    continue  # limit text from the previous ChatGPT ID
                answered = prompts["answered"]
                cooldown.mark(str(exc), slot.name)
                slot.resync = True
                if await offer_switch(answered):
                    continue
                if attempt == waits:
                    raise
                attempt += 1
            except Exception:
                if slot.switches == switches:
                    raise
                log(f"{slot.name}: IMG-{n:02} restarting in a fresh chat after the ChatGPT ID switch")
        async with save:
            dh = dhash_bits(data)
            if dh is None:
                raise ValueError("Cannot hash downloaded image")
            for prev, other in seen.items():
                if other is None or hamming(dh, other) <= DHASH_DUP_MAX_BITS:
                    raise ValueError(f"Possible duplicate IMG-{n:02} vs IMG-{prev:02}. Review before resuming.")
            if valid(dst):
                raise RuntimeError(f"Destination changed during generation: {dst}")
            atomic(dst, data)
            if not valid(dst) or dst.read_bytes() != data:
                raise OSError(f"Saved PNG verification failed: {dst}")
            seen[n] = dh
            log(f"{slot.name}: SAVED {dst.name}")

    async def worker(slot, numbers, retry):
        for n in numbers:
            try:
                await produce(slot, n, retry)
            except Exception as exc:
                if isinstance(exc, ConversationTooLong):
                    reset(slot)
                else:
                    # Recoverable errors stay in this episode's established chat.
                    # send() re-syncs slot.count from the actual DOM user turns.
                    slot.resync = True
                reason = " ".join(str(exc).split())
                if "expected cid=" not in reason and "Visible controls:" not in reason:
                    reason = snippet(reason)
                log(f"{slot.name}: IMG-{n:02} failed ({type(exc).__name__}) {reason}")

    async def complete(numbers):
        missing = numbers
        for retry in range(3):
            if not missing:
                return
            if retry:
                log(f"Catch-up {retry}/2: " + ", ".join(f"IMG-{n:02}" for n in missing))
            await asyncio.gather(
                worker(slots[0], [n for n in missing if n % 2], retry),
                worker(slots[1], [n for n in missing if not n % 2], retry))
            pages[:] = [slot.page for slot in slots]
            missing = [n for n in numbers if not valid(output(folder, n))]
        if missing:
            labels = ", ".join(f"IMG-{n:02}" for n in missing)
            raise RuntimeError(f"{folder.name}: still missing after 2 catch-up retries: {labels}")

    if 1 in pending:
        await complete([1])
    if not valid(output(folder, 1)):
        raise ValueError("Cannot continue without IMG-01")
    log(f"Master verified: {output(folder, 1).name}. TAB-1 odd / TAB-2 even.")
    await complete([n for n in items if n > 1])
    incomplete = [n for n in items if not valid(output(folder, n))]
    if incomplete:
        raise ValueError(f"Incomplete episode {folder.name}: {incomplete}")


PROFILE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
PROFILE_PORT_SPAN = 10


async def cdp_user_data_dirs(p, port):
    """--user-data-dir paths of the Brave on this CDP port, or None when it cannot be read."""
    browser = None
    try:
        browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=10000)
        session = await browser.new_browser_cdp_session()
        try:
            args = (await session.send("Browser.getBrowserCommandLine"))["arguments"]
        finally:
            await session.detach()
        return [Path(x.split("=", 1)[1].strip('"')).resolve() for x in args if x.startswith("--user-data-dir=")]
    except Exception:
        return None
    finally:
        if browser is not None:
            with suppress(Exception):
                await browser.close()  # disconnects only; Brave keeps running


def profile_cdp_port(profile: Path) -> Optional[int]:
    """CDP port of the Brave that runs this profile right now, else None.

    Brave writes its port and browser id to DevToolsActivePort in the profile folder.
    The id must match the live endpoint, so a stale file or a reused port never counts.
    Browser.getBrowserCommandLine cannot be used: it only answers with --enable-automation.
    """
    try:
        port_text, browser_path = (profile / "DevToolsActivePort").read_text(encoding="utf-8").split()[:2]
        port = int(port_text)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as resp:
            live_url = json.load(resp).get("webSocketDebuggerUrl", "")
    except Exception:
        return None
    return port if browser_path.startswith("/devtools/browser/") and live_url.endswith(browser_path) else None


async def profile_port(p, cfg, default_profile):
    """--profile only: reuse the port this profile already runs on, else the first free one.
    The config.json port stays reserved for the config.json profile."""
    profile = Path(cfg["brave_chatgpt_profile_dir"]).resolve()
    first = int(cfg["remote_debugging_port"])
    span = range(first if profile == default_profile else first + 1, first + PROFILE_PORT_SPAN)
    running = await asyncio.to_thread(profile_cdp_port, profile)
    if running:
        return running
    free = None
    for port in span:
        if not await asyncio.to_thread(cdp_endpoint_alive, port):
            if free is None:
                free = port
            continue
        dirs = await cdp_user_data_dirs(p, port)
        if dirs and profile in dirs:
            return port
    if free is None:
        raise RuntimeError(f"No free CDP port in {span.start}-{span.stop - 1} for profile {profile}")
    return free


async def connect(p, cfg):
    port = int(cfg["remote_debugging_port"])
    profile = Path(cfg["brave_chatgpt_profile_dir"]).resolve()
    if not await asyncio.to_thread(cdp_endpoint_alive, port):
        exe = resolve_brave_executable(cfg["brave_executable_path"])
        if not exe:
            raise RuntimeError("Brave executable missing and no running CDP endpoint")
        profile.mkdir(parents=True, exist_ok=True)
        launch_brave_detached(exe, port, profile, "about:blank")
        for _ in range(60):
            if await asyncio.to_thread(cdp_endpoint_alive, port):
                break
            await asyncio.sleep(0.5)
    browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=30000)
    if not browser.contexts:
        raise RuntimeError("Missing default Brave profile context")
    session = await browser.new_browser_cdp_session()
    try:
        args = (await session.send("Browser.getBrowserCommandLine"))["arguments"]
    except Exception:
        log(f"WARNING: CDP cannot confirm profile. Check {profile} before ENTER.")
    else:
        dirs = [Path(x.split("=", 1)[1].strip('"')).resolve() for x in args if x.startswith("--user-data-dir=")]
        if dirs and profile not in dirs:
            raise RuntimeError(f"CDP profile mismatch, expected {profile}")
        if not dirs:
            log(f"WARNING: verify profile {profile} before ENTER.")
    finally:
        await session.detach()
    return browser.contexts[0]


async def live(base, plans, profile=None):
    cfg = load_config()
    default_profile = Path(cfg["brave_chatgpt_profile_dir"]).resolve()
    if profile:
        cfg["brave_chatgpt_profile_dir"] = f"./brave_profiles/{profile}"
    summary = ", ".join(f"EP{extract_episode_number(path.stem):02d} ({len(items)})"
                        for path, items in plans)
    log("=" * 80)
    log(f"AGENT 2 {VERSION} — CHATGPT DUAL-TAB IMAGE GENERATOR")
    log(f"  Episodes   : {summary}")
    log(f"  Profile    : {Path(cfg['brave_chatgpt_profile_dir']).resolve()}")
    log("  Mode       : Dual-Tab Separate Chats + Auto IMG_01 Reference Upload")
    log("=" * 80)
    pages = []
    cooldown = Cooldown()
    from contextlib import AsyncExitStack
    async with AsyncExitStack() as stack:
        context = None
        for path, items in plans:
            folder = prepare(base, path, items)
            if all(valid(output(folder, n)) for n in items):
                log(f"{folder.name}: all {len(items)} verified, skipped")
                continue
            if context is None:
                from playwright.async_api import async_playwright
                p = await stack.enter_async_context(async_playwright())
                if profile:
                    cfg["remote_debugging_port"] = await profile_port(p, cfg, default_profile)
                    log(f"  CDP port   : {cfg['remote_debugging_port']} (--profile {profile})")
                context = await connect(p, cfg)
                first = await context.new_page()
                await first.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                try:
                    await Slot(first, 1, cfg, asyncio.Lock(), cooldown).clean_start()
                except Exception as exc:
                    # Login redirects can replace the document before ENTER.
                    # Recheck both pages after login, before any upload or send.
                    log(f"TAB-1: composer check deferred until login ({' '.join(str(exc).split())})")
                input("TAB-1: verify Brave profile and ChatGPT login, then press ENTER here. ")
                # input() blocked the event loop, so first.url can still show the URL from before login.
                # Ask the tab itself, then send login callbacks (/?...) and old /c/... chats back to HOME.
                current = ""
                with suppress(Exception):
                    current = await asyncio.wait_for(first.evaluate("() => location.href"), 10)
                if not first.is_closed() and current != HOME:
                    await first.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                second = await context.new_page()
                await second.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                pages = [first, second]
            else:
                # Keep the two dedicated tabs, opening fresh chats for each new episode.
                for i, page in enumerate(pages):
                    if page.is_closed():
                        pages[i] = await context.new_page()
                await asyncio.gather(*(page.goto(HOME, wait_until="domcontentloaded", timeout=60000)
                                       for page in pages))
            for i, page in enumerate(pages):
                if page.is_closed():
                    pages[i] = await context.new_page()
                    await pages[i].goto(HOME, wait_until="domcontentloaded", timeout=60000)
            for number, page in enumerate(pages, 1):
                try:
                    await Slot(page, number, cfg, asyncio.Lock(), cooldown).clean_start()
                except Limited as exc:
                    cooldown.mark(str(exc), f"TAB-{number}")
            await pages[0].bring_to_front()
            log("TAB-1 and TAB-2 opened in the same Brave context.")
            await episode(context, cfg, folder, items, cooldown, pages, preloaded=True)
            log(f"Complete: {folder.name} ({len(items)} verified)")


def main():
    setup_console()
    parser = argparse.ArgumentParser(description="WO GALI Agent 2 " + VERSION, allow_abbrev=False)
    parser.add_argument("selector", help="43 | 41-45 | 41,43,45")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--profile", metavar="NAME",
                        help="use ./brave_profiles/NAME on its own CDP port (default: config.json profile)")
    opt = parser.parse_args()
    if opt.profile is not None and not PROFILE_NAME_RE.fullmatch(opt.profile):
        parser.error("--profile NAME: letters, digits, '_', '.', '-' only (no paths)")
    base = Path.cwd()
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
