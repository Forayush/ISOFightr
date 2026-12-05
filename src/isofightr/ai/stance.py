"""How a CPU picks its stance (decision D-087, M29 group 4).

A stance character (Tussle) changes stance with a move that carries ``stance_switch``. The
CPU never weighs such a move as an attack. Every ``CPU_STANCE_EVERY`` frames in neutral it
weighs what it could do in each stance against the same reading of the target (the same
intercept search, with that stance's knowledge), and keeps what it learns in a
:class:`StanceMind`:

- each stance's best value, as a running mean (``CPU_STANCE_MEMORY``): the options differ
  most up close, where a switch is not safe, so the choice is made from memory;
- whether each stance's strongest move would KO the target now: worth
  ``CPU_STANCE_KO_VALUE`` more while the two are engaged, until the chase begins (the search
  alone undervalues a slow finishing stance, and Tussle stayed in Spar at every percent; a
  bonus only while something reaches vanished just as the two stood far enough apart for a
  switch to be safe);
- how many weighings in a row found nothing in reach in any stance: after
  ``CPU_STANCE_CHASE_WEIGHINGS`` of them the fastest stance is worth ``CPU_STANCE_CHASE_VALUE``
  more (a target at high percent kept away from a Tussle in the slow Tail stance for 90 s).

It changes when another stance is worth ``CPU_STANCE_MARGIN`` more than the current one,
nothing threatens it and its target stands beyond the target's own strike reach; then it
keeps the new stance at least ``CPU_STANCE_REST`` frames. So a target at Tail's KO percent,
short of Spar's, draws Tussle into Tail; a target at low percent, or one keeping away, back
into Spar.

Pure Python: no ``arcade``; reads character data and knowledge, never the match.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from isofightr import config
from isofightr.ai.knowledge import Action, CharacterKnowledge, Start
from isofightr.sim.character_def import CharacterDef


def switch_moves(character: CharacterDef) -> frozenset[str]:
    """Every move of a character that changes its stance (none without stances)."""
    if not character.stances:
        return frozenset()
    return frozenset(
        move_id for move_id, move in character.moves.items() if move.stance_switch is not None
    )


def switch_to(
    character: CharacterDef, knowledge: CharacterKnowledge, stance: int, grounded: bool
) -> Action | None:
    """The recorded action that changes from the stance ``knowledge`` was recorded in to
    ``stance``: its ground version on the ground, its air version in the air (``None`` if
    the stance it stands in has none)."""
    name = character.stances[stance].name
    start = Start.GROUND if grounded else Start.AIR
    for action in knowledge.actions:
        move = character.moves.get(action.move_id)
        if move is None or move.stance_switch is None or move.stance_switch.to != name:
            continue
        if action.start is start and not action.name.startswith(("sh_", "fh_")):
            return action
    return None


def best_value(values: Iterable[float]) -> float:
    """The best value among a stance's options (0 when nothing is worth anything)."""
    return max(values, default=0.0)


def fastest(speeds: Mapping[int, float]) -> int:
    """The stance that runs fastest (ties to the lower stance)."""
    return min(speeds, key=lambda stance: (-speeds[stance], stance))


@dataclass(slots=True)
class StanceMind:
    """What a CPU has learnt about its stances lately (see the module's docstring)."""

    worth: dict[int, float] = field(default_factory=dict)
    """Each stance's best value in the search, as a running mean."""
    kills: dict[int, bool] = field(default_factory=dict)
    """Whether each stance's strongest move would KO the target, at the last weighing."""
    out_of_reach: int = 0
    """Weighings in a row in which nothing reached the target in any stance."""

    def weigh(self, best: Mapping[int, float], kills: Mapping[int, bool]) -> None:
        """Take in one weighing: the best value in each stance and whether it KOs now. A
        weighing where nothing reaches only counts toward the chase."""
        self.kills = dict(kills)
        if max(best.values(), default=0.0) <= 0.0:
            self.out_of_reach += 1
            return
        self.out_of_reach = 0
        share = config.CPU_STANCE_MEMORY
        for stance in sorted(best):
            old = self.worth.get(stance)
            self.worth[stance] = best[stance] if old is None else old + (best[stance] - old) * share

    def worth_now(self, speeds: Mapping[int, float]) -> dict[int, float]:
        """Each stance's worth now: its remembered value, plus the KO bonus while engaged
        (a weighing out of reach still counts: that is when a switch is safe), or the chase
        bonus for the fastest stance once nothing has reached for a while."""
        now = {stance: self.worth.get(stance, 0.0) for stance in sorted(speeds)}
        if self.out_of_reach >= config.CPU_STANCE_CHASE_WEIGHINGS:
            now[fastest(speeds)] += config.CPU_STANCE_CHASE_VALUE
        else:
            for stance in now:
                if self.kills.get(stance):
                    now[stance] += config.CPU_STANCE_KO_VALUE
        return now


def prefer(
    worth: Mapping[int, float], current: int, margin: float = config.CPU_STANCE_MARGIN
) -> int | None:
    """The stance to change to, given each stance's worth now, or ``None`` to stay: the
    best stance, if it beats the current one by ``margin`` (ties to the lower stance, so
    the choice never depends on the order of the mapping)."""
    here = worth.get(current, 0.0)
    choice = None
    top = here + margin
    for stance in sorted(worth):
        better = choice is None or worth[stance] > worth[choice]
        if stance != current and worth[stance] >= top and better:
            choice = stance
    return choice
