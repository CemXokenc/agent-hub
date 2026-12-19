"""The arguments of a command: `/rank top=10 class=mage guilds=Some Guild,none`.

Telegram has no typed options, so an argument is text `key=value`. A word without `=` belongs to
the previous value, which is why a value with spaces needs no quotes (a phone keyboard turns
quotes into curly ones).
"""

from collections.abc import Collection, Mapping, Sequence


class ArgumentError(Exception):
    """The user typed something we cannot use; the message is shown to the user as it is."""


def parse_arguments(text: str | None, allowed: Collection[str]) -> dict[str, str]:
    """`top=10 guilds=Some Guild,none` -> {"top": "10", "guilds": "Some Guild,none"}."""
    options: dict[str, str] = {}
    current: str | None = None
    for token in (text or "").split():
        if "=" not in token:
            if current is None:
                raise ArgumentError(f"Unexpected '{token}'. Write options as name=value.")
            options[current] += f" {token}"
            continue
        key, _, value = token.partition("=")
        key = key.casefold()
        if key not in allowed:
            raise ArgumentError(f"Unknown option '{key}'. Options: {', '.join(sorted(allowed))}.")
        if key in options:
            raise ArgumentError(f"The option '{key}' is given twice.")
        options[key] = value
        current = key
    for key, value in options.items():
        if not value:
            raise ArgumentError(f"The option '{key}' has no value.")
    return options


def int_option(
    options: Mapping[str, str], name: str, *, default: int, minimum: int, maximum: int
) -> int:
    if name not in options:
        return default
    try:
        number = int(options[name])
    except ValueError:
        number = minimum - 1  # not a number: reported below like a number out of range
    if not minimum <= number <= maximum:
        raise ArgumentError(f"'{name}' must be a whole number from {minimum} to {maximum}.")
    return number


def choice_option[T: str](
    options: Mapping[str, str], name: str, *, choices: Sequence[T], default: T
) -> T:
    if name not in options:
        return default
    wanted = options[name].casefold()
    for choice in choices:
        if choice.casefold() == wanted:
            return choice
    raise ArgumentError(f"'{name}' must be one of: {', '.join(choices)}.")


def text_option(options: Mapping[str, str], name: str, *, max_length: int) -> str | None:
    value = options.get(name)
    if value is not None and len(value) > max_length:
        raise ArgumentError(f"'{name}' is too long (at most {max_length} characters).")
    return value
