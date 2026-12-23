"""檢查要寫檔的資料夾（軟體下載、艦船圖片）是不是真的寫得進去。

背景：docker compose 掛 ./data/xxx 時，主機上資料夾不存在會由 docker 以 root 建立，容器裡的 appuser（uid 1001）
就寫不進去——上傳／下載圖片要到真的寫的時候才失敗。已經發生兩次，所以：
- 啟動時（app/__init__.py）檢查一次，寫不進去記 error log；
- 後台：軟體下載面板、資料同步排程的「艦船圖片」直接顯示原因與修法。
檢查方式是真的建一個暫存檔再刪掉（只看權限位元不準：ACL、唯讀掛載、uid 對不上都看不出來）。
"""
import logging
import os
import tempfile
import time
from pathlib import Path

log = logging.getLogger(__name__)

#: 容器裡跑 API／worker 的使用者（docker/Dockerfile 的 useradd -u 1001）
APP_UID = 1001


def _dirs() -> dict:
    from src import ship_images
    from src.models import software
    return {'software': ('軟體下載', software.base_dir()), 'ship_images': ('艦船圖片', ship_images.base_dir())}


#: 檢查結果留多久（秒）。排程頁同步中每 3 秒輪詢一次 /item/sync-jobs，不用每次都真的寫一個檔
CACHE_SECONDS = 60
_cache: dict = {}


def check(path: Path) -> str:
    """寫得進去回空字串，不然回原因（給後台看）。資料夾不存在會先試著建立。結果快取 CACHE_SECONDS 秒。"""
    key = str(path)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    err = _check(Path(path))
    _cache[key] = (time.monotonic(), err)
    return err


def _check(path: Path) -> str:
    try:
        path.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix='.write-test-', dir=path)
        os.close(fd)
        os.unlink(tmp)
        return ''
    except OSError as exc:
        owner = ''
        try:
            st = path.stat()
            owner = f'（目前擁有者 uid {st.st_uid}，程式以 uid {os.getuid()} 執行）'
        except OSError:
            pass
        return (f'資料夾 {path} 無法寫入{owner}：{exc.strerror or exc}。'
                f'主機上執行 sudo chown -R {APP_UID}:{APP_UID} data/{path.name}')


def problems() -> dict:
    """{key: {'label', 'path', 'error'}}，只列寫不進去的。"""
    out = {}
    for key, (label, path) in _dirs().items():
        err = check(path)
        if err:
            out[key] = {'label': label, 'path': str(path), 'error': err}
    return out


def log_startup() -> None:
    """啟動時檢查一次；有問題只記 log，不擋啟動（其他功能照常）。"""
    try:
        for key, p in problems().items():
            log.error('storage_check: %s %s', p['label'], p['error'])
    except Exception:  # noqa: BLE001 — 檢查本身出錯不能讓 app 起不來
        log.exception('storage_check: 檢查失敗')
