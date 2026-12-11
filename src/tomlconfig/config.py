import getpass
import importlib.resources as resources
import logging
import platform
import re
import tomllib
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from pprint import pformat
from typing import Any, ClassVar, Mapping, Self, Callable, TypeVar
from functools import wraps

_MISSING = object()
_UNSAFE_USER_CHARACTER = re.compile(r"[^A-Za-z0-9_-]+")

class ConfigError(Exception):
    """Raised for invalid configuration operations."""


C = TypeVar("C")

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

@dataclass
class TomlConfig:
    """
    Base class for package-specific TOML configurations.

    Subclasses normally define:

    - ``package_name``
    - ``package_version``
    - ``template_package``
    - ``template_file``

    The standard user-specific layout is:

        [user.<user-name>]
        path_data = "/some/path"
        file_catalog = "/some/file"
    """
    path: Path | None = None
    active_user: str | None = None
    data: dict[str, Any] | None = None

    package_name: ClassVar[str] = "config"
    package_version: ClassVar[str] = "unknown"
    template_package: ClassVar[str | None] = None
    template_file: ClassVar[str] = None

    @property
    def logger(self) -> logging.Logger:
        return logging.getLogger(self.package_name)


    def load(self, path: str | Path = None, user: str | None = None, *,
        replace: bool = False, auto_user: bool = False,
        config_level: int | str | None = None, check_version: bool = True) -> Self:

        if (path :=(path or self.path)) is None:
            raise ConfigError(f"No file path specified.")
        else:
            path = Path(path)
        
        if user is None and auto_user:
            user = detect_user()

        if not path.exists() or replace:
            path = self.new_config(path, user=user, replace=replace)
            
        self.read_config_file(path)

        if check_version:
            self.check_package_version()

        self.setup_logging(level=config_level)
        self.set_user(user)
        self.validate(user)
        return self

    def read_config_file(self, path: str | Path = None) -> Self:
        """Read and process a TOML configuration file."""
        path = self.get_config_path(path=path)
        
        with path.open("rb") as stream:
            parsed = tomllib.load(stream)

        self.path = path
        self.data = self.post_process(parsed)
        return self

    def post_process(self, data: dict[str, Any]) -> dict[str, Any]:
        """
        Process toml data after reading. The function is called by self.load / self.read_config_file.
        
        The base implementation:
        1. Renames a legacy top-level ``profile`` table to ``user`` (for historic reasons).
        2. Formats references inside each user table.
        3. Leaves path values as strings to keep the loaded data close to TOML.

        Subclasses can override this method but should generally call
        ``super().post_process(data)``.
        """
        if "user" not in data and "profile" in data:
            self.logger.warning("The '[profile.*]' configuration layout is deprecated; use '[user.*]' instead.")
            data["user"] = data.pop("profile")

        users = data.setdefault("user", {})
        if not isinstance(users, Mapping):
            raise ConfigError("The top-level 'user' entry must be a TOML table")

        processed_users: dict[str, Any] = {}
        for name, values in users.items():
            if not isinstance(values, Mapping):
                raise ConfigError(
                    f"User section 'user.{name}' must be a TOML table"
                )
            processed_users[name] = _format_user_values(values)
        data["user"] = processed_users
        return data

    def get_config_path(self, path: str|Path = None) -> Path:
        path = (path or self.path)
        if path is None:
            raise ConfigError("Either specify 'path' or set .path attribute.")
        path = Path(path)
        if path.suffix.lower() != ".toml":
            self.logger.warning(f"Config {path=} does not use the .toml suffix")
        return path

    def new_config(self, path: str | Path = None, user: str | None = None, replace: bool = False,) -> Path:
        """Create a configuration file from the package template."""
        path = self.get_config_path(path)
        user = user or detect_user()

        if path.exists() and not replace:
            self.logger.warning(f"config file {path=} already exists, {replace=}")
            return path

        template = self.get_template_text()
        text = template.format_map(self.template_values(user))

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

        self.logger.warning(
            "Created configuration file '%s'. "
            "Adjust '[user.%s]' as needed.",
            path,
            user,
        )
        return path

    def get_template_file(self) -> Path:
        if self.template_file is None:
            raise ConfigError(f"{type(self).__name__}.template_file is not configured")
        template_file = Path(self.template_file)
        assert template_file.exists(), f"{template_file=} doesnt exists."
        return template_file
        
    def get_template_ressource(self) -> Path:
        raise NotImplementedError("package ressources not implemented.")
        if self.template_package is None:
            raise ConfigError(f"{type(self).__name__}.template_package is not configured")
        template_file = resources.files(self.template_package).joinpath(self.template_file)
        assert template_file.exists(), f"{template_file=} doesnt exists."
        return template_file

    def get_template_text(self) -> str:
        """Read the configuration template supplied by the subclass."""
        if self.template_package is None:
            file = self.get_template_file()
        else:
            file = self.get_template_ressource()
        return file.read_text(encoding="utf-8")
    
    def template_values(self, user: str) -> dict[str, Any]:
        """ Formatting dictionary to generate a new config file.
        Subclasses can / should overwrite for specific config template.
        """
        return {
            "package": self.package_name,
            "package_name": self.package_name,
            "package_version": self.package_version,
            # Backwards compatibility with existing templates.
            "version": self.package_version,
            "user": user,
            "user_id": user,
            "profile": user,
        }

    @property
    def users(self) -> list[str]:
        if self.data is None:
            return []

        users = self.data.get("user", {})
        return list(users) if isinstance(users, Mapping) else []

    @property
    def user(self) -> dict[str, Any] | None:
        """Return the active user's configuration table."""
        if self.data is None or self.active_user is None:
            return None

        users = self.data.get("user", {})
        if not isinstance(users, Mapping):
            return None

        value = users.get(self.active_user)
        return dict(value) if isinstance(value, Mapping) else None

    @needs_config_data
    @needs_user
    def get_user(self, user: str | None = None) -> dict[str, Any]:
        """Return a named user table, or the active user table."""
        users = self.data.get("user", {})
        value = users.get(user) 
        return dict(value)

    def set_user(self, user: str | None = None) -> Self:
        """Select the active user section."""
        if user is None:
            return self

        if user not in self.users:
            self.logger.warning(
                "user=%r not found in %s; available users: %s",
                user,
                self.path,
                self.users,
            )
            return self

        self.active_user = user
        return self

    @needs_config_data
    def get_package_version(self, name: str=None) -> str:
        name = name or self.package_name
        if name in self.data and isinstance(self.data[name], Mapping):
            version = self.data[name].get("version", None)
            if version is not None:
                return str(version)

        if "package" in self.data and isinstance(self.data["package"], Mapping):
            package = self.data["package"]
            if name in package and isinstance(package[name], Mapping):
                version = self.data["package"][name].get("version")
                if version is not None:
                    return str(version)
            if name in package and isinstance(package[name], str):
                return package[name]

        raise ValueError(f"Config {self.path} doesnt contain a version for '{name}'. Define either [{name}][version], [package][{name}] or [package][{name}][version]")

    @needs_config_data
    def check_package_version(self) -> Self:
        config_file_version = (self.get_package_version(self.package_name))
        if config_file_version != self.package_version:
            self.logger.warning(f"The version of '{self.package_name}' in '{self.path}' is '{config_file_version}', this is different from the installed package is at '{self.package_version}'. Check for structural changes and update.")
        return self


    def validate(self, user: str | None = None) -> Self:
        """Base validation intentionally does nothing.
        Subclasses can override this method.
        """
        return self

    @needs_config_data
    @needs_user
    def get_path(self, option: str, user: str | None = None, fallback: Path = _MISSING, must_exists: bool=True):
        """ Read a path from the user section."""
        user = user or self.active_user
        user_data = self.get_user(user)
        if not option in user_data:
            if fallback is not _MISSING:
                return fallback
            raise ConfigError(f"[user.{user}] doesnt define '{option}' in {self.path}")

        value = user_data[option]
        if value is None :
            if must_exists:
                raise FileNotFoundError(f"[user.{user}] defines '{option}' as None.")
            return value

        path  = Path(value).expanduser()
        if must_exists and not path.exists():
            raise FileNotFoundError(f"{option}={path} does not exist")
        return path


    def setup_logging(self, level: int | str | None = None) -> Self:
        """Configure logging from the optional top-level logging table."""
        if self.data is None:
            return self

        options = self.data.get("logging")
        if not isinstance(options, Mapping):
            return self

        configured_level = level or options.get("level", "INFO")
        if isinstance(configured_level, str):
            numeric_level = logging._nameToLevel.get(configured_level.upper(), logging.INFO)
        else:
            numeric_level = configured_level

        logging.basicConfig(
            level=numeric_level,
            format=options.get("format"),
            datefmt=options.get("format_dt", "%H:%M:%S"),
            force=True,
        )
        self.logger.setLevel(numeric_level)
        return self
    
    def show(self, level: int = logging.DEBUG) -> None:
        self.logger.log(level, pformat(self.data))

    def __getitem__(self, key: str) -> Any:
        if self.data is None:
            return None
        return self.data.get(key)

    # def __setitem__(self, key: str, value: Any) -> Self
    #     if self.data is None:
    #         self.data = dict()
    #     self.data[key] = value
    #     return self

    def _repr_json_(self) -> dict[str, Any]:
        """ JSON repr is usefull representation in Jupyter Context."""
        return {
            type(self).__name__: {
                "path": str(self.path) if self.path is not None else None,
                "active_user": self.active_user,
                "data": json_safe(self.data or {}),
            }
        }

