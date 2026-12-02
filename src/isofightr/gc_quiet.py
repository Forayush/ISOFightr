"""Keep the garbage collector's full passes out of a match.

A full (generation 2) collection walks every object the game holds: sprite banks, textures,
the CPU's recorded knowledge, the stage. Measured during a four-CPU match they took 23 to
62 ms, one to four dropped frames each. Freezing what exists when a match starts moves it out
of the collector's sight, so later passes only walk what the match itself makes.

Reference counting still frees everything as usual; only cycles among frozen objects wait,
until :func:`thaw` (called when the match ends) gives them back to the collector.
"""

import gc


def settle() -> None:
    """Collect what is garbage now, then freeze everything left (call as a match starts)."""
    gc.unfreeze()
    gc.collect()
    gc.freeze()


def thaw() -> None:
    """Hand the frozen objects back to the collector (call as a match ends)."""
    gc.unfreeze()
