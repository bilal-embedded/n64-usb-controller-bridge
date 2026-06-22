import pytest

from mapping_model import MappingModel, N64_BUTTONS, STICK_MAX


def kb_snap(*keycodes):
    return {"keys": set(keycodes), "joy": {}}


def joy_snap(axes=None, buttons=None, hats=None):
    return {"keys": set(), "joy": {0: {
        "axes": axes or [], "buttons": buttons or [], "hats": hats or []}}}


def byte(v):
    return v & 0xFF


@pytest.mark.parametrize("button_name,expected_byte,expected_mask", [
    (name, byte_index, mask) for name, (byte_index, mask) in N64_BUTTONS.items()
])
def test_each_n64_button_bit_position(button_name, expected_byte, expected_mask):
    model = MappingModel()
    model.bindings = {button_name: "kb:65"}

    buttons_0, buttons_1, _, _ = model.build_state(kb_snap(65))
    expected = [0, 0]
    expected[expected_byte] = expected_mask

    assert (buttons_0, buttons_1) == tuple(expected)


def test_multiple_buttons_across_both_bytes():
    model = MappingModel()
    model.bindings = {
        "A": "kb:65",
        "Start": "kb:66",
        "L": "kb:67",
        "C-Right": "kb:68",
    }

    assert model.build_state(kb_snap(65, 66, 67, 68))[:2] == (0x90, 0x21)


def test_no_bindings_return_neutral_state():
    assert MappingModel().build_state(kb_snap(65)) == (0, 0, 0, 0)


@pytest.mark.parametrize("source", [
    "not-a-source",
    "joyx:btn0",
    "joy0:btn99",
    "joy0:axis99:+",
    "joy0:hat99:up",
])
def test_unknown_or_out_of_range_sources_are_ignored(source):
    model = MappingModel(device_id="joy0")
    model.bindings = {"A": source, "Stick X axis": source, "Stick X+": source}
    snap = joy_snap(axes=[1.0], buttons=[0], hats=[(0, 0)])

    assert model.build_state(snap) == (0, 0, 0, 0)


@pytest.mark.parametrize("direction,hat,expected", [
    ("up", (0, 1), (0x80, 0)),
    ("down", (0, -1), (0x80, 0)),
    ("left", (-1, 0), (0x80, 0)),
    ("right", (1, 0), (0x80, 0)),
])
def test_hat_directions_map_to_digital_controls(direction, hat, expected):
    model = MappingModel(device_id="joy0")
    model.bindings = {"A": f"joy0:hat0:{direction}"}

    assert model.build_state(joy_snap(hats=[hat]))[:2] == expected


@pytest.mark.parametrize("axis_value,expected_x", [
    (0.5, 0),
    (0.500001, STICK_MAX),
    (-0.5, 0),
    (-0.500001, -STICK_MAX),
])
def test_digital_axis_threshold_boundaries(axis_value, expected_x):
    target = "Stick X+" if axis_value > 0 else "Stick X-"
    model = MappingModel(device_id="joy0")
    model.bindings = {target: "joy0:axis0:+" if axis_value > 0 else "joy0:axis0:-"}

    assert model.build_state(joy_snap(axes=[axis_value]))[2] == expected_x


@pytest.mark.parametrize("axis_value,expected_x", [
    (0.079, 0),
    (0.08, round(0.08 * STICK_MAX)),
])
def test_analog_deadzone_boundary(axis_value, expected_x):
    model = MappingModel(device_id="joy0")
    model.bindings = {"Stick X axis": "joy0:axis0"}

    assert model.build_state(joy_snap(axes=[axis_value]))[2] == expected_x


def test_analog_x_positive_negative_and_twos_complement_byte():
    model = MappingModel(device_id="joy0")
    model.bindings = {"Stick X axis": "joy0:axis0"}

    assert model.build_state(joy_snap(axes=[1.0]))[2] == STICK_MAX
    x_left = model.build_state(joy_snap(axes=[-1.0]))[2]
    assert x_left == -STICK_MAX
    assert byte(x_left) == ((-STICK_MAX) & 0xFF)


