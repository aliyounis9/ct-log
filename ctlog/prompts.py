"""Questions asked at the prompt. Every question has a default (press Enter to take
it), and a wrong answer is asked again with a short reason."""

from ctlog.faults import NetworkConditions


def ask(question: str, default: str) -> str:
    """The answer, or the default if the answer is empty. Ctrl-D counts as empty."""
    try:
        answer = input(f"{question} [{default}]: ").strip()
    except EOFError:
        print()
        return default
    return answer or default


def ask_int(question: str, default: int, low: int, high: int) -> int:
    while True:
        answer = ask(question, str(default))
        try:
            value = int(answer)
        except ValueError:
            print("  please type a whole number")
            continue
        if low <= value <= high:
            return value
        print(f"  please type a number from {low} to {high}")


def ask_probability(question: str, default: float) -> float:
    while True:
        answer = ask(question, str(default))
        try:
            value = float(answer)
        except ValueError:
            print("  please type a number like 0.3")
            continue
        if 0 <= value <= 1:
            return value
        print("  please type a number from 0 to 1")


def ask_latency(question: str, default: tuple[int, int]) -> tuple[int, int]:
    """Two whole numbers, min and max, e.g. "10 500"."""
    while True:
        answer = ask(question, f"{default[0]} {default[1]}")
        parts = answer.split()
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            print("  please type two whole numbers, min and max, like: 10 500")
            continue
        low, high = int(parts[0]), int(parts[1])
        if low <= high:
            return low, high
        print("  min can't be bigger than max")


def ask_yes_no(question: str, default: bool) -> bool:
    while True:
        answer = ask(question, "y" if default else "n").lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  please type y or n")


def ask_conditions(default: NetworkConditions) -> NetworkConditions:
    """The three network questions, with default's values as the defaults."""
    drop = ask_probability("chance a message is dropped (0-1)", default.drop_probability)
    duplicate = ask_probability(
        "chance a message is duplicated (0-1)", default.duplicate_probability
    )
    latency = ask_latency("delay per message in ms, min max", default.latency_ms)
    return NetworkConditions(
        drop_probability=drop, duplicate_probability=duplicate, latency_ms=latency
    )
