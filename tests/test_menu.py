from ctlog import menu


# pretend the user types these answers, one per question
def typed(monkeypatch, *answers):
    answers = iter(answers)
    monkeypatch.setattr("builtins.input", lambda question: next(answers))


# swap the real menu items for ones that only note they were chosen
def fake_items(monkeypatch):
    chosen = []
    for key in menu.CHOICES:
        monkeypatch.setitem(menu.CHOICES, key, lambda key=key: chosen.append(key))
    return chosen


def test_q_quits(monkeypatch):
    chosen = fake_items(monkeypatch)
    typed(monkeypatch, "q")
    menu.menu()
    assert chosen == []


def test_each_number_runs_its_item_and_the_menu_comes_back(monkeypatch):
    chosen = fake_items(monkeypatch)
    typed(monkeypatch, "1", "2", "3", "4", "q")
    menu.menu()
    assert chosen == ["1", "2", "3", "4"]


def test_wrong_choice_is_asked_again(monkeypatch, capsys):
    chosen = fake_items(monkeypatch)
    typed(monkeypatch, "", "7", "2", "q")
    menu.menu()
    assert chosen == ["2"]
    assert capsys.readouterr().out.count("please type 1, 2, 3, 4 or q") == 2


def test_ctrl_c_stops_the_item_not_the_menu(monkeypatch):
    def interrupted():
        raise KeyboardInterrupt

    chosen = fake_items(monkeypatch)
    monkeypatch.setitem(menu.CHOICES, "1", interrupted)
    typed(monkeypatch, "1", "2", "q")
    menu.menu()
    assert chosen == ["2"]


def test_ctrl_d_quits(monkeypatch):
    def ctrl_d(question):
        raise EOFError

    chosen = fake_items(monkeypatch)
    monkeypatch.setattr("builtins.input", ctrl_d)
    menu.menu()
    assert chosen == []
