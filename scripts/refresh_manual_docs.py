"""Build the manual docs from a clone of yade-dev/trunk: ``python scripts/refresh_manual_docs.py <trunk> --rev <commit>``.

The work is in the refresh_docs package beside this file; see its docstring.
"""

from refresh_docs.manual import main

if __name__ == "__main__":
    main()
