from whaxon.adapters.msf import _record_pivot


def test_pivot_store_failure_is_explicit():
    class Broken:
        def _conn(self):
            raise OSError('audit store unavailable')
    assert 'audit store unavailable' in _record_pivot(Broken(), 'job-1', '1', 'exploit/test')



def test_pivot_store_success_is_durable(tmp_path):
    import sqlite3

    from whaxon.core import pivot

    class Store:
        def __init__(self):
            self.conn = sqlite3.connect(tmp_path / 'store.db')
        def _conn(self):
            return self.conn

    store = Store()
    assert _record_pivot(store, 'job-1', '1', 'exploit/test') == ''
    rows = pivot.list_edges(sqlite3.connect(tmp_path / 'store.db'))
    assert rows[0]['parent'] == {'kind': 'exploit', 'id': 'job-1'}
    assert rows[0]['child'] == {'kind': 'session', 'id': '1'}
