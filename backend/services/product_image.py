"""Reuse a prepared product image when it matches the generation upload."""

import filecmp
import re
from pathlib import Path

from PIL import Image

from main import cutout


def prepare_product(source: Path, target: Path, generated_dir: Path, upload_job_id: str) -> Image.Image:
    if re.fullmatch(r"[0-9a-f]{12}", upload_job_id):
        job_dir = generated_dir / upload_job_id
        manual = job_dir / "product_cutout_manual.png"
        automatic = job_dir / "product_cutout.png"
        candidates = (
            (manual, manual),
            (automatic, automatic),
            (job_dir / source.name, automatic),
        )
        for previous_source, prepared in candidates:
            try:
                if not filecmp.cmp(source, previous_source, shallow=False):
                    continue
                with Image.open(prepared) as opened:
                    product = opened.convert("RGBA")
            except OSError:
                continue
            product.save(target)
            return product
    return cutout(source, target)
