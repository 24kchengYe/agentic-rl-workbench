"""Stream the same searchable id/contents projection as upstream WebShop.

The original converter first loads a 5.5 GB JSON array into memory. This module
streams that array and preserves upstream filtering, option order and content
normalization. Unused stored `product` copies are omitted from Lucene documents.
"""
import json


def iter_json_array(reader, block_chars=1024 * 1024, max_record_chars=128 * 1024 * 1024):
    """Decode a top-level JSON array without reading the entire catalog."""
    decoder = json.JSONDecoder()
    buffer, eof = "", False

    def fill():
        nonlocal buffer, eof
        block = reader.read(block_chars)
        if not block:
            eof = True
        buffer += block

    def whitespace():
        nonlocal buffer
        buffer = buffer.lstrip()
        while not buffer and not eof:
            fill()
            buffer = buffer.lstrip()

    whitespace()
    if not buffer.startswith("["):
        raise ValueError("Expected a top-level JSON array")
    buffer = buffer[1:]
    first = True
    while True:
        whitespace()
        if buffer.startswith("]"):
            buffer = buffer[1:]
            break
        if not first:
            if not buffer.startswith(","):
                raise ValueError("Expected a comma between catalog products")
            buffer = buffer[1:]
            whitespace()
            if buffer.startswith("]"):
                raise ValueError("A JSON array cannot have a trailing comma")
        while True:
            try:
                value, end = decoder.raw_decode(buffer)
                # Products are objects, so partial numeric tokens cannot be
                # mistakenly accepted when a read ends in the middle of one.
                if not isinstance(value, dict):
                    raise ValueError("Catalog entries must be JSON objects")
                break
            except json.JSONDecodeError:
                if eof or len(buffer) > max_record_chars:
                    raise ValueError("Invalid or oversized catalog product JSON") from None
                fill()
        buffer = buffer[end:]
        first = False
        yield value
    whitespace()
    if buffer:
        raise ValueError("Unexpected data after the catalog array")


def searchable_document(product):
    options = {}
    for name, values in (product["customization_options"] or {}).items():
        if values is None:
            continue
        normalized = [v["value"].strip().replace("/", " | ").lower() for v in values]
        options[name.lower()] = normalized
    option_texts = [f"{name}: {', '.join(values)}" for name, values in options.items()]
    bullets = product["small_description"]
    first_bullet = bullets[0] if isinstance(bullets, list) else bullets
    return {"id": product["asin"], "contents": " ".join([
        product["name"], product["full_description"], first_bullet,
        ", and ".join(option_texts)]).lower()}


def project_products(products):
    seen = set()
    for product in products:
        asin = product["asin"]
        if asin == "nan" or len(asin) > 10 or asin in seen:
            continue
        seen.add(asin)
        yield searchable_document(product)
