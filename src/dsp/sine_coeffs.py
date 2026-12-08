# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 libre-tr8s authors <https://github.com/marekstodolny/libre-tr8s>
"""Least-squares odd polynomial fit of sin on [-pi/2, pi/2] (stdlib only)."""
import math


def derive(n=4001):
    """Return (a0, a1, a2, a3) with sin(x) ~ x*(a0 + a1 x^2 + a2 x^4 + a3 x^6)."""
    xs = [(-math.pi / 2) + math.pi * i / (n - 1) for i in range(n)]
    A = [[0.0] * 4 for _ in range(4)]
    b = [0.0] * 4
    for x in xs:
        u = x * x
        phi = [x, x * u, x * u * u, x * u * u * u]
        s = math.sin(x)
        for i in range(4):
            b[i] += phi[i] * s
            for j in range(4):
                A[i][j] += phi[i] * phi[j]
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(4):
        pr = max(range(c, 4), key=lambda r: abs(M[r][c]))
        M[c], M[pr] = M[pr], M[c]
        pv = M[c][c]
        for j in range(c, 5):
            M[c][j] /= pv
        for r in range(4):
            if r != c:
                f = M[r][c]
                for j in range(c, 5):
                    M[r][j] -= f * M[c][j]
    return tuple(M[i][4] for i in range(4))


if __name__ == "__main__":
    print(derive())
