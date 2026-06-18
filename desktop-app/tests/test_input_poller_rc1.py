from input_poller import detect_new_input


def base_snapshot():
    return {
        "keys": set(),
        "raw_keys": {},
        "joy": {},
    }


def test_detects_selected_physical_keyboard_only():
    previous = base_snapshot()
    current = base_snapshot()
    previous["raw_keys"] = {
        "rawkbd-a": set(),
        "rawkbd-b": set(),
    }
    current["raw_keys"] = {
        "rawkbd-a": {65},
        "rawkbd-b": {66},
    }

    assert (
        detect_new_input(
            previous,
            current,
            "rawkbd-b",
        )
        == "rawkbd:rawkbd-b:key66"
    )


def test_does_not_capture_other_selected_keyboard():
    previous = base_snapshot()
    current = base_snapshot()
    previous["raw_keys"] = {
        "rawkbd-a": set(),
        "rawkbd-b": set(),
    }
    current["raw_keys"] = {
        "rawkbd-a": {65},
        "rawkbd-b": set(),
    }

    assert detect_new_input(
        previous,
        current,
        "rawkbd-b",
    ) is None
