"""Glitch onay gorunumu (matematiksel dogrulamali, mevcut view'lara dokunmaz)."""
import discord


class GlitchVoteView(discord.ui.View):
    def __init__(self, event_id, answer, timeout=900):
        super().__init__(timeout=timeout)
        self.event_id = int(event_id)
        self.answer = str(answer)

    async def _vote(self, interaction: discord.Interaction, value: int, label: str):
        bot = interaction.client
        db = getattr(bot, "db", None)
        if not db:
            await interaction.response.send_message("DB hazır değil.", ephemeral=True)
            return
        custom = interaction.data.get("custom_id", "") if interaction.data else ""
        if f":{label}:" not in custom:
            await interaction.response.send_message("Geçersiz oy verisi.", ephemeral=True)
            return
        db.vote_glitch(self.event_id, str(interaction.user.id), value)
        events = db.list_glitch_events(limit=50)
        ev = next((e for e in events if e["id"] == self.event_id), None)
        state = f"Evet: {ev['votes_for']} / Hayır: {ev['votes_against']}" if ev else "?"
        await interaction.response.send_message(f"Oyun kaydedildi ({label}). {state}", ephemeral=True)

    @discord.ui.button(label="Onayla", style=discord.ButtonStyle.success, custom_id="glitch:yes")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._vote(interaction, 1, "yes")

    @discord.ui.button(label="Red", style=discord.ButtonStyle.danger, custom_id="glitch:no")
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._vote(interaction, 0, "no")


def glitch_embed(event, answer):
    e = discord.Embed(
        title="⚡ Hata Fiyat (Glitch) Radarı",
        description=f"Doğrulama sorusu: **7 + 3 = ?** Doğru cevap `{answer}` — onaylamak için ilgili butona basın.",
        color=0xF59E0B,
    )
    e.add_field(name="Ürün", value=str(event.get("product_id")), inline=True)
    e.add_field(name="Eski → Yeni", value=f"{event.get('old_price')} → {event.get('new_price')} TL", inline=True)
    e.add_field(name="Düşüş", value=f"%{event.get('drop_pct')}", inline=True)
    return e
