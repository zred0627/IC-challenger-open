# Vendored libraries

Pure-Python, unmodified copies of the wheel contents (package directory only). Used by
`tools/ic.py`, which puts `tools/vendor` on `sys.path`. Excluded from ruff and pyright.

| Package | Version | License | Source |
|---|---|---|---|
| pypdf | 7.2.0 | BSD-3-Clause | PyPI wheel `pypdf-7.2.0-py3-none-any.whl` |
| Markdown (import name `markdown`) | 3.10.3 | BSD-3-Clause | PyPI wheel `markdown-3.10.3-py3-none-any.whl` |
| typing_extensions | 4.16.0 | PSF-2.0 | PyPI wheel `typing_extensions-4.16.0-py3-none-any.whl` |

Notes:

- `typing_extensions` is a hard dependency of pypdf on Python 3.10 (`from typing_extensions import Self`
  in `pypdf/_reader.py`, `_writer.py`, `_utils.py` and `generic/`; it is only skipped on 3.11+).
  It is a single file, so it is bundled next to the other two. No other third-party package is needed;
  `tests/test_vendor_imports.py` verifies this under `python -I`.
- `markdown-3.10.3.dist-info/` is also bundled (metadata only). Python-Markdown resolves short extension
  names such as `"tables"` and `"md_in_html"` through the `markdown.extensions` entry points in
  `entry_points.txt`; without this directory only dotted paths (`markdown.extensions.tables`) work.
- Optional pypdf extras (crypto, image, fonts, brotli) are NOT bundled. Encrypted PDFs (AES) and
  some image filters are therefore unsupported; the extract command must report that as a read failure.
- `LICENSES/pypdf.txt` is the upstream `LICENSE` text (BSD 3-Clause) with one added first line,
  `SPDX-License-Identifier: BSD-3-Clause`, because upstream's file does not name the license.
  `LICENSES/markdown.txt` is upstream `LICENSE.md`; `LICENSES/typing_extensions.txt` is upstream `LICENSE`.

Upgrade: download the new wheels with `pip download <pkg> --no-deps --only-binary=:all: --python-version 3.10`,
unzip into an empty temp directory, replace the package directories and license files, update the table above.
