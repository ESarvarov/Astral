"""Shared account settings for Telegram and Mini App."""
from swap_test_adapter import ROUTE, TestSwapAdapter
from wallet_address import valid_wallet_address


def init_preferences(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS favorite_addresses (
            id INTEGER PRIMARY KEY,
            owner INTEGER NOT NULL,
            asset TEXT NOT NULL,
            network TEXT NOT NULL,
            address TEXT NOT NULL,
            UNIQUE(owner, asset, network, address)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS notification_preferences (
            owner INTEGER PRIMARY KEY,
            sound INTEGER NOT NULL CHECK(sound IN (0, 1))
        )
    """)


def favorite_addresses(conn, owner, asset=None, network=None):
    rows = conn.execute(
        """SELECT id, asset, network, address FROM favorite_addresses
           WHERE owner = ? AND (? IS NULL OR asset = ?) AND (? IS NULL OR network = ?)
           ORDER BY id DESC""",
        (owner, asset, asset, network, network),
    )
    return [dict(zip(("id", "asset", "network", "address"), row)) for row in rows]


def save_favorite(conn, owner, asset, network, address):
    if (asset, network) == (ROUTE.target, ROUTE.target_network):
        valid = TestSwapAdapter().valid_address(ROUTE, address)
    else:
        valid = valid_wallet_address(address, network)
    if not valid:
        raise ValueError("Адрес не соответствует выбранной сети.")
    conn.execute(
        "INSERT OR IGNORE INTO favorite_addresses(owner, asset, network, address) VALUES (?, ?, ?, ?)",
        (owner, asset, network, address),
    )


def delete_favorite(conn, owner, favorite_id):
    return conn.execute(
        "DELETE FROM favorite_addresses WHERE owner = ? AND id = ?", (owner, favorite_id),
    ).rowcount > 0


def notification_sound(conn, owner):
    row = conn.execute("SELECT sound FROM notification_preferences WHERE owner = ?", (owner,)).fetchone()
    return row is None or bool(row[0])


def set_notification_sound(conn, owner, sound):
    conn.execute(
        """INSERT INTO notification_preferences(owner, sound) VALUES (?, ?)
           ON CONFLICT(owner) DO UPDATE SET sound=excluded.sound""", (owner, sound),
    )
