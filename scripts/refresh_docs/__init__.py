"""Refresh the knowledge base of the doc tools from YADE itself.

Three sources, each with its own entry script in scripts/:

``python_api`` (refresh_api_docs.py, runs inside YADE)
    Walks yade.wrapper and the Python modules of the running build and
    writes src/yade_mcp/knowledge/resources/python_api_docs.

    - Every wrapper class that can be is default-instantiated. Each attribute
      comes from the property descriptors of the class MRO; the boost.python
      docstring gives :ydefault:/:yattrtype:/:yattrflags:, live values fill in
      type and default.
    - The result is written over the existing JSON (by class name). The
      runtime is authoritative: descriptions, attributes, types and defaults
      are what this build says. Two things survive a refresh: descriptions
      listed in store._HAND_WRITTEN, and fields added by hand beside a
      description (search_keywords, units, notes). Editing a description in a
      JSON does not last; put it in _HAND_WRITTEN.
    - A class this build does not have keeps its JSON untouched. A class this
      build has and the docs do not gets a new JSON and its place in
      index.json's tree, from its MRO.
    - The Python modules (yade.utils, yade.pack, ...) get module/<name>.json
      with the module's functions, plus one JSON per class the module defines
      itself (SpherePack, the math types, ...). The variables a module's
      source documents with a string after the assignment (yade.plot's plots,
      data, labels, ...) are read from that source, since Python drops the
      string. yade.qt only imports in a desktop session; add it from one
      with ``main(modules=["qt"], classes=False)``.

    Run it headless, pointing YADE_MCP_DOCS_ROOT at the docs tree (the dev
    container mounts it at /docs_output, the default)::

        YADE_MCP_DOCS_ROOT=<repo>/src/yade_mcp/knowledge/resources/python_api_docs \\
            yade -n -x scripts/refresh_api_docs.py

    or, from a YADE console or a bridged session::

        import sys; sys.path.insert(0, "<repo>/scripts")
        import refresh_api_docs; refresh_api_docs.main()

``manual`` (refresh_manual_docs.py, plain Python, no YADE)
    Reads the rst sources of the user manual, the DEM formulation and the
    topic guides out of a clone of yade-dev/trunk and writes
    src/yade_mcp/knowledge/resources/manual_docs::

        python scripts/refresh_manual_docs.py <trunk clone> --rev <commit>

    Take the commit the API docs were scraped from (the one the yadedaily
    build was made of), so every source describes the same YADE.

``examples`` (refresh_examples_docs.py, plain Python, no YADE)
    Reads the scripts and READMEs of examples/ out of the same clone and
    writes src/yade_mcp/knowledge/resources/examples_docs::

        python scripts/refresh_examples_docs.py <trunk clone> --rev <commit>

    Run it after the API refresh: for each script it records which classes
    and module functions of the python_api docs the code uses.

A second run of any of them writes the same bytes.

Modules: ``rst`` (rst read as plain text, shared), ``classes`` and ``modules``
(what the running YADE has), ``store`` (the python_api tree on disk: merge and
index.json), ``api`` (the python_api refresh itself), ``manual``, ``examples``.
"""
