"""Build the examples docs from a clone of yade-dev/trunk: ``python scripts/refresh_examples_docs.py <trunk> --rev <commit>``.

The work is in the refresh_docs package beside this file; see its docstring.
"""

from refresh_docs.examples import main

if __name__ == "__main__":
    main()
