"""Install and verify the renderer's font catalog from the npm build stage."""

import shutil
import sys
from pathlib import Path

from PIL import ImageFont

from font_catalog import FONT_CATALOG, NODE_MODULES_ROOT, resolve_font_path


def install_render_fonts(source: Path) -> None:
    count = 0
    for family, metadata in FONT_CATALOG.items():
        package = Path(metadata["package"])
        for weight, destination in metadata["weights"].items():
            relative = destination.relative_to(NODE_MODULES_ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / relative, destination)
            font = ImageFont.truetype(str(resolve_font_path(family, weight)), 32)
            if not font.getmask("商品海报").getbbox():
                raise ValueError(f"Unable to render with {relative}")
            count += 1
        # Preserve the package's licensing and attribution information.
        for item in (source / package).iterdir():
            if item.is_file() and (item.name == "package.json" or
                                   item.name.lower().startswith(("license", "notice", "readme", "ofl", "copying"))):
                shutil.copyfile(item, NODE_MODULES_ROOT / package / item.name)
    print(f"Verified {count} font files across {len(FONT_CATALOG)} font families")


if __name__ == "__main__":
    install_render_fonts(Path(sys.argv[1]))
