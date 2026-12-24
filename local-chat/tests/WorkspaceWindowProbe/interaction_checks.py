"""Small shared assertions for live probes and replayed user-visible observations."""


def require_prompt(stage, target, visible):
    if target != visible:
        raise AssertionError(f"{stage}: visible prompt {visible!r}, expected {target!r}")


def require_action(action, context):
    if action is None:
        raise AssertionError(f"copy action missing: {context}")


def require_caption(label, color, adjacent):
    if len(color) != 3 or len(adjacent) != 3 or max(abs(a - b) for a, b in zip(color, adjacent)) > 7:
        raise AssertionError(
            f"{label} inactive caption background diverged from its title bar: {color} vs {adjacent}")
