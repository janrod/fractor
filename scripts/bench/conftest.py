"""Keep the frozen bench harnesses off pytest's collection path.

``scripts`` is in ``testpaths`` (pyproject.toml), so every file under it is walked.
Nothing in this tree is a test: these are reproduction harnesses for the measurements
written up in ``docs/bench_results/*.md``, most of them hardware-bound, many with
module-level code that runs on import (``audio_full_bench.py`` reads ``sys.argv[1]``
at import and would raise during collection).

Three files here used to be named ``*_test.py`` and so matched pytest's default
``python_files`` patterns; they were renamed to ``*_bench.py`` on the move out of
``docs/``. This glob is the guard against the next one being added back.
"""

collect_ignore_glob = ["*"]
