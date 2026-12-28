from __future__ import annotations

import pytest
from enclosure_v4 import results


@pytest.fixture(scope="session", autouse=True)
def _own_results_folder(tmp_path_factory: pytest.TempPathFactory):
    """Tests must compute their own results, not read ones saved by the app."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(results, "CACHE_DIR", tmp_path_factory.mktemp("results"))
        yield
