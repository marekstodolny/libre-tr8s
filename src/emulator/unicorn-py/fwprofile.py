"""Per-firmware-version address profiles.

Addresses (function entry points, tables, buffers) differ between firmware versions and custom
builds, so they live in data files, not code. A profile is a TOML file; each module's constants
sit in a table named after the module (e.g. [targets.container]).

    TR8S_PROFILE   path to the profile to use (default: profiles/v300.toml next to this file)

Arrays are returned as tuples (recursively) so they behave like the constants they replaced.
"""
import os
import tomllib

DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profiles", "v300.toml")
_cache = {}


def _tuples(v):
    return tuple(_tuples(x) for x in v) if isinstance(v, list) else v


def profile_path():
    return os.environ.get("TR8S_PROFILE") or DEFAULT


def module_profile(module):
    """Return the constants table for `module` (e.g. "targets.container")."""
    path = profile_path()
    if path not in _cache:
        with open(path, "rb") as fh:
            _cache[path] = tomllib.load(fh)
    node = _cache[path]
    for part in module.split("."):
        node = node[part]
    return _Table(module, node)


class _Table:
    def __init__(self, module, table):
        self._module, self._table = module, table

    def __getitem__(self, name):
        try:
            return _tuples(self._table[name])
        except KeyError:
            raise KeyError(f"profile {profile_path()}: [{self._module}] has no {name!r}") from None
