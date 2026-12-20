"""QR codes for vehicle labels. A code holds one short link: <base url>/q/<token>."""
import io

import segno


def scan_url(base_url, token):
    return f"{base_url.rstrip('/')}/q/{token}"


def _code(text):
    return segno.make(text, error="m")  # level M survives scuffs and dirt on a sticker


def qr_svg(text, dark="#1b2430"):
    """Inline SVG with no fixed size, so CSS decides how big the label is."""
    buffer = io.BytesIO()
    _code(text).save(buffer, kind="svg", scale=1, border=2, dark=dark, light="#ffffff",
                     xmldecl=False, svgns=True, nl=False, omitsize=True)
    return buffer.getvalue().decode("utf-8")


def qr_png(text, scale=10):
    buffer = io.BytesIO()
    _code(text).save(buffer, kind="png", scale=scale, border=4)
    return buffer.getvalue()
