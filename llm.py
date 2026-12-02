"""Thin OpenRouter client: JSON analysis calls and image generation."""
import base64
import io
import json
import math
import re
import urllib.request

from openai import OpenAI
from PIL import Image

import config

# Aspect ratios OpenRouter's image_config accepts.
ASPECTS = {"1:1": 1, "2:3": 2 / 3, "3:2": 3 / 2, "3:4": 3 / 4, "4:3": 4 / 3, "4:5": 4 / 5,
           "5:4": 5 / 4, "9:16": 9 / 16, "16:9": 16 / 9, "21:9": 21 / 9}


MAX_REFS = 3


def inspiration(refs=(), note: str = "") -> tuple[list, str]:
    """Labelled inspiration images + the prompt paragraph that explains them."""
    refs = list(refs)[:MAX_REFS]
    if not refs:
        return [], ""
    imgs = [(f"Inspiration image {k + 1} (uploaded by the user):", r) for k, r in enumerate(refs)]
    text = (f"\nThe user uploaded {len(refs)} inspiration image(s), attached last and labelled "
            "'Inspiration image'. Make something in a similar spirit: borrow their style, colour palette, "
            "composition and visual language"
            + (f" (the user's note about them: {note})" if note else "")
            + ". Do not copy their text, logos or exact content.\n")
    return imgs, text


def nearest_aspect(w: float, h: float) -> str:
    r = w / h
    return min(ASPECTS, key=lambda k: abs(math.log(ASPECTS[k] / r)))


def to_data_url(img: bytes, max_side: int = 1536) -> str:
    im = Image.open(io.BytesIO(img))
    im = im.convert("RGBA")
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, mask=im.split()[3])
    bg.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    bg.save(buf, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _content(text: str, images) -> list:
    parts = [{"type": "text", "text": text}]
    for label, data in images:
        if label:
            parts.append({"type": "text", "text": label})
        parts.append({"type": "image_url", "image_url": {"url": to_data_url(data)}})
    return parts


def _parse_json(s: str) -> dict:
    try:
        return json.loads(s)
    except Exception:
        m = re.search(r"\{.*\}", s or "", re.S)
        if not m:
            raise ValueError(f"Model did not return JSON: {s[:300]!r}")
        return json.loads(m.group(0))


def _decode_image(url: str) -> bytes:
    if url.startswith("data:"):
        return base64.b64decode(url.split(",", 1)[1])
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


class Client:
    def __init__(self, api_key: str, image_model: str = config.IMAGE_MODEL,
                 text_model: str = config.TEXT_MODEL):
        if not api_key:
            raise ValueError("Missing OpenRouter API key.")
        self.image_model = image_model
        self.text_model = text_model
        self.c = OpenAI(base_url=config.OPENROUTER_BASE_URL, api_key=api_key,
                        timeout=600, max_retries=2,
                        default_headers={"X-Title": "Deck Redesigner"})

    def chat_json(self, text: str, images=()) -> tuple[dict, float]:
        resp = self.c.chat.completions.create(
            model=self.text_model,
            messages=[{"role": "user", "content": _content(text, images)}],
            response_format={"type": "json_object"},
            extra_body={"usage": {"include": True}},
        )
        d = resp.model_dump()
        return _parse_json(d["choices"][0]["message"].get("content") or ""), _cost(d)

    def generate_image(self, text: str, images=(), aspect: str = "16:9") -> tuple[bytes, float]:
        resp = self.c.chat.completions.create(
            model=self.image_model,
            messages=[{"role": "user", "content": _content(text, images)}],
            extra_body={
                "modalities": ["image", "text"],
                "image_config": {"aspect_ratio": aspect},
                "usage": {"include": True},
            },
        )
        d = resp.model_dump()
        msg = d["choices"][0]["message"]
        imgs = msg.get("images") or []
        if not imgs:  # some providers put images in content parts
            content = msg.get("content")
            if isinstance(content, list):
                imgs = [p for p in content if p.get("type") == "image_url"]
        if not imgs:
            raise RuntimeError(f"No image returned. Model said: {str(msg.get('content'))[:300]}")
        return _decode_image(imgs[0]["image_url"]["url"]), _cost(d)


def _cost(d: dict) -> float:
    try:
        return float((d.get("usage") or {}).get("cost") or 0)
    except (TypeError, ValueError):
        return 0.0
