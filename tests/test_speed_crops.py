from linecaller.speed.crops import crop_box, dedupe, to_frame


def test_crop_centred():
    assert crop_box(640, 360, 320, 1280, 720) == (480, 200)


def test_crop_shifted_at_left_top_edge():
    assert crop_box(10, 5, 320, 1280, 720) == (0, 0)


def test_crop_shifted_at_right_bottom_edge():
    assert crop_box(1275, 715, 320, 1280, 720) == (960, 400)


def test_crop_centre_outside_image_is_clamped():
    assert crop_box(-50, 900, 320, 1280, 720) == (0, 400)


def test_to_frame_offsets():
    assert to_frame([(10.0, 20.0, 0.9)], 480, 200) == [(490.0, 220.0, 0.9)]


def test_dedupe_keeps_best_of_overlap():
    assert dedupe([(100, 100, 0.5), (102, 101, 0.8), (300, 300, 0.6)]) == [(102, 101, 0.8), (300, 300, 0.6)]
