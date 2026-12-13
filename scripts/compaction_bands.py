"""The two reminder bands shared by both hosts and the context steward."""
SECTION = "## Compaction stop"
KEY = "Nudge bands:"
DEFAULTS = (85, 95)


def validate(bands):
    if (len(bands) != 2 or any(type(value) is not int for value in bands)
            or not 50 <= bands[0] < bands[1] <= 99):
        raise ValueError("choose two whole percentages from 50 to 99, lower first")
    return tuple(bands)


def configured():
    from settings import nudge_bands
    return nudge_bands()
