"""
document_parser.py
------------------
Parses a .docx file and extracts Q&A pairs with associated images.

Heuristics used to identify a "question" paragraph:
  1. Paragraph style starts with "Heading"
  2. Text ends with "?"
  3. Text matches Q:/Question: prefix pattern
  4. All non-empty runs are bold AND text is < 300 chars

Usage (standalone test):
  python document_parser.py "SOP for QR recall.docx"
"""

import json
import os
import re

from docx import Document


# ---------------------------------------------------------------------------
# Image extraction
# ---------------------------------------------------------------------------

def extract_images(doc, images_dir: str, img_prefix: str = "") -> dict:
    """
    Extract every image from the document's relationship parts and save
    them to *images_dir*.  Returns a dict mapping rId -> filename.
    img_prefix is prepended to filenames to avoid clashes across multiple docs.
    """
    os.makedirs(images_dir, exist_ok=True)
    image_map: dict = {}

    for rId, rel in doc.part.rels.items():
        if "/image" not in rel.reltype:
            continue
        try:
            img_part = rel.target_part
            ct = img_part.content_type.lower()

            if "jpeg" in ct or "jpg" in ct:
                ext = "jpg"
            elif "png" in ct:
                ext = "png"
            elif "gif" in ct:
                ext = "gif"
            elif "bmp" in ct:
                ext = "bmp"
            else:
                ext = "png"          # safe fallback

            filename = f"{img_prefix}{rId}.{ext}" if img_prefix else f"{rId}.{ext}"
            filepath = os.path.join(images_dir, filename)
            with open(filepath, "wb") as fh:
                fh.write(img_part.blob)
            image_map[rId] = filename
        except Exception as exc:
            print(f"  [WARN] Could not extract image {rId}: {exc}")

    return image_map


def get_image_rids_in_paragraph(para) -> list:
    """
    Return a list of relationship IDs for images referenced inside a
    paragraph element.  Works by scanning the raw paragraph XML for the
    standard ``r:embed="rIdN"`` attribute pattern used by Word.
    """
    return re.findall(r'r:embed="(rId\d+)"', para._element.xml)


# ---------------------------------------------------------------------------
# Question detection
# ---------------------------------------------------------------------------

def is_question_paragraph(para) -> bool:
    """Return True if this paragraph looks like a question."""
def is_question_paragraph(para) -> bool:
    """Return True only if this paragraph is an explicit question.

    A question is a paragraph whose text starts with a ``Q`` / ``Q1.`` /
    ``Question:`` prefix (e.g. ``Q. How to create a Quick Release:``).
    Everything between two such paragraphs is treated as the answer body,
    so step/note lines stay attached to their question.
    """
    text = para.text.strip()
    if not text:
        return False

    # Explicit Q: / Q. / Q1. / Question: prefixes only
    return bool(re.match(
        r"^(Q\s*\d*\s*[:.)\-]|Question\s*\d*\s*[:.)\-])\s*.+",
        text,
        re.IGNORECASE,
    ))


# ---------------------------------------------------------------------------
# Main parser
# ---------------------------------------------------------------------------

def parse_document(docx_path: str, output_dir: str = "data", save_json: bool = True):
    """
    Parse *docx_path* and write extracted data to *output_dir*.

    Parameters
    ----------
    save_json : if False, skip writing qa_data.json (used when merging multiple docs)

    Returns
    -------
    qa_pairs : list[dict]
        Each dict has keys: id, question, answer, images
    image_map : dict
        Mapping rId -> saved filename
    """
    print(f"[INFO] Parsing: {docx_path}")
    os.makedirs(output_dir, exist_ok=True)
    images_dir = os.path.join(output_dir, "images")

    doc = Document(docx_path)

    # Derive a safe filename prefix so images from different docs don't clash
    stem = os.path.splitext(os.path.basename(docx_path))[0]
    img_prefix = re.sub(r'[^\w]', '_', stem) + "_"

    # Step 1 — extract images
    print("  Extracting images …")
    image_map = extract_images(doc, images_dir, img_prefix)
    print(f"  Found {len(image_map)} image(s)")

    # Step 2 — walk body paragraphs and group into Q&A pairs
    qa_pairs: list = []
    current_q: str | None = None
    current_a_lines: list = []
    current_imgs: list = []

    for para in doc.paragraphs:
        text = para.text.strip()
        para_images = [
            image_map[rid]
            for rid in get_image_rids_in_paragraph(para)
            if rid in image_map
        ]

        if is_question_paragraph(para):
            # Flush previous accumulation
            if current_q is not None:
                qa_pairs.append(_make_qa(len(qa_pairs) + 1, current_q, current_a_lines, current_imgs))
            current_q = text
            current_a_lines = []
            current_imgs = list(para_images)
        elif current_q is not None:
            if text:
                current_a_lines.append(text)
            current_imgs.extend(para_images)

    # Flush the last Q&A
    if current_q is not None:
        qa_pairs.append(_make_qa(len(qa_pairs) + 1, current_q, current_a_lines, current_imgs))

    # Step 3 — persist to JSON (skipped when called from multi-doc loader)
    if save_json:
        json_path = os.path.join(output_dir, "qa_data.json")
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(qa_pairs, fh, indent=2, ensure_ascii=False)
        print(f"  Saved to:  {json_path}")

    print(f"  Extracted {len(qa_pairs)} Q&A pair(s)")
    return qa_pairs, image_map


def _make_qa(qa_id: int, question: str, answer_lines: list, images: list) -> dict:
    # Strip a leading Q / Q. / Q1: / Question: prefix from the displayed text
    clean_q = re.sub(
        r"^(Q\s*\d*\s*[:.)\-]|Question\s*\d*\s*[:.)\-])\s*",
        "",
        question.strip(),
        flags=re.IGNORECASE,
    ).strip()
    return {
        "id": qa_id,
        "question": clean_q or question.strip(),
        "answer": "\n".join(answer_lines).strip(),
        # deduplicate while preserving insertion order
        "images": list(dict.fromkeys(images)),
    }


# ---------------------------------------------------------------------------
# Standalone test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else "SOP for QR recall.docx"
    if not os.path.exists(target):
        print(f"File not found: {target}")
        sys.exit(1)

    pairs, _ = parse_document(target)
    print()
    for p in pairs:
        bar = "=" * 60
        print(f"\n{bar}")
        print(f"[{p['id']}] Q: {p['question']}")
        answer_preview = p["answer"][:200] + ("…" if len(p["answer"]) > 200 else "")
        print(f"     A: {answer_preview}")
        if p["images"]:
            print(f"     Images: {p['images']}")
