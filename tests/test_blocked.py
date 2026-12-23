"""Block processing: clusters of z-scores found block by block = found on the whole signal.
(On real recordings: tests in the private repository.)"""

import numpy as np
import pytest

from hfo_detect.detectors import _clusters, find_clusters


@pytest.mark.parametrize("seed", range(20))
def test_find_clusters_independent_of_block_size(seed):
    rng = np.random.default_rng(seed)
    z = rng.normal(size=500) + np.repeat(rng.normal(size=50), 10)
    epochs = [(0, 170), (170, 340), (340, 500)]
    ref = []
    for es, ee in epochs:
        on, off = _clusters(z[es:ee] >= 0.5)
        ref += [(es + a, es + b, z[es + a:es + b + 1].max()) for a, b in zip(on, off)]
    for chunk in (1, 2, 3, 7, 64, 500):
        on, off, pk = find_clusters(lambda s, e: z[s:e], epochs, 0.5, chunk)
        assert list(zip(on, off, pk)) == ref
