from app.layout import build_answer_layout, selected_choice


def test_layout_is_deterministic_and_maps_each_answer_once():
    first = build_answer_layout(12345)
    second = build_answer_layout(12345)
    assert first == second
    assert sorted(region.choice_index for region in first) == [0, 1, 2, 3]


def test_layout_resolves_card_centers_but_not_whitespace():
    layout = build_answer_layout(99)
    serialized = [region.to_state() for region in layout]
    for region in layout:
        x = (region.left + region.right) / 2 / 760
        y = (region.top + region.bottom) / 2 / 900
        assert selected_choice(serialized, x, y) == region.choice_index
    assert selected_choice(serialized, 0.5, 0.8) is None
