from whaxon.adapters.msf import _record_pivot


def test_pivot_store_failure_is_explicit():
    class Broken:
        def _conn(self):
            raise OSError('audit store unavailable')
    assert 'audit store unavailable' in _record_pivot(Broken(), 'job-1', '1', 'exploit/test')
