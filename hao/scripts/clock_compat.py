"""Pure elapsed-time validation helpers for process generation samples."""
import math


def valid_elapsed(value):
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and not math.isnan(value)
            and value >= 0)


def elapsed_consistent(old_elapsed, new_elapsed, wall_delta):
    """Check monotonic `etime` growth within display-resolution tolerance."""
    if (not valid_elapsed(old_elapsed) or not valid_elapsed(new_elapsed)
            or not valid_elapsed(wall_delta)):
        return False
    if new_elapsed < old_elapsed:
        return False
    expected = old_elapsed + wall_delta
    return abs(new_elapsed - expected) <= 3.5
