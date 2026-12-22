"""System health, frontend configuration, and AI model discovery routes."""

from __future__ import annotations

import os
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException

from ai_copywriter import configured as ai_configured
from cloud_persistence import cloud_persistence_configured
from decoration_generator import configured as image_generation_configured
from font_catalog import public_font_catalog
from learned_layout import load_model
from poster_design_source import available as poster_design_available
from services.account_bootstrap import bootstrap_account_status
from style_specs import STYLE_SPECS


def create_system_router(runtime_dir: Path) -> APIRouter:
    """Build read-only system routes for the configured runtime directory."""
    router = APIRouter(tags=["system"])

    @router.get("/api/health")
    def health():
        layout_model = load_model()
        return {
            "status": "ok",
            "copywriterAi": ai_configured(),
            "imageGeneration": image_generation_configured(),
            "literaryLocalPaper": True,
            "database": cloud_persistence_configured(),
            "runtimeDirectory": str(runtime_dir),
            "aiModel": os.getenv("AI_MODEL", "qwen3-vl-plus"),
            "posterDesign": poster_design_available(),
            "layoutModel": layout_model["modelType"],
            "layoutModelVersion": layout_model["modelVersion"],
            "layoutTrainingSamples": layout_model["trainedSamples"],
            "accountBootstrap": bootstrap_account_status(runtime_dir),
        }

    @router.get("/api/styles")
    def list_styles():
        """Return the fields used by the frontend copy editor for every style."""
        return {
            "styles": [
                {
                    "key": key,
                    "label": spec["label"],
                    "fields": [
                        {
                            "key": field["key"],
                            "label": field["label"],
                            "kind": field["kind"],
                            "maxChars": field.get("maxChars", 30),
                            "maxItems": field.get("maxItems", 1),
                            "generated": field.get("generated", True),
                        }
                        for field in spec["fields"]
                    ],
                }
                for key, spec in STYLE_SPECS.items()
            ]
        }

    @router.get("/api/fonts")
    def list_fonts():
        return {"fonts": public_font_catalog()}

    @router.get("/api/ai-models")
    def ai_models():
        """List model IDs from the configured compatible gateway without exposing its key."""
        base = os.getenv("AI_API_URL", "").strip().rstrip("/")
        key = os.getenv("AI_API_KEY", "").strip()
        if not base or not key:
            raise HTTPException(400, "尚未配置 AI_API_URL 或 AI_API_KEY。")
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        try:
            response = requests.get(
                f"{base}/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=30,
            )
            if not response.ok:
                raise HTTPException(response.status_code, response.text[:800])
            payload = response.json()
            models = payload.get("data", payload)
            ids = [
                item.get("id")
                for item in models
                if isinstance(item, dict) and item.get("id")
            ]
            return {"models": ids}
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(502, f"读取模型列表失败：{error}") from error

    return router
