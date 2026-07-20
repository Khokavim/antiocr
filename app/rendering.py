import io
import hashlib
import math
import random
import textwrap
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .canvas import HEIGHT, WIDTH
from .layout import AnswerRegion
from .questions import Question


@dataclass(frozen=True)
class RenderProfile:
    """Bounded perturbations intended to preserve human readability."""

    glyph_gap_probability: float = 0.14
    decoy_stroke_probability: float = 0.32
    occlusion_probability: float = 0.10
    temporal_split_probability: float = 0.52
    glyph_synthesis_strength: float = 0.14


@dataclass(frozen=True)
class FrameContext:
    round_seed: int
    frame_index: int
    frame_count: int


DEFAULT_PROFILE = RenderProfile()


def _glyph_seed(round_seed: int, line_key: str, index: int) -> int:
    identity = f"{line_key}:{index}".encode()
    digest = int.from_bytes(hashlib.blake2s(identity, digest_size=8).digest(), "big")
    return round_seed ^ digest


def _synthesize_glyph(
    mask: Image.Image,
    shape_rng: random.Random,
    strength: float,
) -> Image.Image:
    if strength <= 0:
        return mask
    shear = shape_rng.uniform(-strength, strength)
    margin = max(2, int(mask.height * abs(shear)) + 2)
    synthesized = mask.transform(
        (mask.width + margin, mask.height),
        Image.Transform.AFFINE,
        (1, -shear, margin // 2, 0, 1, 0),
        resample=Image.Resampling.BICUBIC,
    )
    if shape_rng.random() < strength * 1.6:
        synthesized = synthesized.filter(ImageFilter.MaxFilter(3))
    return synthesized


def _split_temporal_strokes(
    mask: Image.Image,
    rng: random.Random,
    context: FrameContext,
    probability: float,
) -> None:
    if context.frame_count <= 1 or rng.random() >= probability:
        return
    draw = ImageDraw.Draw(mask)
    phase = context.frame_index % 3
    y = max(2, min(mask.height - 3, mask.height * (phase + 1) // 4))
    start = rng.randint(0, max(0, mask.width // 4))
    end = rng.randint(max(start + 2, mask.width * 3 // 4), mask.width)
    draw.line((start, y, end, y + rng.choice((-1, 0, 1))), fill=0, width=2)
    if context.frame_index % 2:
        x = max(2, min(mask.width - 3, mask.width * (phase + 1) // 4))
        top = rng.randint(0, max(0, mask.height // 3))
        draw.line(
            (x, top, x, min(mask.height, top + max(3, mask.height // 3))),
            fill=0,
            width=1,
        )


def _font(
    size: int, configured: str | None = None
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        configured,
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default(size=size)


def _glyph_line(
    canvas: Image.Image,
    text: str,
    xy: tuple[int, int],
    font: ImageFont.ImageFont,
    rng: random.Random,
    profile: RenderProfile,
    context: FrameContext,
    line_key: str,
) -> list[tuple[int, int, int, int]]:
    x, y = xy
    regions: list[tuple[int, int, int, int]] = []
    for char_index, char in enumerate(text):
        if char == " ":
            x += max(12, int(font.getlength(" ")))
            continue
        bbox = font.getbbox(char)
        glyph_w = max(12, bbox[2] - bbox[0] + 16)
        glyph_h = max(20, bbox[3] - bbox[1] + 20)
        mask = Image.new("L", (glyph_w, glyph_h), 0)
        ImageDraw.Draw(mask).text((8 - bbox[0], 8 - bbox[1]), char, font=font, fill=235)
        shape_rng = random.Random(_glyph_seed(context.round_seed, line_key, char_index))
        stretch = shape_rng.uniform(0.88, 1.13)
        mask = mask.resize(
            (max(8, int(glyph_w * stretch)), glyph_h), Image.Resampling.BICUBIC
        )
        mask = mask.rotate(
            shape_rng.uniform(-7.0, 7.0), Image.Resampling.BICUBIC, expand=True
        )
        mask = _synthesize_glyph(mask, shape_rng, profile.glyph_synthesis_strength)
        if rng.random() < profile.glyph_gap_probability:
            gap_draw = ImageDraw.Draw(mask)
            gap_y = rng.randint(max(2, mask.height // 3), max(3, mask.height * 2 // 3))
            gap_draw.line(
                (
                    rng.randint(0, 4),
                    gap_y,
                    mask.width - rng.randint(1, 5),
                    gap_y + rng.choice((-1, 0, 1)),
                ),
                fill=0,
                width=1,
            )
        _split_temporal_strokes(mask, rng, context, profile.temporal_split_probability)
        jitter_x, jitter_y = rng.randint(-2, 2), rng.randint(-4, 4)
        colors = ((231, 66, 92, 105), (44, 218, 194, 105), (237, 242, 255, 235))
        offsets = ((-2, 0), (2, 1), (0, 0))
        for color, offset in zip(colors, offsets, strict=True):
            layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            layer.paste(
                color, (x + jitter_x + offset[0], y + jitter_y + offset[1]), mask
            )
            canvas.alpha_composite(layer)
        regions.append(
            (
                x + jitter_x - 3,
                y + jitter_y - 4,
                x + jitter_x + mask.width + 3,
                y + jitter_y + mask.height + 4,
            )
        )
        x += max(11, int(font.getlength(char) * stretch))
    return regions


def _segmentation_traps(
    image: Image.Image,
    regions: list[tuple[int, int, int, int]],
    rng: random.Random,
    profile: RenderProfile,
    context: FrameContext,
) -> None:
    """Add short, glyph-local features that complicate connected components."""
    draw = ImageDraw.Draw(image, "RGBA")
    for left, top, right, bottom in regions:
        width = max(1, right - left)
        height = max(1, bottom - top)
        if rng.random() < profile.decoy_stroke_probability:
            anchor_x = rng.choice((left + width // 5, right - width // 5))
            anchor_y = rng.randint(top + height // 4, bottom - height // 4)
            length = rng.randint(4, max(5, min(13, width // 2)))
            direction = -1 if anchor_x > (left + right) // 2 else 1
            draw.line(
                (
                    anchor_x,
                    anchor_y,
                    anchor_x + direction * length,
                    anchor_y + rng.randint(-5, 5),
                ),
                fill=(226, 239, 255, rng.randint(105, 165)),
                width=rng.choice((1, 1, 2)),
            )
            if context.frame_index % 3 == 1:
                arc_box = (
                    max(left, anchor_x - 6),
                    max(top, anchor_y - 6),
                    min(right, anchor_x + 7),
                    min(bottom, anchor_y + 7),
                )
                draw.arc(
                    arc_box,
                    start=rng.randint(5, 80),
                    end=rng.randint(190, 315),
                    fill=(226, 239, 255, rng.randint(90, 145)),
                    width=1,
                )
        if rng.random() < profile.occlusion_probability:
            cut_y = rng.randint(top + height // 3, bottom - height // 3)
            cut_left = rng.randint(left + 1, max(left + 1, right - 7))
            draw.line(
                (cut_left, cut_y, min(right - 1, cut_left + rng.randint(3, 7)), cut_y),
                fill=(12, 22, 39, rng.randint(175, 225)),
                width=1,
            )


def _localized_warp(
    image: Image.Image, boxes: list[tuple[int, int, int, int]], rng: random.Random
) -> Image.Image:
    result = image.copy()
    for left, top, right, bottom in boxes:
        patch = result.crop((left, top, right, bottom))
        amplitude = rng.randint(2, 5)
        phase = rng.random() * math.tau
        warped = Image.new("RGBA", patch.size)
        for y in range(patch.height):
            offset = int(math.sin(y / 13 + phase) * amplitude)
            row = patch.crop((0, y, patch.width, y + 1))
            warped.paste(row, (offset, y))
        result.paste(warped, (left, top), warped)
    return result


def render_frame(
    question: Question,
    seed: int,
    font_path: str | None = None,
    profile: RenderProfile = DEFAULT_PROFILE,
    context: FrameContext | None = None,
    layout: tuple[AnswerRegion, ...] | None = None,
) -> bytes:
    rng = random.Random(seed)
    context = context or FrameContext(round_seed=seed, frame_index=0, frame_count=1)
    image = Image.new("RGBA", (WIDTH, HEIGHT), (9, 16, 31, 255))
    draw = ImageDraw.Draw(image, "RGBA")

    for _ in range(44):
        x = rng.randrange(WIDTH)
        y = rng.randrange(HEIGHT)
        radius = rng.randrange(1, 5)
        draw.ellipse(
            (x, y, x + radius, y + radius), fill=(80, 130, 190, rng.randrange(20, 65))
        )

    title_font = _font(42, font_path)
    answer_font = _font(34, font_path)
    boxes: list[tuple[int, int, int, int]] = []
    glyph_regions: list[tuple[int, int, int, int]] = []
    question_lines = textwrap.wrap(question.prompt, width=29)
    y = 86
    for line_index, line in enumerate(question_lines):
        glyph_regions.extend(
            _glyph_line(
                image,
                line,
                (58, y),
                title_font,
                rng,
                profile,
                context,
                f"question-{line_index}",
            )
        )
        boxes.append((42, y - 12, WIDTH - 42, y + 62))
        y += 66

    layout = layout or tuple(
        AnswerRegion(index, 44, 330 + index * 118, WIDTH - 44, 424 + index * 118)
        for index in range(4)
    )
    for region in layout:
        answer = question.answers[region.choice_index]
        draw.rounded_rectangle(
            (region.left, region.top, region.right, region.bottom),
            radius=22,
            fill=(19, 35, 59, 220),
            outline=(94, 234, 212, 145),
            width=2,
        )
        answer_x = region.left + 22
        answer_y = region.top + (region.bottom - region.top - answer_font.size) // 2
        glyph_regions.extend(
            _glyph_line(
                image,
                answer,
                (answer_x, answer_y),
                answer_font,
                rng,
                profile,
                context,
                f"answer-{region.choice_index}",
            )
        )
        boxes.append(
            (region.left + 6, region.top + 6, region.right - 6, region.bottom - 6)
        )

    _segmentation_traps(image, glyph_regions, rng, profile, context)
    image = _localized_warp(image, boxes, rng)
    draw = ImageDraw.Draw(image, "RGBA")
    for _ in range(18):
        y1 = rng.randint(65, HEIGHT - 75)
        points = []
        for x in range(-10, WIDTH + 20, 28):
            points.append(
                (
                    x,
                    y1
                    + int(
                        math.sin(x / rng.uniform(28, 60) + rng.random())
                        * rng.randint(2, 10)
                    ),
                )
            )
        draw.line(
            points,
            fill=(
                rng.randrange(70, 240),
                rng.randrange(80, 240),
                rng.randrange(100, 255),
                rng.randrange(35, 95),
            ),
            width=rng.choice((1, 1, 2)),
        )

    noise_size = (WIDTH // 4, HEIGHT // 4)
    shimmer = Image.frombytes(
        "L", noise_size, rng.randbytes(noise_size[0] * noise_size[1])
    ).resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
    shimmer = shimmer.filter(ImageFilter.GaussianBlur(0.5))
    tint = Image.new("RGBA", image.size, (125, 155, 255, 0))
    tint.putalpha(shimmer.point(lambda p: min(24, p // 7)))
    image = Image.alpha_composite(image, tint).convert("RGB")

    output = io.BytesIO()
    image.save(output, format="WEBP", quality=82, method=4)
    return output.getvalue()


def render_frames(
    question: Question,
    count: int,
    round_seed: int,
    font_path: str | None = None,
    profile: RenderProfile = DEFAULT_PROFILE,
    layout: tuple[AnswerRegion, ...] | None = None,
) -> list[bytes]:
    return [
        render_frame(
            question,
            round_seed ^ (index * 0x9E3779B1),
            font_path,
            profile,
            FrameContext(round_seed, index, count),
            layout,
        )
        for index in range(count)
    ]
