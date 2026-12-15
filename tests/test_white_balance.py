from core.white_balance import kelvin_to_gains

SMALL_CURVE = [2000, 0.5, 0.25, 4000, 0.25, 0.5]

THREE_POINT_CURVE = [2000, 0.5, 0.5, 4000, 0.4, 0.25, 8000, 0.2, 0.125]

IMX477_CURVE = [
    2360.0, 0.6009, 0.3093,
    2848.0, 0.5071, 0.4,
    2903.0, 0.4905, 0.4392,
    3628.0, 0.4261, 0.5564,
    3643.0, 0.4228, 0.5623,
    4660.0, 0.3529, 0.68,
    5579.0, 0.3227, 0.7,
    6125.0, 0.3129, 0.71,
    6671.0, 0.3065, 0.72,
    7217.0, 0.3014, 0.73,
    7763.0, 0.295, 0.74,
    9505.0, 0.2524, 0.7856,
]


def test_interpolates_between_two_points():
    assert kelvin_to_gains(SMALL_CURVE, 3000) == (2.667, 2.667)


def test_exact_first_point():
    assert kelvin_to_gains(SMALL_CURVE, 2000) == (2.0, 4.0)


def test_exact_last_point():
    assert kelvin_to_gains(SMALL_CURVE, 4000) == (4.0, 2.0)


def test_below_curve_uses_first_point():
    assert kelvin_to_gains(SMALL_CURVE, 1000) == (2.0, 4.0)


def test_above_curve_uses_last_point():
    assert kelvin_to_gains(SMALL_CURVE, 9000) == (4.0, 2.0)


def test_uses_first_segment_of_three_point_curve():
    assert kelvin_to_gains(THREE_POINT_CURVE, 3000) == (
        round(1 / 0.45, 3),
        round(1 / 0.375, 3),
    )


def test_uses_second_segment_of_three_point_curve():
    assert kelvin_to_gains(THREE_POINT_CURVE, 6000) == (
        round(1 / 0.3, 3),
        round(1 / 0.1875, 3),
    )


def test_exact_middle_point_of_three_point_curve():
    assert kelvin_to_gains(THREE_POINT_CURVE, 4000) == (2.5, 4.0)


def test_exact_point_on_imx477_curve():
    assert kelvin_to_gains(IMX477_CURVE, 5579) == (
        round(1 / 0.3227, 3),
        round(1 / 0.7, 3),
    )


def test_interpolates_on_imx477_curve():
    r = 0.3227 + (0.3129 - 0.3227) * (5800 - 5579) / (6125 - 5579)
    b = 0.7 + (0.71 - 0.7) * (5800 - 5579) / (6125 - 5579)
    assert kelvin_to_gains(IMX477_CURVE, 5800) == (round(1 / r, 3), round(1 / b, 3))


def test_imx477_below_and_above_curve():
    assert kelvin_to_gains(IMX477_CURVE, 1000) == (
        round(1 / 0.6009, 3),
        round(1 / 0.3093, 3),
    )
    assert kelvin_to_gains(IMX477_CURVE, 12000) == (
        round(1 / 0.2524, 3),
        round(1 / 0.7856, 3),
    )


def test_returns_tuple_of_floats():
    gains = kelvin_to_gains(SMALL_CURVE, 3000)
    assert isinstance(gains, tuple)
    assert len(gains) == 2
    assert all(isinstance(g, float) for g in gains)


def test_gains_have_three_decimals():
    for gain in kelvin_to_gains(IMX477_CURVE, 5800):
        assert gain == round(gain, 3)
