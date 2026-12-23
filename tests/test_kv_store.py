"""src/kv_store.py：Redis 檢查結果留幾秒、中途斷線改用記憶體。"""
from src import kv_store


class _Redis:
    def __init__(self):
        self.pings = 0
        self.data = {}
        self.down = False

    def ping(self):
        self.pings += 1

    def get(self, k):
        if self.down:
            raise ConnectionError('down')
        return self.data.get(k)

    def set(self, k, v, ex=None):
        if self.down:
            raise ConnectionError('down')
        self.data[k] = v


def test_ping_cached_and_fallback(monkeypatch):
    fake = _Redis()
    monkeypatch.setattr(kv_store.redis_client, 'get_redis', lambda: fake)
    st = kv_store.KvStore()
    st.set('a', '1', 60)
    assert st.get('a') == '1' and fake.pings == 1, '5 秒內不重複 ping'
    fake.down = True
    st.set('b', '2', 60)                      # 斷線：改寫記憶體
    assert st.memory['b'][1] == '2'
    fake.down = False
    assert st.get('a') == '1', '重新檢查後回到 Redis'
