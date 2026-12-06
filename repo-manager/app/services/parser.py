"""Batch input parser for Branch Sync (`from-repo from-branch to-repo to-branch`)."""

import re
from typing import Any, Dict, List


def parse_raw_text(raw_text: str) -> List[Dict[str, Any]]:
    """Parse multi-line whitespace/comma/tab-delimited migration targets."""
    parsed: List[Dict[str, Any]] = []
    if not raw_text:
        return parsed

    for idx, line in enumerate(raw_text.splitlines(), start=1):
        clean_line = line.strip()
        if not clean_line or clean_line.startswith("#"):
            continue

        parts = re.split(r"[\s,]+", clean_line)
        if len(parts) != 4:
            parsed.append(
                {
                    "line_num": idx,
                    "raw": clean_line,
                    "error": f"형식 오류 (4개 항목 필요: from-repo from-branch to-repo to-branch, 현재 {len(parts)}개)",
                    "status": "ERROR",
                    "action": "BLOCKED",
                    "from_repo": parts[0] if len(parts) > 0 else "",
                    "from_branch": parts[1] if len(parts) > 1 else "",
                    "to_repo": parts[2] if len(parts) > 2 else "",
                    "to_branch": parts[3] if len(parts) > 3 else "",
                }
            )
        else:
            parsed.append(
                {
                    "line_num": idx,
                    "raw": clean_line,
                    "from_repo": parts[0],
                    "from_branch": parts[1],
                    "to_repo": parts[2],
                    "to_branch": parts[3],
                    "status": "PENDING",
                }
            )
    return parsed
