#!/usr/bin/env python3
"""Gera um feed RSS 2.0 a partir de uma loja do Gumroad (somente biblioteca padrão).

A cada execução:
  1. lê a página da loja e coleta os links /l/<slug> (produtos);
  2. compara com docs/seen.json (o que já foi visto);
  3. para produtos novos, abre a página do produto (título, descrição, imagem)
     e registra a data/hora em que foi detectado;
  4. regrava docs/feed.xml.
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from email.utils import format_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from xml.sax.saxutils import escape

STORE_URL = "https://flaviocoelho.com"
FEED_TITLE = "Flavio Coelho – Novos produtos"
FEED_DESC = "Lançamentos da loja de Flavio Coelho no Gumroad"
OUT_DIR = Path("docs")
STATE_FILE = OUT_DIR / "seen.json"
FEED_FILE = OUT_DIR / "feed.xml"
UA = "Mozilla/5.0 (compatible; gumroad-feed/1.0)"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


class PageParser(HTMLParser):
    """Coleta links de produto (/l/slug) e as metatags da página."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = {}   # slug -> texto do link (pode ficar vazio)
        self.order = []   # slugs na ordem em que aparecem
        self.meta = {}
        self._cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            key = a.get("property") or a.get("name")
            if key and "content" in a:
                self.meta.setdefault(key, a["content"])
        elif tag == "a":
            m = re.match(r"^/l/([^/?#]+)", urlparse(a.get("href") or "").path)
            if m:
                slug = m.group(1)
                if slug not in self.links:
                    self.links[slug] = ""
                    self.order.append(slug)
                self._cur = slug

    def handle_endtag(self, tag):
        if tag == "a":
            self._cur = None

    def handle_data(self, data):
        if self._cur:
            self.links[self._cur] = (self.links[self._cur] + " " + data).strip()


def parse(html_text):
    p = PageParser()
    p.feed(html_text)
    return p


def slug_to_title(slug):
    return slug.replace("-", " ").capitalize()


def clean_title(t):
    # Gumroad costuma usar "Produto | Autor" no og:title
    return unescape(t).split(" | ")[0].strip()


def product_details(slug, listing_text):
    url = f"{STORE_URL}/l/{slug}"
    info = {"url": url, "title": listing_text or slug_to_title(slug),
            "description": "", "image": ""}
    try:
        p = parse(fetch(url))
        info["title"] = clean_title(p.meta.get("og:title") or info["title"])
        info["description"] = (p.meta.get("og:description") or "").strip()
        info["image"] = p.meta.get("og:image", "")
    except Exception as exc:  # o item entra mesmo sem detalhes
        print(f"aviso: não consegui abrir {url}: {exc}", file=sys.stderr)
    return info


def build_rss(items):
    now = format_datetime(datetime.now(timezone.utc))
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "<channel>",
        f"<title>{escape(FEED_TITLE)}</title>",
        f"<link>{escape(STORE_URL)}</link>",
        f"<description>{escape(FEED_DESC)}</description>",
        f"<lastBuildDate>{now}</lastBuildDate>",
    ]
    for it in items:
        body = ""
        if it["image"]:
            body += f'<p><img src="{escape(it["image"])}" alt=""></p>'
        if it["description"]:
            body += f"<p>{escape(it['description'])}</p>"
        pub = format_datetime(datetime.fromisoformat(it["first_seen"]))
        out += [
            "<item>",
            f"<title>{escape(it['title'])}</title>",
            f"<link>{escape(it['url'])}</link>",
            f'<guid isPermaLink="true">{escape(it["url"])}</guid>',
            f"<pubDate>{pub}</pubDate>",
            f"<description>{escape(body)}</description>",
            "</item>",
        ]
    out += ["</channel>", "</rss>"]
    return "\n".join(out) + "\n"


def main():
    page = parse(fetch(STORE_URL))
    if not page.order:
        # Não sobrescreve o feed com algo vazio se o layout mudou ou fomos bloqueados.
        sys.exit("Nenhum produto encontrado na página da loja; feed não alterado.")

    OUT_DIR.mkdir(exist_ok=True)
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}

    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    for slug in page.order:
        if slug not in state:
            print(f"novo produto: {slug}")
            state[slug] = {**product_details(slug, page.links[slug]), "first_seen": now_iso}

    # Só entram no feed os produtos que ainda estão na loja; mais novos primeiro,
    # e dentro do mesmo instante vale a ordem da página.
    pos = {s: i for i, s in enumerate(page.order)}
    current = sorted(page.order, key=lambda s: pos[s])
    current.sort(key=lambda s: state[s]["first_seen"], reverse=True)
    items = [state[s] for s in current]

    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n")
    FEED_FILE.write_text(build_rss(items), encoding="utf-8")
    print(f"feed gerado com {len(items)} produtos")


if __name__ == "__main__":
    main()
