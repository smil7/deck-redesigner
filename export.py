"""Build output files: PDF/PPTX from slide images, in-place image swaps, ZIPs."""
import io
import zipfile

import pymupdf as fitz
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from ingest import SlideImage, iter_pictures


def cover_crop(img: bytes, w: float, h: float, fmt: str = "PNG") -> bytes:
    """Center-crop img to the aspect ratio w:h (like CSS object-fit: cover)."""
    im = Image.open(io.BytesIO(img))
    im = im.convert("RGBA" if fmt == "PNG" else "RGB")
    target = w / h
    iw, ih = im.size
    if iw / ih > target:
        nw = int(ih * target)
        im = im.crop(((iw - nw) // 2, 0, (iw - nw) // 2 + nw, ih))
    else:
        nh = int(iw / target)
        im = im.crop((0, (ih - nh) // 2, iw, (ih - nh) // 2 + nh))
    buf = io.BytesIO()
    im.save(buf, fmt, **({"quality": 92} if fmt == "JPEG" else {}))
    return buf.getvalue()


def images_to_pdf(pages: list, page_w: float, page_h: float) -> bytes:
    doc = fitz.open()
    for img in pages:
        page = doc.new_page(width=page_w, height=page_h)
        page.insert_image(page.rect, stream=cover_crop(img, page_w, page_h, "JPEG"))
    return doc.tobytes(deflate=True)


def images_to_pptx(pages: list, page_w: float, page_h: float) -> bytes:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = int(prs.slide_width * page_h / page_w)
    blank = prs.slide_layouts[6]
    for img in pages:
        slide = prs.slides.add_slide(blank)
        data = cover_crop(img, page_w, page_h, "JPEG")
        slide.shapes.add_picture(io.BytesIO(data), 0, 0, prs.slide_width, prs.slide_height)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def replace_in_pptx(src: bytes, replacements: list[tuple[SlideImage, bytes]]) -> bytes:
    prs = Presentation(io.BytesIO(src))
    for im, new in replacements:
        _, sidx, shape_id = im.ref
        for parent, sh in iter_pictures(prs.slides[sidx].shapes):
            if sh.shape_id != shape_id:
                continue
            data = cover_crop(new, sh.width, sh.height)
            pic = parent.add_picture(io.BytesIO(data), sh.left, sh.top, sh.width, sh.height)
            old = sh._element
            old.addprevious(pic._element)  # keep the original z-order
            old.getparent().remove(old)
            break
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def replace_slides_in_pptx(src: bytes, slides: dict[int, bytes]) -> bytes:
    """Keep the original PPTX, but turn the given slides (pptx index -> image) into full-bleed image slides.
    Other slides stay fully editable; speaker notes of replaced slides are kept."""
    prs = Presentation(io.BytesIO(src))
    sw, sh_ = prs.slide_width, prs.slide_height
    for sidx, img in slides.items():
        slide = prs.slides[sidx]
        for shape in list(slide.shapes):
            el = shape._element
            el.getparent().remove(el)
        data = cover_crop(img, sw, sh_, "JPEG")
        slide.shapes.add_picture(io.BytesIO(data), 0, 0, sw, sh_)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def replace_in_pdf(src_pdf: bytes, replacements: list[tuple[SlideImage, bytes]]) -> bytes:
    doc = fitz.open(stream=src_pdf, filetype="pdf")
    for im, new in replacements:
        _, page, xref = im.ref
        doc[page].replace_image(xref, stream=cover_crop(new, im.frame_w, im.frame_h))
    return doc.tobytes(garbage=3, deflate=True)


def zip_files(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()
