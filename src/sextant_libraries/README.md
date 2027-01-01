# The libraries Sextant reads where a project does not install them

Unchanged files of the wheels `libraries.txt` lists, made by `scripts/copy_libraries.py`, in the
layout of a `site-packages` folder. They are data: Sextant parses them and never runs them.

Each library keeps its own license, in its `*.dist-info` folder. The wheel of `apache-beam` holds no
license file; it is under the Apache License 2.0, whose text is in the `*.dist-info` folder of
`requests`.
