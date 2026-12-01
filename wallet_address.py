import base64
import binascii
import hashlib
import re

BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
CURRENCY_NETWORKS = {
    "BTC": ("BITCOIN",), "ETH": ("ERC20",), "USDT": ("TRC20", "ERC20", "BEP20"),
    "XRP": ("XRP",), "DOGE": ("DOGE",), "ADA": ("CARDANO",), "LTC": ("LITECOIN",),
    "BNB": ("BEP20",), "TRX": ("TRC20",), "TON": ("TON",), "SOL": ("SOLANA",),
}


def _decode_base58(address, alphabet=BASE58):
    if not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{1,44}", address):
        return b""
    value = 0
    for char in address:
        value = value * 58 + alphabet.index(char)
    zeros = len(address) - len(address.lstrip(alphabet[0]))
    return bytes(zeros) + value.to_bytes((value.bit_length() + 7) // 8, "big")


def _base58check(address, prefixes, alphabet=BASE58):
    decoded = _decode_base58(address, alphabet)
    if len(decoded) != 25 or decoded[0] not in prefixes:
        return False
    return hashlib.sha256(hashlib.sha256(decoded[:21]).digest()).digest()[:4] == decoded[21:]


def _segwit(address, hrp="bc"):
    if address != address.lower() and address != address.upper():
        return False
    address = address.lower()
    offset = len(hrp) + 1
    if not address.startswith(hrp + "1") or not 14 <= len(address) <= 90:
        return False
    if any(char not in BECH32 for char in address[offset:]):
        return False
    values = [BECH32.index(char) for char in address[offset:]]
    version = values[0]
    if version > 16:
        return False
    checksum = 1
    for value in [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp] + values:
        top = checksum >> 25
        checksum = ((checksum & 0x1FFFFFF) << 5) ^ value
        for bit, generator in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            if (top >> bit) & 1:
                checksum ^= generator
    if checksum != (1 if version == 0 else 0x2BC830A3):
        return False
    program = values[1:-6]
    length, padding = divmod(len(program) * 5, 8)
    if not 2 <= length <= 40 or padding >= 5 or program[-1] & ((1 << padding) - 1):
        return False
    return version != 0 or length in (20, 32)


def _ton(address):
    if re.fullmatch(r"(?:0|-1):[0-9a-fA-F]{64}", address):
        return True
    if not re.fullmatch(r"(?:[A-Za-z0-9_-]{48}|[A-Za-z0-9+/]{48})", address):
        return False
    decoded = base64.urlsafe_b64decode(address)
    return (
        decoded[0] in (0x11, 0x51)
        and decoded[1] in (0, 255)
        and binascii.crc_hqx(decoded[:34], 0).to_bytes(2, "big") == decoded[34:]
    )


def valid_wallet_address(address: str, network: str) -> bool:
    network = network.upper()
    if network in ("ERC20", "BEP20"):
        return re.fullmatch(r"0x[0-9a-fA-F]{40}", address) is not None
    if network == "TRC20":
        return len(address) == 34 and _base58check(address, (0x41,))
    if network == "BITCOIN":
        return _base58check(address, (0x00, 0x05)) or _segwit(address)
    if network == "LITECOIN":
        return _base58check(address, (0x30, 0x32, 0x05)) or _segwit(address, "ltc")
    if network == "DOGE":
        return _base58check(address, (0x1E, 0x16))
    if network == "XRP":
        return _base58check(address, (0,), "rpshnaf39wBUDNEGHJKLM4PQRST7VWXYZ2bcdeCg65jkm8oFqi1tuvAxyz")
    if network == "CARDANO":
        return re.fullmatch(r"addr1[" + BECH32 + r"]{58,110}", address) is not None
    if network == "TON":
        return _ton(address)
    if network == "SOLANA":
        return len(_decode_base58(address)) == 32
    return False


def valid_currency_address(address: str, currency: str) -> bool:
    return any(valid_wallet_address(address, network) for network in CURRENCY_NETWORKS.get(currency, ()))
