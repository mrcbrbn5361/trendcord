import discord
import logging
from discord.ext import commands

logger = logging.getLogger("Trendcord")


class Favorites(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.orange = 0xF27A1A

    @commands.hybrid_command(name="favori", description="Ürünü favorilere ekle/çıkar")
    async def toggle_favorite(self, ctx, product_id: str):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        uid = str(ctx.author.id)
        if self.bot.db.is_favorite(uid, product_id):
            self.bot.db.remove_favorite(uid, product_id)
            msg = f"💔 `{product_id}` favorilerden çıkarıldı."
        else:
            self.bot.db.add_favorite(uid, product_id)
            msg = f"❤️ `{product_id}` favorilere eklendi."
        if isinstance(ctx, commands.Context):
            await ctx.send(msg)
        else:
            await ctx.followup.send(msg)

    @commands.hybrid_command(name="favoriler", description="Favori ürünlerinizi listele")
    async def list_favorites(self, ctx):
        if isinstance(ctx, discord.Interaction):
            await ctx.response.defer()
        uid = str(ctx.author.id)
        favs = self.bot.db.get_favorites(uid)
        if not favs:
            msg = "💔 Henüz favori ürününüz yok."
            if isinstance(ctx, commands.Context):
                await ctx.send(msg)
            else:
                await ctx.followup.send(msg)
            return
        embed = discord.Embed(title="❤️ Favori Ürünlerim", color=self.orange)
        for f in favs[:15]:
            price = f.get("current_price")
            price_str = f"{price:.2f} TL" if price is not None else "N/A"
            embed.add_field(name=f"{f.get('name', 'Ürün')[:40]}", value=f"Fiyat: **{price_str}**\nID: `{f['product_id']}`", inline=False)
        embed.set_footer(text=f"Toplam {len(favs)} favori")
        if isinstance(ctx, commands.Context):
            await ctx.send(embed=embed)
        else:
            await ctx.followup.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Favorites(bot))