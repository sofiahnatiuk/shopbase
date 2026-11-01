"""``TransitionTable``: the rules of a status machine (which status may follow which), as data.

Orders and shipments each have one (D26, D28). The table only answers questions; each app keeps
its own exception, locking and history recording, because those differ.
"""

from collections.abc import Iterable, Mapping


class TransitionTable:
    """Allowed moves between the statuses of one model.

    Built from every status of the model (e.g. ``Order.Status``) and a mapping of status ->
    statuses it may move to. A table that leaves a status out, or names one that does not
    exist, is refused when the module is imported, so a typo fails at start-up instead of
    silently forbidding a move later. A status that may move nowhere is final.
    """

    def __init__(self, statuses: Iterable[str], moves: Mapping[str, Iterable[str]]) -> None:
        known = {str(status) for status in statuses}
        listed = {str(status) for status in moves}
        targets = {str(target) for allowed in moves.values() for target in allowed}
        if missing := known - listed:
            raise ValueError(f"No transitions listed for: {', '.join(sorted(missing))}")
        if unknown := (listed | targets) - known:
            raise ValueError(f"Unknown statuses in the table: {', '.join(sorted(unknown))}")
        self._moves = {
            str(status): frozenset(str(target) for target in allowed)
            for status, allowed in moves.items()
        }

    def allows(self, current: str, new: str) -> bool:
        """Whether a ``current`` -> ``new`` move is allowed."""
        return new in self._moves[current]

    def __getitem__(self, current: str) -> frozenset[str]:
        """The statuses ``current`` may move to (empty for a final status)."""
        return self._moves[current]

    @property
    def final_statuses(self) -> frozenset[str]:
        """Statuses nothing can follow (for an order: delivered, cancelled)."""
        return frozenset(status for status, allowed in self._moves.items() if not allowed)
