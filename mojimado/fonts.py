"""Windowsに似たフォントを入れる・置き換えを設定する

Windowsのフォント（メイリオ・游ゴシック・MSゴシックなど）はライセンス上
Ubuntuにコピーできないので、無料で使える似たフォントを入れる。
さらに fontconfig の設定で「MS ゴシック」などの名前を似たフォントに
置き換え、Windowsで作った文書の見た目が近くなるようにする。
"""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from mojimado import actions, detect

FONTCONFIG_FILE = Path.home() / ".config" / "fontconfig" / "conf.d" / "60-mojimado-windows.conf"


@dataclass
class FontSet:
    fid: str
    name: str
    packages: list
    instead_of: str     # Windowsのどのフォントの代わりか
    desc: str
    families: list      # 見本表示に使うフォント名
    sample: str = "あいうえお　登記識別情報　ABC 123"
    default: bool = True


FONT_SETS = [
    FontSet("bizud", "BIZ UDゴシック／BIZ UD明朝",
            ["fonts-morisawa-bizud-gothic", "fonts-morisawa-bizud-mincho"],
            "Windows 10以降に入っている BIZ UD フォントと同じもの",
            "モリサワのユニバーサルデザインフォント。読みやすく、書類にも向いています",
            ["BIZ UDPGothic", "BIZ UDMincho"]),
    FontSet("ipa", "IPAexゴシック／IPAex明朝・IPAフォント",
            ["fonts-ipaexfont-gothic", "fonts-ipaexfont-mincho",
             "fonts-ipafont-gothic", "fonts-ipafont-mincho"],
            "MS ゴシック・MS 明朝の代わり",
            "役所や会社の書類でよく使われる MS ゴシック・MS 明朝に近い形です",
            ["IPAexGothic", "IPAexMincho"]),
    FontSet("noto", "Noto Sans／Serif CJK JP",
            ["fonts-noto-cjk"],
            "メイリオ・游ゴシックの代わり",
            "画面で見やすい、きれいな日本語フォント",
            ["Noto Sans CJK JP", "Noto Serif CJK JP"]),
    FontSet("office", "Liberation・Carlito・Caladea",
            ["fonts-liberation2", "fonts-crosextra-carlito", "fonts-crosextra-caladea"],
            "Arial・Times New Roman・Courier New・Calibri・Cambria の代わり",
            "文字の幅が同じなので、Word・Excelの文書をLibreOfficeで開いてもレイアウトが崩れにくくなります",
            ["Liberation Sans", "Carlito"],
            "Liberation Sans: The quick brown fox 0123456789"),
]

# Windowsのフォント名 → 置き換えるフォント（前にあるものほど優先）
ALIASES = [
    (["MS Gothic", "ＭＳ ゴシック", "MS UI Gothic"], ["IPAGothic", "IPAexGothic", "BIZ UDGothic"]),
    (["MS PGothic", "ＭＳ Ｐゴシック"], ["IPAPGothic", "IPAexGothic", "BIZ UDPGothic"]),
    (["MS Mincho", "ＭＳ 明朝"], ["IPAMincho", "IPAexMincho", "BIZ UDMincho"]),
    (["MS PMincho", "ＭＳ Ｐ明朝"], ["IPAPMincho", "IPAexMincho", "BIZ UDPMincho"]),
    (["Meiryo", "メイリオ", "Meiryo UI", "Yu Gothic", "游ゴシック", "Yu Gothic UI",
      "Yu Gothic Medium", "游ゴシック Medium"],
     ["BIZ UDPGothic", "Noto Sans CJK JP", "IPAexGothic"]),
    (["Yu Mincho", "游明朝"], ["BIZ UDPMincho", "Noto Serif CJK JP", "IPAexMincho"]),
]


def installed(fs: FontSet):
    """入手できるパッケージがすべて入っていれば True"""
    relevant = [p for p in fs.packages
                if detect.package_installed(p) or detect.package_available(p)]
    return bool(relevant) and all(detect.package_installed(p) for p in relevant)


def missing_packages(sets):
    pkgs = []
    for fs in sets:
        for p in fs.packages:
            if not detect.package_installed(p) and detect.package_available(p) and p not in pkgs:
                pkgs.append(p)
    return pkgs


def aliases_enabled():
    return FONTCONFIG_FILE.exists()


def fontconfig_text():
    parts = ['<?xml version="1.0"?>',
             '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">',
             '<!-- もじ窓が作った設定: Windowsのフォント名を、似た無料フォントに置き換えます -->',
             '<fontconfig>']
    for wins, subs in ALIASES:
        for w in wins:
            parts.append('  <alias binding="same">')
            parts.append(f'    <family>{w}</family>')
            parts.append('    <accept>')
            for s in subs:
                parts.append(f'      <family>{s}</family>')
            parts.append('    </accept>')
            parts.append('  </alias>')
    parts.append('</fontconfig>')
    return "\n".join(parts) + "\n"


def write_aliases():
    data = actions._load_backup()
    actions._backup_file(FONTCONFIG_FILE, "fontconfig_windows", data)
    actions._save_backup(data)
    FONTCONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    FONTCONFIG_FILE.write_text(fontconfig_text(), encoding="utf-8")
    refresh_cache()
    return "「MS ゴシック」「メイリオ」などを似たフォントで表示するようにしました"


def remove_aliases():
    if FONTCONFIG_FILE.exists():
        FONTCONFIG_FILE.unlink()
        refresh_cache()
        return "フォントの置き換え設定を外しました"
    return "置き換え設定はありませんでした"


def refresh_cache():
    if shutil.which("fc-cache"):
        subprocess.run(["fc-cache", "-f"], capture_output=True)


def build_steps(sets, aliases=True):
    steps = []
    pkgs = missing_packages(sets)
    not_found = [p for fs in sets for p in fs.packages
                 if not detect.package_installed(p) and not detect.package_available(p)]
    if not_found:
        def warn(nf=not_found):
            return "見つからないので飛ばします: " + " ".join(nf)
        steps.append(actions.Step("このUbuntuで見つからないフォントを確かめる", "py", warn,
                                  "見つからない: " + " ".join(not_found)))
    if pkgs:
        cmd = ["pkexec", "apt-get", "install", "-y"] + pkgs
        steps.append(actions.Step("フォントを入れる（パスワードを聞かれます）", "cmd", cmd, " ".join(cmd)))
    if aliases:
        steps.append(actions.Step("Windowsのフォント名を似たフォントに置き換える", "py",
                                  write_aliases, f"{FONTCONFIG_FILE} を書く"))
    return steps
