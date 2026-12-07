"""窓シリーズとの連携（うち窓など）

もじ窓が調べた結果を ~/.config/mojimado/status.json に保存する。
うち窓はこれを読んで、キーボード配列や日本語入力の状態を知る。
"""

import json
import shutil
import subprocess
import time
from pathlib import Path

from mojimado import VERSION, detect, fonts, mozcdict

STATUS_FILE = Path.home() / ".config" / "mojimado" / "status.json"
UCHIMADO_URL = "https://github.com/kenjiiida-commits/UchiMado"

# うち窓の練習の種類（uchimado --mode=...）
UCHI_MODES = [
    ("basic", "ふつうの練習"),
    ("shiho", "司法書士の用語"),
    ("linux", "Linuxの用語"),
]


def write_status(st):
    data = {
        "schema": 1,      # キーの名前を変えるときだけ番号を上げる（うつし窓・うち窓が読んでいる）
        "app": "mojimado",
        "version": VERSION,
        "updated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "desktop": detect.desktop_name(),
        "framework": st.framework or None,          # "ibus" / "fcitx5" / null
        "recommended_framework": st.recommended,
        "keyboard_layout": st.layout or None,       # "jp" / "us" など
        "mozc_installed": detect.package_installed("ibus-mozc")
        or detect.package_installed("fcitx5-mozc"),
        "japanese_ready": bool(st.framework) and (
            detect.package_installed("ibus-mozc") or detect.package_installed("fcitx5-mozc")),
        "dict_packs": mozcdict.installed_packs(),
        "font_sets": [fs.fid for fs in fonts.FONT_SETS if fonts.installed(fs)],
        "font_aliases": fonts.aliases_enabled(),
    }
    try:
        STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATUS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(STATUS_FILE)
    except OSError:
        pass
    return data


def uchimado_installed():
    return shutil.which("uchimado") is not None


def launch_uchimado(mode):
    subprocess.Popen(["uchimado", f"--mode={mode}"], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
