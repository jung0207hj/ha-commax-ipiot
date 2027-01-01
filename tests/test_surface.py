"""Static + reflection audit of the names the integration calls.

v0.1.1 failed at first setup with:

    'CommaxRuvieApi' object has no attribute 'async_list_devices'

The coordinator called ``self.api.async_list_devices()`` while ``api.py``
defines ``list_devices()`` (and ``async_send_command`` vs ``send_command``).
These tests parse every module of the integration and check that

* every attribute accessed on the API client (``api.X`` / ``self.api.X``,
  including ``getattr(api, "X")``) is really defined on ``CommaxRuvieApi``;
* every attribute accessed on the coordinator (``coordinator.X`` /
  ``self.coordinator.X``) is defined on ``CommaxCoordinator`` or inherited from
  Home Assistant's ``DataUpdateCoordinator``;
* every ``self.X`` access inside a class in the package resolves to a method,
  property or attribute of that class (through the MRO) or to an attribute the
  package assigns somewhere (``self.X = ...``).

When a new method is added to api.py or the coordinator, these tests pick it up
automatically; a typo or a renamed method fails the suite before Home Assistant
ever loads the integration.

Run: python3 -m unittest discover -s tests -v   (from the repository root)
"""

from __future__ import annotations

import ast
import importlib
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import ha_stub  # noqa: E402

PKG_DIR = TESTS_DIR.parent / "custom_components" / "commax_ipiot"
MODULE_FILES = sorted(path.name for path in PKG_DIR.glob("*.py"))

# Members CommaxCoordinator inherits from Home Assistant's DataUpdateCoordinator
# (modelled in tests/ha_stub.py). Anything else must be defined by the
# CommaxCoordinator class itself.
COORDINATOR_BASE_MEMBERS = {
    "hass",
    "logger",
    "name",
    "update_interval",
    "config_entry",
    "data",
    "last_update_success",
    "async_config_entry_first_refresh",
    "async_refresh",
    "async_request_refresh",
    "async_update_listeners",
    "async_add_listener",
    "async_set_updated_data",
}


def _tree(filename: str) -> ast.AST:
    return ast.parse((PKG_DIR / filename).read_text(encoding="utf-8"), filename=filename)


def _self_assignment_targets(node: ast.AST):
    targets: list[ast.AST] = []
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    for target in targets:
        # tuple unpacking: self.a, self.b = ...
        if isinstance(target, (ast.Tuple, ast.List)):
            yield from target.elts
        else:
            yield target


def _class_members(filename: str, class_name: str) -> set[str]:
    """Names defined on a class: methods, properties, class attrs, self.X assigns."""
    members: set[str] = set()
    for node in ast.walk(_tree(filename)):
        if not (isinstance(node, ast.ClassDef) and node.name == class_name):
            continue
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                members.add(item.name)
            elif isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        members.add(target.id)
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                members.add(item.target.id)
        for sub in ast.walk(node):
            for target in _self_assignment_targets(sub):
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                ):
                    members.add(target.attr)
    return members


def _references(filename: str, variable: str, owner_attr: str) -> set[tuple[str, int]]:
    """Attribute names accessed on ``variable`` or ``<anything>.<owner_attr>``.

    Also follows ``getattr(<variable>, "name")`` with a literal attribute name.
    """

    def matches(node: ast.AST) -> bool:
        return (isinstance(node, ast.Name) and node.id == variable) or (
            isinstance(node, ast.Attribute) and node.attr == owner_attr
        )

    refs: set[tuple[str, int]] = set()
    for node in ast.walk(_tree(filename)):
        if isinstance(node, ast.Attribute) and matches(node.value):
            refs.add((node.attr, node.lineno))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and matches(node.args[0])
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            refs.add((node.args[1].value, node.lineno))
    return refs


