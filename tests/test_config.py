import copy

import pytest

from m256app.config import Config, ConfigError, load_config


def test_repo_config_loads():
    c = load_config()
    assert c["display"]["default_colormap"] in c["display"]["colormaps"]
    assert c.path("app", "db_path").is_absolute()


def _base():
    return copy.deepcopy(load_config().data)


def test_missing_key_fails_loud():
    d = _base()
    del d["view"]["zoom_step"]
    with pytest.raises(ConfigError, match="view.zoom_step"):
        Config(d, ".")


def test_missing_section_and_bad_type_and_bad_value():
    d = _base()
    del d["camera"]
    with pytest.raises(ConfigError, match="camera"):
        Config(d, ".")
    d = _base()
    d["export"]["upscale"] = "4"
    with pytest.raises(ConfigError, match="export.upscale"):
        Config(d, ".")
    d = _base()
    d["thumbnail"]["width_px"] = 0
    with pytest.raises(ConfigError, match="positive"):
        Config(d, ".")
    d = _base()
    d["display"]["default_colormap"] = "Nope"
    with pytest.raises(ConfigError, match="default_colormap"):
        Config(d, ".")


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.yaml")


def test_v110_keys_required_and_ports_validated():
    for section, key in (("app", "user_settings_path"), ("database", "backup_dir"),
                         ("email", "max_attachment_mb"), ("help", "guide_path")):
        d = _base()
        del d[section][key]
        with pytest.raises(ConfigError, match=f"{section}.{key}"):
            Config(d, ".")
    d = _base()
    d["email"]["default_ports"] = {"none": 25}
    with pytest.raises(ConfigError, match="default_ports"):
        Config(d, ".")
