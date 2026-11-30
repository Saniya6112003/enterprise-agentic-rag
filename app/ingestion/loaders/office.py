import logfire
import docx as python_docx
from pptx import Presentation


def _parse_docx(file_path: str) -> str:
    doc = python_docx.Document(file_path)
    # Blank-line separated so the paragraph chunker can split on "\n\n".
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _parse_pptx(file_path: str) -> str:
    prs = Presentation(file_path)
    slides = []
    for slide in prs.slides:
        texts = [shape.text.strip() for shape in slide.shapes
                 if hasattr(shape, "text") and shape.text.strip()]
        if texts:
            slides.append("\n".join(texts))
    return "\n\n".join(slides)


def parse_office(file_path: str):
    """
    Parses Office documents (.docx, .pptx) locally with python-docx / python-pptx.
    These formats are structured and lightweight, so no layout model is needed —
    and the Unstructured partitioner used previously hangs on this environment
    (same reason evals/data_parser.py bypasses it).
    """
    with logfire.span("📄 Office Document Parsing", filename=file_path):
        try:
            if file_path.lower().endswith(".pptx"):
                full_text = _parse_pptx(file_path)
            else:
                full_text = _parse_docx(file_path)

            if not full_text.strip():
                logfire.warning(f"⚠️ Office parser returned empty text for {file_path}")
            else:
                logfire.info(f"✅ Successfully parsed {len(full_text)} characters")

            return full_text
        except Exception as e:
            logfire.error(f"❌ Office Parse Failed: {e}")
            raise e
