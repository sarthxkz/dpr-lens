from . import chainage, boq, consistency, irc
from ..observations import finalize


def run_all(data: dict, disabled=(), group=True):
    """group=False keeps every finding separate (the evaluation needs row-level findings).
    `disabled` may hold 'chainage', 'boq', 'consistency' or the id of an irc_rules.yaml rule."""
    out = [f for name, rule in (("chainage", chainage), ("boq", boq), ("consistency", consistency))
           if name not in disabled for f in rule.run(data)]
    return finalize(out + irc.run(data, disabled), group=group)
