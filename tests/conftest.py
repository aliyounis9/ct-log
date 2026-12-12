import pytest


# lets you pick the seed of the chaos test: python -m pytest --seed 7
def pytest_addoption(parser):
    parser.addoption("--seed", type=int, default=0, help="seed for the chaos test")


@pytest.fixture(scope="session")
def seed(request):
    return request.config.getoption("--seed")
