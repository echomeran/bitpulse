"""Screenshot every BitPulse screen on an emulator across screen sizes and font sizes.

Pre-release visual check (see the wiki's release QA page). Needs a running emulator with the
app installed. For every screen size x system font size it opens the news list, an article,
the newsletter, the AI tab, the market tab (top and scrolled), and the Contact us page, saves the
screenshots and one contact sheet per configuration, and lists the visible texts so words that
got split across lines ("Extre/me") can be spotted. The emulator is put back to its own size,
density, font size and rotation at the end.

    python scripts/qa_matrix.py [--out DIR] [--only phone5,tablet_land] [--fonts 1.0,2.0]
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PACKAGE = "io.github.echomeran.bitpulse"
ADB = os.environ.get(
    "ADB", str(Path(os.environ.get("LOCALAPPDATA", "")) / "Android/Sdk/platform-tools/adb.exe")
)

# name -> (physical size, density, rotation). dp = px * 160 / density.
CONFIGS = {
    "phone5": ("720x1280", 320, 0),  # 360x640 dp, small phone
    "phone67": ("1080x2400", 420, 0),  # 411x914 dp
    "phone_land": ("1080x2400", 420, 1),  # the same phone turned sideways
    "fold": ("1840x2208", 420, 0),  # ~700x840 dp, foldable inner screen
    "tablet": ("1600x2560", 320, 0),  # 800x1280 dp
    "tablet_land": ("1600x2560", 320, 1),
}


def adb(*args: str, check: bool = True) -> str:
    result = subprocess.run([ADB, *args], capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=90)
    if check and result.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def shell(cmd: str) -> str:
    return adb("shell", cmd).strip()


def nodes() -> list[dict]:
    """Visible accessibility nodes: label and centre point."""
    shell("uiautomator dump /sdcard/qa.xml")
    xml = adb("exec-out", "cat /sdcard/qa.xml")
    found = []
    for node in re.findall(r"<node [^>]*>", xml):
        label = " ".join(re.findall(r'(?:text|content-desc)="([^"]+)"', node))
        box = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node)
        if not box:
            continue
        x1, y1, x2, y2 = map(int, box.groups())
        found.append({"label": label.replace("&#10;", " | "), "x": (x1 + x2) // 2,
                      "y": (y1 + y2) // 2, "box": (x1, y1, x2, y2),
                      "button": 'clickable="true"' in node})
    return found


def tap_label(pattern: str, tries: int = 3) -> bool:
    for _ in range(tries):
        for n in nodes():
            if re.search(pattern, n["label"], re.I):
                shell(f"input tap {n['x']} {n['y']}")
                time.sleep(3)
                return True
        time.sleep(2)
    return False


def snap(path: Path) -> None:
    data = subprocess.run([ADB, "exec-out", "screencap", "-p"], capture_output=True,
                          timeout=90).stdout
    path.write_bytes(data)


def texts(path: Path) -> None:
    lines = [f"{n['label']}\t{n['box']}" for n in nodes() if n["label"]]
    path.write_text("\n".join(lines), encoding="utf-8")


def on_home(found: list[dict] | None = None) -> bool:
    """True when the bottom tab bar is showing, i.e. no screen is open on top."""
    return any("Tab 1 of 3" in n["label"] for n in (found or nodes()))


def back() -> None:
    """Close the open screen; on the home screen Back would leave the app, so it is skipped."""
    if on_home():
        return
    shell("input keyevent 4")
    time.sleep(2)


def restart_app() -> None:
    shell(f"am force-stop {PACKAGE}")
    shell(f"monkey -p {PACKAGE} -c android.intent.category.LAUNCHER 1")
    time.sleep(14)  # splash + first news load


def run_config(name: str, font: float, out: Path) -> list[Path]:
    size, density, rotation = CONFIGS[name]
    shell(f"wm size {size}")
    shell(f"wm density {density}")
    shell(f"settings put system font_scale {font}")
    # Android 16 ignores the old user_rotation setting; `wm user-rotation lock` works.
    shell(f"wm user-rotation lock {rotation}")
    time.sleep(2)
    restart_app()
    # Locked before the launch, the rotation does not stick (the home screen is portrait-only).
    shell(f"wm user-rotation lock {rotation}")
    time.sleep(8)  # the emulator can take several seconds to finish turning
    folder = out / f"{name}_x{font:g}"
    folder.mkdir(parents=True, exist_ok=True)
    shots = []

    def take(label: str) -> None:
        path = folder / f"{len(shots) + 1:02d}_{label}.png"
        snap(path)
        texts(path.with_suffix(".txt"))
        shots.append(path)

    take("news")
    # First article card: the first long label below the category chips.
    cards = [n for n in nodes() if n["button"] and len(n["label"]) > 40
             and "bülten" not in n["label"].lower() and "newsletter" not in n["label"].lower()]
    if cards:
        shell(f"input tap {cards[0]['x']} {cards[0]['y']}")
        time.sleep(4)
        take("article")
        back()
    # The newsletter edge tab: a collapsed tab opens on the first tap, opens the issue on the second.
    tabs = [n for n in nodes() if re.search(r"newsletter|bülten|boletín|boletim", n["label"], re.I)]
    if tabs:
        shell(f"input tap {tabs[0]['x']} {tabs[0]['y']}")
        time.sleep(1)
        if on_home():
            shell(f"input tap {tabs[0]['box'][0] + 40} {tabs[0]['y']}")
        time.sleep(5)
        if not on_home():
            take("newsletter")
            back()
    if tap_label(r"Tab 2 of 3"):
        take("ai")
    if tap_label(r"Tab 3 of 3"):
        time.sleep(3)
        take("market")
        w, h = map(int, size.split("x"))
        if rotation % 2:
            w, h = h, w
        # Swipe over the price, above the chart: a swipe that starts on the chart moves its
        # cursor, and the screen edges belong to the system (back gesture, camera cutout).
        for _ in range(2):
            shell(f"input swipe {w // 2} {int(h * 0.45)} {w // 2} {int(h * 0.12)} 400")
            time.sleep(1)
        time.sleep(2)
        take("market_scrolled")
    if tap_label(r"Tab 1 of 3"):
        # Contact us: the mail icon in the header (second icon from the right).
        buttons = [n for n in nodes() if n["button"] and not n["label"]]
        top = sorted(buttons, key=lambda n: (n["y"], n["x"]))[:3]
        if len(top) >= 2:
            icon = sorted(top, key=lambda n: n["x"])[-2]
            shell(f"input tap {icon['x']} {icon['y']}")
            time.sleep(3)
            take("contact")
            back()
    return shots


def contact_sheet(shots: list[Path], target: Path) -> None:
    try:
        from PIL import Image
    except ImportError:
        return
    images = [Image.open(p) for p in shots]
    if not images:
        return
    height = 900
    scaled = [im.resize((int(im.width * height / im.height), height)) for im in images]
    sheet = Image.new("RGB", (sum(im.width for im in scaled) + 10 * len(scaled), height), "white")
    x = 0
    for im in scaled:
        sheet.paste(im, (x, 0))
        x += im.width + 10
    sheet.save(target)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="qa_shots")
    parser.add_argument("--only", default=",".join(CONFIGS))
    parser.add_argument("--fonts", default="1.0,2.0")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    saved = {k: shell(f"settings get system {k}") for k in ("font_scale",)}
    try:
        for name in args.only.split(","):
            for font in map(float, args.fonts.split(",")):
                print(f"{name} x{font:g} ...", flush=True)
                shots = run_config(name, font, out)
                contact_sheet(shots, out / f"sheet_{name}_x{font:g}.png")
                print(f"  {len(shots)} screens", flush=True)
    finally:
        shell("wm size reset")
        shell("wm density reset")
        shell("wm user-rotation free")
        for key, value in saved.items():
            if value and value != "null":
                shell(f"settings put system {key} {value}")
    crashes = adb("logcat", "-b", "crash", "-d").strip()
    print("crash log:", "empty" if not crashes else crashes[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
