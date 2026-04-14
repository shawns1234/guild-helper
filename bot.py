import discord
from discord import app_commands
from discord.ext import commands
import aiohttp
from aiohttp import web
import asyncio
import json
import os
from datetime import datetime

CONFIG_FILE = "/app/data/config.json"

if not os.path.exists("/app/data"):
    os.makedirs("/app/data")

if not os.path.exists(CONFIG_FILE):
    with open(CONFIG_FILE, "w") as f:
        json.dump({
            "movers": {
                "mover-1": {
                    "source": "Waiting-Room",
                    "dest": "raid",
                    "log_channel": "guest-voice-logging",
                    "auto_enabled": False
                },
                "mover-2": {
                    "source": "Waiting-Room",
                    "dest": "m+ 1",
                    "log_channel": "<#1492216470879600815>",
                    "auto_enabled": False
                }
            },
            "admin_roles": ["Officer"],
            "auto_timer_minutes": 180,
            "role_notifications": {
                "enabled": True,
                "officers_channel": "officers",
                "watched_roles": ["Guild Applicant", "Guest"]
            }
        }, f, indent=4)

with open(CONFIG_FILE, "r") as f:
    config = json.load(f)

if "role_notifications" not in config:
    config["role_notifications"] = {
        "enabled": True,
        "officers_channel": "officers",
        "watched_roles": ["Guild Applicant", "Guest"]
    }
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=4)

intents = discord.Intents.default()
intents.members = True
intents.voice_states = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree

routes = web.RouteTableDef()

@routes.post('/move')
async def move_handler(request):
    try:
        data = await request.json()
        mover_name = data.get("mover", "mover-1")
        result = await perform_move(mover_name, manual=True)
        return web.json_response(result)
    except Exception as e:
        return web.json_response({"status": "error", "message": str(e)})

@routes.post('/auto')
async def auto_handler(request):
    try:
        data = await request.json()
        mover_name = data.get("mover", "mover-1")
        enabled = data.get("enabled", True)
        result = await toggle_auto(mover_name, enabled)
        return web.json_response(result)
    except Exception as e:
        return web.json_response({"status": "error", "message": str(e)})

async def toggle_auto(mover_name: str, enabled: bool):
    if mover_name not in config["movers"]:
        return {"status": "error", "message": f"Mover {mover_name} not found"}

    config["movers"][mover_name]["auto_enabled"] = enabled
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=4)

    if enabled:
        asyncio.create_task(global_auto_off_timer(mover_name))
        return {"status": "success", "message": f"Auto mode for {mover_name} turned ON"}
    else:
        return {"status": "success", "message": f"Auto mode for {mover_name} turned OFF"}

async def global_auto_off_timer(mover_name: str):
    minutes = config["auto_timer_minutes"]
    await asyncio.sleep(minutes * 60)
    config["movers"][mover_name]["auto_enabled"] = False
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=4)

async def perform_move(mover_name: str, manual: bool = False):
    try:
        guild = bot.guilds[0]
        mover = config["movers"].get(mover_name)
        if not mover:
            return {"status": "error", "message": f"Mover {mover_name} not found"}

        source = discord.utils.get(guild.voice_channels, name=mover["source"])
        dest = discord.utils.get(guild.voice_channels, name=mover["dest"])
        log_ch = discord.utils.get(guild.text_channels, name=mover["log_channel"])

        if not source or not dest:
            return {"status": "error", "message": "Channel(s) not found"}

        moved_count = 0
        moved_members = []
        for member in list(source.members):
            await member.move_to(dest)
            moved_count += 1
            moved_members.append(member)

        if moved_count > 0 and log_ch:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            mode = "auto" if not manual else "manual"
            for member in moved_members:
                await log_ch.send(
                    f"**[{timestamp}] Move Audit** • {member.mention} moved from **{source.name}** → **{dest.name}** (via {mover_name} - {mode})"
                )

        return {"status": "success", "moved": moved_count, "mover": mover_name}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@bot.event
async def on_voice_state_update(member, before, after):
    if before.channel == after.channel or not after.channel:
        return
    for mover_name, mover in config["movers"].items():
        if mover.get("auto_enabled") and after.channel.name == mover["source"]:
            await member.move_to(discord.utils.get(member.guild.voice_channels, name=mover["dest"]))
            log_ch = discord.utils.get(member.guild.text_channels, name=mover["log_channel"])
            if log_ch:
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                mode = "auto" if not manual else "manual"
                for member in moved_members:
                    await log_ch.send(
                        f"**[{timestamp}] Move Audit** • {member.mention} moved from **{source.name}** → **{dest.name}** (via {mover_name} - {mode})"
                    )

    # Per-mover voice logging (joins to source or moves out of source) - uses existing movers config
    for mover_name, mover in config["movers"].items():
        source_name = mover.get("source")
        log_channel_name = mover.get("log_channel")
        if not source_name or not log_channel_name:
            continue

        log_ch = discord.utils.get(member.guild.text_channels, name=log_channel_name)
        if not log_ch:
            continue

        # Join into source channel
        if before.channel is None and after.channel and after.channel.name == source_name:
            embed = discord.Embed(
                title="Member joined voice channel",
                description=f"{member.mention} joined **{source_name}**\nID: {member.id}",
                color=0x00ff00,
                timestamp=datetime.now()
            )
            embed.set_author(name=bot.user.display_name)
            embed.set_footer(text=f"Logged by {bot.user.display_name}")
            await log_ch.send(embed=embed)

        # Move out of source channel to another channel
        elif before.channel and before.channel.name == source_name and after.channel and after.channel.name != source_name:
            embed = discord.Embed(
                title="Member moved voice channels",
                description=f"{member.mention} moved from **{source_name}** to **{after.channel.name}**\nID: {member.id}",
                color=0xffaa00,
                timestamp=datetime.now()
            )
            embed.set_author(name=bot.user.display_name)
            embed.set_footer(text=f"Logged by {bot.user.display_name}")
            await log_ch.send(embed=embed)

