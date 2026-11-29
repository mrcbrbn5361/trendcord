"""Firsat bildirim embed'i (Discord)."""
from __future__ import annotations

def format_deal_digest(category: str, deals: list):
    try:
        import discord
    except Exception:
        return None
    e = discord.Embed(
        title=f"🔥 {category} fırsatları",
        description=f"{len(deals)} üründe indirim/kupon tespit edildi.",
        color=0xF27A1A,
    )
    for d in deals[:5]:
        price = d.get("price") or d.get("current_price")
        try:
            price_txt = f"{float(price):,.0f} TL" if price else "fiyat yok"
        except (TypeError, ValueError):
            price_txt = "fiyat yok"
        name = str(d.get("name") or "Ürün")[:80]
        url = d.get("url") or ""
        label = f"[{name}]({url})" if url else name
        extra = []
        if d.get("campaign_name"):
            extra.append(str(d["campaign_name"])[:40])
        if d.get("original_price") and price:
            try:
                pct = (float(d["original_price"]) - float(price)) / float(d["original_price"]) * 100
                extra.append(f"%{pct:.0f} indirim")
            except (TypeError, ValueError):
                pass
        e.add_field(name=label, value=price_txt + (" · " + ", ".join(extra) if extra else ""), inline=False)
    return e
