#!/bin/bash
# もじ窓の DEB パッケージを作る
set -e
cd "$(dirname "$0")"

VERSION=$(python3 -c "import mojimado; print(mojimado.VERSION)")
PKG=mojimado
BUILD=build/${PKG}_${VERSION}_all
rm -rf "$BUILD"

mkdir -p "$BUILD/DEBIAN" \
         "$BUILD/usr/lib/$PKG" \
         "$BUILD/usr/bin" \
         "$BUILD/usr/share/applications" \
         "$BUILD/usr/share/icons/hicolor/scalable/apps" \
         "$BUILD/usr/share/doc/$PKG" \
         "$BUILD/usr/share/mado-jisho"

cp -r mojimado "$BUILD/usr/lib/$PKG/"
find "$BUILD" -name "__pycache__" -prune -exec rm -rf {} +

cat > "$BUILD/usr/bin/$PKG" <<'EOF'
#!/bin/sh
export PYTHONPATH=/usr/lib/mojimado
exec python3 -m mojimado "$@"
EOF
chmod 755 "$BUILD/usr/bin/$PKG"

cp data/mojimado.desktop "$BUILD/usr/share/applications/"
cp data/mojimado.svg "$BUILD/usr/share/icons/hicolor/scalable/apps/"
cp LICENSE "$BUILD/usr/share/doc/$PKG/copyright"
# 窓シリーズ共通の辞書パック（うち窓も使う）
cp data/mado-jisho/*.tsv "$BUILD/usr/share/mado-jisho/"

# アプリセンターで文字化けしないよう、説明は英語
cat > "$BUILD/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets, policykit-1 | pkexec
Recommends: im-config, fontconfig
Maintainer: Kenji Iida <kenjiiida-commits@users.noreply.github.com>
Homepage: https://github.com/kenjiiida-commits/MojiMado
Description: Easy Japanese input setup for Ubuntu
 MojiMado checks your Japanese input status (IBus or Fcitx5),
 installs Mozc, enables the Hankaku/Zenkaku key, and makes Mozc
 start in Hiragana mode. It also adds dictionary packs (legal terms,
 Linux terms and more) to the Mozc user dictionary with one click,
 installs free fonts similar to Windows fonts (BIZ UD, IPAex, Noto CJK,
 Liberation, Carlito) with font name substitution for Windows documents,
 and links to UchiMado, the typing practice app.
 Includes a trial mode that changes nothing and a restore button.
 Part of the Mado series.
EOF

cat > "$BUILD/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
EOF
chmod 755 "$BUILD/DEBIAN/postinst"

dpkg-deb --root-owner-group --build "$BUILD" "build/${PKG}_${VERSION}_all.deb"
echo "できました: build/${PKG}_${VERSION}_all.deb"
