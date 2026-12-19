#!/bin/bash
# Builds DM41_Explorer and PX41_Explorer (#103) via PyInstaller. Run from
# src/ (or just ./build.sh from anywhere, it cd's there itself), with the
# project's venv active and its build requirements installed:
#
#   python3 -m venv dm41-venv
#   source dm41-venv/bin/activate
#   pip install -r requirements-dev.txt
#   (On Ubuntu) sudo apt install python3-tk
#   cd src
#   ./build.sh            # both apps
#   ./build.sh px41       # or just one: dm41 or px41
#
# Each app lands in its own folder under src/dist/, with its README,
# license and the files the README links to:
#
#   macOS:          dist/DM41_Explorer/DM41_Explorer.app
#                   dist/PX41_Explorer/PX41_Explorer.app
#   Linux, Windows: dist/dm41explorer/   (the executable and _internal/)
#                   dist/px41explorer/

set -e
cd "$(dirname "$0")"

APPS=("$@")
if [ ${#APPS[@]} -eq 0 ]; then
    APPS=(dm41 px41)
fi
for app in "${APPS[@]}"; do
    case "$app" in
        dm41 | px41) ;;
        *)
            echo "usage: $0 [dm41] [px41]" >&2
            exit 2
            ;;
    esac
done

rm -rf build dist

# Generate a version id for the about box; both apps show it.
echo "APP_VERSION = '$(git describe --tags --always)'" >dm41version.py

# Make the icons
bash ../resources/makeicon.sh

# The README and license go next to the app, with what the README links
# to: its screenshots, and the XROM library guide (which links to the
# trigraph reference). The README is the app's own (README_DM41.md or
# README_PX41.md) with README_common.md put in (#104). Its relative links
# are kept as they are in the repository, so they work from the build
# output too. `python` is the build's venv (or CI's setup-python); Windows
# has no `python3`.
copy_docs() {
    local readme="$1" dest="$2"
    python ../tools/assemble_readme.py "../$readme" "$dest/README.md"
    cp ../LICENSE "$dest/"
    mkdir -p "$dest/resources/screenshots" "$dest/docs"
    cp ../resources/screenshots/*.png "$dest/resources/screenshots/"
    cp ../docs/xrom_libraries.md ../docs/trigraphs.md "$dest/docs/"
}

# build_app SPEC APP_NAME EXE_NAME README
build_app() {
    local spec="$1" name="$2" exe="$3" readme="$4"
    pyinstaller --noconfirm "$spec"

    if [ "$(uname)" = "Darwin" ]; then
        # macOS requires at least an ad-hoc signature for the app to
        # launch at all on Apple Silicon -- this is separate from (and
        # needed even without) a real Apple Developer ID, which a signed
        # and notarized release would also need.
        codesign --force --deep --sign - "dist/$name.app"
        # The .app goes in a folder of its own, with its README beside it:
        # each app has a README.md, so they can't share dist/.
        mkdir "dist/$name"
        mv "dist/$name.app" "dist/$name/"
        # The GPL asks that every binary distribution carry the license
        # text.
        copy_docs "$readme" "dist/$name"
    else
        # Drop a short README into that output directory so anyone who
        # unzips a release and sees an unfamiliar _internal folder next to
        # the exe knows it's required, not clutter. (A macOS .app has no
        # _internal folder beside it, so it doesn't get this file.)
        sed -e "s/@APP@/$name/g" -e "s/@EXE@/$exe/g" \
            ../resources/dist_readme.txt >"dist/$exe/README.txt"

        # Add a "sample" icon to the Linux bundle.
        if [ "$(uname)" = "Linux" ]; then
            cp "../resources/MyIcon.png" "dist/$exe/MyIcon.png"
        fi

        # The GPL asks that every binary distribution carry the license
        # text.
        copy_docs "$readme" "dist/$exe"
    fi
}

for app in "${APPS[@]}"; do
    case "$app" in
        dm41) build_app dm41explorer.spec DM41_Explorer dm41explorer README_DM41.md ;;
        px41) build_app px41explorer.spec PX41_Explorer px41explorer README_PX41.md ;;
    esac
done
