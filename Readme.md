# TomlConfig

a toml base config structure, implementing commonly used methods for several packages.

To use within a package add this to the dependencies, and create your subclass. F.e.:

```python
from tomlconfig import TomlConfig

class MyConfig(ConfigToml):
    package_name = "my_package"
    package_version = "0.1"
    # template_package = "cutils._supplement"
    template_name = "template_config.toml"

    def template_values(self, user) -> dict[str, Any]:
        """ overwrite this method to pass key=value as needed for the package config template."""

    def post_process(self, data: dict[str, Any]) -> dict[str, Any]:
        """ overwrite this method to skip / alter the processing of values."""
        data = super().post_process(data)
        return data

    def validate(self, user: str) -> Self:
        """ overwrite this method to validate a config file on load."""
```

Find more information:

- [the Github Repository](https://github.com/kolja-wagner/python-toml-config)
- [the Documentation](https://toml-config.readthedocs.io/en/latest/)
- [the PyPi page](https://pypi.org/project/pipeline-toml-config/)