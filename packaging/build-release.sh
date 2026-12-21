#!/usr/bin/env bash
# Build RPM, deb and AppImage for the version in mibuds_probe/__init__.py.
# Internal files (HANDOFF.md, __pycache__, *.pyc) are always excluded.
#
# Usage: packaging/build-release.sh [--publish] [--skip-sign] [--skip-appimage]
#   --publish        copy artifacts into packed/ (archiving older versions) and refresh SHA256SUMS
#   --skip-sign      leave the RPM unsigned
#   --skip-appimage  skip the AppImage step (useful offline); cannot publish without it
#
# Environment:
#   OUT            release root (default: /home/hans/Projects/MibudsController Linux)
#   WORK           build work dir (default: /tmp/mibuds-build-<version>)
#   SIGN_KEY       RPM signing key fingerprint
#   APPIMAGETOOL   path to appimagetool-x86_64.AppImage
#   APPIMAGETOOL_DOWNLOAD=1  try downloading appimagetool when not found (otherwise use mksquashfs assembly)
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${OUT:-/home/hans/Projects/MibudsController Linux}"
PACKED="$OUT/packed"
SIGN_KEY="${SIGN_KEY:-EAC41C9F4C8C63F97F98710A7CCBE5B4D4FED2BE}"
DIST=".fc45"
PUBLISH=0
SKIP_SIGN=0
SKIP_APPIMAGE=0

for arg in "$@"; do
    case "$arg" in
        --publish) PUBLISH=1 ;;
        --skip-sign) SKIP_SIGN=1 ;;
        --skip-appimage) SKIP_APPIMAGE=1 ;;
        -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$SRC/mibuds_probe/__init__.py")"
if [ -z "$VERSION" ]; then
    echo "cannot read version from $SRC/mibuds_probe/__init__.py" >&2
    exit 1
fi
WORK="${WORK:-/tmp/mibuds-build-$VERSION}"
rm -rf "$WORK"
mkdir -p "$WORK"
EXCLUDES=(--exclude HANDOFF.md --exclude __pycache__ --exclude '*.pyc' --exclude .git)

