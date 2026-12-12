import pytest
from ctlog.faults import NetworkConditions
from ctlog.prompts import ask_conditions, ask_int, ask_latency, ask_probability, ask_yes_no


# pretend the user types these answers, one per question
def typed(monkeypatch, *answers):
    answers = iter(answers)
    monkeypatch.setattr("builtins.input", lambda question: next(answers))


def test_enter_gives_the_default(monkeypatch):
    typed(monkeypatch, "")
    assert ask_int("nodes", 5, 2, 13) == 5


def test_ctrl_d_gives_the_default(monkeypatch):
    def ctrl_d(question):
        raise EOFError

    monkeypatch.setattr("builtins.input", ctrl_d)
    assert ask_yes_no("record?", False) is False


def test_wrong_numbers_are_asked_again(monkeypatch, capsys):
    typed(monkeypatch, "abc", "20", "1", "7")
    assert ask_int("nodes", 5, 2, 13) == 7
    out = capsys.readouterr().out
    assert "please type a whole number" in out
    assert out.count("please type a number from 2 to 13") == 2


@pytest.mark.parametrize("wrong", ["1.5", "-0.1", "lots"])
def test_probability_must_be_between_0_and_1(monkeypatch, wrong):
    typed(monkeypatch, wrong, "0.25")
    assert ask_probability("drop", 0.9) == 0.25


@pytest.mark.parametrize("wrong", ["500 10", "10", "a b", "10 20 30"])
def test_latency_needs_min_then_max(monkeypatch, wrong):
    typed(monkeypatch, wrong, "10 200")
    assert ask_latency("latency", (10, 500)) == (10, 200)


def test_yes_no(monkeypatch):
    typed(monkeypatch, "maybe", "YES")
    assert ask_yes_no("record?", False) is True


def test_conditions_from_three_answers(monkeypatch):
    typed(monkeypatch, "0.2", "", "1 100")
    assert ask_conditions(NetworkConditions(0.9, (10, 500), 0.8)) == NetworkConditions(
        drop_probability=0.2, duplicate_probability=0.8, latency_ms=(1, 100)
    )
