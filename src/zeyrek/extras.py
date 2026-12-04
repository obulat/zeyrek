"""Finds the packages of data that zeyrek's extras install."""

from importlib import resources
from importlib.resources.abc import Traversable


def extra_files(package: str, extra: str, otherwise: str) -> Traversable:
    """
    The folder of a data package that one of zeyrek's extras installs.

    Args:
        package: The package's import name, such as "zeyrek_langid_models".
        extra: The extra that installs it, such as "langid".
        otherwise: What to do without the package, to end the error message with.

    Raises:
        ImportError: If the package isn't installed.
    """
    try:
        return resources.files(package)
    except ModuleNotFoundError as error:
        raise ImportError(
            f'{package} isn\'t installed. Install it with `pip install "zeyrek[{extra}]"`, '
            f"or {otherwise}."
        ) from error
