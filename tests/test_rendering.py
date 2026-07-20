from app.questions import QUESTIONS
from app.rendering import FrameContext, RenderProfile, render_frame, render_frames


def test_renderer_emits_distinct_webp_frames_without_plaintext():
    question = QUESTIONS[0]
    frames = render_frames(question, 3, 12345)
    assert len(frames) == 3
    assert len(set(frames)) == 3
    assert all(frame[:4] == b"RIFF" and frame[8:12] == b"WEBP" for frame in frames)
    assert all(question.prompt.encode() not in frame for frame in frames)
    assert all(
        answer.encode() not in frame for frame in frames for answer in question.answers
    )


def test_segmentation_profile_changes_pixels_deterministically():
    question = QUESTIONS[1]
    clean = RenderProfile(0.0, 0.0, 0.0)
    trapped = RenderProfile(0.30, 0.65, 0.25)
    clean_frame = render_frame(question, 991, profile=clean)
    trapped_frame = render_frame(question, 991, profile=trapped)
    assert clean_frame != trapped_frame
    assert trapped_frame == render_frame(question, 991, profile=trapped)


def test_temporal_frames_are_distinct_and_reproducible():
    question = QUESTIONS[2]
    profile = RenderProfile(temporal_split_probability=0.75)
    first = render_frame(
        question,
        1001,
        profile=profile,
        context=FrameContext(round_seed=77, frame_index=0, frame_count=3),
    )
    second = render_frame(
        question,
        1002,
        profile=profile,
        context=FrameContext(round_seed=77, frame_index=1, frame_count=3),
    )
    assert first != second
    assert first == render_frame(
        question,
        1001,
        profile=profile,
        context=FrameContext(round_seed=77, frame_index=0, frame_count=3),
    )
