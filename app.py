"""Deck Redesigner - Streamlit UI.  Run:  streamlit run app.py"""
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import streamlit as st

import config
import export
import improve
import ingest
import redesign
from llm import Client

st.set_page_config(page_title="Deck Redesigner", page_icon="🎨", layout="wide")
ss = st.session_state
for k, v in {"spend": 0.0, "deck": None, "deck_id": None, "redesigned": {}, "anchor": None,
             "suggestions": [], "options": {}, "custom_seq": 0}.items():
    ss.setdefault(k, v)


def remove_suggestions(keys=None):
    """Drop suggestions (all if keys is None) together with their options and widget state."""
    keys = {s.key for s in ss.suggestions} if keys is None else set(keys)
    ss.suggestions = [s for s in ss.suggestions if s.key not in keys]
    for k in keys:
        ss.options.pop(k, None)
        for prefix in ("prompt_", "sel_", "pick_"):
            ss.pop(prefix + k, None)

# ---------------- sidebar ----------------
with st.sidebar:
    st.header("Settings")
    api_key = st.text_input("OpenRouter API key", value=config.api_key(), type="password",
                            help="Get one at https://openrouter.ai/keys")
    if st.button("Save key to .env", disabled=not api_key):
        config.save_api_key(api_key)
        st.success("Saved.")
    image_model = st.text_input("Image model", config.IMAGE_MODEL)
    text_model = st.text_input("Analysis model", config.TEXT_MODEL)
    workers = st.slider("Parallel requests", 1, 8, 4)
    spend_box = st.empty()


def client() -> Client:
    if not api_key:
        st.error("Add your OpenRouter API key in the sidebar first.")
        st.stop()
    return Client(api_key, image_model, text_model)


def run_parallel(jobs: dict, label: str) -> dict:
    """jobs: key -> fn returning (value, cost). Returns key -> value."""
    results = {}
    if not jobs:
        return results
    bar = st.progress(0.0, text=label)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fn): k for k, fn in jobs.items()}
        for n, f in enumerate(as_completed(futs), 1):
            k = futs[f]
            try:
                val, cost = f.result()
                results[k] = val
                ss.spend += cost or 0
            except Exception as e:
                st.error(f"{label} - {k}: {e}")
            bar.progress(n / len(futs), text=f"{label} ({n}/{len(futs)})")
    bar.empty()
    return results


# ---------------- upload ----------------
st.title("🎨 Deck Redesigner")
uploaded = st.file_uploader("Upload a presentation (PDF or PPTX)", type=["pdf", "pptx"])
if uploaded:
    data = uploaded.getvalue()
    deck_id = hashlib.sha1(data).hexdigest()
    if ss.deck_id != deck_id:
        with st.spinner("Reading the deck..."):
            try:
                ss.deck = ingest.load(uploaded.name, data)
            except Exception as e:
                st.error(f"Could not read this file: {e}")
                st.stop()
        ss.deck_id = deck_id
        ss.redesigned, ss.anchor, ss.suggestions, ss.options = {}, None, [], {}

deck = ss.deck if uploaded else None
if not deck:
    st.info("Upload a PDF or PPTX to start.")
    spend_box.metric("Spent this session", f"${ss.spend:.3f}")
    st.stop()

n_slides = len(deck.slides)
n_imgs = sum(len(s.images) for s in deck.slides)
st.caption(f"**{deck.name}** - {n_slides} slides, {n_imgs} embedded images")
stem = Path(deck.name).stem

with st.expander("🎯 Inspiration images (optional): the model will make something in a similar style",
                 expanded=False):
    ref_files = st.file_uploader("Upload up to 3 images you like (slides, posters, diagrams, photos...)",
                                 type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True)
    ref_files = (ref_files or [])[:3]
    refs = [f.getvalue() for f in ref_files]
    ref_note = st.text_input("What should it take from them? (optional)",
                             placeholder="e.g. the colour palette and the flat illustration style")
    if refs:
        for col, f in zip(st.columns(len(refs)), ref_files):
            col.image(f.getvalue(), caption=f.name, width="stretch")
        st.caption("Used by both tabs: the style guide, every redesigned slide, the image review and "
                   "every generated image.")
if refs:
    st.caption(f"🎯 Using {len(refs)} inspiration image(s).")

tab_redesign, tab_images = st.tabs(["✨ Redesign the whole deck", "🖼️ Improve images"])

