"""Mozc のユーザー辞書（user_dictionary.db）を読み書きする。

user_dictionary.db は Mozc の UserDictionaryStorage（protobuf）をそのまま
保存したファイル。外部ライブラリを使わず、必要な分だけ自前で読み書きする。

  UserDictionaryStorage { 1: version, 2: repeated UserDictionary }
  UserDictionary        { 1: id, 3: name, 4: repeated Entry }
  Entry                 { 1: key(読み), 2: value(単語), 4: comment, 5: pos(品詞) }

もじ窓が入れた辞書は名前の頭に「もじ窓:」を付けて区別し、
利用者が自分で作った辞書には手を触れない。
"""

import os
import random
import shutil
import subprocess
from pathlib import Path

PACK_PREFIX = "もじ窓:"

# 品詞の名前 → Mozc の番号（user_dictionary_storage.proto の PosType）
POS = {
    "品詞なし": 0, "名詞": 1, "短縮よみ": 2, "サジェストのみ": 3, "固有名詞": 4,
    "人名": 5, "姓": 6, "名": 7, "組織": 8, "地名": 9, "名詞サ変": 10,
    "名詞形動": 11, "数": 12, "アルファベット": 13, "記号": 14, "顔文字": 15,
    "副詞": 16, "連体詞": 17, "接続詞": 18, "感動詞": 19, "接頭語": 20,
    "助数詞": 21, "接尾一般": 22, "接尾人名": 23, "接尾地名": 24,
    "形容詞": 40, "終助詞": 41, "句読点": 42, "独立語": 43, "抑制単語": 44,
}

MAX_DICTIONARIES = 100
MAX_ENTRIES = 1_000_000


# ---------- 保存場所 ----------

def db_path() -> Path:
    home = Path.home()
    new = home / ".config" / "mozc" / "user_dictionary.db"
    old = home / ".mozc" / "user_dictionary.db"
    if not new.parent.exists() and old.parent.exists():
        return old
    return new


# ---------- protobuf の最小限の実装 ----------

