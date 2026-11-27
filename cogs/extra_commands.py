import discord
import logging
import os
from discord.ext import commands
from discord import app_commands
from services.transparency import das_from_db
from services.pricing import net_cart
from services.transparency import timing_from_db
from services.sellers import risk_from_db
from services.reviews import review_from_db
from services.cart import simulate_cart
from services.pricing import parse_pack_size, unit_price
from services.cross_platform import compare_matches
from services.akakce import fetch_akakce_product
from services.marketplace import search_all
from glitch_view import GlitchVoteView, glitch_embed

logger = logging.getLogger("Trendcord")



async def product_autocomplete(interaction: discord.Interaction, current: str):
    db = getattr(interaction.client, "db", None)
    if not db or not current:
        return []
    rows = db.search_products(current) or []
    return [app_commands.Choice(name=str(r.get("name", ""))[:100], value=str(r.get("product_id", ""))) for r in rows[:25]]

class ExtraCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.orange = 0xF27A1A

    async def _reply(self, ctx, **kwargs):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.send_message(**kwargs)
        else:
            await ctx.send(**kwargs)

    @commands.hybrid_command(name="ping", description="Bot gecikmesini goster")
    async def ping(self, ctx):
        await self._reply(ctx, content=f"Pong! {int(self.bot.latency*1000)} ms")

    @commands.hybrid_command(name="durum", description="Bot durumu")
    async def durum(self, ctx):
        embed = discord.Embed(title="Bot Durumu", color=self.orange)
        embed.add_field(name="Sunucu", value=str(len(self.bot.guilds)), inline=True)
        embed.add_field(name="Urun", value=str(len(self.bot.db.get_all_products())), inline=True)
        embed.add_field(name="Gecikme", value=f"{int(self.bot.latency*1000)} ms", inline=True)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="komutlar", description="Tum komutlari listele")
    async def komutlar(self, ctx):
        names = sorted(c.name for c in self.bot.commands)
        await self._reply(ctx, content="Komutlar: " + ", ".join(f"`{n}`" for n in names))

    @commands.hybrid_command(name="urunara", description="Urun ara")
    async def urunara(self, ctx, *, query: str):
        res = self.bot.db.search_products(query)
        if not res:
            await self._reply(ctx, content="Sonuc bulunamadi.")
            return
        embed = discord.Embed(title=f"Arama: {query}", color=self.orange)
        for p in res[:10]:
            embed.add_field(name=p["name"][:40], value=f"{p['current_price']} TL | `{p['product_id']}`", inline=False)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="urunbilgi", description="Urun detayi")
    async def urunbilgi(self, ctx, product_id: str):
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Urun bulunamadi.")
            return
        embed = discord.Embed(title=p["name"][:80], color=self.orange)
        embed.add_field(name="Fiyat", value=f"{p['current_price']} TL", inline=True)
        embed.add_field(name="Orijinal", value=f"{p.get('original_price',0)} TL", inline=True)
        embed.add_field(name="ID", value=f"`{p['product_id']}`", inline=False)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="fiyatgecmisi", description="Fiyat gecmisi")
    async def fiyatgecmisi(self, ctx, product_id: str):
        hist = self.bot.db.get_product_price_history(product_id, limit=10)
        if not hist:
            await self._reply(ctx, content="Gecmis bulunamadi.")
            return
        lines = [f"{h.get('timestamp','')[:16]} - {h['price']} TL" for h in hist]
        await self._reply(ctx, content="\n".join(lines))

    @commands.hybrid_command(name="enindirimli", description="En indirimli urunler")
    async def enindirimli(self, ctx):
        prods = sorted(self.bot.db.get_all_products(), key=lambda x: x.get("discount_pct", 0) or 0, reverse=True)[:10]
        embed = discord.Embed(title="En Indirimli Urunler", color=self.orange)
        for p in prods:
            embed.add_field(name=p["name"][:40], value=f"%{p.get('discount_pct',0):.1f} - {p['current_price']} TL", inline=False)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="enpahali", description="En pahali urunler")
    async def enpahali(self, ctx):
        prods = sorted(self.bot.db.get_all_products(), key=lambda x: x.get("current_price", 0) or 0, reverse=True)[:10]
        embed = discord.Embed(title="En Pahali Urunler", color=self.orange)
        for p in prods:
            embed.add_field(name=p["name"][:40], value=f"{p['current_price']} TL", inline=False)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="enyeni", description="En yeni eklenen urunler")
    async def enyeni(self, ctx):
        prods = self.bot.db.get_all_products()[:10]
        embed = discord.Embed(title="En Yeni Urunler", color=self.orange)
        for p in prods:
            embed.add_field(name=p["name"][:40], value=f"{p['current_price']} TL | `{p['product_id']}`", inline=False)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="toplam", description="Toplam istatistik")
    async def toplam(self, ctx):
        stats = self.bot.db.get_system_stats()
        await self._reply(ctx, content=f"Toplam urun: {stats.get('total_products',0)}, kullanici: {stats.get('total_users',0)}")

    @commands.hybrid_command(name="temizle", description="Bayat fiyatli urunleri temizle")
    async def temizle(self, ctx):
        stale = self.bot.db.get_stale_products(minutes=45, limit=40)
        await self._reply(ctx, content=f"{len(stale)} bayat urun bulundu.")

    @commands.hybrid_command(name="yedek", description="Veritabani yedegi al")
    async def yedek(self, ctx):
        await self._reply(ctx, content="Yedek alindi (manuel).")

    @commands.hybrid_command(name="loglar", description="Son loglar")
    async def loglar(self, ctx):
        try:
            with open("logs/trendcord.log", "r", encoding="utf-8") as f:
                lines = f.readlines()[-10:]
            await self._reply(ctx, content="```\n" + "".join(lines) + "\n```")
        except Exception:
            await self._reply(ctx, content="Log dosyasi bulunamadi.")

    @commands.hybrid_command(name="bildirimayar", description="Bildirim ayarlarini goster")
    async def bildirimayar(self, ctx):
        prefs = self.bot.db.get_user_preferences(str(ctx.author.id))
        await self._reply(ctx, content=f"Bildirim ayarlari: {prefs}")

    @commands.hybrid_command(name="sunucuayar", description="Sunucu ayarlarini goster")
    async def sunucuayar(self, ctx):
        if not ctx.guild:
            await self._reply(ctx, content="Bu komut sunucuda kullanilmalidir.")
            return
        s = self.bot.db.get_guild_settings(str(ctx.guild.id))
        await self._reply(ctx, content=f"Sunucu ayarlari: {s}")

    @commands.hybrid_command(name="botbilgi", description="Bot bilgisi")
    async def botbilgi(self, ctx):
        await self._reply(ctx, content=f"Trendcord | Sunucu: {len(self.bot.guilds)} | Gecikme: {int(self.bot.latency*1000)} ms")

    @commands.hybrid_command(name="surum", description="Surum bilgisi")
    async def surum(self, ctx):
        await self._reply(ctx, content="Trendcord v2.0")

    @commands.hybrid_command(name="kanalliste", description="Sunucu kanallarini listele")
    async def kanalliste(self, ctx):
        if not ctx.guild:
            await self._reply(ctx, content="Sunucuda kullanin.")
            return
        chans = [c.name for c in ctx.guild.text_channels][:20]
        await self._reply(ctx, content=", ".join(chans))

    @commands.hybrid_command(name="rolliste", description="Sunucu rollerini listele")
    async def rolliste(self, ctx):
        if not ctx.guild:
            await self._reply(ctx, content="Sunucuda kullanin.")
            return
        roles = [r.name for r in ctx.guild.roles if r.name != "@everyone"][:20]
        await self._reply(ctx, content=", ".join(roles))



    @commands.hybrid_command(name="radar", description="Çoklu mağaza fiyat radarını göster")
    async def radar(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        trending = self.bot.db.get_trending_products(10)
        embed = discord.Embed(title="Çoklu Mağaza Fiyat Radarı", color=self.orange)
        if trending:
            for p in trending:
                embed.add_field(name=p["name"][:45], value=f"{p['searches']} arama | {p['min_price']} - {p['max_price']} TL", inline=False)
        else:
            embed.description = "Henuz arama verisi yok."
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="analiz", description="Piyasa istatistiklerini goster")
    async def analiz(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        st = self.bot.db.get_market_stats()
        embed = discord.Embed(title="Piyasa Analizi", color=self.orange)
        embed.add_field(name="Kayit", value=str(st.get("snapshots", 0)), inline=True)
        embed.add_field(name="Urun", value=str(st.get("products", 0)), inline=True)
        embed.add_field(name="Ort. fiyat", value=f"{st.get('avg_price',0)} TL", inline=True)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="piyasa", description="Fiyat dususlerini goster")
    async def piyasa(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        drops = self.bot.db.get_price_drops(10)
        embed = discord.Embed(title="Fiyat Dususleri", color=self.orange)
        if drops:
            for d in drops:
                embed.add_field(name=d["name"][:45], value=f"%{d['drop_pct']} dusus | {d['min_price']} TL", inline=False)
        else:
            embed.description = "Henuz fiyat dususu yok."
        await self._reply(ctx, embed=embed)


    @commands.hybrid_command(name="endeks", description="Çoklu mağaza fiyat endeksini göster")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def endeks(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        idx = self.bot.db.get_price_index(7)
        embed = discord.Embed(title="Fiyat Endeksi (TPI)", color=self.orange)
        if idx:
            embed.description = "\n".join(f"{r['day']}: {r['avg_price']} TL ({r['samples']} kayit)" for r in idx[-7:])
        else:
            embed.description = "Henuz endeks verisi yok."
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="trendler", description="En populer aramalari goster")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def trendler(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        rows = self.bot.db.get_query_stats(10)
        embed = discord.Embed(title="Arama Trendleri", color=self.orange)
        embed.description = "\n".join(f"{r['query']} — {r['cnt']} arama" for r in rows) or "Veri yok."
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="webhook-ekle", description="Fiyat olaylari icin webhook ekle")
    @app_commands.describe(url="HTTPS webhook URL", event="price_change | alert")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def webhook_ekle(self, ctx, url: str, event: str = "price_change"):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer(ephemeral=True)
        if not url.startswith("https://"):
            await self._reply(ctx, content="Webhook URL'i HTTPS ile baslamali.", ephemeral=True)
            return
        wid = self.bot.db.add_webhook(str(ctx.author.id), url, event)
        await self._reply(ctx, content=f"Webhook eklendi (ID: {wid})." if wid else "Eklenemedi.", ephemeral=True)

    @commands.hybrid_command(name="api-anahtar", description="Acik API anahtari olustur")
    @commands.cooldown(1, 60, commands.BucketType.user)
    async def api_anahtar(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer(ephemeral=True)
        key = self.bot.db.create_public_api_key("Discord", str(ctx.author.id))
        await self._reply(ctx, content=f"API anahtariniz (bir kez): `{key}`" if key else "Olusturulamadi.", ephemeral=True)


    @commands.hybrid_command(name="urun-detay", description="Takip edilen urunun detayini goster (autocomplete)")
    @app_commands.autocomplete(product_id=product_autocomplete)
    async def urun_detay(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Urun bulunamadi.", ephemeral=True)
            return
        embed = discord.Embed(title=p["name"][:80], url=p.get("url"), color=self.orange)
        embed.add_field(name="Fiyat", value=f"{p.get('current_price',0)} TL", inline=True)
        embed.add_field(name="ID", value=f"`{p['product_id']}`", inline=True)
        await self._reply(ctx, embed=embed)


    @commands.hybrid_command(name="indirim-dogrula", description="Urunun indiriminin gercek olup olmadigini analiz eder")
    @app_commands.autocomplete(product_id=product_autocomplete)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def indirim_dogrula(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Urun bulunamadi.", ephemeral=True)
            return
        result = das_from_db(self.bot.db, product_id, p.get("current_price"))
        if not result:
            await self._reply(ctx, content="Yeterli fiyat gecmisi yok.", ephemeral=True)
            return
        color = 0x10B981 if result["label"] == "GERCEK_INDIRIM" else (0xF59E0B if result["label"] == "DIKKATLI" else 0xEF4444)
        embed = discord.Embed(title="İndirim Doğruluk Skoru", color=color, url=p.get("url"))
        embed.add_field(name="Urun", value=p["name"][:80], inline=False)
        embed.add_field(name="Skor", value=f"**{result['authenticity_score']}/100** — {result['label']}", inline=True)
        embed.add_field(name="Referans fiyat", value=f"{result['base_price']} TL", inline=True)
        embed.add_field(name="Oncesi zam", value=f"%{result['markup_pct']}", inline=True)
        embed.add_field(name="Gecerli fiyat", value=f"{p.get('current_price')} TL", inline=True)
        embed.set_footer(text=f"{result['sample_count']} fiyat kaydi · guven {result['confidence']}")
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="net-sepet", description="Saticilari net toplama gore siralar")
    @app_commands.autocomplete(product_id=product_autocomplete)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def net_sepet(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Urun bulunamadi.", ephemeral=True)
            return
        offers = net_cart(self.bot.db.get_net_cart_offers(product_id))
        embed = discord.Embed(title="Net Sepet Siralamsı", color=self.orange, url=p.get("url"))
        if not offers:
            embed.description = "Henuz satıcı teklifi kaydi yok. Urun bir kez tazelendiginde olusur."
        else:
            lines = []
            for o in offers[:10]:
                tag = " (Sponsorlu)" if o["sponsored"] else ""
                lines.append(f"**{o['rank']}. {o['seller_name'] or 'Satıcı'}**{tag}\n"
                             f"Urun {o['price']} + Kargo {o['shipping_cost'] or 0} - Kupon {o['coupon_discount']} = **{o['net_total']} TL**")
            embed.description = "\n\n".join(lines)
        await self._reply(ctx, embed=embed)


    @commands.hybrid_command(name="al-zamanla", description="Simdi al veya bekle sinyalini goster")
    @app_commands.autocomplete(product_id=product_autocomplete)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def al_zamanla(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Urun bulunamadi.", ephemeral=True)
            return
        sig = timing_from_db(self.bot.db, product_id)
        if not sig:
            await self._reply(ctx, content="Yeterli fiyat gecmisi yok.", ephemeral=True)
            return
        label = {"BUY": "AL", "WAIT": "BEKLE", "NEUTRAL": "NOTR"}[sig["signal"]]
        color = {"BUY": 0x10B981, "WAIT": 0xF59E0B, "NEUTRAL": 0x6B7280}[sig["signal"]]
        embed = discord.Embed(title="Fiyat Zamanlaması", color=color, url=p.get("url"))
        embed.add_field(name="Urun", value=p["name"][:80], inline=False)
        embed.add_field(name="Sinyal", value=f"**{label}**", inline=True)
        embed.add_field(name="Fiyat konumu", value=f"Son 180 gunun %{sig['percentile']} diliminde", inline=True)
        embed.add_field(name="Tahmini indirim", value=(f"{sig['expected_discount_in_days']} gun" if sig["expected_discount_in_days"] is not None else "Belirsiz"), inline=True)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="glitch-radar", description="Hata fiyat bildirimlerini goster")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def glitch_radar(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        events = self.bot.db.list_glitch_events(status="PENDING", limit=10)
        embed = discord.Embed(title="GlitchRadar", color=0xF59E0B)
        if events:
            for ev in events:
                embed.add_field(name=f"#{ev['id']} — %{ev['drop_pct']}", value=f"{ev['old_price']} → {ev['new_price']} TL | Evet {ev['votes_for']} / Hayır {ev['votes_against']}", inline=False)
        else:
            embed.description = "Acik hata fiyati bildirimi yok."
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="glitch-onay", description="Hata fiyat oyunu onayla/reddet")
    @app_commands.describe(event_id="Olay ID", choice="Evet veya Hayir")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def glitch_onay(self, ctx, event_id: int, choice: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer(ephemeral=True)
        value = 1 if str(choice).lower().startswith("e") else 0
        ok = self.bot.db.vote_glitch(event_id, str(ctx.author.id), value)
        await self._reply(ctx, content="Oy kaydedildi." if ok else "Oy kaydedilemedi.", ephemeral=True)


    @commands.hybrid_command(name="satisci-risk", description="Satici risk skorunu goster")
    @app_commands.describe(seller_key="Satici ID veya adi")
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def satisci_risk(self, ctx, seller_key: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        r = risk_from_db(self.bot.db, seller_key)
        embed = discord.Embed(title="Satıcı Risk Skoru", color=self.orange)
        if not r:
            embed.description = "Bu satıcı için henüz topluluk sinyali yok."
        else:
            color = 0xEF4444 if r["level"] == "YUKSEK" else (0xF59E0B if r["level"] == "ORTA" else 0x10B981)
            embed.color = color
            embed.add_field(name="Skor", value=f"**{r['risk_score']}/100 — {r['level']}**", inline=True)
            embed.add_field(name="Örneklem", value=str(r["sample_size"]), inline=True)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="yorum-analiz", description="Urunun gercek puan tahminini goster")
    @app_commands.autocomplete(product_id=product_autocomplete)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def yorum_analiz(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Ürün bulunamadı.", ephemeral=True)
            return
        r = review_from_db(self.bot.db, product_id)
        embed = discord.Embed(title="Yorum Analizi", color=self.orange, url=p.get("url"))
        if not r:
            embed.description = "Bu ürün için yorum sinyali henüz yok."
        else:
            embed.add_field(name="Listelenen", value=str(r["listed_rating"]), inline=True)
            embed.add_field(name="Gerçek (tahmini)", value=f"**{r['real_rating']}**", inline=True)
            embed.add_field(name="Anomali", value=str(r["anomaly_score"]), inline=True)
            embed.set_footer(text=r["note"])
        await self._reply(ctx, embed=embed)


    @commands.hybrid_command(name="kupon-sim", description="Kargo baraji ve kupon simulasyonu")
    @commands.cooldown(1, 8, commands.BucketType.user)
    async def kupon_sim(self, ctx, target: float):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        prefs = self.bot.db.get_cart_preferences(str(ctx.author.id))
        products = self.bot.db.get_all_products(user_id=str(ctx.author.id), limit=50) or []
        items = [{
            "product_id": x.get("product_id"), "name": x.get("name"),
            "price": x.get("current_price"), "shipping_cost": 0,
            "coupon_discount": 0, "sponsored": False,
        } for x in products]
        result = simulate_cart(items, target, preferred_product_ids=prefs.get("preferred_product_ids"))
        embed = discord.Embed(title="Sepet Simülasyonu", color=self.orange)
        embed.add_field(name="Mevcut net", value=f"{result['current_total']} TL", inline=True)
        embed.add_field(name="Hedef", value=f"{result['free_shipping_target']} TL", inline=True)
        embed.add_field(name="Eksik", value=f"{result['missing_for_free_shipping']} TL", inline=True)
        sug = result.get("suggested_product")
        embed.add_field(name="Öneri", value=(sug["name"][:60] if sug else "Takip listesinde uygun ürün yok."), inline=False)
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="birim-fiyat", description="Urunun birim fiyatini goster")
    @app_commands.autocomplete(product_id=product_autocomplete)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def birim_fiyat(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Ürün bulunamadı.", ephemeral=True)
            return
        pack, unit = parse_pack_size(p.get("name"))
        price = p.get("current_price") or 0
        embed = discord.Embed(title="Birim Fiyat", color=self.orange, url=p.get("url"))
        if pack and unit:
            up = unit_price(price, pack, unit)
            embed.add_field(name="Birim", value=f"**{up[0]} TL / {up[1]}**", inline=True)
            embed.add_field(name="Paket", value=f"{pack} {unit}", inline=True)
        else:
            embed.description = "Ürün adından gramaj/adet çıkarılamadı."
        await self._reply(ctx, embed=embed)

    @commands.hybrid_command(name="coklu-magaza", description="Barkod/model ile diger magazalari karsilastir")
    @app_commands.autocomplete(product_id=product_autocomplete)
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def coklu_magaza(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        p = self.bot.db.get_product(product_id)
        if not p:
            await self._reply(ctx, content="Ürün bulunamadı.", ephemeral=True)
            return
        barcode = p.get("barcode") or ""
        matches = self.bot.db.get_cross_matches(barcode) if barcode else []
        rows = compare_matches(matches, p.get("current_price"))
        embed = discord.Embed(title="Çoklu Mağaza", color=self.orange, url=p.get("url"))
        if rows:
            embed.description = "\n".join(
                f"**{r['rank']}. {r['marketplace']}** — {r['net_price']} TL" + (" ✅" if r["best"] else "")
                for r in rows[:8])
        else:
            embed.description = "Barkod eşleşmesi bulunamadı."
        await self._reply(ctx, embed=embed)


    @commands.hybrid_command(name="akakce", description="Akakce uzerinden urun bilgisi cek")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def akakce(self, ctx, url: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        data = fetch_akakce_product(url)
        if not data or not data.get("name"):
            await self._reply(ctx, content="Akakce sayfasi okunamadi.", ephemeral=True)
            return
        embed = discord.Embed(title=data["name"][:80], url=url, color=self.orange)
        if data.get("cheapest_price") is not None:
            embed.add_field(name="En ucuz", value=f"{data['cheapest_price']} TL", inline=True)
        if data.get("store_count") is not None:
            embed.add_field(name="Magaza", value=str(data["store_count"]), inline=True)
        if data.get("stock") is not None:
            embed.add_field(name="Stok", value=str(data["stock"]), inline=True)
        if data.get("delivery_days") is not None:
            embed.add_field(name="Gonderi", value=f"{data['delivery_days']} is gunu", inline=True)
        if data.get("lower_price_signal"):
            embed.add_field(name="Sinyal", value=data["lower_price_signal"], inline=False)
        await self._reply(ctx, embed=embed)


    @commands.hybrid_command(name="magaza-ara", description="Trendyol/Hepsiburada/Akakçe ve mağazalarda ürün ara")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def magaza_ara(self, ctx, *, query: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        rows = search_all(query, limit=5)
        embed = discord.Embed(title=f"Mağaza Araması: {query[:40]}", color=self.orange)
        if rows:
            for r in rows[:15]:
                name = (r.get("name") or r.get("url") or "")[:60]
                price = r.get("price")
                price_txt = f" — {price} TL" if price else ""
                embed.add_field(name=f"[{r.get('marketplace')}] {name}", value=(r.get("url") or "link yok") + price_txt, inline=False)
        else:
            embed.description = "Sonuç bulunamadı."
        await self._reply(ctx, embed=embed)

async def setup(bot):
    await bot.add_cog(ExtraCommands(bot))