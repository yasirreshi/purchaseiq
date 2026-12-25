"""Made-up store pages for the browser tests. They are shaped like the real ones, and nothing leaves this computer."""
import json
import ssl
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import trustme

IMAGES = "https://m.media-amazon.com/images/"


def product_page(title, price, *, mrp=None, brand=None, rating=None, count=None, reviews=(), specs=None, seller=None, returns=None, warranty=None,
                 photo=None, offers=(), countdown=None, sizes=(), style_code=None):
    data = {
        "@type": "Product", "name": title, "brand": brand, "image": photo and IMAGES + photo, "offers": {"price": price, "availability": "InStock"},
        "aggregateRating": rating and {"ratingValue": rating, "ratingCount": count},
        "review": [{"reviewRating": {"ratingValue": stars}, "datePublished": f"2026-11-{i + 1:02}", "reviewBody": text} for i, (stars, text) in enumerate(reviews)],
    }
    lines = [
        f'<img src="{IMAGES}{photo}" width=300 height=400>' if photo else "", f"<h1>{title}</h1>",
        f'<div style="font-size:30px">₹{price:,}</div>', f"<div>MRP <s>₹{mrp:,}</s></div>" if mrp else "",
        *(f"<p>{offer}</p>" for offer in offers),
        f"<p>Deal ends in</p><p id=clock></p><script>let s={countdown};const t=()=>clock.textContent='00:'+String(s/60|0).padStart(2,0)+':'+String(s--%60).padStart(2,0);t();setInterval(t,1000)</script>" if countdown else "",
        "<p>Select size</p><div>" + "".join(f"<button {'' if there else 'disabled'}>{size}</button> " for size, there in sizes) + "</div>" if sizes else "",
        f"<p>Style Code</p><p>{style_code}</p>" if style_code else "",
        f"<p>Sold by</p><p>{seller}</p>" if seller else "", f"<p>{returns}</p>" if returns else "", f"<p>{warranty}</p>" if warranty else "",
        "<table>" + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in (specs or {}).items()) + "</table>",
    ]
    return f'<!doctype html><meta charset=utf-8><title>{title}</title><script type="application/ld+json">{json.dumps(data)}</script>{"".join(lines)}'


def results_page(*rows):
    """rows: (path, title, price, photo)"""
    cards = "".join(f'<div class=card><a href="{path}"><img src="{IMAGES}{photo}" alt="{title}"><h2>{title}</h2></a><div>₹{price:,}</div></div>' for path, title, price, photo in rows)
    return f"<!doctype html><meta charset=utf-8><title>Search</title><nav><a href='/'>Home</a></nav>{cards or '<p>No results found</p>'}"


def png(paint, width=120, height=160) -> bytes:
    """A small picture. `paint(x, y)` gives the colour of a point."""
    rows = b"".join(b"\0" + bytes(c for x in range(width) for c in paint(x, y)) for y in range(height))

    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def shirt(colour, stripes=0, left=30):
    """A shirt on a white background: another colour, stripes or place in the picture makes another photo."""
    def paint(x, y):
        if not (left < x < left + 60 and 25 < y < 140) or (y > 60 and abs(x - left - 30) > 24):
            return 250, 250, 250
        shade = (stripes // 2 if y // 8 % 2 else -stripes // 2) + (x - left) // 4  # on average the same colour
        return tuple(max(0, min(255, c - shade)) for c in colour)
    return paint


BLUE, GREEN = (90, 120, 200), (90, 170, 100)
SHIRTS = {
    "blue": shirt(BLUE), "blue-cut": shirt(BLUE, left=26), "green": shirt(GREEN),
    "blue-striped": shirt(BLUE, stripes=70), "blue-faint": shirt(BLUE, stripes=36),
}


class Shops:
    """A web server that plays all shops: pages[host][path], and the pictures of SHIRTS. `browser_flags` send every address of the
    test browser here, also in the tabs that the extension opens itself, so the tests never reach the real internet."""

    def __init__(self, pages: dict):
        shops = self
        photos = {f"{name}.png": png(paint) for name, paint in SHIRTS.items()}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlsplit(self.path)
                photo = photos.get(url.path.rsplit("/", 1)[1])
                body = photo or pages.get(self.headers["Host"], {}).get(url.path, "").encode()
                shops.visits.append(self.headers["Host"] + url.path)
                self.send_response(200 if body else 404)
                self.send_header("Content-Type", "image/png" if photo else "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.visits = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        trustme.CA().issue_cert("shop.test").configure_cert(tls)
        self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.browser_flags = [f"--host-resolver-rules=MAP * 127.0.0.1:{self.server.server_port}, EXCLUDE 127.0.0.1", "--ignore-certificate-errors"]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
