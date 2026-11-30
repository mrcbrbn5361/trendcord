"""8 sitenin kategori agaclarini tek kanonik agacta birlestirir.

Kural:
- Ayni (normalize edilmis) isimli kategori tek dugumde toplanir; siteler listesi ve
  alt kategoriler birlesir.
- Yeni bir isim gelirse yeni dugum olarak eklenir.
- Alt kategorilerde ayni kural uygulanir.
- Akakce bu agaca KATILMAZ; sadece mantik/model referans alinir.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


# Ayni anlami tasiyan Turkce varyantlar tek kategoriye baglanir.
# Bilinmeyen/isim benzerligi düsük olanlar birlestirilmez (yanlis birlesme yapilmaz).
ALIASES: Dict[str, str] = {
    "cep telefonlari": "Telefon & Aksesuar",
    "telefon": "Telefon & Aksesuar",
    "telefon ve aksesuar": "Telefon & Aksesuar",
    "telefon aksesuar": "Telefon & Aksesuar",
    "bilgisayar": "Bilgisayar & Tablet",
    "tablet": "Bilgisayar & Tablet",
    "bilgisayar ve tablet": "Bilgisayar & Tablet",
    "kadin": "Moda",
    "erkek": "Moda",
    "giyim": "Moda",
    "moda": "Moda",
    "ayakkabi": "Ayakkabı & Çanta",
    "canta": "Ayakkabı & Çanta",
    "ayakkabi ve canta": "Ayakkabı & Çanta",
    "cocuk": "Çocuk & Bebek",
    "bebek": "Çocuk & Bebek",
    "bebek ve cocuk": "Çocuk & Bebek",
    "anne ve bebek": "Anne & Çocuk",
    "ev": "Ev & Yaşam",
    "ev yasam": "Ev & Yaşam",
    "ev ve yasam": "Ev & Yaşam",
    "yapi": "Yapı & Bahçe",
    "yapi ve bahce": "Yapı & Bahçe",
    "market": "Market",
    "gida": "Market",
    "supermarket": "Market",
    "kozmetik": "Kozmetik",
    "guzellik": "Kozmetik",
    "bakim": "Kozmetik",
    "spor": "Spor & Outdoor",
    "spor ve outdoor": "Spor & Outdoor",
    "beyaz esya": "Beyaz Eşya",
    "ses": "Ses & Görüntü",
    "ses ve goruntu": "Ses & Görüntü",
    "tv": "Ses & Görüntü",
    "oyun": "Oyun & Konsol",
    "oyun ve konsol": "Oyun & Konsol",
    "kitap": "Kitap & Oyuncak",
    "oyuncak": "Kitap & Oyuncak",
    "cicek": "Çiçek & Hediye",
    "hediye": "Çiçek & Hediye",
    "temizlik": "Temizlik",
    "gozluk": "Gözlük & Optik",
}


def normalize(name: str) -> str:
    s = str(name or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = s.replace("ı", "i").replace("İ", "i")
    s = re.sub(r"[^a-z0-9& ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def canonical_name(name: str) -> str:
    key = normalize(name)
    if not key:
        return ""
    if key in ALIASES:
        return ALIASES[key]
    # Coklu kelimeli kanonik adlarin normalize edilmis hali
    for alias, canonical in ALIASES.items():
        if normalize(canonical) == key:
            return canonical
    # Orijinal adinilk harflerini koru
    return str(name).strip()


class MergedTree:
    def __init__(self) -> None:
        self.roots: Dict[str, dict] = {}

    def add(self, site: str, category: str, code: str = "", url: str = "",
            parent: Optional[str] = None) -> None:
        name = canonical_name(category)
        if not name:
            return
        key = normalize(name)
        if parent:
            pname = canonical_name(parent)
            pkey = normalize(pname)
            pnode = self.roots.get(pkey)
            if not pnode:
                pnode = self._new(pname, pkey)
                self.roots[pkey] = pnode
            children = pnode.setdefault("children", {})
            node = children.get(key) or self._new(name, key)
            children[key] = node
        else:
            node = self.roots.get(key) or self._new(name, key)
            self.roots[key] = node
        if site not in node["sites"]:
            node["sites"].append(site)
        if code and code not in node["codes"]:
            node["codes"].append(str(code))
        if url and url not in node["urls"]:
            node["urls"].append(str(url))

    @staticmethod
    def _new(name: str, key: str) -> dict:
        return {"key": key, "name": name, "sites": [], "codes": [], "urls": [], "children": {}}

    def to_json(self) -> dict:
        def render(node: dict) -> dict:
            return {
                "name": node["name"],
                "sites": node["sites"],
                "codes": node["codes"],
                "urls": node["urls"][:5],
                "subcategories": [render(c) for c in node["children"].values()],
            }
        cats = [render(n) for n in self.roots.values()]
        cats.sort(key=lambda c: (-len(c["sites"]), -len(c["subcategories"]), c["name"]))
        return {"canonical_categories": cats}


def ingest(site: str, tree: Any, merged: MergedTree) -> int:
    """Bir sitenin kategori agacini MergedTree'ye ekler. Donen: dugum sayisi."""
    count = 0

    def walk(items: Iterable[Any], parent: Optional[str] = None) -> None:
        nonlocal count
        for it in items or []:
            if not isinstance(it, dict):
                continue
            name = it.get("name") or it.get("title") or it.get("label")
            if not name:
                continue
            merged.add(site, str(name), str(it.get("code") or it.get("id") or ""),
                       str(it.get("url") or it.get("link") or ""), parent)
            count += 1
            children = it.get("children") or it.get("subcategories") or it.get("items") or []
            walk(children, str(name))

    if isinstance(tree, dict):
        for key in ("categories", "tree", "nodes", "items", "data"):
            if isinstance(tree.get(key), list):
                walk(tree[key])
                break
        else:
            walk([tree])
    elif isinstance(tree, list):
        walk(tree)
    return count


def load_tree(path: Path) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    # Raf run'larda cikti degisik sekillerde olabilir; ilk listeyi bul.
    if isinstance(data, dict):
        for key in ("categories", "tree", "nodes", "items", "data", "result"):
            if isinstance(data.get(key), (list, dict)):
                return data[key]
    return data


def build(output: Path, inputs: Dict[str, Path]) -> dict:
    merged = MergedTree()
    stats = {}
    for site, path in inputs.items():
        tree = load_tree(path)
        stats[site] = ingest(site, tree, merged) if tree is not None else 0
    payload = merged.to_json()
    payload["stats"] = stats
    payload["method"] = "reverse-api-engineer category API + REA DOM/network evidence; exact-name merge"
    payload["note"] = "Akakce dahil edilmedi; sadece birlestirme mantigi referans alindi."
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
