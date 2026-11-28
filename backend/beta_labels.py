"""Fixed landscape print layouts for Beta inventory labels."""

import io
from functools import lru_cache

import qrcode
from fastapi import HTTPException
from PIL import Image, ImageDraw

from warehouse_v18 import label_font


LABEL_SIZE_MM = {"equipment": (50, 30), "consumable": (80, 50)}


def label_resolution(dpi):
    if dpi not in (203, 300):
        raise HTTPException(400, "Выберите 203 или 300 dpi")
    # All media edges are multiples of 10 mm. This keeps PDF page sizes exact.
    return round(dpi / 2.54) * 2.54


def label_pixels(kind, dpi):
    resolution = label_resolution(dpi)
    return tuple(round(edge * resolution / 25.4) for edge in LABEL_SIZE_MM[kind])


@lru_cache(maxsize=128)
def _font(size):
    return label_font(size)


def _wrap(draw, text, font, width):
    lines = []
    line = ""
    for word in text.split():
        joined = f"{line} {word}".strip()
        if draw.textlength(joined, font=font) <= width:
            line = joined
            continue
        if line:
            lines.append(line)
        if draw.textlength(word, font=font) <= width:
            line = word
            continue
        line = ""
        for char in word:
            if line and draw.textlength(line + char, font=font) > width:
                lines.append(line)
                line = ""
            line += char
    return "\n".join([*lines, line])


def _draw_text(draw, text, area, max_size, max_lines, *, align):
    left, top, width, height = area
    # Prefer a single line when it has room, then wrap longer product names or codes.
    for limit, min_size in ((1, max(8, max_size // 3)), (max_lines, 8)):
        largest = max_size
        fitted = None
        while min_size <= largest:
            size = (min_size + largest) // 2
            font = _font(size)
            value = text if limit == 1 else _wrap(draw, text, font, width)
            spacing = max(1, size // 8)
            bounds = draw.multiline_textbbox(
                (0, 0), value, font=font, spacing=spacing, align=align,
            )
            x0, y0, x1, y1 = bounds
            if value.count("\n") < limit and x1 - x0 <= width and y1 - y0 <= height:
                fitted = value, font, spacing, bounds
                min_size = size + 1
            else:
                largest = size - 1

        if fitted:
            value, font, spacing, (x0, y0, x1, y1) = fitted
            offset = (width - (x1 - x0)) / 2 if align == "center" else 0
            draw.multiline_text(
                (left + offset - x0, top + (height - (y1 - y0)) / 2 - y0),
                value, font=font, spacing=spacing, align=align, fill="black",
            )
            return
    raise HTTPException(400, "Текст не помещается на этикетке. Сократите название или код.")


def label_image(code, name, kind, dpi=203):
    width, height = label_pixels(kind, dpi)
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    pad = round(label_resolution(dpi) / 25.4)
    heading = round(height * .25) if kind == "consumable" else 0
    if heading:
        _draw_text(draw, " ".join(str(name).split()), (pad, pad, width - 2 * pad, heading),
                   round(heading * 1.15), 2, align="left")

    top = pad + heading if heading else 0
    bottom_height = height - top
    qr_area = min(bottom_height, round(width * .48)) if heading else bottom_height
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4, box_size=1)
    qr.add_data(str(code))
    qr.make(fit=True)
    qr.box_size = qr_area // (qr.modules_count + 2 * qr.border)
    with qr.make_image(fill_color="black", back_color="white").convert("RGB") as symbol:
        # The four-module quiet zone already provides the QR's outer print margin.
        image.paste(symbol, (0, top + (bottom_height - symbol.height) // 2))
        code_left = symbol.width + pad // 2
    code_width = width - code_left - pad
    code_size = round(height * .40)
    if heading:
        _draw_text(draw, str(code), (code_left, top, code_width, bottom_height),
                   code_size, 4, align="center")
    else:
        with Image.new("RGB", (height - 2 * pad, code_width), "white") as strip:
            _draw_text(ImageDraw.Draw(strip), str(code), (0, 0, *strip.size),
                       code_size, 4, align="center")
            with strip.transpose(Image.Transpose.ROTATE_270) as vertical_code:
                image.paste(vertical_code, (code_left, pad))
    return image


def labels_pdf_bytes(rows, dpi, copies=1):
    resolution = label_resolution(dpi)
    if not rows:
        raise HTTPException(400, "Нет товаров для печати")
    if len(rows) * copies > 500:
        raise HTTPException(400, "Выберите до 500 этикеток с учётом копий")
    sizes = {kind: label_pixels(kind, dpi) for kind in LABEL_SIZE_MM}
    if copies * sum(sizes[row["kind"]][0] * sizes[row["kind"]][1] for row in rows) > 100_000_000:
        raise HTTPException(400, "Уменьшите число этикеток или разрешение печати")

    images = []
    try:
        for row in rows:
            images.append(label_image(row["code"], row["name"], row["kind"], dpi))
        pages = [image for image in images for _ in range(copies)]
        output = io.BytesIO()
        pages[0].save(output, format="PDF", resolution=resolution, save_all=True, append_images=pages[1:])
        output.seek(0)
        return output
    finally:
        for image in images:
            image.close()
