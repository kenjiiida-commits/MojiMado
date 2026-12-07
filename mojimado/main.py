"""もじ窓の画面"""

import subprocess
import sys
import time
import traceback

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget,
)

from mojimado import APP_ID, APP_NAME, VERSION, actions, detect, fonts, mozcdict, packs, renkei

STYLE = """
QMainWindow { background: #f6f8fb; }
QGroupBox { font-weight: bold; border: 1px solid #c9d3e0; border-radius: 8px;
            margin-top: 14px; padding: 10px; background: white; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; color: #2b4a7a; }
QPushButton { padding: 6px 14px; border-radius: 6px; border: 1px solid #9fb2cc;
              background: #eef3fa; }
QPushButton:hover { background: #dde8f6; }
QPushButton#big { font-size: 16px; font-weight: bold; padding: 10px 24px;
                  background: #2f6fd0; color: white; border: none; }
QPushButton#big:hover { background: #255bb0; }
QPushButton#big:disabled { background: #9db6dc; }
QLabel#ok { color: #1c8a3c; font-weight: bold; }
QLabel#ng { color: #c0392b; font-weight: bold; }
QLabel#info { color: #555; }
QLabel#trial { background: #fff3c4; color: #7a5a00; padding: 6px; border-radius: 6px; }
QFrame#busy { background: #e8f0fc; border-top: 2px solid #2f6fd0; }
"""


class Runner(QObject):
    """手順を1つずつ実行する。お試しモードでは何も変更しない。"""
    log = Signal(str)
    finished = Signal(bool)
    progress = Signal(str, int)   # (いま何をしているか, 0〜100。-1 は「進み具合不明」)

    def __init__(self, steps, trial):
        super().__init__()
        self.steps = list(steps)
        self.trial = trial
        self.index = 0
        self.ok = True
        self.proc = None
        self._buf = ""
        self._last_logged = -10

    def start(self):
        QTimer.singleShot(0, self._next)

    def _next(self):
        if self.index >= len(self.steps):
            self.finished.emit(self.ok)
            return
        step = self.steps[self.index]
        n = f"[{self.index + 1}/{len(self.steps)}]"
        if self.trial:
            self.log.emit(f"{n} {step.label}\n      （お試し）実際には行いません: {step.show}")
            self.index += 1
            QTimer.singleShot(150, self._next)
            return
        self.log.emit(f"{n} {step.label} …")
        self.progress.emit(f"{n} {step.label}", -1)
        if step.kind == "py":
            try:
                msg = step.payload()
                self.log.emit(f"      ○ {msg}")
            except Exception as e:
                self.ok = False
                self.log.emit(f"      × うまくいきませんでした: {e}")
            self.index += 1
            QTimer.singleShot(0, self._next)
        else:
            self.proc = QProcess(self)
            self.proc.setProcessChannelMode(QProcess.MergedChannels)
            self.proc.readyReadStandardOutput.connect(self._read)
            self.proc.finished.connect(self._done)
            self.proc.errorOccurred.connect(self._error)
            args = list(step.payload[1:])
            if "apt-get" in args:
                # apt の進み具合を「dlstatus:」「pmstatus:」の行で受け取る
                i = args.index("apt-get") + 1
                args[i:i] = ["-o", "APT::Status-Fd=1"]
            self._buf = ""
            self._last_logged = -10
            self.proc.start(step.payload[0], args)

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput()).decode(errors="ignore")
        *lines, self._buf = self._buf.split("\n")
        for line in lines:
            line = line.rstrip()
            if not line.strip():
                continue
            if line.startswith(("dlstatus:", "pmstatus:")):
                self._apt_status(line)
            else:
                self.log.emit("      " + line)

    def _apt_status(self, line):
        parts = line.split(":", 3)
        if len(parts) < 4:
            return
        kind, _, pct, msg = parts
        try:
            pct = float(pct)
        except ValueError:
            return
        if kind == "dlstatus":
            overall, phase = pct * 0.6, "ダウンロード中"
        else:
            overall, phase = 60 + pct * 0.4, "インストール中"
        n = f"[{self.index + 1}/{len(self.steps)}]"
        self.progress.emit(f"{n} {phase}: {msg}", int(overall))
        if overall - self._last_logged >= 10:
            self._last_logged = overall
            self.log.emit(f"      … {phase} {pct:.0f}%")

    def _done(self, code, _status):
        if code == 0:
            self.log.emit("      ○ できました")
        else:
            self.ok = False
            if code in (126, 127) and self.steps[self.index].payload[0] == "pkexec":
                self.log.emit("      × パスワード入力がキャンセルされたか、許可されませんでした")
            else:
                self.log.emit(f"      × うまくいきませんでした（終了コード {code}）")
        self.index += 1
        QTimer.singleShot(0, self._next)

    def _error(self, err):
        if err == QProcess.FailedToStart:
            self.ok = False
            self.log.emit(f"      × コマンドが見つかりません: {self.steps[self.index].payload[0]}")
            self.index += 1
            QTimer.singleShot(0, self._next)