class ApiReferenceTest(unittest.TestCase):
    def test_every_api_reference_exists_on_commax_ruvie_api(self):
        api_members = _class_members("api.py", "CommaxRuvieApi")

        # Sanity: the real public surface is visible to this audit.
        for name in (
            "authenticate",
            "get_gateways",
            "async_ensure_auth",
            "list_devices",
            "send_command",
            "async_close",
            "token",
            "is_authenticated",
            "gateway_no",
            "gateways",
            "server_iot",
            "resource_no",
            "api_base",
        ):
            self.assertIn(name, api_members, f"CommaxRuvieApi.{name} not detected")

        problems = []
        checked = 0
        for filename in MODULE_FILES:
            for attr, lineno in sorted(_references(filename, "api", "api")):
                checked += 1
                if attr not in api_members:
                    problems.append(f"{filename}:{lineno}: api.{attr} is not defined on CommaxRuvieApi")

        self.assertGreater(checked, 0, "no api.* references were found; audit is broken")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_v0_1_1_mismatches_are_gone(self):
        api_members = _class_members("api.py", "CommaxRuvieApi")
        self.assertNotIn("async_list_devices", api_members)
        self.assertNotIn("async_send_command", api_members)

        for filename in MODULE_FILES:
            refs = {attr for attr, _ in _references(filename, "api", "api")}
            self.assertNotIn("async_list_devices", refs, filename)
            self.assertNotIn("async_send_command", refs, filename)

        # The coordinator really calls the defined methods.
        coordinator_refs = _references("__init__.py", "api", "api")
        __init__ = (PKG_DIR / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("self.api.list_devices()", __init__)
        self.assertIn("self.api.send_command(", __init__)
        self.assertNotIn("self.api.async_list_devices", __init__)
        self.assertNotIn("self.api.async_send_command", __init__)
        self.assertTrue(coordinator_refs)

    def test_commax_ruvie_api_runtime_surface_matches_audit(self):
        ha_stub.install()
        api_module = importlib.import_module(f"{ha_stub.PACKAGE}.api")
        cls = api_module.CommaxRuvieApi
        instance = cls("test-user", "test-password", session=object())
        api_members = _class_members("api.py", "CommaxRuvieApi")
        for name in sorted(api_members):
            self.assertTrue(
                hasattr(instance, name),
                f"audit found CommaxRuvieApi.{name} in source but it is missing at runtime",
            )
        for name in ("list_devices", "send_command", "get_gateways", "authenticate"):
            self.assertTrue(hasattr(instance, name), name)
        for missing in ("async_list_devices", "async_send_command"):
            self.assertFalse(hasattr(instance, missing), missing)


class CoordinatorReferenceTest(unittest.TestCase):
    def test_every_coordinator_reference_exists(self):
        members = _class_members("__init__.py", "CommaxCoordinator") | COORDINATOR_BASE_MEMBERS
        for name in (
            "devices",
            "get_device",
            "get_subdevice_by_sort",
            "get_subdevice_by_uuid",
            "async_send_set",
            "_async_update_data",
            "_async_delayed_refresh",
            "api",
        ):
            self.assertIn(name, _class_members("__init__.py", "CommaxCoordinator"), name)

        problems = []
        checked = 0
        for filename in MODULE_FILES:
            for attr, lineno in sorted(_references(filename, "coordinator", "coordinator")):
                checked += 1
                if attr not in members:
                    problems.append(
                        f"{filename}:{lineno}: coordinator.{attr} is not defined on "
                        "CommaxCoordinator or its Home Assistant base class"
                    )

        self.assertGreater(checked, 0, "no coordinator.* references were found; audit is broken")
        self.assertEqual(problems, [], "\n".join(problems))


class SelfAttributeReferenceTest(unittest.TestCase):
    """Every self.X used inside a class must exist (method, property or attr)."""

    @classmethod
    def setUpClass(cls):
        ha_stub.install()
        ha_stub.import_integration()
        cls.modules = {}
        for filename in MODULE_FILES:
            module_name = filename[:-3]
            if module_name == "__init__":
                module_name = ha_stub.PACKAGE
            else:
                module_name = f"{ha_stub.PACKAGE}.{module_name}"
            cls.modules[filename] = importlib.import_module(module_name)

    def test_self_attributes_resolve_on_their_class(self):
        trees = {filename: _tree(filename) for filename in MODULE_FILES}

        # Attributes assigned via self.X = ... anywhere in the package
        # (e.g. self._root_uuid in CommaxEntity.__init__).
        assigned: set[str] = set()
        for tree in trees.values():
            for node in ast.walk(tree):
                for target in _self_assignment_targets(node):
                    if (
                        isinstance(target, ast.Attribute)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                    ):
                        assigned.add(target.attr)

        problems = []
        checked = 0
        for filename, tree in trees.items():
            module = self.modules[filename]
            for class_node in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
                cls = getattr(module, class_node.name, None)
                if not isinstance(cls, type):
                    continue
                for func in class_node.body:
                    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    for sub in ast.walk(func):
                        if not (
                            isinstance(sub, ast.Attribute)
                            and isinstance(sub.value, ast.Name)
                            and sub.value.id == "self"
                        ):
                            continue
                        checked += 1
                        attr = sub.attr
                        if attr in assigned or hasattr(cls, attr):
                            continue
                        problems.append(
                            f"{filename}:{sub.lineno}: {class_node.name}.self.{attr} "
                            "does not exist"
                        )

        self.assertGreater(checked, 0, "no self.* references were found; audit is broken")
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
