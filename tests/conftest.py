import sys
import types

if "keyboard" not in sys.modules:
    sys.modules["keyboard"] = types.ModuleType("keyboard")
