from typing import Callable, Any, TypeVar, Mapping
from functools import wraps
import re
import platform
import getpass

from datetime import date, datetime
from pathlib import Path


class ConfigError(Exception):
    """Raised for invalid configuration operations."""

C = TypeVar("C")

_UNSAFE_USER_CHARACTER = re.compile(r"[^A-Za-z0-9_-]+")


def needs_config_data(method: Callable[..., C]) -> Callable[..., C]:
    """ check whether config is loaded."""
    @wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any):
        if getattr(self, "data", None) is None:
            raise ConfigError("Configuration has not been loaded")
        return method(self, *args, **kwargs)
    return wrapper


def needs_user(method: Callable[..., C]) -> Callable[..., C]:
    """ check whether given or self.active_user is defined in self.data. """
    @wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any,) -> C:

        user = kwargs.get('user', None) or getattr(self, "active_user", None)
        if user is None:
            raise ConfigError("No active configuration user has been selected")
        users = self.data.get("user", {})
        if user not in users:
            raise ConfigError(f"User '{user}' not defined in '{self.path}'")

        return method(self, *args, **kwargs)
    return wrapper


def detect_user() -> str:
    """
    Return a stable ``user_machine`` identifier.
    The result is safe to use as an unquoted TOML table component, for example:
        [user.jdoe_workstation]
    """
    login = getpass.getuser()
    uname = platform.uname()
    if "levante" in uname.node or uname.node.endswith("lvt.dkrz.de"):
        machine = "levante"
    elif uname.system == "Darwin":
        machine = uname.node.split(".")[0]
    else:
        machine = uname.node
    identifier = f"{login}_{machine}"
    return _UNSAFE_USER_CHARACTER.sub("_", identifier).strip("_")

def json_safe(obj: Any) -> Any:
    """Convert an object into JSON-compatible values."""
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Mapping):
        return {str(key): json_safe(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(value) for value in obj]
    return obj

class _FormatMapping(dict[str, Any]):
    """ Mapping that leaves unknown format fields untouched. """
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"

def _format_user_values(values: Mapping[str, Any]) -> dict[str, Any]:
    """
    Resolve references between values in a user section.
        home = "/home/me"
        path_data = "{home}/data"
        file_catalog = "{path_data}/catalog.nc"
    """
    result = dict(values)
    for _ in range(max(1, len(result) + 1)):
        changed = False
        context = _FormatMapping(result)
        for key, value in list(result.items()):
            if not isinstance(value, str):
                continue
            formatted = value.format_map(context)
            if formatted != value:
                result[key] = formatted
                changed = True
        if not changed:
            break
    return result