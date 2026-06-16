from input_poller import detect_new_input


def snap(buttons=None, axes=None, hats=None):
    return {
        "keys": set(),
        "joy": {
            0: {
                "buttons": buttons or [],
                "axes": axes or [],
                "hats": hats or [],
            }
        },
    }


def test_detect_new_button_press():
    prev = snap(buttons=[0, 0, 0])
    cur = snap(buttons=[0, 1, 0])

    assert detect_new_input(prev, cur) == "joy0:btn1"


def test_detect_positive_axis_crossing_threshold():
    prev = snap(axes=[0.3])
    cur = snap(axes=[0.61])

    assert detect_new_input(prev, cur) == "joy0:axis0:+"


def test_detect_negative_axis_crossing_threshold():
    prev = snap(axes=[-0.3])
    cur = snap(axes=[-0.61])

    assert detect_new_input(prev, cur) == "joy0:axis0:-"


def test_axis_not_reported_without_new_threshold_crossing():
    prev = snap(axes=[0.7])
    cur = snap(axes=[0.8])

    assert detect_new_input(prev, cur) is None


def test_detect_hat_up_down_left_right_transitions():
    neutral = snap(hats=[(0, 0)])

    assert detect_new_input(neutral, snap(hats=[(0, 1)])) == "joy0:hat0:up"
    assert detect_new_input(neutral, snap(hats=[(0, -1)])) == "joy0:hat0:down"
    assert detect_new_input(neutral, snap(hats=[(-1, 0)])) == "joy0:hat0:left"
    assert detect_new_input(neutral, snap(hats=[(1, 0)])) == "joy0:hat0:right"


def test_no_new_input_returns_none():
    prev = snap(buttons=[0], axes=[0.0], hats=[(0, 0)])
    cur = snap(buttons=[0], axes=[0.0], hats=[(0, 0)])

    assert detect_new_input(prev, cur) is None


def test_newly_connected_device_does_not_trigger_binding():
    prev = {"keys": set(), "joy": {}}
    cur = snap(buttons=[1], axes=[1.0], hats=[(1, 0)])

    assert detect_new_input(prev, cur) is None
