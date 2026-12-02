"""Use case 2: find weak images/diagrams and generate better replacements."""
from dataclasses import dataclass

from ingest import Deck, SlideImage
from llm import Client, inspiration, nearest_aspect

ANALYZE_PROMPT = """You are a presentation art director.
User request: <<<{user_prompt}>>>

Deck outline (first line of each slide): {outline}

You are looking at slide {n}. The first image is the whole slide as rendered. Its text:
<<<
{text}
>>>
{image_list}

Decide which embedded images should be replaced with a better visual that fully matches the slide content and the deck's look.
Do not replace logos, photos of real people, screenshots, or charts with real data unless the user explicitly asks for it.
Also decide whether this slide would clearly benefit from a NEW visual (diagram, illustration) it does not have yet.

For each prompt you write, be specific: subject, composition, style, colour palette that matches the slide (hex codes),
and the exact wording of any labels (keep labels short). Do not ask for the whole slide, only the image itself.
{inspiration}

Return JSON:
{{"images": [{{"image_id": "...", "replace": true, "issue": "why it is weak (one sentence)", "prompt": "..."}}],
  "new_visual": {{"needed": false, "issue": "...", "prompt": "..."}}}}"""

GENERATE_PROMPT = """Create a single image for slide {n} of a presentation. It will sit in a frame with aspect ratio {aspect}.

What to make:
{prompt}

User request for the deck: {user_prompt}

Slide text, for context only (do not render the whole slide):
<<<
{text}
>>>

The reference "Slide" image shows the slide this goes on: match its colours and visual style so the new image looks like it belongs there.
{orig_note}
{inspiration}
Output only the image."""


@dataclass
class Suggestion:
    key: str
    slide: int
    image: SlideImage | None   # None = a new visual to add
    issue: str
    prompt: str

    @property
    def aspect(self) -> str:
        return nearest_aspect(self.image.frame_w, self.image.frame_h) if self.image else "16:9"


def _outline(deck: Deck) -> str:
    return " | ".join(f"{s.index + 1}: {(s.text.splitlines() or [''])[0][:60]}" for s in deck.slides)[:3000]


def analyze_slide(client: Client, deck: Deck, i: int, user_prompt: str,
                  refs=(), ref_note: str = "") -> tuple[list, float]:
    s = deck.slides[i]
    imgs = [("Slide:", s.render)] + [(f"Image ID {im.id}:", im.data) for im in s.images]
    ref_imgs, ref_text = inspiration(refs, ref_note)
    if ref_text:
        ref_text += "Write your prompts so the new images follow these inspiration images.\n"
    image_list = (f"The following {len(s.images)} images are embedded in it, each labelled with its ID."
                  if s.images else "This slide has no embedded images.")
    prompt = ANALYZE_PROMPT.format(user_prompt=user_prompt, outline=_outline(deck), n=i + 1,
                                   text=s.text or "(no text)", image_list=image_list,
                                   inspiration=ref_text)
    data, cost = client.chat_json(prompt, imgs + ref_imgs)
    by_id = {im.id: im for im in s.images}
    out = []
    for item in data.get("images") or []:
        im = by_id.get(str(item.get("image_id")))
        if im and item.get("replace") and item.get("prompt"):
            out.append(Suggestion(f"{im.id}", i, im, item.get("issue", ""), item["prompt"]))
    nv = data.get("new_visual") or {}
    if nv.get("needed") and nv.get("prompt"):
        out.append(Suggestion(f"s{i}-new", i, None, nv.get("issue", ""), nv["prompt"]))
    return out, cost


def generate_option(client: Client, deck: Deck, sug: Suggestion, prompt: str,
                    user_prompt: str, refs=(), ref_note: str = "") -> tuple[bytes, float]:
    s = deck.slides[sug.slide]
    imgs = [("Slide:", s.render)]
    ref_imgs, ref_text = inspiration(refs, ref_note)
    orig_note = ""
    if sug.image:
        imgs.append(("Current image (to be replaced):", sug.image.data))
        orig_note = "The \"Current image\" reference is what is there now; make something clearly better, not a copy."
    text = GENERATE_PROMPT.format(n=sug.slide + 1, aspect=sug.aspect, prompt=prompt,
                                  user_prompt=user_prompt, text=s.text or "(no text)", orig_note=orig_note,
                                  inspiration=ref_text)
    return client.generate_image(text, imgs + ref_imgs, sug.aspect)
