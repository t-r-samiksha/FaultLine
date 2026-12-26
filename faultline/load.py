"""Find the company's connector. It is in the company's own code, and one setting says where: FAULTLINE_CONNECTOR=company_connector:Connector

There is no default. Whatever is missing is said exactly, before anything is read."""
import importlib
import os
import re
import sys

from faultline.connectors.base import OPTIONAL, Connector

SETTING = "FAULTLINE_CONNECTOR"
HOW = f"Set {SETTING}=company_connector:Connector in the file .env, in the folder where you start faultline"


class ConnectorProblem(Exception):
    """There is no connector to use. The message says why, and what to do."""


def load_connector(name: str | None = None) -> type:
    """name is module:Class. Without one, the setting is used. The module is looked for in the current folder first."""
    name = name or os.getenv(SETTING) or ""
    if not name:
        raise ConnectorProblem(f"No connector is set. {HOW}. To make one: faultline new-connector")
    if not re.fullmatch(r"\w+(?:\.\w+)*:\w+", name):
        raise ConnectorProblem(f"{SETTING} is {name}, but it must be module:Class. {HOW}")
    module_name, class_name = name.split(":")
    if (here := os.getcwd()) not in sys.path:
        sys.path.insert(0, here)
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        if error.name and (module_name == error.name or module_name.startswith(f"{error.name}.")):
            raise ConnectorProblem(f"There is no module {module_name}. FAULTLINE looked in {here} and in the installed packages") from None
        raise ConnectorProblem(f"{module_name} needs the module {error.name}, which is not installed") from None
    except Exception as error:
        raise ConnectorProblem(f"{module_name} cannot be loaded. {type(error).__name__}: {error}") from error
    found = getattr(module, class_name, None)
    if not isinstance(found, type):
        there = [key for key, value in vars(module).items() if isinstance(value, type) and value.__module__ == module.__name__]
        raise ConnectorProblem(f"{module_name} has no class {class_name}. " + (f"It has: {', '.join(there)}" if there else "It has no class of its own"))
    if missing := what_is_missing(found):
        raise ConnectorProblem(f"{name} is not complete. Missing: {', '.join(missing)}. faultline/connectors/base.py says what each one must return")
    return found


def what_is_missing(connector: type) -> list[str]:
    """What the engine needs, and what the classes it is built on need, such as the schema for PostgreSQL."""
    values = {name for kind in connector.__mro__ if kind.__module__.startswith("faultline.") for name in getattr(kind, "__annotations__", {})}
    values |= set(Connector.__annotations__)
    functions = {name for name, value in vars(Connector).items() if not name.startswith("_") and (callable(value) or isinstance(value, classmethod))}
    missing = [name for name in sorted(values - OPTIONAL) if not hasattr(connector, name)]
    missing += [f"{name}()" for name in sorted(functions - OPTIONAL) if not callable(getattr(connector, name, None))]
    if not missing and connector.main_metric not in connector.metrics:
        missing.append(f"{connector.main_metric} in the list metrics, because it is the main_metric")
    return missing


def connector_of(report) -> type:
    """The connector for a saved report. It must be about the platform that is connected now."""
    found = load_connector()
    if found.name != report.platform:
        raise ConnectorProblem(f"{report.incident_id} is about {report.platform}, but {SETTING} is the connector of {found.name}")
    return found
