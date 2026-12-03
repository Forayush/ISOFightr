"""How Morse's command grabs look and sound (decision D-085): a heavy seize in place of the
throw's whoosh, and a shield that cracks when a command grab takes the fighter behind it.
Presentation only: read from the states, so the grab's event has no new field.

Plan notes "09 - Art Direction" (VFX) and "14 - Audio".
"""

from isofightr.audio.cues import SEIZE, MatchSounds, required_sounds
from isofightr.render.effects import CHARACTER_FAMILIES, CRACK_SHARDS, BattleEffects
from isofightr.settings import HIT_EFFECTS_OFF
from isofightr.sim.input_frame import VERTICAL_DOWN, Button, InputFrame
from isofightr.sim.move_def import Effect
from test_morse import NEUTRAL, SHIELD, duel

HUG = InputFrame(vertical=VERTICAL_DOWN, held=Button.SPECIAL)
GRAB = InputFrame(held=Button.GRAB)


def play(
    press: InputFrame, second: InputFrame, effects: BattleEffects, frames: int = 30
) -> tuple[list[str], int, int]:
    """Rook holds ``second`` from the start; Morse presses ``press`` on the 6th tick. Return
    the state sounds heard, the most shards in the air at once and the ice sparks made."""
    match, _, _ = duel()
    sounds = MatchSounds()
    heard: list[str] = []
    most = ice = 0
    for tick in range(1, frames + 1):
        match.tick([press if tick in (6, 7) else NEUTRAL, second])
        effects.consume(match.events)
        effects.observe(match.fighters, match.stage, match.frame)
        heard += [cue.name for cue in sounds.observe(match)]
        most = max(most, sum(fx.kind == "shard" for fx in effects.fx))
        ice += sum(spark.effect is Effect.ICE and spark.age == 0 for spark in effects.sparks)
        effects.tick()
    return heard, most, ice


def test_iron_hug_through_a_shield_seizes_and_cracks_it() -> None:
    effects = BattleEffects()
    heard, shards, ice = play(HUG, SHIELD, effects)
    assert SEIZE in heard and "throw" not in heard, "a heavy seize, not a throw's whoosh"
    assert shards == CRACK_SHARDS and ice == 0


def test_with_hit_effects_off_a_cracked_shield_is_the_old_shield_spark() -> None:
    effects = BattleEffects(hit_effects=HIT_EFFECTS_OFF)
    heard, shards, ice = play(HUG, SHIELD, effects)
    assert SEIZE in heard and shards == 0 and ice == 1


def test_a_command_grab_on_an_open_fighter_seizes_but_cracks_nothing() -> None:
    effects = BattleEffects()
    heard, shards, ice = play(HUG, NEUTRAL, effects)
    assert SEIZE in heard and shards == 0 and ice == 0


def test_an_ordinary_grab_through_a_shield_cracks_nothing() -> None:
    effects = BattleEffects()
    heard, shards, ice = play(GRAB, SHIELD, effects)
    assert SEIZE not in heard and shards == 0 and ice == 0


def test_morse_has_its_sound_and_family() -> None:
    assert SEIZE in required_sounds()
    assert CHARACTER_FAMILIES["morse"] == "pale"
