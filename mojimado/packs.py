"""辞書パックの一覧と、窓シリーズで共通に使う置き場所"""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Pack:
    pid: str          # ファイル名（拡張子なし）。うち窓の --mode にも使う
    name: str         # Mozc に入れるときの辞書名
    desc: str
    default: bool     # 最初からチェックを入れておくか


PACKS = [
    Pack("houritsu", "司法書士試験の法律用語",
         "所有権移転登記・表見代理・詐害行為取消権など、試験でよく使う言葉", True),
    Pack("linux", "Linux用語",
         "ubuntu→Ubuntu、くのっぴっくす→Knoppix など、ディストリ・コマンド・ソフトの名前", True),
    Pack("madoseries", "窓シリーズの名前",
         "もじまど→もじ窓、うちまど→うち窓 など", True),
    Pack("kihon", "一般の言葉（大きな辞書）",
         "名詞・人名・地名など約3万8千語。Mozcの標準辞書と重なる言葉も多めです", False),
]


def jisho_dir() -> Path:
    """辞書パックの置き場所。DEBでは /usr/share/mado-jisho"""
    env = os.environ.get("MADO_JISHO_DIR")
    if env and Path(env).is_dir():
        return Path(env)
    system = Path("/usr/share/mado-jisho")
    if system.is_dir():
        return system
    return Path(__file__).resolve().parent.parent / "data" / "mado-jisho"


def pack_file(pack: Pack) -> Path:
    return jisho_dir() / f"{pack.pid}.tsv"


def count_words(pack: Pack) -> int:
    f = pack_file(pack)
    if not f.exists():
        return 0
    n = 0
    with f.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip() and not line.startswith("#"):
                n += 1
    return n
