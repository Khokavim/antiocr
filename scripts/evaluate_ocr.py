#!/usr/bin/env python3
import argparse
import io
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.evaluation import mean_frame, transcription_metrics
from app.questions import choose_question
from app.rendering import render_frames


def run_tesseract(image_bytes: bytes) -> str:
    if not shutil.which("tesseract"):
        raise RuntimeError("tesseract is not installed or not on PATH")
    with tempfile.TemporaryDirectory(prefix="trivia-ocr-") as directory:
        image_path = Path(directory) / "frame.png"
        Image.open(io.BytesIO(image_bytes)).save(image_path, format="PNG")
        result = subprocess.run(
            ["tesseract", str(image_path), "stdout", "--psm", "6"],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return result.stdout


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate generated frames with local OCR"
    )
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--mode", choices=("single", "mean"), default="single")
    args = parser.parse_args()
    if not 1 <= args.samples <= 500:
        parser.error("--samples must be between 1 and 500")

    results = []
    try:
        for index in range(args.samples):
            question = choose_question()
            expected = " ".join((question.prompt, *question.answers))
            frames = render_frames(question, 8, index + 1)
            image = frames[0] if args.mode == "single" else mean_frame(frames)
            recognized = run_tesseract(image)
            results.append(transcription_metrics(expected, recognized))
    except (RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    summary = {
        "samples": len(results),
        "mode": args.mode,
        "exact_match_rate": sum(bool(item["exact_match"]) for item in results)
        / len(results),
        "mean_token_recall": sum(float(item["token_recall"]) for item in results)
        / len(results),
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
