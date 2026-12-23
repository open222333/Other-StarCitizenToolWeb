"""「有 Redis 用 Redis，連不上就退回行程內字典」的小型鍵值存放（AA7）。

AI 問答的冷卻／次數（src/ai/router.py）、網路搜尋的快取／月用量（src/ai/websearch.py）原本各寫一份 Redis／記憶體兩條路。
記憶體備援只在這個行程有效（多個 worker 不共用），Redis 恢復後自動改用 Redis。
"""
import time

import src.redis_client as redis_client


class KvStore:
    #: Redis 可不可以用的檢查結果留幾秒（每次讀寫都先 ping 一次＝多一趟來回）
    CHECK_SECONDS = 5.0

    def __init__(self) -> None:
        #: Redis 不能用時的備援 {key: (到期 time.time(), value)}；測試可以直接清
        self.memory: dict = {}
        self._checked_at = 0.0
        self._client = None

    def redis(self):
        now = time.monotonic()
        if now - self._checked_at < self.CHECK_SECONDS:
            return self._client
        try:
            r = redis_client.get_redis()
            r.ping()
            self._client = r
        except Exception:
            self._client = None
        self._checked_at = now
        return self._client

    def _do(self, on_redis, on_memory):
        """有 Redis 用 Redis；Redis 中途斷線（檢查結果還沒過期）就改用記憶體，並馬上重新檢查。"""
        r = self.redis()
        if r is not None:
            try:
                return on_redis(r)
            except Exception:
                self._client, self._checked_at = None, 0.0
        return on_memory()

    def set(self, name, value, ttl) -> None:
        def mem():
            self.memory[name] = (time.time() + ttl, value)
        self._do(lambda r: r.set(name, value, ex=max(1, int(ttl))), mem)

    def get(self, name):
        def mem():
            hit = self.memory.get(name)
            if hit and hit[0] > time.time():
                return hit[1]
            self.memory.pop(name, None)
            return None
        return self._do(lambda r: r.get(name), mem)

    def ttl(self, name) -> int:
        def mem():
            hit = self.memory.get(name)
            return max(0, int(hit[0] - time.time())) if hit else 0
        return self._do(lambda r: max(0, int(r.ttl(name) or 0)), mem)

    def incr(self, name, ttl) -> int:
        """加 1 並（重新）設定存活秒數，回傳新的值。"""
        def red(r):
            n = r.incr(name)
            r.expire(name, int(ttl))
            return int(n)

        def mem():
            exp, val = self.memory.get(name, (time.time() + ttl, 0))
            if exp <= time.time():
                exp, val = time.time() + ttl, 0
            self.memory[name] = (exp, int(val) + 1)
            return int(val) + 1
        return self._do(red, mem)

    def count(self, name) -> int:
        v = self.get(name)
        try:
            return int(v or 0)
        except (TypeError, ValueError):
            return 0
