#!/usr/bin/env python3
# Generates the raster variants of the official icon from the single
# source of truth: assets/kura.svg (a plain scalable SVG, not an embedded
# bitmap). It does not redraw anything: every PNG is rendered directly from
# that vector at the target size, so the icon stays crisp at any scale.
#
# It produces, next to this script:
#   - kura-{32,48,64,128,256}.png : rasterizations for the hicolor theme.
#
# kura-symbolic.svg is maintained by hand next to kura.svg (same K geometry,
# currentColor so GTK/Qt can recolor it). Requires rsvg-convert
# (librsvg2-bin). Re-run only if kura.svg changes.
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC_SVG = HERE / "kura.svg"
SIZES = (32, 48, 64, 128, 256)


def main():
    if shutil.which("rsvg-convert") is None:
        raise SystemExit("rsvg-convert is required (librsvg2-bin)")
    if not SRC_SVG.is_file():
        raise SystemExit(f"{SRC_SVG} is missing")

    for size in SIZES:
        subprocess.run(
            [
                "rsvg-convert",
                "-w", str(size),
                "-h", str(size),
                str(SRC_SVG),
                "-o", str(HERE / f"kura-{size}.png"),
            ],
            check=True,
        )

    print("generated: kura-{32,48,64,128,256}.png")


if __name__ == "__main__":
    main()
