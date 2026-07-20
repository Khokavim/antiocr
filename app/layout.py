import random
from dataclasses import dataclass

from .canvas import HEIGHT, WIDTH


@dataclass(frozen=True)
class AnswerRegion:
    """A server-owned answer-card region in the fixed canvas coordinate space."""

    choice_index: int
    left: int
    top: int
    right: int
    bottom: int

    def contains_normalized(self, x: float, y: float) -> bool:
        pixel_x = x * WIDTH
        pixel_y = y * HEIGHT
        return self.left <= pixel_x < self.right and self.top <= pixel_y < self.bottom

    def to_state(self) -> dict[str, int]:
        return {
            "choice_index": self.choice_index,
            "left": self.left,
            "top": self.top,
            "right": self.right,
            "bottom": self.bottom,
        }

    @classmethod
    def from_state(cls, state: dict[str, int]) -> "AnswerRegion":
        return cls(
            choice_index=int(state["choice_index"]),
            left=int(state["left"]),
            top=int(state["top"]),
            right=int(state["right"]),
            bottom=int(state["bottom"]),
        )


_SLOTS = (
    (42, 352, 366, 492),
    (394, 352, 718, 492),
    (42, 540, 366, 680),
    (394, 540, 718, 680),
)


def build_answer_layout(seed: int) -> tuple[AnswerRegion, ...]:
    """Shuffle answer-to-card assignment without exposing it to the client."""
    choices = list(range(4))
    random.Random(seed ^ 0xD1CEB00C).shuffle(choices)
    return tuple(
        AnswerRegion(choice, *slot)
        for choice, slot in zip(choices, _SLOTS, strict=True)
    )


def selected_choice(
    layout_state: list[dict[str, int]], x: float, y: float
) -> int | None:
    for raw_region in layout_state:
        region = AnswerRegion.from_state(raw_region)
        if region.contains_normalized(x, y):
            return region.choice_index
    return None
