"""Reuse a prepared product image when it matches the generation upload."""

import filecmp
import re
from pathlib import Path

from PIL import Image

from cutout_refinement import solidify_foreground_interior
from main import cutout


def prepare_product(
    source: Path,
    target: Path,
    generated_dir: Path,
    upload_job_id: str,
    *,
    precut: bool = False,
) -> Image.Image:
    if precut:
        with Image.open(source) as opened:
            product = solidify_foreground_interior(opened.convert("RGBA"))
        bounds = product.getchannel("A").getbbox()
        if not bounds:
            raise ValueError("透明商品图没有可见主体。")
        product = product.crop(bounds)
        target.parent.mkdir(parents=True, exist_ok=True)
        product.save(target)
        return product
    if re.fullmatch(r"[0-9a-f]{12}", upload_job_id):
        job_dir = generated_dir / upload_job_id
        manual = job_dir / "product_cutout_manual.png"
        candidates = (
            (manual, manual),
            (job_dir / source.name, job_dir / "product_cutout.png"),
        )
        for previous_source, prepared in candidates:
            try:
                if not filecmp.cmp(source, previous_source, shallow=False):
                    continue
                with Image.open(prepared) as opened:
                    product = solidify_foreground_interior(opened.convert("RGBA"))
            except OSError:
                continue
            product.save(target)
            return product
    return cutout(source, target)
