"""Shared formatting utilities."""

from typing import Union

MAX_VALID_BYTES = 10**15  # Guard against systemd UINT64_MAX sentinel values


def format_bytes(size: Union[int, float], zero_label: str = "0 B") -> str:
    """Format byte count into a human-readable string."""
    if size is None or size <= 0 or size > MAX_VALID_BYTES:
        return zero_label
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0:
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} PB"