# Pick the newest existing package as a template; prefer a different version so
# same-version rebuilds still reuse a clean package skeleton.
latest_template() {
    local pattern="$1" d f pass
    for pass in other any; do
        for d in $(ls -1d "$PACKED"/archive/*/ 2>/dev/null | sort -Vr) "$PACKED"/; do
            for f in "$d"$pattern; do
                [ -f "$f" ] || continue
                if [ "$pass" = other ] && [[ "$f" == *"$VERSION"* ]]; then
                    continue
                fi
                echo "$f"
                return 0
            done
        done
    done
    return 1
}

echo "==> version $VERSION (work dir $WORK)"

# ---------- RPM ----------
echo "==> RPM"
RPMTOP="$WORK/rpmbuild"
mkdir -p "$RPMTOP"/{BUILD,BUILDROOT,RPMS,SRPMS,SOURCES,SPECS} "$RPMTOP/stage/mibuds-controller-$VERSION"
rsync -a "${EXCLUDES[@]}" "$SRC/" "$RPMTOP/stage/mibuds-controller-$VERSION/"
(cd "$RPMTOP/stage" && tar czf "$RPMTOP/SOURCES/mibuds-controller-$VERSION.tar.gz" "mibuds-controller-$VERSION")
rpmbuild --define "_topdir $RPMTOP" --define "dist $DIST" -bb "$SRC/packaging/mibuds-controller.spec" >"$WORK/rpmbuild.log" 2>&1
RPM="$RPMTOP/RPMS/noarch/mibuds-controller-$VERSION-1$DIST.noarch.rpm"
if [ "$SKIP_SIGN" -eq 0 ]; then
    rpmsign --define "_openpgp_sign_id $SIGN_KEY" --addsign "$RPM"
    rpmkeys --checksig "$RPM"
else
    echo "    skipped RPM signing"
fi

# ---------- deb ----------
echo "==> deb"
OLD_DEB="$(latest_template 'mibuds-controller_*-1_amd64.deb')" || { echo "no deb template found under $PACKED" >&2; exit 1; }
DEBROOT="$WORK/debroot"
dpkg-deb -R "$OLD_DEB" "$DEBROOT"
rsync -a --delete "${EXCLUDES[@]}" "$SRC/" "$DEBROOT/usr/lib/mibuds-controller/"
SIZE="$(du -sk "$DEBROOT" | cut -f1)"
sed -i "s/^Version: .*/Version: $VERSION-1/; s/^Installed-Size: .*/Installed-Size: $SIZE/" "$DEBROOT/DEBIAN/control"
DEB="$WORK/mibuds-controller_$VERSION-1_amd64.deb"
dpkg-deb --build --root-owner-group "$DEBROOT" "$DEB" >/dev/null

# ---------- AppImage ----------
APPIMAGE="$WORK/MiBudsController-$VERSION-x86_64.AppImage"
if [ "$SKIP_APPIMAGE" -eq 0 ]; then
    echo "==> AppImage"
    OLD_APP="$(latest_template 'MiBudsController-*-x86_64.AppImage')" || { echo "no AppImage template found under $PACKED" >&2; exit 1; }
    mkdir -p "$WORK/appdir"
    (cd "$WORK/appdir" && "$OLD_APP" --appimage-extract >/dev/null)
    APPROOT="$WORK/appdir/squashfs-root"
    rsync -a --delete "${EXCLUDES[@]}" "$SRC/" "$APPROOT/usr/lib/mibuds-controller/"
    sed -i -E "s/version=\"[^\"]*\" date=\"[^\"]*\"/version=\"$VERSION\" date=\"$(date +%F)\"/" "$APPROOT/usr/share/metainfo/"*.xml
    # The extracted template carries GIR typelibs from the system it was built
    # on; running newer host libraries (e.g. glib 2.90.x update) with stale
    # typelibs corrupts vfunc offsets, so refresh them from this host.
    if [ -d /usr/lib64/girepository-1.0 ]; then
        rsync -a /usr/lib64/girepository-1.0/ "$APPROOT/usr/lib64/girepository-1.0/"
    else
        echo "no /usr/lib64/girepository-1.0 to refresh typelibs from" >&2
        exit 1
    fi
    chmod -R a+rX "$APPROOT"

    RUNTIME="$WORK/runtime-x86_64"
    OFFSET="$("$OLD_APP" --appimage-offset)"
    head -c "$OFFSET" "$OLD_APP" > "$RUNTIME"

    TOOL="${APPIMAGETOOL:-}"
    if [ -z "$TOOL" ]; then
        for candidate in /tmp/appimagetool-x86_64.AppImage "$WORK/appimagetool-x86_64.AppImage"; do
            [ -x "$candidate" ] && TOOL="$candidate" && break
        done
    fi
    if [ -z "$TOOL" ] && [ "${APPIMAGETOOL_DOWNLOAD:-0}" = "1" ]; then
        TOOL="$WORK/appimagetool-x86_64.AppImage"
        echo "    downloading appimagetool"
        curl -fL --retry 2 --connect-timeout 10 --max-time 60 -o "$TOOL" \
            "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage" \
            || { echo "    appimagetool download failed; using manual mksquashfs assembly" >&2; rm -f "$TOOL"; TOOL=""; }
        [ -n "$TOOL" ] && chmod +x "$TOOL"
    fi
    if [ -n "$TOOL" ]; then
        (cd "$WORK" && ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" \
            --runtime-file "$RUNTIME" "$APPROOT" "$APPIMAGE" >"$WORK/appimage.log" 2>&1) \
            || { echo "    appimagetool failed; using manual mksquashfs assembly" >&2; rm -f "$APPIMAGE"; TOOL=""; }
    fi
    if [ -z "$TOOL" ]; then
        command -v mksquashfs >/dev/null || { echo "mksquashfs is required for manual AppImage assembly (install squashfs-tools)" >&2; exit 1; }
        mksquashfs "$APPROOT" "$WORK/payload.squashfs" -root-owned -noappend -comp zstd -b 131072 \
            -mkfs-time 0 -all-time 0 -no-progress >"$WORK/mksquashfs.log" 2>&1
        cat "$RUNTIME" "$WORK/payload.squashfs" > "$APPIMAGE"
        chmod +x "$APPIMAGE"
    fi

    mkdir -p "$WORK/verify"
    (cd "$WORK/verify" && "$APPIMAGE" --appimage-extract >/dev/null)
    grep -q "__version__ = \"$VERSION\"" "$WORK/verify/squashfs-root/usr/lib/mibuds-controller/mibuds_probe/__init__.py"
    [ ! -e "$WORK/verify/squashfs-root/usr/lib/mibuds-controller/HANDOFF.md" ]
else
    echo "==> AppImage skipped"
fi

# ---------- verify payload exclusions ----------
for path in "$DEBROOT/usr/lib/mibuds-controller" "$RPMTOP/stage/mibuds-controller-$VERSION"; do
    if [ -e "$path/HANDOFF.md" ] || find "$path" -name __pycache__ -print -quit | grep -q .; then
        echo "internal files leaked into payload: $path" >&2
        exit 1
    fi
done

# ---------- publish ----------
if [ "$PUBLISH" -eq 1 ]; then
    if [ "$SKIP_APPIMAGE" -ne 0 ]; then
        echo "--publish requires the AppImage step" >&2
        exit 1
    fi
    echo "==> publish"
    mkdir -p "$PACKED/archive"
    for f in "$PACKED"/MiBudsController-*-x86_64.AppImage "$PACKED"/mibuds-controller_*-1_amd64.deb "$PACKED"/mibuds-controller-*.noarch.rpm; do
        [ -f "$f" ] || continue
        file_version="$(basename "$f" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
        if [ "$file_version" != "$VERSION" ]; then
            mkdir -p "$PACKED/archive/$file_version"
            mv "$f" "$PACKED/archive/$file_version/"
        fi
    done
    if [ -f "$PACKED/SHA256SUMS" ] && ! grep -q "$VERSION" "$PACKED/SHA256SUMS"; then
        previous="$(grep -oE '[0-9]+\.[0-9]+\.[0-9]+' "$PACKED/SHA256SUMS" | head -1)"
        [ -n "$previous" ] && mkdir -p "$PACKED/archive/$previous" && mv "$PACKED/SHA256SUMS" "$PACKED/archive/$previous/"
    fi
    cp "$APPIMAGE" "$DEB" "$RPM" "$PACKED/"
    (
        cd "$PACKED"
        sha256sum "MiBudsController-$VERSION-x86_64.AppImage" "mibuds-controller_$VERSION-1_amd64.deb" \
            "mibuds-controller-$VERSION-1$DIST.noarch.rpm" mibuds-controller-signing-key.asc > SHA256SUMS
        sha256sum -c SHA256SUMS
    )
fi

echo "==> done: $WORK"
ls -l "$RPM" "$DEB" 2>/dev/null || true
[ -f "$APPIMAGE" ] && ls -l "$APPIMAGE"
