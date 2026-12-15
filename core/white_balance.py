def kelvin_to_gains(ct_curve, kelvin):
    points = [ct_curve[i : i + 3] for i in range(0, len(ct_curve), 3)]
    if kelvin <= points[0][0]:
        r, b = points[0][1], points[0][2]
    elif kelvin >= points[-1][0]:
        r, b = points[-1][1], points[-1][2]
    else:
        for (k0, r0, b0), (k1, r1, b1) in zip(points, points[1:]):
            if k0 <= kelvin <= k1:
                t = (kelvin - k0) / (k1 - k0)
                r = r0 + (r1 - r0) * t
                b = b0 + (b1 - b0) * t
                break
    return (round(1 / r, 3), round(1 / b, 3))