def test_analog_y_is_inverted_from_sdl_to_n64_direction():
    model = MappingModel(device_id="joy0")
    model.bindings = {"Stick Y axis": "joy0:axis1"}

    assert model.build_state(joy_snap(axes=[0.0, -1.0]))[3] == STICK_MAX
    assert model.build_state(joy_snap(axes=[0.0, 1.0]))[3] == -STICK_MAX


def test_analog_stick_values_are_clamped_to_n64_range():
    model = MappingModel(device_id="joy0")
    model.bindings = {"Stick X axis": "joy0:axis0"}

    assert model.build_state(joy_snap(axes=[2.0]))[2] == STICK_MAX
    assert model.build_state(joy_snap(axes=[-2.0]))[2] == -STICK_MAX


def test_opposite_digital_stick_directions_cancel_to_zero():
    model = MappingModel()
    model.bindings = {"Stick X+": "kb:68", "Stick X-": "kb:65"}

    assert model.build_state(kb_snap(68, 65))[2] == 0


def test_digital_stick_wins_when_larger_than_analog():
    model = MappingModel(device_id="joy0")
    model.bindings = {
        "Stick X axis": "joy0:axis0",
        "Stick X+": "joy0:btn0",
    }
    snap = joy_snap(axes=[0.25], buttons=[1])
    assert model.build_state(snap)[2] == STICK_MAX
def test_analog_stick_wins_tie_against_digital_direction():
    model = MappingModel(device_id="joy0")
    model.bindings = {
        "Stick X axis": "joy0:axis0",
        "Stick X-": "joy0:btn0",
    }
    snap = joy_snap(axes=[1.0], buttons=[1])
    assert model.build_state(snap)[2] == STICK_MAX
def test_profile_save_and_load_preserves_bindings(tmp_path):
    profile_path = tmp_path / "profile.json"
    saved = MappingModel(device_id="joy0")
    saved.bindings = {
        "A": "joy0:btn0",
        "Stick X axis": "joy0:axis0",
    }
    saved.save(profile_path)

    loaded = MappingModel()
    loaded.load(profile_path)

    assert loaded.device_id == "joy0"
    assert loaded.bindings == {
        "A": ["joy0:btn0"],
        "Stick X axis": ["joy0:axis0"],
    }


def test_multiple_sources_can_trigger_one_n64_button():
    model = MappingModel()
    model.bindings = {"A": ["kb:65", "kb:66"]}

    assert model.build_state(kb_snap(65))[0] == 0x80
    assert model.build_state(kb_snap(66))[0] == 0x80
    assert model.build_state(kb_snap(67))[0] == 0x00


def test_add_binding_does_not_duplicate_same_source():
    model = MappingModel()
    model.add_binding("A", "kb:65")
    model.add_binding("A", "kb:65")

    assert model.bindings["A"] == ["kb:65"]


def test_clear_single_binding_leaves_other_targets():
    model = MappingModel()
    model.add_binding("A", "kb:65")
    model.add_binding("B", "kb:66")

    model.clear_binding("A")

    assert "A" not in model.bindings
    assert model.bindings["B"] == ["kb:66"]


def test_profile_save_and_load_preserves_controller_pak_file_path(tmp_path):
    profile_path = tmp_path / "profile-with-pak.json"
    pak_path = tmp_path / "port1.mpk"

    saved = MappingModel(
        device_id="joy0",
        accessory_mode=1,
        pak_file_path=str(pak_path),
    )
    saved.add_binding("A", "joy0:btn0")
    saved.save(profile_path)

    loaded = MappingModel()
    loaded.load(profile_path)

    assert loaded.device_id == "joy0"
    assert loaded.accessory_mode == 1
    assert loaded.pak_file_path == str(pak_path)
    assert loaded.bindings == {"A": ["joy0:btn0"]}


def test_legacy_profile_defaults_to_no_controller_pak_file(tmp_path):
    profile_path = tmp_path / "legacy.json"
    profile_path.write_text(
        '{"version": 1, "bindings": {"A": "kb:65"}}',
        encoding="utf-8",
    )

    loaded = MappingModel()
    loaded.load(profile_path)

    assert loaded.pak_file_path == ""