@tree.command(name="move", description="Manually trigger a mover")
@app_commands.describe(mover="mover name (default: mover-1)")
async def slash_move(interaction: discord.Interaction, mover: str = "mover-1"):
    await interaction.response.defer()
    result = await perform_move(mover, manual=True)
    await interaction.followup.send(f"{mover} executed. Users moved: {result.get('moved', 0)}", ephemeral=True)

@tree.command(name="config_mover", description="Configure a mover (Officer only)")
@app_commands.describe(mover="mover name", source="source channel name", dest="dest channel name", log="log channel name")
async def config_mover(interaction: discord.Interaction, mover: str, source: str, dest: str, log: str):
    if not any(role.name in config["admin_roles"] for role in interaction.user.roles):
        await interaction.response.send_message("Officer role required.", ephemeral=True)
        return
    if mover not in config["movers"]:
        config["movers"][mover] = {"auto_enabled": False}
    config["movers"][mover].update({"source": source, "dest": dest, "log_channel": log})
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=4)
    await interaction.response.send_message(f"{mover} updated successfully.", ephemeral=True)

@tree.command(name="move_auto", description="Turn auto mode on/off for a mover")
@app_commands.describe(mover="mover name", enabled="true or false")
async def move_auto(interaction: discord.Interaction, mover: str, enabled: bool):
    if not any(role.name in config["admin_roles"] for role in interaction.user.roles):
        await interaction.response.send_message("Officer role required.", ephemeral=True)
        return
    if mover not in config["movers"]:
        await interaction.response.send_message(f"Mover {mover} not found.", ephemeral=True)
        return

    config["movers"][mover]["auto_enabled"] = enabled
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=4)

    if enabled:
        asyncio.create_task(global_auto_off_timer(mover))
        await interaction.response.send_message(f"Auto mode for {mover} turned **ON** — global {config['auto_timer_minutes']} minute window started.", ephemeral=True)
    else:
        await interaction.response.send_message(f"Auto mode for {mover} turned **OFF**.", ephemeral=True)

@tree.command(name="set_timer", description="Set global auto timer in minutes (Officer only)")
@app_commands.describe(minutes="minutes")
async def set_timer(interaction: discord.Interaction, minutes: int):
    if not any(role.name in config["admin_roles"] for role in interaction.user.roles):
        await interaction.response.send_message("Officer role required.", ephemeral=True)
        return
    config["auto_timer_minutes"] = minutes
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=4)
    await interaction.response.send_message(f"Global auto timer set to {minutes} minutes.", ephemeral=True)

@tree.command(name="help_mover", description="Show current configuration")
async def help_mover(interaction: discord.Interaction):
    help_text = "Current Mover Configuration:\n```json\n" + json.dumps(config, indent=2) + "\n```"
    await interaction.response.send_message(help_text, ephemeral=True)

@tree.command(name="set_role_notify", description="Turn role-reaction alerts on/off (Officer only)")
@app_commands.describe(enabled="true or false")
async def set_role_notify(interaction: discord.Interaction, enabled: bool = True):
    if not any(role.name in config["admin_roles"] for role in interaction.user.roles):
        await interaction.response.send_message("Officer role required.", ephemeral=True)
        return

    config["role_notifications"]["enabled"] = enabled
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=4)

    status = "ON" if enabled else "OFF"
    await interaction.response.send_message(f"Role reaction alerts are now **{status}**.", ephemeral=True)

@bot.event
async def on_member_update(before, after):
    notify = config.get("role_notifications", {})
    if not notify.get("enabled", True):
        return

    watched = set(notify.get("watched_roles", ["Guild Applicant", "Guest"]))

    newly_added = [role for role in after.roles if role.name in watched and role not in before.roles]
    if not newly_added:
        return

    officers_ch = discord.utils.get(after.guild.text_channels, name=notify.get("officers_channel", "officers"))
    if officers_ch:
        role_name = newly_added[0].name
        await officers_ch.send(
            f"**{after.mention}** has selected **{role_name}** from within the #Guest-Welcome channel.\n"
            f"Please review and assign their roles accordingly."
        )

@bot.event
async def on_ready():
    await tree.sync()
    print(f"Bot logged in as {bot.user}")
    app = web.Application()
    app.add_routes(routes)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', 8080)
    await site.start()
    print("HTTP listener ready on port 8080")

bot.run(os.getenv("DISCORD_BOT_TOKEN"))