"""Safe, versioned web suite result artifacts."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def write_suite_result(run_dir: Path, result: dict[str, Any]) -> Path:
    path = run_dir / "suite-result.json"
    fd, temporary = tempfile.mkstemp(prefix=".suite-result-", dir=run_dir, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(result, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        Path(temporary).replace(path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path
