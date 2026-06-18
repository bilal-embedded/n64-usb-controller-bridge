from mapping_model import MappingModel


def empty_snapshot():
    return {
        "keys": set(),
        "raw_keys": {},
        "joy": {},
    }


def test_physical_keyboard_binding_is_device_specific():
    model = MappingModel(device_id="rawkbd-a")
    model.bindings["A"] = "rawkbd:rawkbd-a:key32"

    snapshot = empty_snapshot()
    snapshot["raw_keys"] = {
        "rawkbd-a": {32},
        "rawkbd-b": set(),
    }
    assert model.build_state(snapshot)[0] == 0x80

    snapshot["raw_keys"] = {
        "rawkbd-a": set(),
        "rawkbd-b": {32},
    }
    assert model.build_state(snapshot)[0] == 0x00


def test_version_one_profile_compatibility(tmp_path):
    profile = tmp_path / "legacy.json"
    profile.write_text(
        '{"version": 1, "bindings": {"A": "kb:32"}}',
        encoding="utf-8",
    )

    model = MappingModel(port_id=0)
    model.load(profile)

    assert model.bindings["A"] == "kb:32"
    assert model.device_id == "combined-keyboard"


def test_version_two_profile_round_trip(tmp_path):
    profile = tmp_path / "port2.json"

    model = MappingModel(
        port_id=1,
        device_id="rawkbd-123",
        enabled=True,
    )
    model.bindings["B"] = "rawkbd:rawkbd-123:key66"
    model.save(profile)

    restored = MappingModel(port_id=1)
    restored.load(profile)

    assert restored.device_id == "rawkbd-123"
    assert restored.enabled is True
    assert restored.bindings == model.bindings
