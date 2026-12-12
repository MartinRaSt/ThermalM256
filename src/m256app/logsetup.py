"""Rotating file logging."""

import logging
from logging.handlers import RotatingFileHandler


def setup_logging(cfg):
    """Log to the configured rotating file (and stderr). Returns the app logger."""
    path = cfg.path("app", "log_path")
    path.parent.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("m256app")
    log.setLevel(logging.INFO)
    if not any(isinstance(h, RotatingFileHandler) for h in log.handlers):
        fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        for h in (RotatingFileHandler(path, maxBytes=cfg["app"]["log_max_bytes"],
                                      backupCount=cfg["app"]["log_backup_count"], encoding="utf-8"),
                  logging.StreamHandler()):
            h.setFormatter(fmt)
            log.addHandler(h)
    return log
