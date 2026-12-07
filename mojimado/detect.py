"""今の日本語入力の状態を調べる（何も変更しない）"""

import ast
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()
MOZC_IBUS_CONFIG = HOME / ".config" / "mozc" / "ibus_config.textproto"
FCITX5_PROFILE = HOME / ".config" / "fcitx5" / "profile"


def _run(cmd, timeout=5):
    """コマンドを実行して標準出力を返す。失敗したら空文字。"""
    if not shutil.which(cmd[0]):
        return ""
    # 日本語環境では apt などの表示が日本語になるので、英語で受け取る
    env = dict(os.environ, LC_ALL="C", LANG="C", LANGUAGE="C")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.stdout.strip()
    except Exception:
        return ""


def package_installed(name):
    out = _run(["dpkg-query", "-W", "-f=${Status}", name])
    return "install ok installed" in out


def package_available(name):
    """apt でその名前のパッケージが入手できるか"""
    out = _run(["apt-cache", "policy", name])
    return "Candidate:" in out and "Candidate: (none)" not in out


def process_running(name):
    return bool(_run(["pgrep", "-x", name]))


def desktop_name():
    d = os.environ.get("XDG_CURRENT_DESKTOP", "")
    return d or "不明"


def is_gnome():
    return "GNOME" in desktop_name().upper()


def is_kde():
    return "KDE" in desktop_name().upper()


def keyboard_layout():
    """jp / us など。分からなければ空文字"""
    out = _run(["localectl", "status"])
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("X11 Layout:"):
            return line.split(":", 1)[1].strip().split(",")[0]
    # GNOME の入力ソースから推測
    for kind, name in gnome_input_sources():
        if kind == "xkb":
            return name.split("+")[0]
    return ""


def parse_gvariant_sources(text):
    """gsettings の [('xkb', 'jp'), ('ibus', 'mozc-jp')] を Python のリストにする"""
    text = text.strip()
    if not text or text.startswith("@a(ss)"):
        return []
    try:
        value = ast.literal_eval(text)
        return [(str(a), str(b)) for a, b in value]
    except Exception:
        return []


def gnome_input_sources():
    if not shutil.which("gsettings"):
        return []
    out = _run(["gsettings", "get", "org.gnome.desktop.input-sources", "sources"])
    return parse_gvariant_sources(out)


def current_framework():
    """いま使われている入力のしくみ: 'ibus' / 'fcitx5' / ''"""
    env = " ".join(os.environ.get(k, "") for k in
                   ("GTK_IM_MODULE", "QT_IM_MODULE", "XMODIFIERS")).lower()
    if process_running("fcitx5") or "fcitx" in env:
        return "fcitx5"
    if process_running("ibus-daemon") or "ibus" in env:
        return "ibus"
    xinputrc = HOME / ".xinputrc"
    if xinputrc.exists():
        t = xinputrc.read_text(errors="ignore")
        if "fcitx5" in t:
            return "fcitx5"
        if "ibus" in t:
            return "ibus"
    return ""


def recommended_framework():
    """おすすめの入力のしくみ"""
    cur = current_framework()
    if cur:
        return cur
    return "fcitx5" if is_kde() else "ibus"


def mozc_active_on_launch():
    if not MOZC_IBUS_CONFIG.exists():
        return False
    t = MOZC_IBUS_CONFIG.read_text(errors="ignore").replace(" ", "")
    return "active_on_launch:True" in t


def fcitx5_has_mozc():
    if not FCITX5_PROFILE.exists():
        return False
    return "Name=mozc" in FCITX5_PROFILE.read_text(errors="ignore")


@dataclass
class Check:
    label: str
    value: str
    ok: bool | None  # True=○ False=× None=情報だけ
    hint: str = ""


@dataclass
class Status:
    framework: str = ""
    recommended: str = "ibus"
    layout: str = ""
    checks: list = field(default_factory=list)


def collect():
    st = Status()
    st.framework = current_framework()
    st.recommended = recommended_framework()
    st.layout = keyboard_layout()

    fw_label = {"ibus": "IBus", "fcitx5": "Fcitx5"}.get(st.framework, "見つかりません")
    st.checks.append(Check("デスクトップ", desktop_name(), None))
    st.checks.append(Check("入力のしくみ", fw_label, bool(st.framework),
                           "IBusかFcitx5のどちらかが動いていると日本語が打てます"))

    if st.layout == "jp":
        kb = "日本語キーボード（JIS）"
    elif st.layout == "us":
        kb = "英語キーボード（US）"
    else:
        kb = st.layout or "不明"
    st.checks.append(Check("キーボード", kb, None))

    ibus_mozc = package_installed("ibus-mozc")
    fcitx_mozc = package_installed("fcitx5-mozc")
    st.checks.append(Check("Mozc（IBus用）", "入っています" if ibus_mozc else "入っていません",
                           ibus_mozc if st.recommended == "ibus" else None))
    st.checks.append(Check("Mozc（Fcitx5用）", "入っています" if fcitx_mozc else "入っていません",
                           fcitx_mozc if st.recommended == "fcitx5" else None))

    if st.recommended == "ibus" and is_gnome():
        srcs = gnome_input_sources()
        has = ("ibus", "mozc-jp") in srcs
        names = "、".join(n for _, n in srcs) or "なし"
        st.checks.append(Check("入力ソースにMozc", f"{'あります' if has else 'ありません'}（{names}）", has))
    if st.recommended == "ibus":
        a = mozc_active_on_launch()
        st.checks.append(Check("最初からひらがな", "はい" if a else "いいえ（最初は英字）", a,
                               "「いいえ」だと、切り替えるまで英字しか出ません"))
    if st.recommended == "fcitx5":
        h = fcitx5_has_mozc()
        st.checks.append(Check("Fcitx5にMozc", "登録済み" if h else "未登録", h))
    return st
