"""Load a PDF or PPTX into slides: a render, the text, and the embedded images."""
import io
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

import pymupdf as fitz
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

RENDER_WIDTH = 1600
MIN_PDF_PT = 50          # ignore images smaller than this (points) on PDF pages
MIN_PPTX_EMU = 457200    # 0.5 inch
MAX_IMAGES_PER_SLIDE = 6


@dataclass
class SlideImage:
    id: str
    slide: int          # 0-based page index in the rendered deck
    data: bytes         # PNG
    frame_w: float      # size of the frame it sits in (any unit; used for aspect)
    frame_h: float
    ref: tuple          # ("pdf", page, xref) or ("pptx", pptx_slide_idx, shape_id)


@dataclass
class Slide:
    index: int
    render: bytes
    text: str
    images: list = field(default_factory=list)
    pptx_index: int | None = None  # index of this page's slide in the source PPTX (hidden slides are skipped)


@dataclass
class Deck:
    name: str
    kind: str           # "pdf" | "pptx"
    source: bytes
    pdf: bytes
    slides: list
    page_w: float
    page_h: float


# ---------- PPTX -> PDF ----------

def _powerpoint_export(src: str, out: str) -> None:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        app = win32com.client.Dispatch("PowerPoint.Application")
        pres = app.Presentations.Open(src, True, False, False)  # ReadOnly, Untitled, WithWindow
        try:
            pres.SaveAs(out, 32)  # ppSaveAsPDF
        finally:
            pres.Close()
        if app.Presentations.Count == 0:  # don't close the user's own open decks
            app.Quit()
    finally:
        pythoncom.CoUninitialize()


def _find_soffice():
    for c in (shutil.which("soffice"), r"C:\Program Files\LibreOffice\program\soffice.exe",
              "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if c and os.path.exists(c):
            return c
    return None


def pptx_to_pdf(data: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        src, out = os.path.join(d, "deck.pptx"), os.path.join(d, "deck.pdf")
        with open(src, "wb") as f:
            f.write(data)
        errors = []
        try:
            _powerpoint_export(src, out)
        except Exception as e:
            errors.append(f"PowerPoint: {e}")
        if not os.path.exists(out):
            soffice = _find_soffice()
            if soffice:
                subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", d, src],
                               check=False, timeout=300, capture_output=True)
            else:
                errors.append("LibreOffice: not found")
        if not os.path.exists(out):
            raise RuntimeError("Could not convert PPTX to PDF. Install PowerPoint or LibreOffice. "
                               + "; ".join(errors))
        with open(out, "rb") as f:
            return f.read()


# ---------- image extraction ----------

def iter_pictures(shapes):
    """Yield (parent_shapes, shape) for every picture, including inside groups."""
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from iter_pictures(sh.shapes)
            continue
        try:
            sh.image  # raises for non-picture shapes / empty placeholders
        except Exception:
            continue
        yield shapes, sh


def _to_png(blob: bytes):
    try:
        im = Image.open(io.BytesIO(blob))
        im.load()
        buf = io.BytesIO()
        im.convert("RGBA").save(buf, "PNG")
        return buf.getvalue()
    except Exception:
        return None  # e.g. EMF/WMF


def _pptx_images(data: bytes, page_count: int) -> tuple[dict, list]:
    """Returns ({page: [SlideImage]}, [pptx slide index for each page])."""
    prs = Presentation(io.BytesIO(data))
    all_idx = list(range(len(prs.slides)))
    visible = [i for i, s in enumerate(prs.slides) if s._element.get("show") != "0"]
    order = visible if len(visible) == page_count else all_idx
    result = {}
    for page, sidx in enumerate(order[:page_count]):
        imgs = []
        for _, sh in iter_pictures(prs.slides[sidx].shapes):
            if not sh.width or sh.width < MIN_PPTX_EMU or sh.height < MIN_PPTX_EMU:
                continue
            png = _to_png(sh.image.blob)
            if png:
                imgs.append(SlideImage(f"s{page}-shape{sh.shape_id}", page, png,
                                       sh.width, sh.height, ("pptx", sidx, sh.shape_id)))
        imgs.sort(key=lambda im: -im.frame_w * im.frame_h)
        result[page] = imgs[:MAX_IMAGES_PER_SLIDE]
    return result, order[:page_count]


def _pdf_images(page, i: int) -> list:
    seen, out = set(), []
    for img in page.get_images(full=True):
        xref = img[0]
        if xref in seen:
            continue
        seen.add(xref)
        try:
            rects = page.get_image_rects(xref)
        except Exception:
            continue
        if not rects:
            continue
        r = rects[0]
        if r.width < MIN_PDF_PT or r.height < MIN_PDF_PT:
            continue
        clip = r & page.rect
        if clip.is_empty:
            continue
        png = page.get_pixmap(clip=clip, dpi=150).tobytes("png")
        out.append(SlideImage(f"p{i}-x{xref}", i, png, r.width, r.height, ("pdf", i, xref)))
    out.sort(key=lambda im: -im.frame_w * im.frame_h)
    return out[:MAX_IMAGES_PER_SLIDE]


def load(name: str, data: bytes) -> Deck:
    kind = "pptx" if name.lower().endswith(".pptx") else "pdf"
    pdf = pptx_to_pdf(data) if kind == "pptx" else data
    doc = fitz.open(stream=pdf, filetype="pdf")
    pptx_imgs, pptx_order = _pptx_images(data, doc.page_count) if kind == "pptx" else ({}, [])
    slides = []
    for i, page in enumerate(doc):
        zoom = RENDER_WIDTH / page.rect.width
        render = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png")
        images = pptx_imgs.get(i, []) if kind == "pptx" else _pdf_images(page, i)
        pptx_index = pptx_order[i] if i < len(pptx_order) else None
        slides.append(Slide(i, render, page.get_text().strip(), images, pptx_index))
    w, h = doc[0].rect.width, doc[0].rect.height
    doc.close()
    return Deck(name, kind, data, pdf, slides, w, h)
