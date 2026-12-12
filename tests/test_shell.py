from ctlog.live.shell import Shell


class FakeCluster:
    """Stands in for the running processes: three nodes, and it notes every
    request sent to the network process."""

    def __init__(self) -> None:
        self.ports = {"a": 9001, "b": 9002, "c": 9003}
        self.network_requests = []

    def ask_network(self, request: dict) -> dict | None:
        self.network_requests.append(request)
        return None


def run(command: str) -> tuple[FakeCluster, Shell]:
    cluster = FakeCluster()
    shell = Shell(cluster, record=False)
    shell.onecmd(command)
    return cluster, shell


def test_help_for_a_command_has_no_indentation(capsys):
    run("help submit")
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "submit NODE DOMAIN ISSUER [NODE DOMAIN ISSUER ...]"
    assert all(not line.startswith("        ") for line in lines)


def test_unknown_command_says_how_to_see_the_commands(capsys):
    run("sumbit a x.com CA")
    assert capsys.readouterr().out == "unknown command: sumbit (help lists the commands)\n"


def test_unknown_node_is_named(capsys):
    run("submit a x.com CA z y.com CA")
    assert capsys.readouterr().out == "z is not a node; the nodes are a b c\n"


def test_conditions_out_of_range_are_not_sent(capsys):
    cluster, _ = run("conditions 1.5 0 10 200")
    assert "must be from 0 to 1" in capsys.readouterr().out
    cluster, _ = run("conditions 0.1 0 200 10")
    assert "0 <= MIN_MS <= MAX_MS" in capsys.readouterr().out
    assert cluster.network_requests == []


def test_conditions_needs_four_numbers(capsys):
    cluster, _ = run("conditions 0.1 0 10")
    assert capsys.readouterr().out.startswith("usage: conditions DROP DUPLICATE MIN_MS MAX_MS")
    assert cluster.network_requests == []
