"""Load and validate config.yaml. Missing or malformed keys are a hard error (no defaults)."""

from pathlib import Path

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config.yaml"

# Numbers are required to be > 0 unless listed here.
_ANY_SIGN = {"display.range_limit_min_c", "display.range_limit_max_c"}

_SCHEMA = {
    "app": {"db_path": str, "log_path": str, "log_max_bytes": int, "log_backup_count": int,
            "window_width": int, "window_height": int, "left_panel_width": int,
            "right_panel_width": int, "user_settings_path": str, "recent_dbs_max": int},
    "camera": {"default_index": int, "max_index": int, "poll_interval_ms": int,
               "stop_timeout_ms": int, "capture_name_prefix": str},
    "display": {"initial_scale": float, "default_colormap": str, "colormaps": dict,
                "range_limit_min_c": float, "range_limit_max_c": float, "range_decimals": int,
                "colorbar_width_px": int, "colorbar_ticks": int, "stats_decimals": int},
    "view": {"zoom_min": float, "zoom_max": float, "zoom_step": float, "crosshair_arm_px": int,
             "crosshair_color": str, "crosshair_label_pt": int, "crosshair_label_pad_px": int,
             "crosshair_label_offset_px": int, "background": str, "handle_size_px": int,
             "edge_hit_px": int, "min_roi_size_px": float, "roi_line_width_px": int,
             "roi_label_pt": int, "roi_label_color": str, "roi_fill_alpha": int,
             "toolbar_icon_px": int, "roi_halo_color": str, "roi_halo_px": int},
    "roi": {"name_prefix": str, "paste_offset_px": float, "palette": list},
    "thumbnail": {"width_px": int},
    "export": {"default_dir": str, "upscale": int, "csv_float_format": str, "matrix_float_format": str,
               "colorbar_width_px": int, "colorbar_gap_px": int, "colorbar_label_px": int,
               "colorbar_ticks": int, "font_scale": float, "line_px": int},
    "database": {"backup_dir": str, "backup_prefix": str, "safety_prefix": str},
    "email": {"max_attachment_mb": int, "smtp_timeout_s": int, "outbox_dir": str, "zip_prefix": str,
              "default_ports": dict},
    "help": {"guide_path": str, "window_width": int, "window_height": int},
}
SMTP_SECURITY = ("none", "starttls", "ssl")
# Keys that may legitimately be zero.
_ALLOW_ZERO = {"app.log_backup_count", "view.roi_fill_alpha", "view.crosshair_label_pad_px",
               "display.range_decimals", "display.stats_decimals", "view.crosshair_label_offset_px",
               "camera.default_index", "export.colorbar_gap_px"}


class ConfigError(ValueError):
    """Invalid or incomplete configuration."""


def _check_type(path, value, typ):
    if typ is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif typ is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    else:
        ok = isinstance(value, typ)
    if not ok:
        raise ConfigError(f"config key '{path}': expected {typ.__name__}, got {value!r}")


def validate(data):
    """Validate a parsed config dict; raises ConfigError with the dotted path of the problem."""
    if not isinstance(data, dict):
        raise ConfigError("config root must be a mapping")
    for section, keys in _SCHEMA.items():
        if section not in data or not isinstance(data[section], dict):
            raise ConfigError(f"missing config section '{section}'")
        for key, typ in keys.items():
            path = f"{section}.{key}"
            if key not in data[section]:
                raise ConfigError(f"missing config key '{path}'")
            value = data[section][key]
            _check_type(path, value, typ)
            if typ in (int, float) and path not in _ANY_SIGN:
                if value < 0 or (value == 0 and path not in _ALLOW_ZERO):
                    raise ConfigError(f"config key '{path}' must be positive, got {value!r}")
    d, v = data["display"], data["view"]
    if not d["colormaps"] or not all(isinstance(k, str) and isinstance(c, str)
                                     for k, c in d["colormaps"].items()):
        raise ConfigError("display.colormaps must map names to OpenCV constant names")
    if d["default_colormap"] not in d["colormaps"]:
        raise ConfigError("display.default_colormap is not a key of display.colormaps")
    if d["range_limit_min_c"] >= d["range_limit_max_c"]:
        raise ConfigError("display.range_limit_min_c must be < display.range_limit_max_c")
    if not v["zoom_min"] < v["zoom_max"] or v["zoom_step"] <= 1.0:
        raise ConfigError("view.zoom_min < view.zoom_max and view.zoom_step > 1 are required")
    if not data["roi"]["palette"] or not all(isinstance(c, str) for c in data["roi"]["palette"]):
        raise ConfigError("roi.palette must be a non-empty list of color strings")
    ports = data["email"]["default_ports"]
    if sorted(ports) != sorted(SMTP_SECURITY) or not all(isinstance(p, int) and 0 < p < 65536
                                                         for p in ports.values()):
        raise ConfigError(f"email.default_ports must map exactly {list(SMTP_SECURITY)} to valid ports")
    if not 0 <= v["roi_fill_alpha"] <= 255:
        raise ConfigError("view.roi_fill_alpha must be in 0..255")


class Config:
    """Validated configuration. `cfg["section"]["key"]`; paths via `cfg.path(section, key)`."""

    def __init__(self, data, base_dir):
        validate(data)
        self.data = data
        self.base_dir = Path(base_dir)

    def __getitem__(self, section):
        return self.data[section]

    def path(self, section, key):
        """Path-valued key resolved against the config directory."""
        p = Path(self.data[section][key])
        return p if p.is_absolute() else self.base_dir / p


def load_config(path=None):
    """Load config from `path` (default: config.yaml in the repository root)."""
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return Config(data, path.resolve().parent)
