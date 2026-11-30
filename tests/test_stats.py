import pytest

from eval.stats import cluster_bootstrap, mcnemar_exact, paired_counts, proportion, wilson


def test_wilson_known_values():
    lo, hi = wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4) and hi == pytest.approx(0.7634, abs=1e-4)
    lo, hi = wilson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-4)
    assert wilson(10, 10)[1] == 1.0
    assert wilson(0, 0) is None


def test_wilson_rejects_bad_counts():
    with pytest.raises(ValueError):
        wilson(11, 10)


def test_proportion_empty_is_none_not_zero():
    assert proportion(0, 0) == {"k": 0, "n": 0, "rate": None, "wilson_lo": None, "wilson_hi": None}


@pytest.mark.parametrize("a,b,p", [(0, 5, 0.0625), (5, 0, 0.0625), (1, 1, 1.0), (0, 0, 1.0), (2, 8, 0.109375)])
def test_mcnemar_exact(a, b, p):
    assert mcnemar_exact(a, b) == pytest.approx(p)


def test_paired_counts_uses_only_shared_keys():
    a = {("s1", 0): True, ("s2", 0): True, ("s3", 0): False, ("only_a", 0): True}
    b = {("s1", 0): False, ("s2", 0): True, ("s3", 0): False}
    c = paired_counts(a, b)
    assert (c["n_pairs"], c["a_only"], c["b_only"], c["both"], c["neither"]) == (3, 1, 0, 1, 1)


def test_cluster_bootstrap():
    rate = lambda rs: sum(rs) / len(rs) if rs else None
    assert cluster_bootstrap({"a": [1, 1], "b": [1]}, rate, n_boot=200) == (1.0, 1.0)
    clusters = {f"s{i}": [i % 2] * 5 for i in range(20)}
    ci1 = cluster_bootstrap(clusters, rate, n_boot=500, seed=1)
    assert ci1 == cluster_bootstrap(clusters, rate, n_boot=500, seed=1)
    assert ci1[0] < 0.5 < ci1[1]
    assert cluster_bootstrap({}, rate) is None


def test_cluster_bootstrap_is_wider_than_naive_for_correlated_runs():
    """5 identical runs per scenario: clustering should not treat them as independent."""
    rate = lambda rs: sum(rs) / len(rs)
    clustered = {f"s{i}": [i % 2] * 5 for i in range(20)}
    independent = {f"t{j}": [j % 2] for j in range(100)}
    lo_c, hi_c = cluster_bootstrap(clustered, rate, n_boot=2000, seed=0)
    lo_i, hi_i = cluster_bootstrap(independent, rate, n_boot=2000, seed=0)
    assert (hi_c - lo_c) > (hi_i - lo_i)
