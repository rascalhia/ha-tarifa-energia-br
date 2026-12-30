"""Print the path of the package constraints shipped with Home Assistant."""

from pathlib import Path

import homeassistant

print(Path(homeassistant.__file__).parent / "package_constraints.txt")
