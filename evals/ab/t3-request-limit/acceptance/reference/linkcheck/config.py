"""Read the `[linkcheck]` section of an INI config file."""

import configparser
from dataclasses import dataclass

SECTION = "linkcheck"


class ConfigError(ValueError):
    """The config file holds a value the tool cannot use."""


@dataclass(frozen=True)
class Config:
    timeout: int = 10
    retries: int = 2
    request_limit: int = 60


def _integer(section, key, default, minimum):
    raw = section.get(key)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from None
    if value < minimum:
        raise ConfigError(f"{key} must be at least {minimum}, got {value}")
    return value


def load_config(path=None):
    """The config from `path`, or the defaults when no path is given."""
    if path is None:
        return Config()
    parser = configparser.ConfigParser()
    with open(path, encoding="utf-8") as stream:
        parser.read_file(stream)
    section = parser[SECTION] if parser.has_section(SECTION) else {}
    return Config(
        timeout=_integer(section, "timeout", Config.timeout, 1),
        retries=_integer(section, "retries", Config.retries, 0),
        request_limit=_integer(section, "request_limit", Config.request_limit, 1),
    )
