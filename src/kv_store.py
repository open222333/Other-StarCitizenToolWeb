"""「有 Redis 用 Redis，連不上就退回行程內字典」的小型鍵值存放（AA7）。

AI 問答的冷卻／次數（src/ai/router.py）、網路搜尋的快取／月用量（src/ai/websearch.py）原本各寫一份 Redis／記憶體兩條路。
記憶體備援只在這個行程有效（多個 worker 不共用），Redis 恢復後自動改用 Redis。
"""
import time

import src.redis_client as redis_client


class KvStore:
    def __init__(self) -> None:
        #: Redis 不能用時的備援 {key: (到期 time.time(), value)}；測試可以直接清
        self.memory: dict = {}

    @staticmethod
    def redis():
        try:
            r = redis_client.get_redis()
            r.ping()
            return r
        except Exception:
            return None

    def set(self, name, value, ttl) -> None:
        r = self.redis()
        if r is not None:
            r.set(name, value, ex=max(1, int(ttl)))
        else:
            self.memory[name] = (time.time() + ttl, value)

    def get(self, name):
        r = self.redis()
        if r is not None:
            return r.get(name)
        hit = self.memory.get(name)
        if hit and hit[0] > time.time():
            return hit[1]
        self.memory.pop(name, None)
        return None

    def ttl(self, name) -> int:
        r = self.redis()
        if r is not None:
            return max(0, int(r.ttl(name) or 0))
        hit = self.memory.get(name)
        return max(0, int(hit[0] - time.time())) if hit else 0

    def incr(self, name, ttl) -> int:
        """加 1 並（重新）設定存活秒數，回傳新的值。"""
        r = self.redis()
        if r is not None:
            n = r.incr(name)
            r.expire(name, int(ttl))
            return int(n)
        exp, val = self.memory.get(name, (time.time() + ttl, 0))
        if exp <= time.time():
            exp, val = time.time() + ttl, 0
        self.memory[name] = (exp, int(val) + 1)
        return int(val) + 1

    def count(self, name) -> int:
        v = self.get(name)
        try:
            return int(v or 0)
        except (TypeError, ValueError):
            return 0