# ---------------- use case 1: redesign ----------------
with tab_redesign:
    prompt = st.text_area(
        "How should the deck look?",
        "Redesign this presentation with a modern, cohesive and professional look. "
        "Use clear visual hierarchy, a tasteful colour palette and relevant icons or illustrations.",
        key="rd_prompt")
    c1, c2 = st.columns([3, 2])
    selected = c1.multiselect("Slides to redesign", list(range(1, n_slides + 1)),
                              default=list(range(1, n_slides + 1)))
    use_anchor = c2.checkbox("Do the first slide first and use it as the style reference", True,
                             help="Slower, but the slides look much more consistent.")
    st.caption(f"This will make {len(selected)} image calls and 1 analysis call.")

    if st.button("Redesign", type="primary", disabled=not selected):
        c = client()
        with st.spinner("Writing a style guide for the deck..."):
            brief, cost = redesign.style_brief(c, deck, prompt, refs, ref_note)
            ss.spend += cost
            ss.brief = brief
        idxs = [i - 1 for i in selected]
        ss.anchor = None
        if use_anchor:
            first = idxs.pop(0)
            res = run_parallel({first: lambda: redesign.redesign_slide(
                c, deck, first, ss.brief, prompt, None, refs, ref_note)},
                               "Designing the first slide")
            ss.redesigned.update(res)
            ss.anchor = res.get(first)
        res = run_parallel({i: (lambda i=i: redesign.redesign_slide(
                                c, deck, i, ss.brief, prompt, ss.anchor, refs, ref_note))
                            for i in idxs}, "Redesigning slides")
        ss.redesigned.update(res)

    if "brief" in ss:
        st.text_area("Style guide (edit it, then regenerate single slides below)", key="brief", height=140)

    if ss.redesigned:
        pages = [ss.redesigned.get(i) or s.render for i, s in enumerate(deck.slides)]
        d1, d2, d3 = st.columns(3)
        d1.download_button("⬇️ PDF", export.images_to_pdf(pages, deck.page_w, deck.page_h),
                           f"{stem}-redesigned.pdf", "application/pdf")
        d2.download_button("⬇️ PowerPoint (image slides)",
                           export.images_to_pptx(pages, deck.page_w, deck.page_h),
                           f"{stem}-redesigned.pptx")
        d3.download_button("⬇️ Slide images (ZIP)",
                           export.zip_files({f"slide-{i + 1:02d}.png": img
                                             for i, img in sorted(ss.redesigned.items())}),
                           f"{stem}-slides.zip", "application/zip")

        for i in sorted(ss.redesigned):
            st.divider()
            st.subheader(f"Slide {i + 1}")
            a, b = st.columns(2)
            a.image(deck.slides[i].render, caption="Original", width="stretch")
            b.image(ss.redesigned[i], caption="Redesigned", width="stretch")
            if b.button("🔄 Regenerate this slide", key=f"regen{i}"):
                res = run_parallel({i: lambda: redesign.redesign_slide(
                    client(), deck, i, ss.get("brief", ""), prompt, ss.anchor, refs, ref_note)}, f"Slide {i + 1}")
                ss.redesigned.update(res)
                st.rerun()

