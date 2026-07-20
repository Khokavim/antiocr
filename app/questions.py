from dataclasses import dataclass
import secrets


@dataclass(frozen=True)
class Question:
    prompt: str
    answers: tuple[str, str, str, str]
    correct_index: int


QUESTIONS = (
    Question(
        "Which planet has the shortest day?",
        ("Mars", "Jupiter", "Mercury", "Neptune"),
        1,
    ),
    Question(
        "What is the largest ocean on Earth?",
        ("Atlantic", "Indian", "Pacific", "Arctic"),
        2,
    ),
    Question(
        "Which element has the chemical symbol Au?",
        ("Silver", "Gold", "Argon", "Copper"),
        1,
    ),
    Question(
        "Who painted The Starry Night?",
        ("Monet", "Picasso", "Van Gogh", "Rembrandt"),
        2,
    ),
    Question(
        "What is the capital of New Zealand?",
        ("Auckland", "Wellington", "Christchurch", "Hamilton"),
        1,
    ),
    Question(
        "Which language is primarily spoken in Brazil?",
        ("Spanish", "Portuguese", "French", "Italian"),
        1,
    ),
)


def choose_question() -> Question:
    selected = secrets.choice(QUESTIONS)
    shuffled = list(enumerate(selected.answers))
    secrets.SystemRandom().shuffle(shuffled)
    correct_index = next(
        index
        for index, (original, _) in enumerate(shuffled)
        if original == selected.correct_index
    )
    return Question(
        selected.prompt, tuple(answer for _, answer in shuffled), correct_index
    )
