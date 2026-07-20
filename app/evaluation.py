import re
import io

from PIL import Image


def normalize_ocr_text(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def transcription_metrics(expected: str, recognized: str) -> dict[str, float | bool]:
    normalized_expected = normalize_ocr_text(expected)
    normalized_recognized = normalize_ocr_text(recognized)
    expected_tokens = normalized_expected.split()
    recognized_tokens = set(normalized_recognized.split())
    token_recall = (
        sum(token in recognized_tokens for token in expected_tokens)
        / len(expected_tokens)
        if expected_tokens
        else 1.0
    )
    return {
        "exact_match": normalized_expected == normalized_recognized,
        "token_recall": token_recall,
    }


def mean_frame(frame_bytes: list[bytes]) -> bytes:
    if not frame_bytes:
        raise ValueError("at least one frame is required")
    accumulator = Image.open(io.BytesIO(frame_bytes[0])).convert("RGB")
    for index, raw in enumerate(frame_bytes[1:], start=2):
        frame = Image.open(io.BytesIO(raw)).convert("RGB")
        if frame.size != accumulator.size:
            raise ValueError("all frames must have the same dimensions")
        accumulator = Image.blend(accumulator, frame, 1 / index)
    output = io.BytesIO()
    accumulator.save(output, format="PNG", optimize=True)
    return output.getvalue()
