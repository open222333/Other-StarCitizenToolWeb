"""備份檔加密（雲端備份可選）：AES-256-GCM，金鑰由密碼經 scrypt 推導。

檔案格式：MAGIC（8 bytes）＋ salt（16）＋ nonce（12）＋ 密文（含 16 bytes 驗證碼）。內容是原本的 .json.gz。
用的是 requirements.txt 已有的 cryptography（不加新依賴）。密碼遺失＝備份無法還原。
"""
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b'SCTBENC1'
SUFFIX = '.enc'
PASSWORD_MIN = 8
PASSWORD_MAX = 200
#: scrypt 參數（約 32 MB 記憶體、零點幾秒）：一天跑一次、還原時跑一次，不怕慢
_N, _R, _P = 2 ** 15, 8, 1


class CryptoError(ValueError):
    """密碼錯誤或檔案損毀；訊息可以直接給使用者看。"""


def _key(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=_N, r=_R, p=_P).derive(password.encode('utf-8'))


def is_encrypted(raw: bytes) -> bool:
    return bool(raw) and raw[:len(MAGIC)] == MAGIC


def encrypt(data: bytes, password: str) -> bytes:
    salt, nonce = os.urandom(16), os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(password, salt)).encrypt(nonce, data, MAGIC)


def decrypt(raw: bytes, password: str) -> bytes:
    if not is_encrypted(raw):
        raise CryptoError('不是加密的備份檔')
    if not password:
        raise CryptoError('這是加密的備份檔，請輸入備份密碼')
    head = len(MAGIC)
    salt, nonce, body = raw[head:head + 16], raw[head + 16:head + 28], raw[head + 28:]
    try:
        return AESGCM(_key(password, salt)).decrypt(nonce, body, MAGIC)
    except InvalidTag:
        raise CryptoError('備份密碼不對，或檔案損毀')
