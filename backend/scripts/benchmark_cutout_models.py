"""Compare local rembg segmentation models on a folder of real images."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


DEFAULT_MODELS = (
    "birefnet-general-lite",
    "birefnet-general",
    "isnet-general-use",
    "bria-rmbg",
)


def _alpha_metrics(image: Image.Image) -> dict[str, float | list[int] | None]:
    rgba = image.convert("RGBA")
    alpha = np.asarray(rgba.getchannel("A"), dtype=np.uint8)
    visible = alpha > 16
    bbox = rgba.getchannel("A").getbbox()
    return {
        "visibleRatio": round(float(np.mean(visible)), 6),
        "opaqueRatio": round(float(np.mean(alpha > 245)), 6),
        "bbox": list(bbox) if bbox else None,
    }


def _checkerboard(size: tuple[int, int], cell: int = 16) -> Image.Image:
    width, height = size
    image = Image.new("RGB", size, "#f4f4f4")
    draw = ImageDraw.Draw(image)
    for y in range(0, height, cell):
        for x in range(0, width, cell):
            if (x // cell + y // cell) % 2:
                draw.rectangle(
                    (x, y, min(width - 1, x + cell), min(height - 1, y + cell)),
                    fill="#d9d9d9",
                )
    return image


def _thumbnail(image: Image.Image, size: int) -> Image.Image:
    rgba = image.convert("RGBA")
    rgba.thumbnail((size, size), Image.Resampling.LANCZOS)
    canvas = _checkerboard((size, size)).convert("RGBA")
    canvas.alpha_composite(
        rgba,
        ((size - rgba.width) // 2, (size - rgba.height) // 2),
    )
    return canvas.convert("RGB")


def _contact_sheet(
    source: Image.Image,
    label: str,
    outputs: dict[str, Image.Image],
    target: Path,
) -> None:
    cell = 280
    label_height = 32
    columns = len(outputs) + 1
    sheet = Image.new("RGB", (columns * cell, cell + label_height), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 8), label, fill="#111111")
    sheet.paste(_thumbnail(source, cell), (0, label_height))
    for index, (model, image) in enumerate(outputs.items(), start=1):
        draw.text((index * cell + 8, 8), model, fill="#111111")
        sheet.paste(_thumbnail(image, cell), (index * cell, label_height))
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, quality=92)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare BiRefNet, ISNet and Bria RMBG alpha mattes.",
    )
    parser.add_argument("--input", type=Path, required=True, help="Image folder.")
    parser.add_argument("--output", type=Path, default=Path("cutout-benchmark"))
    parser.add_argument(
        "--models",
        default=",".join(DEFAULT_MODELS),
        help="Comma-separated rembg model names.",
    )
    args = parser.parse_args()
    models = [item.strip() for item in args.models.split(",") if item.strip()]
    if not models:
        parser.error("--models 不能为空。")

    from rembg import new_session, remove

    images = sorted(
        path
        for path in args.input.glob("*")
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    )
    if not images:
        parser.error(f"目录中没有图片：{args.input}")

    report: dict[str, object] = {
        "input": str(args.input),
        "models": {},
        "images": [],
    }
    model_reports = report["models"]
    assert isinstance(model_reports, dict)
    sessions: dict[str, object] = {}
    session_errors: dict[str, Exception] = {}
    for model in models:
        model_reports[model] = {"totalSeconds": 0.0, "errors": []}
        try:
            sessions[model] = new_session(model)
        except Exception as error:
            session_errors[model] = error

    for source_path in images:
        with Image.open(source_path) as opened:
            source = opened.convert("RGBA")
        row = {"image": source_path.name, "models": {}}
        model_rows = row["models"]
        assert isinstance(model_rows, dict)
        rendered: dict[str, Image.Image] = {}
        for model in models:
            started = time.perf_counter()
            model_report = model_reports[model]
            assert isinstance(model_report, dict)
            try:
                if model in session_errors:
                    raise session_errors[model]
                cutout = remove(
                    source,
                    session=sessions[model],
                    post_process_mask=True,
                    decontaminate=True,
                ).convert("RGBA")
                target_dir = args.output / model
                target_dir.mkdir(parents=True, exist_ok=True)
                target = target_dir / f"{source_path.stem}.png"
                cutout.save(target)
                rendered[model] = cutout
                model_rows[model] = {
                    "ok": True,
                    "seconds": round(time.perf_counter() - started, 3),
                    **_alpha_metrics(cutout),
                }
            except Exception as error:
                model_rows[model] = {
                    "ok": False,
                    "seconds": round(time.perf_counter() - started, 3),
                    "error": str(error)[:500],
                }
                errors = model_report["errors"]
                assert isinstance(errors, list)
                errors.append({"image": source_path.name, "error": str(error)[:500]})
            total = float(model_report["totalSeconds"])
            model_report["totalSeconds"] = round(total + float(model_rows[model]["seconds"]), 3)
        if rendered:
            _contact_sheet(
                source,
                source_path.name,
                rendered,
                args.output / "contact-sheets" / f"{source_path.stem}.jpg",
            )
        image_rows = report["images"]
        assert isinstance(image_rows, list)
        image_rows.append(row)

    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Comparison saved to: {(args.output / 'report.json').resolve()}")


if __name__ == "__main__":
    main()
