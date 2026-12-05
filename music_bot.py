"""
بوت موسيقى ديسكورد: اكتب اسم الأغنية وهو يدوّر عليها ويشغّلها في الروم الصوتي.

التثبيت (مرة واحدة):
    pip install -U "discord.py[voice]" yt-dlp
    وثبّت FFmpeg (على ويندوز: winget install ffmpeg)

التشغيل:
    ضع ملف token.txt جنب هذا الملف (فيه التوكن بس) ثم: python music_bot.py
"""
import asyncio
from pathlib import Path

import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

TOKEN = Path("token.txt").read_text(encoding="utf-8").strip()

# لو عايز البوت ليك أنت بس، حط الأيدي بتاعك هنا (ديسكورد > Settings > Advanced > Developer Mode
# ثم كليك يمين على اسمك > Copy User ID). اتركه 0 لو عايز أي حد في السيرفر يستخدمه.
OWNER_ID = 0

YDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
}
FFMPEG_OPTS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}


class MusicBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=discord.Intents.default())
        self.queues: dict[int, list[tuple[str, str]]] = {}  # guild_id -> [(title, query)]

    async def setup_hook(self):
        await self.tree.sync()


bot = MusicBot()


def resolve(query: str):
    """يدوّر على يوتيوب ويرجّع (العنوان، رابط الصوت المباشر)."""
    try:
        with yt_dlp.YoutubeDL(YDL_OPTS) as ydl:
            info = ydl.extract_info(f"ytsearch1:{query}", download=False)
            entry = info["entries"][0]
            return entry["title"], entry["url"]
    except Exception:
        # يوتيوب بيحظر سيرفرات الاستضافة، فبنجرب ساوند كلاود
        with yt_dlp.YoutubeDL(YDL_OPTS) as ydl:
            info = ydl.extract_info(f"scsearch1:{query}", download=False)
            entry = info["entries"][0]
            return entry["title"], entry["url"]


def allowed(interaction: discord.Interaction) -> bool:
    return OWNER_ID == 0 or interaction.user.id == OWNER_ID


def play_next(guild: discord.Guild):
    vc = guild.voice_client
    queue = bot.queues.get(guild.id, [])
    if vc is None or not vc.is_connected() or not queue:
        return
    title, query = queue.pop(0)

    async def start():
        try:
            _, url = await asyncio.to_thread(resolve, query)
        except Exception:
            play_next(guild)
            return
        source = discord.FFmpegPCMAudio(url, **FFMPEG_OPTS)
        vc.play(source, after=lambda e: bot.loop.call_soon_threadsafe(play_next, guild))

    asyncio.run_coroutine_threadsafe(start(), bot.loop)


@bot.tree.command(name="play", description="شغّل أغنية بالاسم")
@app_commands.describe(song="اسم الأغنية")
async def play(interaction: discord.Interaction, song: str):
    if not allowed(interaction):
        await interaction.response.send_message("البوت خاص.", ephemeral=True)
        return
    if interaction.user.voice is None:
        await interaction.response.send_message("ادخل روم صوتي الأول.", ephemeral=True)
        return

    await interaction.response.defer()
    channel = interaction.user.voice.channel
    vc = interaction.guild.voice_client
    if vc is None:
        vc = await channel.connect()
    elif vc.channel != channel:
        await vc.move_to(channel)

    try:
        title, _ = await asyncio.to_thread(resolve, song)
    except Exception:
        await interaction.followup.send("ملقيتش الأغنية دي، جرّب اسم تاني.")
        return

    bot.queues.setdefault(interaction.guild.id, []).append((title, song))
    if vc.is_playing() or vc.is_paused():
        await interaction.followup.send(f"➕ اتضافت للقايمة: **{title}**")
    else:
        await interaction.followup.send(f"▶️ بشغّل: **{title}**")
        play_next(interaction.guild)


@bot.tree.command(name="skip", description="تخطي الأغنية الحالية")
async def skip(interaction: discord.Interaction):
    if not allowed(interaction):
        return
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.stop()
        await interaction.response.send_message("⏭ تم التخطي.")
    else:
        await interaction.response.send_message("مفيش حاجة شغالة.", ephemeral=True)


@bot.tree.command(name="stop", description="إيقاف الأغنية ومسح القايمة")
async def stop(interaction: discord.Interaction):
    if not allowed(interaction):
        return
    bot.queues[interaction.guild.id] = []
    vc = interaction.guild.voice_client
    if vc and (vc.is_playing() or vc.is_paused()):
        vc.stop()
    await interaction.response.send_message("⏹ تم الإيقاف.")


@bot.tree.command(name="queue", description="عرض قايمة الانتظار")
async def queue(interaction: discord.Interaction):
    q = bot.queues.get(interaction.guild.id, [])
    if not q:
        await interaction.response.send_message("القايمة فاضية.")
        return
    text = "\n".join(f"{i}. {t}" for i, (t, _) in enumerate(q, 1))
    await interaction.response.send_message(text)


@bot.tree.command(name="leave", description="اخرج البوت من الروم")
async def leave(interaction: discord.Interaction):
    if not allowed(interaction):
        return
    bot.queues[interaction.guild.id] = []
    vc = interaction.guild.voice_client
    if vc:
        await vc.disconnect()
    await interaction.response.send_message("👋")


@bot.event
async def on_ready():
    print(f"شغال كـ {bot.user}")


bot.run(TOKEN)
