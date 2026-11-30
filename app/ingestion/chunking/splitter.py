from typing import List
import logfire


def _split_oversized(paragraph: str, chunk_size: int) -> List[str]:
    """
    Breaks a single paragraph longer than chunk_size into pieces, preferring line
    boundaries, then word boundaries. Without this, sources with no blank lines
    (e.g. parsed HTML) became one multi-thousand-character chunk.
    """
    pieces, current = [], ""
    for line in paragraph.split("\n"):
        while len(line) > chunk_size:
            cut = line.rfind(" ", 0, chunk_size)
            cut = cut if cut > 0 else chunk_size
            if current.strip():
                pieces.append(current.strip())
                current = ""
            pieces.append(line[:cut].strip())
            line = line[cut:]
        if len(current) + len(line) + 1 > chunk_size and current.strip():
            pieces.append(current.strip())
            current = ""
        current += line + "\n"
    if current.strip():
        pieces.append(current.strip())
    return pieces


def chunk_text(text: str, chunk_size: int = 1500) -> List[str]:
    """
    Simple semantic-ish chunker that splits by paragraphs.
    Ensures chunks do not exceed the specified size.
    """
    with logfire.span("✂️ Text Chunking", text_length=len(text)):
        if not text.strip():
            return []

        paragraphs = []
        for p in text.split("\n\n"):
            paragraphs.extend(_split_oversized(p, chunk_size) if len(p) > chunk_size else [p])

        chunks = []
        current_chunk = ""

        for p in paragraphs:
            if len(current_chunk) + len(p) < chunk_size:
                current_chunk += p + "\n\n"
            else:
                if current_chunk.strip():
                    chunks.append(current_chunk.strip())
                current_chunk = p + "\n\n"

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        valid_chunks = [c for c in chunks if c.strip()]
        logfire.info(f"✅ Generated {len(valid_chunks)} chunks")
        return valid_chunks
