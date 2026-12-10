"""Parse and validate the firmware's ASCII observation frame."""

HEADER = "CALFRAME v1"


class FrameError(ValueError):
    pass


def parse_frame(raw):
    """Decode a captured frame.

    Returns a dict with the board, accessed offset, 16 raw window bytes,
    endian mode and half-select. Raises FrameError when any required line or
    field is missing or malformed, so incomplete observations never silently
    become measurements.
    """
    if isinstance(raw, bytes):
        text = raw.decode("ascii", errors="strict")
    else:
        text = raw

    lines = [line for line in text.split("\n") if line != ""]
    if not lines or lines[0] != HEADER:
        raise FrameError("missing CALFRAME header")

    fields = {}
    for line in lines[1:]:
        if "=" not in line:
            raise FrameError(f"malformed frame line: {line!r}")
        key, _, value = line.partition("=")
        fields[key] = value

    if fields.get("STATUS") != "OK":
        raise FrameError(f"frame status is {fields.get('STATUS')!r}, not OK")

    required = ("BOARD", "OFFSET", "WINDOW", "ENDIAN", "HALF")
    for key in required:
        if key not in fields:
            raise FrameError(f"missing field {key}")

    try:
        offset = int(fields["OFFSET"], 16)
        endian = int(fields["ENDIAN"], 16)
        half = int(fields["HALF"], 16)
        window = bytes.fromhex(fields["WINDOW"])
    except ValueError as exc:
        raise FrameError(f"unparseable numeric field: {exc}") from exc

    if len(window) != 16:
        raise FrameError(
            f"window must contain 16 bytes, got {len(window)}")
    if len(fields["BOARD"]) != 1:
        raise FrameError("BOARD must be a single character")

    return {
        "board": fields["BOARD"],
        "record_offset": offset,
        "window_hex": fields["WINDOW"].upper(),
        "window": window,
        "endian_mode": endian,
        "half_select": half,
    }
