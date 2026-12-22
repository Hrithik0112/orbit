import pytest
from orbit.experiments.statistics import fisher_two_sided, wilson


def test_fisher_tiny_known_table_and_symmetry():
    assert fisher_two_sided(5, 5, 0, 5) == pytest.approx(2 / 252)
    assert fisher_two_sided(0, 5, 5, 5) == pytest.approx(2 / 252)
    assert fisher_two_sided(2, 4, 2, 4) == 1
    assert fisher_two_sided(0, 100, 0, 100) == 1


def test_wilson_bounds_are_finite_for_zero_and_full_conversion():
    assert wilson(0, 30)[0] == 0
    assert wilson(30, 30)[1] == 1
