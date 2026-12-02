"""Use case 1: redesign slides as finished images.

Two ways to set the look:
- "new look": invent a style guide from the user's prompt (style_brief) and optionally anchor on the first slide.
- "match the deck": describe the design of the slides that are NOT being redesigned (match_brief) and show the
  nearest ones to the model, so a single redesigned slide fits in with the rest.
"""
from ingest import Deck
from llm import Client, inspiration, nearest_aspect

MAX_TEXT = 12000
MAX_STYLE_REFS = 3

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

MATCH_PROMPT = """You are a senior presentation designer.
The images below are slides from one deck. Some other slides of this deck will be redesigned and must look like they
belong to it. Describe the existing design precisely, as a style guide (max 180 words) an image model can follow:
background, colour palette with hex codes, typography (weights, sizes, case, alignment), title placement, layout grid
and margins, icon/illustration/photo style, and recurring elements (logos, footers, page numbers, bars, shapes) with
their positions.
Describe what IS there; do not invent a new style. The user's request for the redesigned slides: <<<{user_prompt}>>>
{inspiration}
Return JSON: {{"style_brief": "..."}}"""

SLIDE_PROMPT = """Redesign this presentation slide as a finished, polished, {aspect} slide image.

User request: {user_prompt}

Style guide (apply it exactly; this deck must look consistent):
{brief}

This is slide {n} of {total}. Its text content is below. Reproduce ALL of it verbatim and spelled exactly.
You may change layout, hierarchy, emphasis and add visuals/icons, but do not add, drop or paraphrase text.
<<<
{text}
>>>

The image labelled "Current slide" is this slide as it is now: use it for content, and redraw any charts, tables or
diagrams cleanly while keeping their data exactly.
{ref_note}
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


def match_brief(client: Client, others: list[tuple[int, bytes]], user_prompt: str,
                refs=(), ref_note: str = "") -> tuple[str, float]:
    """Style guide describing the slides that stay as they are. others: [(slide_index, image)]."""
    step = max(1, len(others) // 6)
    sample = others[::step][:6]
    imgs = [(f"Slide {i + 1}:", img) for i, img in sample]
    ref_imgs, ref_text = inspiration(refs, ref_note)
    data, cost = client.chat_json(MATCH_PROMPT.format(user_prompt=user_prompt, inspiration=ref_text),
                                  imgs + ref_imgs)
    return data.get("style_brief", "").strip(), cost


def nearest_others(i: int, others: list[tuple[int, bytes]], k: int = MAX_STYLE_REFS) -> list[tuple[int, bytes]]:
    """The k slides closest to slide i (by position) among the ones that are not being redesigned."""
    return sorted(others, key=lambda o: (abs(o[0] - i), o[0]))[:k]


def redesign_slide(client: Client, deck: Deck, i: int, brief: str, user_prompt: str,
                   anchor: bytes | None = None, refs=(), ref_note: str = "",
                   style_refs: list[tuple[int, bytes]] = ()) -> tuple[bytes, float]:
    """anchor: one already-redesigned slide to copy the style of.
    style_refs: [(slide_index, image)] of other slides in the deck whose design this slide must match."""
    s = deck.slides[i]
    aspect = nearest_aspect(deck.page_w, deck.page_h)
    imgs = [("Current slide:", s.render)]
    ref_imgs, ref_text = inspiration(refs, ref_note)
    notes = []
    if anchor:
        imgs.append(("Already-redesigned slide from the same deck (style reference):", anchor))
        notes.append("The \"Already-redesigned slide\" is another slide of this deck: match its style exactly "
                     "(palette, fonts, background, layout language), but not its content.")
    if style_refs:
        imgs += [(f"Deck slide {j + 1} (design to match):", img) for j, img in style_refs[:MAX_STYLE_REFS]]
        notes.append("The \"Deck slide\" images are other slides of this same deck that stay as they are. "
                     "This slide must look like it belongs with them: same background, colours, fonts, title "
                     "position, margins and recurring elements (logos, footers, page numbers). Do not copy their content.")
    prompt = SLIDE_PROMPT.format(aspect=aspect, user_prompt=user_prompt, brief=brief, n=i + 1,
                                 total=len(deck.slides), text=s.text or "(no text on this slide)",
                                 ref_note="\n".join(notes), inspiration=ref_text)
    return client.generate_image(prompt, imgs + ref_imgs, aspect)