# ---------------- use case 2: improve images ----------------
with tab_images:
    prompt2 = st.text_area(
        "What should change?",
        "Look at the images and diagrams in this deck and suggest better ones that match each "
        "slide's content and the deck's existing look.",
        key="im_prompt")
    if st.button("🔍 Find images to improve", type="primary"):
        c = client()
        res = run_parallel({i: (lambda i=i: improve.analyze_slide(c, deck, i, prompt2, refs, ref_note))
                            for i in range(n_slides)}, "Reviewing slides")
        # keep the user's own requests (and their options) when re-running the review
        customs = [s for s in ss.suggestions if "-custom" in s.key]
        ss.suggestions = [s for i in sorted(res) for s in res[i]] + customs
        ss.options = {k: v for k, v in ss.options.items() if "-custom" in k}
        if not ss.suggestions:
            st.info("The reviewer found nothing worth changing. Try a more specific request.")

    with st.expander("➕ Add your own request (e.g. \"make the diagram on slide 3 like my inspiration image\")"):
        cs = st.selectbox("Slide", list(range(1, n_slides + 1)), key="custom_slide") - 1
        cslide = deck.slides[cs]
        targets = ["New visual"] + [im.id for im in cslide.images]
        a, b = st.columns([1, 2])
        target = b.selectbox("Replace", targets, format_func=lambda t: (
            "Nothing - add a new visual" if t == "New visual" else f"Image {t}"), key="custom_target")
        target_img = next((im for im in cslide.images if im.id == target), None)
        a.image(target_img.data if target_img else cslide.render, width="stretch")
        cprompt = b.text_area("What should the image show?", key="custom_prompt",
                              placeholder="e.g. a clean flowchart of the 4 steps, in the style of my "
                                          "inspiration image")
        if b.button("Add to the list", disabled=not cprompt.strip()):
            ss.custom_seq += 1  # never reuse a key, even after items are removed
            key = f"{target_img.id if target_img else f's{cs}-new'}-custom{ss.custom_seq}"
            ss.suggestions.append(improve.Suggestion(key, cs, target_img, "Your request", cprompt.strip()))
            st.rerun()

    if ss.suggestions:
        h1, h2 = st.columns([4, 1])
        h1.write(f"**{len(ss.suggestions)} items.** Edit the prompts, untick what you don't want, "
                 "then generate options. Remove items you're done with to keep the list tidy.")
        h2.button("🗑️ Clear list", on_click=remove_suggestions, width="stretch",
                  help="Removes every item and its generated options.")
        for sug in ss.suggestions:
            with st.container(border=True):
                left, right = st.columns([1, 2])
                if sug.image:
                    left.image(sug.image.data, caption=f"Slide {sug.slide + 1} - current image",
                               width="stretch")
                else:
                    left.image(deck.slides[sug.slide].render,
                               caption=f"Slide {sug.slide + 1} - new visual suggested",
                               width="stretch")
                right.markdown(f"**Slide {sug.slide + 1}** - {sug.issue}")
                right.text_area("Image prompt", sug.prompt, key=f"prompt_{sug.key}", height=110)
                r1, r2 = right.columns([3, 1])
                r1.checkbox("Generate options for this", True, key=f"sel_{sug.key}")
                r2.button("🗑️ Remove", key=f"del_{sug.key}", on_click=remove_suggestions,
                          args=([sug.key],), width="stretch",
                          help="Remove this item and its generated options from the list.")
                opts = ss.options.get(sug.key, [])
                if opts:
                    cols = st.columns(len(opts))
                    for k, (col, img) in enumerate(zip(cols, opts)):
                        col.image(img, caption=f"Option {k + 1}", width="stretch")
                    none_label = "Keep original" if sug.image else "Don't add"
                    st.radio("Use", [none_label] + [f"Option {k + 1}" for k in range(len(opts))],
                             index=1, horizontal=True, key=f"pick_{sug.key}")

        n_opts = st.slider("Options per image", 1, 4, 2)
        chosen = [s for s in ss.suggestions if ss.get(f"sel_{s.key}", True)]
        st.caption(f"This will make {len(chosen) * n_opts} image calls.")
        if st.button("🎨 Generate options", type="primary", disabled=not chosen):
            c = client()
            jobs = {(s.key, k): (lambda s=s: improve.generate_option(
                        c, deck, s, ss.get(f"prompt_{s.key}", s.prompt), prompt2, refs, ref_note))
                    for s in chosen for k in range(n_opts)}
            res = run_parallel(jobs, "Generating images")
            for s in chosen:
                ss.options[s.key] = [res[(s.key, k)] for k in range(n_opts) if (s.key, k) in res]
                ss.pop(f"pick_{s.key}", None)
            st.rerun()

        # ---- downloads ----
        picks = []
        for s in ss.suggestions:
            opts = ss.options.get(s.key, [])
            label = ss.get(f"pick_{s.key}", "")
            if opts and label.startswith("Option "):
                picks.append((s, opts[int(label.split()[1]) - 1]))
        if ss.options:
            st.divider()
            st.subheader("Download")
            all_opts = {f"slide-{s.slide + 1:02d}_{s.key}_option-{k + 1}.png": img
                        for s in ss.suggestions for k, img in enumerate(ss.options.get(s.key, []))}
            d1, d2, d3 = st.columns(3)
            d1.download_button("⬇️ Chosen images (ZIP)",
                               export.zip_files({f"slide-{s.slide + 1:02d}_{s.key}.png": img
                                                 for s, img in picks}),
                               f"{stem}-chosen-images.zip", "application/zip", disabled=not picks)
            d2.download_button("⬇️ All options (ZIP)", export.zip_files(all_opts),
                               f"{stem}-all-options.zip", "application/zip")
            swaps = [(s.image, img) for s, img in picks if s.image]
            if swaps:
                try:
                    if deck.kind == "pptx":
                        d3.download_button("⬇️ Deck with images swapped (PPTX)",
                                           export.replace_in_pptx(deck.source, swaps),
                                           f"{stem}-new-images.pptx")
                    else:
                        d3.download_button("⬇️ Deck with images swapped (PDF)",
                                           export.replace_in_pdf(deck.source, swaps),
                                           f"{stem}-new-images.pdf", "application/pdf")
                except Exception as e:
                    d3.error(f"Could not swap images into the deck: {e}")
            if any(not s.image for s, _ in picks):
                st.caption("New visuals (slides that had no image) are in the ZIP. Place them yourself.")

spend_box.metric("Spent this session", f"${ss.spend:.3f}")