class MainWindow(QMainWindow):
    def __init__(self, trial=False, page=None):
        super().__init__()
        self.start_page = page
        self.setWindowTitle(f"{APP_NAME} v{VERSION} — 日本語入力をかんたん設定")
        self.setWindowIcon(QIcon.fromTheme(APP_ID))
        self.resize(760, 860)
        self.runner = None
        self.status = None

        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer = QWidget()
        ol = QVBoxLayout(outer)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(0)
        ol.addWidget(scroll, 1)
        # 作業中だけ出る、画面下の進み具合バー
        self.busy_bar = QFrame()
        self.busy_bar.setObjectName("busy")
        bl = QVBoxLayout(self.busy_bar)
        bl.setContentsMargins(14, 8, 14, 10)
        self.busy_label = QLabel()
        self.busy_label.setWordWrap(True)
        self.busy_progress = QProgressBar()
        self.busy_progress.setTextVisible(True)
        bl.addWidget(self.busy_label)
        bl.addWidget(self.busy_progress)
        self.busy_bar.hide()
        ol.addWidget(self.busy_bar)
        self.setCentralWidget(outer)
        self.busy_timer = QTimer(self)
        self.busy_timer.timeout.connect(self._tick)
        self.busy_started = 0
        self.busy_text = ""
        lay = QVBoxLayout(body)
        lay.setContentsMargins(18, 14, 18, 18)

        title = QLabel(f"<span style='font-size:22px;font-weight:bold;color:#2b4a7a'>"
                       f"{APP_NAME}</span>　<span style='color:#666'>"
                       f"日本語が打てるようにする窓</span>")
        lay.addWidget(title)

        top = QHBoxLayout()
        self.trial_box = QCheckBox("お試しモード（何も変更せず、やることだけ見る）")
        self.trial_box.setChecked(trial)
        self.trial_box.toggled.connect(self._update_trial_label)
        top.addWidget(self.trial_box)
        top.addStretch()
        lay.addLayout(top)
        self.trial_label = QLabel("お試しモード中です。ボタンを押しても、パソコンの設定は変わりません。")
        self.trial_label.setObjectName("trial")
        lay.addWidget(self.trial_label)

        # 1. 今の状態
        self.status_box = QGroupBox("① 今の状態")
        self.status_grid = QGridLayout(self.status_box)
        lay.addWidget(self.status_box)

        # 2. おまかせ設定
        setup = self.setup_box = QGroupBox("② おまかせ設定")
        sl = QVBoxLayout(setup)
        sl.addWidget(QLabel("日本語入力のしくみ:"))
        fw_row = QHBoxLayout()
        self.rb_ibus = QRadioButton("IBus（Ubuntu標準）")
        self.rb_fcitx = QRadioButton("Fcitx5（KDEなど）")
        self.fw_group = QButtonGroup(self)
        self.fw_group.addButton(self.rb_ibus)
        self.fw_group.addButton(self.rb_fcitx)
        self.rb_ibus.toggled.connect(self._update_options)
        fw_row.addWidget(self.rb_ibus)
        fw_row.addWidget(self.rb_fcitx)
        fw_row.addStretch()
        sl.addLayout(fw_row)
        self.fw_hint = QLabel()
        self.fw_hint.setObjectName("info")
        sl.addWidget(self.fw_hint)

        self.cb_install = QCheckBox("Mozc（日本語変換）を入れる")
        self.cb_keys = QCheckBox("半角/全角キーで日本語と英字を切り替えられるようにする")
        self.cb_only = QCheckBox("　└ Mozc を入力ソースの一番目にして、すぐ日本語が打てるようにする（おすすめ）")
        self.cb_hira = QCheckBox("Mozc を最初からひらがなで始める（英字のまま問題を防ぐ）")
        for cb in (self.cb_install, self.cb_keys, self.cb_only, self.cb_hira):
            cb.setChecked(True)
            sl.addWidget(cb)
        self.cb_keys.toggled.connect(self._update_options)

        btn_row = QHBoxLayout()
        self.go_btn = QPushButton("おまかせで設定する")
        self.go_btn.setObjectName("big")
        self.go_btn.clicked.connect(self.run_setup)
        btn_row.addStretch()
        btn_row.addWidget(self.go_btn)
        btn_row.addStretch()
        sl.addLayout(btn_row)
        lay.addWidget(setup)

        # 3. 記録
        logbox = QGroupBox("③ やったこと")
        ll = QVBoxLayout(logbox)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(170)
        self.log.setFont(QFont("Monospace", 9))
        ll.addWidget(self.log)
        lay.addWidget(logbox)

        # 4. ためし打ち
        test = QGroupBox("④ ためし打ち")
        tl = QVBoxLayout(test)
        self.test_hint = QLabel()
        self.test_hint.setWordWrap(True)
        tl.addWidget(self.test_hint)
        self.test_edit = QLineEdit()
        self.test_edit.setPlaceholderText("ここをクリックして、日本語を打ってみよう（例: にほんご → 日本語）")
        self.test_edit.setMinimumHeight(36)
        f = self.test_edit.font()
        f.setPointSize(f.pointSize() + 3)
        self.test_edit.setFont(f)
        tl.addWidget(self.test_edit)
        lay.addWidget(test)

        # 5. 辞書パック
        jisho = self.jisho_box = QGroupBox("⑤ 辞書パック（Mozcに言葉を追加）")
        jl = QVBoxLayout(jisho)
        jl.addWidget(QLabel("入れたい辞書を選んでください。自分で登録した単語は消えません。"))
        self.pack_boxes = {}
        for pk in packs.PACKS:
            cb = QCheckBox()
            cb.setChecked(pk.default)
            self.pack_boxes[pk.pid] = cb
            jl.addWidget(cb)
            d = QLabel(f"　　{pk.desc}")
            d.setObjectName("info")
            d.setWordWrap(True)
            jl.addWidget(d)
        jrow = QHBoxLayout()
        self.pack_add_btn = QPushButton("選んだ辞書をMozcに入れる")
        self.pack_add_btn.clicked.connect(self.run_pack_install)
        self.pack_del_btn = QPushButton("選んだ辞書を外す")
        self.pack_del_btn.clicked.connect(self.run_pack_remove)
        self.pack_manual_btn = QPushButton("手動で入れる")
        self.pack_manual_btn.setToolTip("Mozcの辞書ツールと辞書ファイルの場所を開きます")
        self.pack_manual_btn.clicked.connect(self.open_manual_import)
        for b in (self.pack_add_btn, self.pack_del_btn, self.pack_manual_btn):
            jrow.addWidget(b)
        jrow.addStretch()
        jl.addLayout(jrow)
        self.pack_hint = QLabel()
        self.pack_hint.setObjectName("info")
        self.pack_hint.setWordWrap(True)
        jl.addWidget(self.pack_hint)
        lay.addWidget(jisho)

        # 6. フォント
        fbox = self.font_box = QGroupBox("⑥ フォント（Windowsに似た文字）")
        fl = QVBoxLayout(fbox)
        note = QLabel("Windowsのフォントはライセンスの都合でコピーできないので、"
                      "無料で使える似たフォントを入れます。")
        note.setWordWrap(True)
        fl.addWidget(note)
        self.font_boxes = {}
        self.font_samples = {}
        for fs in fonts.FONT_SETS:
            cb = QCheckBox()
            cb.setChecked(fs.default)
            self.font_boxes[fs.fid] = cb
            fl.addWidget(cb)
            d = QLabel(f"　　{fs.instead_of}。{fs.desc}")
            d.setObjectName("info")
            d.setWordWrap(True)
            fl.addWidget(d)
            s = QLabel()
            s.setWordWrap(True)
            self.font_samples[fs.fid] = s
            fl.addWidget(s)
        self.cb_alias = QCheckBox("「MS ゴシック」「メイリオ」などの名前を、似たフォントで表示する（おすすめ）")
        self.cb_alias.setChecked(True)
        fl.addWidget(self.cb_alias)
        frow = QHBoxLayout()
        self.font_add_btn = QPushButton("選んだフォントを入れる")
        self.font_add_btn.clicked.connect(self.run_font_install)
        self.font_alias_del_btn = QPushButton("置き換え設定を外す")
        self.font_alias_del_btn.clicked.connect(self.run_font_alias_remove)
        frow.addWidget(self.font_add_btn)
        frow.addWidget(self.font_alias_del_btn)
        frow.addStretch()
        fl.addLayout(frow)
        self.font_hint = QLabel()
        self.font_hint.setObjectName("info")
        self.font_hint.setWordWrap(True)
        fl.addWidget(self.font_hint)
        lay.addWidget(fbox)

        # 7. うち窓
        uchi = self.uchi_box = QGroupBox("⑦ タイピング練習（うち窓）")
        ul = QHBoxLayout(uchi)
        self.uchi_mode = QComboBox()
        for mode, label in renkei.UCHI_MODES:
            self.uchi_mode.addItem(label, mode)
        self.uchi_btn = QPushButton("うち窓で練習する")
        self.uchi_btn.clicked.connect(self.open_uchimado)
        ul.addWidget(self.uchi_mode)
        ul.addWidget(self.uchi_btn)
        ul.addStretch()
        lay.addWidget(uchi)

        # 7. 困ったとき
        help_box = QGroupBox("⑧ 困ったとき")
        hl = QVBoxLayout(help_box)
        help_text = QLabel(
            "・設定したのに日本語にならない → <b>一度ログアウトして入り直す</b>と、確実に反映されます。<br>"
            "・画面右上に「あ」「A」が出ていれば、日本語入力は動いています。<br>"
            "・英語キーボード（US）の人は、<b>Super（Windows）キー＋スペース</b>で切り替えます。<br>"
            "・元の設定に戻したいときは、下の「元に戻す」を押してください。")
        help_text.setWordWrap(True)
        help_text.setTextFormat(Qt.RichText)
        hl.addWidget(help_text)
        hrow = QHBoxLayout()
        self.mozc_btn = QPushButton("Mozcの細かい設定を開く")
        self.mozc_btn.clicked.connect(self.open_mozc_settings)
        self.restore_btn = QPushButton("元に戻す")
        self.restore_btn.clicked.connect(self.run_restore)
        self.logout_btn = QPushButton("ログアウトする")
        self.logout_btn.clicked.connect(self.logout)
        for b in (self.mozc_btn, self.restore_btn, self.logout_btn):
            hrow.addWidget(b)
        hrow.addStretch()
        hl.addLayout(hrow)
        lay.addWidget(help_box)
        lay.addStretch()

        self.refresh()
        self._update_trial_label()
        if self.start_page:
            QTimer.singleShot(200, lambda: self.go_page(self.start_page))

    def go_page(self, page):
        """--page=fonts などで、その場所までスクロールして目立たせる"""
        box = {"input": self.setup_box, "fonts": self.font_box,
               "dict": self.jisho_box, "typing": self.uchi_box}.get(page)
        if box is None:
            return
        self.scroll.verticalScrollBar().setValue(max(0, box.y() - 10))
        box.setStyleSheet("QGroupBox { border: 2px solid #2f6fd0; }")
        QTimer.singleShot(2500, lambda: box.setStyleSheet(""))

    # ---------- 表示 ----------

    def _update_trial_label(self):
        self.trial_label.setVisible(self.trial_box.isChecked())

    def _update_options(self):
        ibus = self.rb_ibus.isChecked()
        self.cb_hira.setEnabled(ibus)
        self.cb_only.setEnabled(ibus and self.cb_keys.isChecked() and detect.is_gnome())
        if self.status:
            rec = "IBus" if self.status.recommended == "ibus" else "Fcitx5"
            self.fw_hint.setText(f"このパソコンでは {rec} がおすすめです。迷ったらそのままでOK。")

    def refresh(self):
        self.status = detect.collect()
        grid = self.status_grid
        while grid.count():
            w = grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for row, c in enumerate(self.status.checks):
            mark = QLabel("○" if c.ok else "×" if c.ok is False else "・")
            mark.setObjectName("ok" if c.ok else "ng" if c.ok is False else "info")
            name = QLabel(c.label)
            val = QLabel(c.value)
            val.setWordWrap(True)
            if c.hint and c.ok is False:
                val.setToolTip(c.hint)
                val.setText(f"{c.value}<br><span style='color:#888;font-size:11px'>{c.hint}</span>")
            grid.addWidget(mark, row, 0)
            grid.addWidget(name, row, 1)
            grid.addWidget(val, row, 2)
        grid.setColumnStretch(2, 1)
        again = QPushButton("もう一度しらべる")
        again.clicked.connect(self.refresh)
        grid.addWidget(again, len(self.status.checks), 2, Qt.AlignRight)

        if self.runner is None:
            (self.rb_ibus if self.status.recommended == "ibus" else self.rb_fcitx).setChecked(True)
        if self.status.layout == "us":
            self.test_hint.setText("Super（Windows）キー＋スペースで日本語と英字を切り替えて、打ってみましょう。")
        else:
            self.test_hint.setText("<b>半角/全角</b>キーを押して日本語に切り替えて、打ってみましょう。")
        self.restore_btn.setEnabled(actions.has_backup())
        self._update_options()
        self._refresh_packs()
        self._refresh_fonts()
        renkei.write_status(self.status)

    def _refresh_fonts(self):
        db_families = set(QFontDatabase.families())
        for fs in fonts.FONT_SETS:
            ok = fonts.installed(fs)
            self.font_boxes[fs.fid].setText(f"{fs.name}{'　✔ 入っています' if ok else ''}")
            fam = next((f for f in fs.families if f in db_families), None)
            s = self.font_samples[fs.fid]
            if fam:
                s.setText("　　" + fs.sample)
                s.setFont(QFont(fam, 12))
                s.show()
            else:
                s.hide()
        self.font_add_btn.setEnabled(self.runner is None)
        self.font_alias_del_btn.setEnabled(fonts.aliases_enabled() and self.runner is None)
        self.font_hint.setText(
            "置き換え設定: " + ("オン" if fonts.aliases_enabled() else "オフ")
            + "。入れたあと、開いているソフト（LibreOfficeなど）は一度閉じて開き直してください。")

    def _refresh_packs(self):
        installed = set(mozcdict.installed_packs())
        for pk in packs.PACKS:
            n = packs.count_words(pk)
            mark = "　✔ 入っています" if pk.name in installed else ""
            self.pack_boxes[pk.pid].setText(f"{pk.name}（{n:,}語）{mark}")
        mozc_ok = detect.package_installed("ibus-mozc") or detect.package_installed("fcitx5-mozc")
        self.pack_add_btn.setEnabled(mozc_ok and self.runner is None)
        self.pack_del_btn.setEnabled(bool(installed) and self.runner is None)
        if not mozc_ok:
            self.pack_hint.setText("先に②の「おまかせで設定する」でMozcを入れてください。")
        else:
            self.pack_hint.setText(f"辞書の保存場所: {mozcdict.db_path()}（入れる前に自動でバックアップします）")

    def add_log(self, text):
        self.log.appendPlainText(text)
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

    # ---------- 実行 ----------

    def _run(self, steps, title):
        if self.runner is not None:
            return
        if not steps:
            self.add_log("やることはありません。もう設定済みのようです。")
            return
        trial = self.trial_box.isChecked()
        self.add_log(f"── {title}{'（お試し）' if trial else ''} ──")
        self.go_btn.setEnabled(False)
        self.restore_btn.setEnabled(False)
        self.pack_add_btn.setEnabled(False)
        self.pack_del_btn.setEnabled(False)
        self.font_add_btn.setEnabled(False)
        self.font_alias_del_btn.setEnabled(False)
        self.runner = Runner(steps, trial)
        self.runner.log.connect(self.add_log)
        self.runner.progress.connect(self._on_progress)
        self.runner.finished.connect(lambda ok: self._finished(ok, trial))
        self.busy_started = time.monotonic()
        self.busy_text = title
        self.busy_progress.setRange(0, 0)
        self.busy_bar.show()
        self.busy_timer.start(1000)
        self._tick()
        self.runner.start()

    def run_setup(self):
        fw = "ibus" if self.rb_ibus.isChecked() else "fcitx5"
        if not self.trial_box.isChecked() and self.status and self.status.framework \
                and self.status.framework != fw:
            r = QMessageBox.question(
                self, APP_NAME,
                "今使っている入力のしくみとは別のものを選んでいます。\n"
                "切り替えてもよいですか？（ログアウト後に切り替わります）")
            if r != QMessageBox.Yes:
                return
        steps = actions.build_steps(
            fw,
            install=self.cb_install.isChecked(),
            keys=self.cb_keys.isChecked(),
            only_mozc=self.cb_only.isChecked() and self.cb_only.isEnabled(),
            hiragana=self.cb_hira.isChecked() and fw == "ibus",
            layout=self.status.layout if self.status else "",
        )
        self._run(steps, "おまかせ設定")

    def run_restore(self):
        r = QMessageBox.question(self, APP_NAME,
                                 "もじ窓が変えた設定を、元に戻しますか？\n"
                                 "（入れたMozcはそのまま残ります）")
        if r == QMessageBox.Yes:
            self._run(actions.build_restore_steps(), "元に戻す")

    def _on_progress(self, text, pct):
        self.busy_text = text
        if pct < 0:
            self.busy_progress.setRange(0, 0)       # 動き続ける縞模様（進み具合不明）
        else:
            self.busy_progress.setRange(0, 100)
            self.busy_progress.setValue(pct)
        self._tick()

    def _tick(self):
        sec = int(time.monotonic() - self.busy_started)
        m, s = divmod(sec, 60)
        el = f"{m}分{s:02d}秒" if m else f"{s}秒"
        self.busy_label.setText(f"<b>作業中です。そのままお待ちください</b>（経過 {el}）<br>{self.busy_text}")

    def _finished(self, ok, trial):
        self.busy_timer.stop()
        self.busy_bar.hide()
        self.runner = None
        self.go_btn.setEnabled(True)
        if trial:
            self.add_log("お試しなので、何も変更していません。\n")
        elif ok:
            self.add_log("すべて終わりました。下の「ためし打ち」で打ってみてください。\n"
                         "うまくいかなければ、一度ログアウトして入り直してください。\n")
        else:
            self.add_log("うまくいかなかった作業があります。上の × の行を見てください。\n")
        self.refresh()

    # ---------- 辞書パック ----------

    def _selected_packs(self):
        return [pk for pk in packs.PACKS if self.pack_boxes[pk.pid].isChecked()]

    def run_pack_install(self):
        sel = self._selected_packs()
        if not sel:
            self.add_log("入れる辞書が選ばれていません。")
            return
        missing = [pk.name for pk in sel if not packs.pack_file(pk).exists()]
        if missing:
            self.add_log("辞書ファイルが見つかりません: " + "、".join(missing))
            return
        items = [(pk.name, str(packs.pack_file(pk))) for pk in sel]
        names = "、".join(pk.name for pk in sel)
        step = actions.Step(f"辞書をMozcに入れる（{names}）", "py",
                            lambda: mozcdict.install_packs(items),
                            f"{mozcdict.db_path()} に {names} を追加")
        self._run([step], "辞書パック")

    def run_pack_remove(self):
        installed = set(mozcdict.installed_packs())
        sel = [pk.name for pk in self._selected_packs() if pk.name in installed]
        if not sel:
            self.add_log("選んだ辞書のうち、入っているものはありません。")
            return
        if not self.trial_box.isChecked():
            r = QMessageBox.question(self, APP_NAME, "次の辞書をMozcから外しますか？\n" + "\n".join(sel))
            if r != QMessageBox.Yes:
                return
        step = actions.Step("辞書をMozcから外す（" + "、".join(sel) + "）", "py",
                            lambda: mozcdict.remove_packs(sel), "、".join(sel) + " を外す")
        self._run([step], "辞書パック")

    def open_manual_import(self):
        opened = False
        try:
            subprocess.Popen(["/usr/lib/mozc/mozc_tool", "--mode=dictionary_tool"],
                             start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            opened = True
        except FileNotFoundError:
            pass
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(packs.jisho_dir())))
        QMessageBox.information(
            self, APP_NAME,
            ("Mozcの辞書ツールを開きました。\n\n" if opened else "") +
            "1. 辞書ツールの「管理」→「新規辞書にインポート」を選びます\n"
            "2. 開いたフォルダの辞書ファイル（.tsv）を選びます\n"
            "3. 辞書の名前を付けて「インポート」を押します\n"
            "4. 最後に「保存」を押して閉じれば完了です")

    # ---------- フォント ----------

    def run_font_install(self):
        sel = [fs for fs in fonts.FONT_SETS if self.font_boxes[fs.fid].isChecked()]
        steps = fonts.build_steps(sel, aliases=self.cb_alias.isChecked())
        self._run(steps, "フォント")

    def run_font_alias_remove(self):
        step = actions.Step("フォントの置き換え設定を外す", "py", fonts.remove_aliases,
                            f"{fonts.FONTCONFIG_FILE} を消す")
        self._run([step], "フォント")

    # ---------- うち窓 ----------

    def open_uchimado(self):
        mode = self.uchi_mode.currentData()
        if renkei.uchimado_installed():
            renkei.launch_uchimado(mode)
            self.add_log(f"うち窓を開きました（{self.uchi_mode.currentText()}）")
            return
        r = QMessageBox.question(
            self, APP_NAME,
            "うち窓（タイピング練習）はまだ入っていません。\n"
            "うち窓のページを開きますか？")
        if r == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl(renkei.UCHIMADO_URL))

    # ---------- その他のボタン ----------

    def open_mozc_settings(self):
        for cmd in (["/usr/lib/mozc/mozc_tool", "--mode=config_dialog"],
                    ["fcitx5-config-qt"]):
            try:
                subprocess.Popen(cmd, start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except FileNotFoundError:
                continue
        QMessageBox.information(self, APP_NAME,
                                "設定画面が見つかりません。先に「おまかせで設定する」でMozcを入れてください。")

    def logout(self):
        r = QMessageBox.question(self, APP_NAME,
                                 "ログアウトします。開いている作業は保存しましたか？")
        if r == QMessageBox.Yes:
            for cmd in (["gnome-session-quit", "--logout", "--no-prompt"],
                        ["qdbus", "org.kde.Shutdown", "/Shutdown", "logout"]):
                try:
                    subprocess.Popen(cmd)
                    return
                except FileNotFoundError:
                    continue


def run():
    if "--status" in sys.argv:
        # 画面を出さずに状態を調べて status.json を書く（うち窓などから使う）
        import json
        data = renkei.write_status(detect.collect())
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setStyleSheet(STYLE)
    trial = "--trial" in sys.argv or "--otameshi" in sys.argv
    page = None
    for a in sys.argv[1:]:
        if a.startswith("--page="):
            page = a.split("=", 1)[1]
    try:
        w = MainWindow(trial=trial, page=page)
    except Exception:
        QMessageBox.critical(None, APP_NAME, traceback.format_exc())
        return 1
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(run())
