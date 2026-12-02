"""Use case 1: redesign every slide as a finished image."""
from ingest import Deck
from llm import Client, inspiration, nearest_aspect

MAX_TEXT = 12000

STYLE_PROMPT = """You are a senior presentation designer.
The user wants their presentation redesigned. Their request:
<<<{user_prompt}>>>

Below are renders of the first slides, followed by the full text of the deck.
Write a concise visual style guide (max 180 words) that an image model will apply to EVERY slide so the deck looks consistent:
background treatment, colour palette with hex codes, typography feel, layout principles, icon/illustration style, recurring motifs.
Respect the user's request.
{inspiration}
Return JSON: {{"style_brief": "..."}}

Deck text:
{deck_text}"""

SLIDE_PROMPT = """Redesign this presentation slide as a finished, polished, {aspect} slide image.

User request: {user_prompt}

Style guide (apply it exactly; this deck must look consistent):
{brief}

This is slide {n} of {total}. Its text content is below. Reproduce ALL of it verbatim and spelled exactly.
You may change layout, hierarchy, emphasis and add visuals/icons, but do not add, drop or paraphrase text.
<<<
{text}
>>>

The first reference image is the current slide: use it for content, and redraw any charts, tables or diagrams cleanly while keeping their data exactly.
{anchor_note}
{inspiration}
Output only the slide image."""


def style_brief(client: Client, deck: Deck, user_prompt: str,
                refs=(), ref_note: str = "") -> tuple[str, float]:
    text = "\n\n".join(f"[Slide {s.index + 1}]\n{s.text}" for s in deck.slides)[:MAX_TEXT]
    renders = [(f"Slide {s.index + 1}:", s.render) for s in deck.slides[:6]]
    ref_imgs, ref_text = inspiration(refs, ref_note)
    prompt = STYLE_PROMPT.format(user_prompt=user_prompt, deck_text=text, inspiration=ref_text)
    data, cost = client.chat_json(prompt, renders + ref_imgs)
    return data.get("style_brief", "").strip(), cost


def redesign_slide(client: Client, deck: Deck, i: int, brief: str, user_prompt: str,
                   anchor: bytes | None = None, refs=(), ref_note: str = "") -> tuple[bytes, float]:
    s = deck.slides[i]
    aspect = nearest_aspect(deck.page_w, deck.page_h)
    imgs = [("Current slide:", s.render)]
    ref_imgs, ref_text = inspiration(refs, ref_note)
    anchor_note = ""
    if anchor:
        imgs.append(("Already-redesigned slide from the same deck (style reference):", anchor))
        anchor_note = ("The second reference image is another slide from this deck that was already redesigned. "
                       "Match its style exactly (palette, fonts, background, layout language), but not its content.")
    prompt = SLIDE_PROMPT.format(aspect=aspect, user_prompt=user_prompt, brief=brief, n=i + 1,
                                 total=len(deck.slides), text=s.text or "(no text on this slide)",
                                 anchor_note=anchor_note, inspiration=ref_text)
    return client.generate_image(prompt, imgs + ref_imgs, aspect)
