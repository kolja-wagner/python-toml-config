Package
=======

the contents of the :mod:`pipeline-toml-config` package.

Concept
-------

Example ::

    class MyConfig(ConfigToml):
        package_name = "my_package"
        package_version = "0.1"
        template_package = "my_package.data"    # define the package subdirectory to find the resource
        template_name = "template_config.toml"

        def template_values(self, user) -> dict[str, Any]:
            """ overwrite this method to pass key=value as needed for the package config template."""

        def post_process(self, data: dict[str, Any]) -> dict[str, Any]:
            """ overwrite this method to skip / alter the processing of values."""
            data = super().post_process(data)
            return data

        def validate(self, user: str) -> Self:
            """ overwrite this method to validate a config file on load."""

    
    
Reference
---------

.. automodule:: tomlconfig.config
   :members:
   :member-order: bysource
   
.. automodule:: tomlconfig.utils
   :members:
   