def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(data: bytes, i: int):
    shift = 0
    result = 0
    while True:
        if i >= len(data):
            raise ValueError("壊れたデータです（varint）")
        b = data[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _fields(data: bytes):
    """(番号, 型, 値, 生のバイト列) を順に返す"""
    i = 0
    while i < len(data):
        start = i
        tag, i = _read_varint(data, i)
        num, wt = tag >> 3, tag & 7
        if wt == 0:
            val, i = _read_varint(data, i)
        elif wt == 1:
            val = data[i:i + 8]
            i += 8
        elif wt == 2:
            ln, i = _read_varint(data, i)
            val = data[i:i + ln]
            i += ln
        elif wt == 5:
            val = data[i:i + 4]
            i += 4
        else:
            raise ValueError(f"知らない形式です（wire type {wt}）")
        if i > len(data):
            raise ValueError("壊れたデータです（長さ）")
        yield num, wt, val, data[start:i]


def _key(num, wt):
    return _varint((num << 3) | wt)


def _bytes_field(num, b: bytes):
    return _key(num, 2) + _varint(len(b)) + b


def _str_field(num, s: str):
    return _bytes_field(num, s.encode("utf-8"))


def _int_field(num, n: int):
    return _key(num, 0) + _varint(n)


# ---------- 読み込み ----------

class Storage:
    """user_dictionary.db の中身。知らない部分は生のまま残して書き戻す。"""

    def __init__(self):
        self.head = b""          # 辞書以外のトップレベル項目（version など）
        self.dictionaries = []   # dict(raw, id, name, count)

    @classmethod
    def load(cls, path: Path):
        st = cls()
        if not path.exists() or path.stat().st_size == 0:
            return st
        data = path.read_bytes()
        for num, wt, val, raw in _fields(data):
            if num == 2 and wt == 2:
                st.dictionaries.append(_parse_dictionary(val, raw))
            else:
                st.head += raw
        return st

    def names(self):
        return [d["name"] for d in self.dictionaries]

    def pack_names(self):
        return [n[len(PACK_PREFIX):] for n in self.names() if n.startswith(PACK_PREFIX)]

    def to_bytes(self) -> bytes:
        return self.head + b"".join(d["raw"] for d in self.dictionaries)


def _parse_dictionary(val: bytes, raw: bytes):
    d = {"raw": raw, "id": 0, "name": "", "count": 0}
    for num, wt, v, _ in _fields(val):
        if num == 1 and wt == 0:
            d["id"] = v
        elif num == 3 and wt == 2:
            d["name"] = v.decode("utf-8", errors="replace")
        elif num == 4 and wt == 2:
            d["count"] += 1
    return d


# ---------- 辞書パックのファイル ----------

def read_pack_file(path: Path):
    """読み<TAB>単語<TAB>品詞<TAB>コメント の TSV を読む"""
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 2 or not cols[0] or not cols[1]:
            continue
        pos = POS.get(cols[2].strip(), 1) if len(cols) > 2 else 1
        comment = cols[3] if len(cols) > 3 else ""
        entries.append((cols[0][:300], cols[1][:300], pos, comment[:300]))
    return entries


def build_dictionary(dict_id: int, name: str, entries) -> bytes:
    body = _int_field(1, dict_id) + _str_field(3, name)
    for key, value, pos, comment in entries:
        e = _str_field(1, key) + _str_field(2, value)
        if comment:
            e += _str_field(4, comment)
        e += _int_field(5, pos)
        body += _bytes_field(4, e)
    return _bytes_field(2, body)


def _new_id(used):
    while True:
        n = random.getrandbits(63)
        if n and n not in used:
            return n


# ---------- 実際の作業 ----------

def dictionary_tool_running():
    r = subprocess.run(["pgrep", "-f", "mozc_tool.*dictionary"], capture_output=True)
    return r.returncode == 0


def _write_atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".mojimado-tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _backup_once(path: Path):
    bak = path.with_name(path.name + ".mojimado-bak")
    if path.exists() and not bak.exists():
        shutil.copy2(path, bak)
    return bak


def restart_mozc_server():
    """Mozc のサーバーを止める。次に文字を打つと自動で起動し、辞書を読み直す。"""
    subprocess.run(["pkill", "-x", "mozc_server"], capture_output=True)


def install_packs(packs):
    """packs: [(表示名, ファイルのパス)]。同じ名前の辞書があれば入れ替える。"""
    if dictionary_tool_running():
        raise RuntimeError("Mozcの辞書ツールが開いています。閉じてからもう一度お試しください")
    path = db_path()
    st = Storage.load(path)
    _backup_once(path)

    targets = {PACK_PREFIX + name for name, _ in packs}
    st.dictionaries = [d for d in st.dictionaries if d["name"] not in targets]
    if len(st.dictionaries) + len(packs) > MAX_DICTIONARIES:
        raise RuntimeError(f"Mozcの辞書は{MAX_DICTIONARIES}個までです")

    used = {d["id"] for d in st.dictionaries}
    messages = []
    for name, file in packs:
        entries = read_pack_file(Path(file))
        if len(entries) > MAX_ENTRIES:
            entries = entries[:MAX_ENTRIES]
        new_id = _new_id(used)
        used.add(new_id)
        raw = build_dictionary(new_id, PACK_PREFIX + name, entries)
        st.dictionaries.append({"raw": raw, "id": new_id,
                                "name": PACK_PREFIX + name, "count": len(entries)})
        messages.append(f"{name}（{len(entries):,}語）")

    _write_atomic(path, st.to_bytes())
    # 書いたものを読み直して確かめる
    check = Storage.load(path)
    for name, _ in packs:
        if PACK_PREFIX + name not in check.names():
            raise RuntimeError("書き込んだ辞書が見つかりません")
    restart_mozc_server()
    return "Mozcに入れました: " + "、".join(messages)


def remove_packs(names):
    if dictionary_tool_running():
        raise RuntimeError("Mozcの辞書ツールが開いています。閉じてからもう一度お試しください")
    path = db_path()
    st = Storage.load(path)
    targets = {PACK_PREFIX + n for n in names}
    before = len(st.dictionaries)
    st.dictionaries = [d for d in st.dictionaries if d["name"] not in targets]
    if len(st.dictionaries) == before:
        return "外す辞書はありませんでした"
    _backup_once(path)
    _write_atomic(path, st.to_bytes())
    restart_mozc_server()
    return "Mozcから外しました: " + "、".join(names)


def installed_packs():
    try:
        return Storage.load(db_path()).pack_names()
    except Exception:
        return []
