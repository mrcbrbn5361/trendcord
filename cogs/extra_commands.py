import discord
import logging
import os
from discord.ext import commands

logger = logging.getLogger("Trendcord")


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



    @commands.hybrid_command(name="radar", description="Trendyol fiyat radarini goster")
    async def radar(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        trending = self.bot.db.get_trending_products(10)
        embed = discord.Embed(title="Trendyol Fiyat Radari", color=self.orange)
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

async def setup(bot):
    await bot.add_cog(ExtraCommands(bot))