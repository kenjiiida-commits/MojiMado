"""設定の手順を組み立てる。実際の実行は main.py の Runner が行う。

手順は Step のリスト。kind が "cmd" ならコマンド、"py" なら Python の関数。
変更する前の値は ~/.config/mojimado/backup.json に保存し、「元に戻す」で戻せる。
"""

import json
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from mojimado import detect

BACKUP_DIR = Path.home() / ".config" / "mojimado"
BACKUP_FILE = BACKUP_DIR / "backup.json"

MOZC_IBUS_CONFIG_TEXT = """engines {
  name : "mozc-jp"
  longname : "Mozc"
  layout : "default"
  layout_variant : ""
  layout_option : ""
  rank : 80
}
active_on_launch: True
"""


@dataclass
class Step:
    label: str          # 画面に出す説明
    kind: str           # "cmd" or "py"
    payload: object     # コマンドのリスト or 関数
    show: str = ""      # お試しモードで見せる内容


# ---------- バックアップ ----------

def _load_backup():
    try:
        return json.loads(BACKUP_FILE.read_text())
    except Exception:
        return {}


def _save_backup(data):
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def _backup_file(path: Path, key: str, data: dict):
    """ファイルを .mojimado-bak にコピーして記録（最初の1回だけ）"""
    if key in data:
        return
    if path.exists():
        bak = path.with_name(path.name + ".mojimado-bak")
        shutil.copy2(path, bak)
        data[key] = {"path": str(path), "backup": str(bak)}
    else:
        data[key] = {"path": str(path), "backup": None}


def has_backup():
    return bool(_load_backup())


# ---------- 個別の作業（Python） ----------

def write_mozc_active_on_launch():
    data = _load_backup()
    _backup_file(detect.MOZC_IBUS_CONFIG, "mozc_ibus_config", data)
    _save_backup(data)
    detect.MOZC_IBUS_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    detect.MOZC_IBUS_CONFIG.write_text(MOZC_IBUS_CONFIG_TEXT)
    return "Mozcが最初からひらがなで始まるようにしました"


def make_gnome_sources(current, only_mozc):
    """GNOMEの入力ソースの新しい並びを作る"""
    mozc = ("ibus", "mozc-jp")
    if only_mozc:
        # Mozc を先頭にする（キーボード配列の入力ソースは、配列を決めるので残す）
        rest = [s for s in current if s != mozc]
        return [mozc] + rest
    if mozc in current:
        return current
    return current + [mozc]


def sources_to_gvariant(sources):
    if not sources:
        return "@a(ss) []"
    return "[" + ", ".join(f"('{a}', '{b}')" for a, b in sources) + "]"


def set_gnome_sources_step(only_mozc):
    import subprocess

    def work():
        current = detect.gnome_input_sources()
        data = _load_backup()
        if "gnome_sources" not in data:
            data["gnome_sources"] = sources_to_gvariant(current)
            _save_backup(data)
        new = make_gnome_sources(current, only_mozc)
        subprocess.run(["gsettings", "set", "org.gnome.desktop.input-sources",
                        "sources", sources_to_gvariant(new)], check=True)
        return "入力ソース: " + "、".join(n for _, n in new)
    return work


def fcitx5_profile_text(layout):
    layout = layout or "jp"
    return f"""[Groups/0]
# Group Name
Name=Default
# Layout
Default Layout={layout}
# Default Input Method
DefaultIM=mozc

[Groups/0/Items/0]
# Name
Name=keyboard-{layout}
# Layout
Layout=

[Groups/0/Items/1]
# Name
Name=mozc
# Layout
Layout=

[GroupOrder]
0=Default
"""


