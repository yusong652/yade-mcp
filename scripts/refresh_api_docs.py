"""Refresh the python_api docs against the running YADE: ``yade -n -x scripts/refresh_api_docs.py``.

The work is in the refresh_docs package beside this file; see its docstring.
"""

import os
import sys

# ``yade -x`` executes this file in yade's own namespace: __file__ is then
# yade's, and the script is sys.argv[0].
for _candidate in (globals().get("__file__") or "", sys.argv[0] if sys.argv else ""):
    _scripts = os.path.dirname(os.path.abspath(_candidate))
    if os.path.isdir(os.path.join(_scripts, "refresh_docs")):
        if _scripts not in sys.path:
            sys.path.insert(0, _scripts)
        break

from refresh_docs.api import main  # noqa: E402

if __name__ == "__main__":
    main()
