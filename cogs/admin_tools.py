import discord
import logging
import os
import asyncio
from discord.ext import commands
from discord import app_commands

logger = logging.getLogger("Trendcord")


def _owner_id() -> str:
    return str(os.getenv("OWNER_ID", "") or "").strip()


class AdminTools(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.orange = 0xF27A1A

    async def cog_load(self):
        logger.info("AdminTools cog yüklendi.")

    async def cog_unload(self):
        logger.info("AdminTools cog kaldırıldı.")

    @commands.hybrid_command(name="fiyat-tazele",
                             description="Bayat kalan ürün fiyatlarını hemen tazeler (bot sahibi)")
    @app_commands.describe(kapsam="hepsi | sunucu")
    @app_commands.choices(kapsam=[
        app_commands.Choice(name="hepsi — tüm bayat ürünler", value="hepsi"),
        app_commands.Choice(name="sunucu — bu sunucudakiler", value="sunucu"),
    ])
    @commands.guild_only()
    async def fiyat_tazele(self, ctx, kapsam: str = "hepsi"):
        if str(ctx.author.id) != _owner_id():
            await ctx.reply("⛔ Bu komut yalnızca bot sahibine açık.", ephemeral=True)
            return
        if ctx.interaction:
            await ctx.interaction.response.defer(thinking=True)
        else:
            await ctx.defer()
        import main as botmain
        gid = str(ctx.guild.id) if kapsam == "sunucu" else None
        if gid is None:
            bayat = self.bot.db.count_stale_products()
        else:
            bayat = len([p for p in self.bot.db.get_all_products(guild_id=gid)
                         if not p.get("last_checked")])
        n = await botmain.force_refresh(guild_id=gid)
        # Context.send() hem message baglaminda hem defer edilmis
        # interaction'da calisir (discord.py 2.7'de Context.followup yok).
        await ctx.send(
            f"🔄 **{n}** ürün tazelendi (işaretli: {bayat}).", ephemeral=True)

    @commands.command(name="reload")
    @commands.is_owner()
    async def reload_cog(self, ctx, cog_name: str):
        """Tek bir cog'u yeniden yükler."""
        try:
            await self.bot.reload_extension(f"cogs.{cog_name}")
            await ctx.send(f"✅ `{cog_name}` yeniden yüklendi.")
        except Exception as e:
            await ctx.send(f"❌ Yeniden yükleme hatası: `{e}`")

    @commands.command(name="reloadall")
    @commands.is_owner()
    async def reload_all(self, ctx):
        """Tüm cog'ları yeniden yükler."""
        loaded = []
        failed = []
        for filename in __import__('os').listdir("cogs"):
            if filename.endswith(".py") and not filename.startswith("__"):
                name = filename[:-3]
                if name == "admin_tools":
                    continue  # komutun calistigi cog'u reload etme
                try:
                    await self.bot.reload_extension(f"cogs.{name}")
                    loaded.append(name)
                except Exception as e:
                    failed.append(f"{name}: {e}")

        embed = discord.Embed(title="🔄 Cog Yeniden Yükleme", color=self.orange)
        embed.add_field(name="✅ Başarılı", value=", ".join(loaded) if loaded else "Yok", inline=False)
        if failed:
            embed.add_field(name="❌ Başarısız", value="\n".join(failed), inline=False)
        await ctx.send(embed=embed)

    @commands.hybrid_command(name="sistem-guncelle", description="Tüm cog'ları yeniden yükler ve slash komutlarını tüm sunucularda senkronize eder (bot sahibi)")
    @commands.is_owner()
    async def sistem_guncelle(self, ctx):
        """Kod güncellemesini sunucuya yeniden davet etmeden tüm sunucularda uygular."""
        if ctx.interaction:
            await ctx.interaction.response.defer(thinking=True)
        else:
            await ctx.defer()

        loaded, failed = [], []
        for filename in sorted(os.listdir("cogs")):
            if filename.endswith(".py") and not filename.startswith("__"):
                name = filename[:-3]
                try:
                    await self.bot.reload_extension(f"cogs.{name}")
                    loaded.append(name)
                except Exception as e:
                    failed.append(f"{name}: {e}")

        # Global sync (1-60 dk içinde yayılır)
        global_ok = True
        try:
            await self.bot.tree.sync()
        except Exception as e:
            global_ok = False
            failed.append(f"global sync: {e}")

        # Guild sync (anında) — rate limit dostu tempo
        guild_ok, guild_fail = 0, 0
        for g in self.bot.guilds:
            try:
                await self.bot.tree.sync(guild=discord.Object(id=g.id))
                guild_ok += 1
            except Exception:
                guild_fail += 1
            await asyncio.sleep(1)

        embed = discord.Embed(
            title="Sistem Güncelleme Tamamlandı",
            description="Bot yeniden davet edilmeden tüm sunuculara uygulandı.",
            color=self.orange,
        )
        embed.add_field(name="Cog'lar", value=f"{len(loaded)} yüklendi", inline=True)
        embed.add_field(name="Global sync", value="OK" if global_ok else "HATA", inline=True)
        embed.add_field(name="Sunucu sync", value=f"{guild_ok} OK / {guild_fail} hata", inline=True)
        if failed:
            embed.add_field(name="Hatalar", value="\n".join(failed[:8]), inline=False)
        embed.set_footer(text=f"Toplam sunucu: {len(self.bot.guilds)}")
        await ctx.send(embed=embed)

    @commands.command(name="coglist")
    @commands.is_owner()
    async def list_cogs(self, ctx):
        """Yüklenen cog'ları listeler."""
        cogs = list(self.bot.cogs.keys())
        embed = discord.Embed(title="📦 Yüklenen Cog'lar", color=self.orange,
            description="\n".join(f"• `{c}`" for c in cogs) or "Hiç cog yüklenmemiş.")
        await ctx.send(embed=embed)

    @commands.hybrid_command(name="bakım", description="Bakım modunu aç/kapat")
    @commands.is_owner()
    async def toggle_maintenance(self, ctx):
        """Bakım modunu açar veya kapatır."""
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()

        current = getattr(self.bot, 'maintenance_mode', False)
        self.bot.maintenance_mode = not current
        status = "🔴 Bakım modu AÇILDI" if self.bot.maintenance_mode else "🟢 Bakım modu KAPANDI"

        if isinstance(ctx, commands.Context):
            await ctx.send(status)
        else:
            await ctx.followup.send(status)

async def setup(bot):
    await bot.add_cog(AdminTools(bot))
