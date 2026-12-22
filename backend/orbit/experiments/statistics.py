"""Two-sided Fisher exact test and a Newcombe interval for B minus A."""

from math import comb, sqrt

from orbit.experiments.contracts import ArmMetrics, Comparison


def fisher_two_sided(a: int, n_a: int, b: int, n_b: int) -> float:
    successes = a + b
    size = n_a + n_b
    lower = max(0, successes - n_b)
    upper = min(n_a, successes)

    def weight(x: int) -> int:
        return comb(n_a, x) * comb(n_b, successes - x)

    observed = weight(a)
    extreme = sum(count for x in range(lower, upper + 1) if (count := weight(x)) <= observed)
    return extreme / comb(size, successes)


def wilson(successes: int, size: int) -> tuple[float, float]:
    z = 1.959963984540054
    p = successes / size
    scale = 1 + z * z / size
    center = (p + z * z / (2 * size)) / scale
    half = z * sqrt(p * (1 - p) / size + z * z / (4 * size * size)) / scale
    return (
        0.0 if successes == 0 else max(0.0, center - half),
        1.0 if successes == size else min(1.0, center + half),
    )


def compare(
    a: ArmMetrics,
    b: ArmMetrics,
    *,
    closed: bool,
    minimum: int,
    exploratory: bool,
) -> Comparison:
    if exploratory:
        return Comparison(
            status="EXPLORATORY", explanation="Filtered results are descriptive only."
        )
    if not closed:
        return Comparison(
            status="COLLECTING", explanation="The fixed attribution window is not finalized."
        )
    if min(a.assigned, b.assigned) < minimum:
        return Comparison(
            status="INSUFFICIENT_SAMPLE",
            explanation=f"At least {minimum} assigned contacts per arm are required.",
        )
    pa = a.converted / a.assigned
    pb = b.converted / b.assigned
    lo_a, hi_a = wilson(a.converted, a.assigned)
    lo_b, hi_b = wilson(b.converted, b.assigned)
    difference = pb - pa
    interval = (
        max(-1.0, difference - sqrt((pb - lo_b) ** 2 + (hi_a - pa) ** 2)),
        min(1.0, difference + sqrt((hi_b - pb) ** 2 + (pa - lo_a) ** 2)),
    )
    p_value = fisher_two_sided(a.converted, a.assigned, b.converted, b.assigned)
    convincing = p_value < 0.05 and (interval[0] > 0 or interval[1] < 0)
    return Comparison(
        status="WINNER" if convincing else "INCONCLUSIVE",
        explanation=(
            "The fixed-horizon result meets the predeclared evidence threshold."
            if convincing
            else "The fixed-horizon result did not meet the evidence threshold."
        ),
        difference_b_minus_a=difference,
        confidence_interval=interval,
        p_value=p_value,
        winner=("B" if difference > 0 else "A") if convincing else None,
    )