def write_fcitx5_profile_step(layout):
    import subprocess

    def work():
        data = _load_backup()
        _backup_file(detect.FCITX5_PROFILE, "fcitx5_profile", data)
        _save_backup(data)
        # Fcitx5 は終了時に profile を書き戻すので、先に止める
        subprocess.run(["pkill", "-x", "fcitx5"], capture_output=True)
        time.sleep(1)
        detect.FCITX5_PROFILE.parent.mkdir(parents=True, exist_ok=True)
        detect.FCITX5_PROFILE.write_text(fcitx5_profile_text(layout))
        subprocess.Popen(["fcitx5", "-d"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return "Fcitx5にMozcを登録して、起動し直しました"
    return work


# ---------- 手順の組み立て ----------

def build_steps(framework, install=True, keys=True, only_mozc=True,
                hiragana=True, layout=""):
    steps = []
    if framework == "ibus":
        if install:
            pkgs = [p for p in ("ibus-mozc", "mozc-utils-gui")
                    if not detect.package_installed(p)]
            if pkgs:
                cmd = ["pkexec", "apt-get", "install", "-y"] + pkgs
                steps.append(Step("Mozc（IBus用）を入れる（パスワードを聞かれます）",
                                  "cmd", cmd, " ".join(cmd)))
        steps.append(Step("入力のしくみを IBus にする", "cmd",
                          ["im-config", "-n", "ibus"], "im-config -n ibus"))
        if keys and detect.is_gnome():
            steps.append(Step("入力ソースに Mozc を入れる"
                              + ("（一番目にする）" if only_mozc else ""),
                              "py", set_gnome_sources_step(only_mozc),
                              "gsettings set org.gnome.desktop.input-sources sources ..."))
        if hiragana:
            steps.append(Step("Mozc を最初からひらがなにする", "py",
                              write_mozc_active_on_launch,
                              f"{detect.MOZC_IBUS_CONFIG} を書く"))
        steps.append(Step("IBus を再起動する", "cmd", ["ibus", "restart"], "ibus restart"))

    elif framework == "fcitx5":
        if install:
            want = ["fcitx5", "fcitx5-mozc", "fcitx5-config-qt",
                    "fcitx5-frontend-gtk3", "fcitx5-frontend-gtk4",
                    "fcitx5-frontend-qt5", "fcitx5-frontend-qt6"]
            pkgs = [p for p in want if not detect.package_installed(p)
                    and detect.package_available(p)]
            if pkgs:
                cmd = ["pkexec", "apt-get", "install", "-y"] + pkgs
                steps.append(Step("Fcitx5 と Mozc を入れる（パスワードを聞かれます）",
                                  "cmd", cmd, " ".join(cmd)))
        steps.append(Step("入力のしくみを Fcitx5 にする", "cmd",
                          ["im-config", "-n", "fcitx5"], "im-config -n fcitx5"))
        if keys:
            steps.append(Step("Fcitx5 に Mozc を登録する（半角/全角で切り替え）", "py",
                              write_fcitx5_profile_step(layout),
                              f"{detect.FCITX5_PROFILE} を書く"))
    return steps


def build_restore_steps():
    import subprocess
    data = _load_backup()
    steps = []

    if "gnome_sources" in data:
        value = data["gnome_sources"]
        steps.append(Step("入力ソースを元に戻す", "cmd",
                          ["gsettings", "set", "org.gnome.desktop.input-sources",
                           "sources", value], f"sources = {value}"))

    for key, label in (("mozc_ibus_config", "Mozcの「最初からひらがな」設定"),
                       ("fcitx5_profile", "Fcitx5の設定"),
                       ("fontconfig_windows", "フォントの置き換え設定")):
        if key not in data:
            continue
        info = data[key]

        def work(info=info, key=key):
            p = Path(info["path"])
            if key == "fcitx5_profile":
                subprocess.run(["pkill", "-x", "fcitx5"], capture_output=True)
                time.sleep(1)
            if info["backup"] and Path(info["backup"]).exists():
                shutil.copy2(info["backup"], p)
            elif p.exists():
                p.unlink()
            if key == "fontconfig_windows" and shutil.which("fc-cache"):
                subprocess.run(["fc-cache", "-f"], capture_output=True)
            if key == "fcitx5_profile" and shutil.which("fcitx5"):
                subprocess.Popen(["fcitx5", "-d"], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            return f"{p} を元に戻しました"
        steps.append(Step(f"{label}を元に戻す", "py", work, f"{info['path']} を戻す"))

    def clear():
        BACKUP_FILE.unlink(missing_ok=True)
        return "バックアップの記録を片付けました"
    if steps:
        steps.append(Step("記録を片付ける", "py", clear, str(BACKUP_FILE)))
    return steps
