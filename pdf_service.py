from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from textwrap import wrap

from jinja2 import Environment, FileSystemLoader, select_autoescape

from config import OUTPUT_DIR, TEMPLATE_DIR, ensure_app_dirs


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=select_autoescape(["html", "xml"]),
    )


def generate_share_pdf(
    *,
    share_id: int,
    recipient: str,
    purpose: str,
    expires_on: str,
    access_mode: str,
    watermark: str,
    documents: list,
) -> Path:
    ensure_app_dirs()
    template = _env().get_template("share_template.html")
    now = datetime.now()
    html = template.render(
        share_id=share_id,
        recipient=recipient,
        purpose=purpose,
        expires_on=expires_on,
        access_mode=access_mode,
        watermark=watermark,
        documents=documents,
        generated_at=now.strftime("%d %b %Y, %I:%M %p"),
    )
    filename = f"share_{share_id}_{now.strftime('%Y%m%d_%H%M%S')}.pdf"
    output_path = OUTPUT_DIR / filename
    if os.getenv("DOCUMENT_HANDLER_USE_WEASYPRINT", "").lower() in {"1", "true", "yes"}:
        from weasyprint import HTML

        HTML(string=html, base_url=str(TEMPLATE_DIR)).write_pdf(output_path)
    else:
        _write_basic_pdf(
            output_path=output_path,
            share_id=share_id,
            recipient=recipient,
            purpose=purpose,
            expires_on=expires_on,
            access_mode=access_mode,
            watermark=watermark,
            documents=documents,
            generated_at=now.strftime("%d %b %Y, %I:%M %p"),
        )
    return output_path


def _pdf_escape(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _draw_line(commands: list[str], text: str, x: int, y: int, size: int = 10) -> None:
    commands.append(f"BT /F1 {size} Tf {x} {y} Td ({_pdf_escape(text)}) Tj ET")


def _field(item, key: str, default: str = ""):
    if isinstance(item, dict):
        return item.get(key, default)
    try:
        value = item[key]
    except Exception:
        return default
    return value if value is not None else default


def _write_basic_pdf(
    *,
    output_path: Path,
    share_id: int,
    recipient: str,
    purpose: str,
    expires_on: str,
    access_mode: str,
    watermark: str,
    documents: list,
    generated_at: str,
) -> None:
    commands: list[str] = []
    annotations: list[tuple[int, int, int, int, str]] = []

    y = 790
    _draw_line(commands, "Document Access Sheet", 50, y, 20)
    y -= 24
    _draw_line(commands, f"Share ID: DH-{share_id:05d}", 50, y, 10)
    y -= 28

    details = [
        ("Recipient", recipient),
        ("Purpose", purpose),
        ("Valid Until", expires_on),
        ("Access Mode", access_mode),
    ]
    for label, value in details:
        _draw_line(commands, f"{label}: {value}", 50, y, 11)
        y -= 18

    if watermark:
        y -= 4
        _draw_line(commands, f"Watermark: {watermark}", 50, y, 10)
        y -= 22

    _draw_line(commands, "Documents Shared", 50, y, 14)
    y -= 20

    for index, doc in enumerate(documents, start=1):
        if y < 120:
            _draw_line(commands, "More documents were selected than fit this starter template.", 50, y, 10)
            break

        _draw_line(
            commands,
            f"{index}. {_field(doc, 'name')} | {_field(doc, 'category')} | {_field(doc, 'sensitivity')}",
            50,
            y,
            11,
        )
        y -= 16

        url = _field(doc, "access_url") or _field(doc, "external_url")
        if url:
            link_text = str(url)
            for line in wrap(link_text, width=80):
                _draw_line(commands, line, 68, y, 9)
                annotations.append((68, y - 2, 530, y + 11, link_text))
                y -= 13
        else:
            _draw_line(
                commands,
                "Stored in encrypted local vault. Provide access manually if required.",
                68,
                y,
                9,
            )
            y -= 14
        y -= 8

    notice = (
        "Confidential: intended only for the named recipient and purpose. "
        "Do not forward, upload, archive, or reuse without written permission."
    )
    y = max(y - 12, 90)
    for line in wrap(notice, width=88):
        _draw_line(commands, line, 50, y, 9)
        y -= 12

    _draw_line(commands, f"Generated at {generated_at}. Revoke links after use.", 50, 45, 8)

    content = "\n".join(commands).encode("latin-1", errors="replace")
    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")

    annot_refs = []
    first_annotation_obj = 6
    for idx, _ in enumerate(annotations):
        annot_refs.append(f"{first_annotation_obj + idx} 0 R")
    annots = f"/Annots [{' '.join(annot_refs)}]" if annot_refs else ""
    objects.append(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        f"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R {annots} >>".encode()
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream"
    )

    for x1, y1, x2, y2, url in annotations:
        escaped_url = _pdf_escape(url)
        objects.append(
            (
                f"<< /Type /Annot /Subtype /Link /Rect [{x1} {y1} {x2} {y2}] "
                f"/Border [0 0 0] /A << /S /URI /URI ({escaped_url}) >> >>"
            ).encode("latin-1", errors="replace")
        )

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode())
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")

    xref_start = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_start}\n%%EOF\n"
        ).encode()
    )
    output_path.write_bytes(pdf)
