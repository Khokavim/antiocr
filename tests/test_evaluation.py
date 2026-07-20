import io

import pytest
from PIL import Image

from app.evaluation import mean_frame, normalize_ocr_text, transcription_metrics


def test_ocr_normalization_and_metrics():
    assert normalize_ocr_text("Gold—AU!\n") == "gold au"
    metrics = transcription_metrics("largest ocean Pacific", "Largest OCEAN: paciflc")
    assert metrics["exact_match"] is False
    assert metrics["token_recall"] == 2 / 3


def test_mean_frame_combines_equal_sized_images():
    frames = []
    for color in ((0, 0, 0), (255, 255, 255)):
        output = io.BytesIO()
        Image.new("RGB", (4, 4), color).save(output, format="PNG")
        frames.append(output.getvalue())
    combined = Image.open(io.BytesIO(mean_frame(frames)))
    assert combined.getpixel((0, 0)) == (127, 127, 127)
    with pytest.raises(ValueError):
        mean_frame([])
