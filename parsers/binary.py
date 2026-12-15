import base64


def to_bytes(value):
    """Raw bytes from a Binary field value.

    Odoo 20 returns a BinaryValue (raw content); older versions return
    base64-encoded bytes/str.
    """
    if not value:
        return b""
    content = getattr(value, "content", None)
    if content is not None:
        return content
    return base64.b64decode(value)
