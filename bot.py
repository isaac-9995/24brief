import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "bot24.json")
TICKETS_PATH = os.path.join(BASE, "tickets24.json")
DISCORD_JSON_PATH = os.path.join(BASE, "discord.json")

COLOR_AMBER = discord.Color(0xF6BE00)
COLOR_MAGENTA = discord.Color(0xC2185B)
COLOR_RED = discord.Color(0xE5484D)
COLOR_CYAN = discord.Color(0x38BDF8)


def _load_discord_json():
    try:
        with open(DISCORD_JSON_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


_dc = _load_discord_json()


def _to_int(value):
    try:
        return int(str(value).strip())
    except Exception:
        return 0


def utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


DEFAULT_CONFIG = {
    "token": None,
    "app_id": None,
    "guild_id": None,
    "staff_role_id": None,
    "channels": {"support": None, "suggestions": None, "bugs": None, "tickets": None},
}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            for key in ("token", "app_id"):
                if d.get(key):
                    cfg[key] = str(d[key]).strip()
            for key in ("guild_id", "staff_role_id"):
                if d.get(key):
                    cfg[key] = _to_int(d[key]) or None
            ch = d.get("channels") if isinstance(d.get("channels"), dict) else {}
            for key in cfg["channels"]:
                if ch.get(key):
                    cfg["channels"][key] = _to_int(ch[key]) or None
    except Exception:
        pass
    env = os.environ
    token = (env.get("DISCORD_BOT_TOKEN") or "").strip()
    if token:
        cfg["token"] = token
    app_id = (env.get("BOT_APP_ID") or "").strip()
    if app_id:
        cfg["app_id"] = app_id
    guild_id = _to_int(env.get("BOT_GUILD_ID"))
    if guild_id:
        cfg["guild_id"] = guild_id
    staff_role_id = _to_int(env.get("BOT_STAFF_ROLE_ID"))
    if staff_role_id:
        cfg["staff_role_id"] = staff_role_id
    for key, env_name in (
        ("support", "BOT_SUPPORT_CHANNEL_ID"),
        ("suggestions", "BOT_SUGGESTIONS_CHANNEL_ID"),
        ("bugs", "BOT_BUGS_CHANNEL_ID"),
        ("tickets", "BOT_TICKETS_CHANNEL_ID"),
    ):
        channel_id = _to_int(env.get(env_name))
        if channel_id:
            cfg["channels"][key] = channel_id
    return cfg


config = load_config()


def save_config():
    data = dict(config)
    if os.environ.get("DISCORD_BOT_TOKEN"):
        data["token"] = None
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIG_PATH)


def resolve_token():
    token = (os.environ.get("DISCORD_BOT_TOKEN") or "").strip()
    if token:
        return token
    return str(config.get("token") or "").strip()


GUILD_ID = _to_int(config.get("guild_id"))


class TicketStore:
    def __init__(self, path):
        self.path = path
        self.data = {"seq": 0, "open": {}, "closed": []}
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                self.data["seq"] = _to_int(d.get("seq"))
                if isinstance(d.get("open"), dict):
                    self.data["open"] = d["open"]
                if isinstance(d.get("closed"), list):
                    self.data["closed"] = d["closed"]
        except Exception:
            pass

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def next_number(self):
        return _to_int(self.data.get("seq")) + 1

    def open_ticket(self, number, user, thread_id, channel_id, guild_id, header_id, subject, issue):
        record = {
            "num": int(number),
            "user_id": str(user.id),
            "user_name": str(user.name),
            "display_name": str(getattr(user, "display_name", user.name)),
            "thread_id": int(thread_id),
            "channel_id": int(channel_id),
            "guild_id": int(guild_id),
            "header_id": int(header_id or 0),
            "subject": subject,
            "issue": issue,
            "opened_at": utcnow(),
            "status": "open",
        }
        self.data["seq"] = int(number)
        self.data["open"][str(int(number))] = record
        self.save()
        return record

    def by_user(self, user_id):
        uid = str(user_id)
        for t in self.data["open"].values():
            if str(t.get("user_id")) == uid:
                return t
        return None

    def by_thread(self, thread_id):
        tid = int(thread_id)
        for t in self.data["open"].values():
            if _to_int(t.get("thread_id")) == tid:
                return t
        return None

    def close_ticket(self, number, closed_by_name, reason=""):
        record = self.data["open"].pop(str(int(number)), None)
        if record is None:
            return None
        record["status"] = "closed"
        record["closed_at"] = utcnow()
        record["closed_by"] = closed_by_name
        record["close_reason"] = reason or ""
        self.data["closed"].append(record)
        self.data["closed"] = self.data["closed"][-200:]
        self.save()
        return record


tickets = TicketStore(TICKETS_PATH)


def staff_overwrite():
    return discord.PermissionOverwrite(
        view_channel=True,
        send_messages=True,
        create_public_threads=True,
        send_messages_in_threads=True,
        embed_links=True,
        attach_files=True,
    )


def is_staff(member):
    if not isinstance(member, discord.Member):
        return False
    try:
        perms = member.guild_permissions
        if perms.administrator or perms.manage_guild or perms.manage_channels or perms.manage_messages or perms.manage_threads:
            return True
    except Exception:
        pass
    role_id = config.get("staff_role_id")
    if role_id:
        return any(getattr(r, "id", None) == int(role_id) for r in getattr(member, "roles", []))
    return False


async def get_user_safe(user_id):
    uid = _to_int(user_id)
    if not uid:
        return None
    user = bot.get_user(uid)
    if user is not None:
        return user
    try:
        return await bot.fetch_user(uid)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


async def fetch_channel_safe(channel_id):
    cid = _to_int(channel_id)
    if not cid:
        return None
    channel = bot.get_channel(cid)
    if channel is None:
        try:
            channel = await bot.fetch_channel(cid)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            channel = None
    return channel


async def configured_channel(key, fallbacks=()):
    for name in (key,) + tuple(fallbacks):
        cid = config.get("channels", {}).get(name)
        if cid:
            channel = await fetch_channel_safe(cid)
            if channel is not None:
                return channel
    return None


async def send_dm(user, **kwargs):
    try:
        await user.send(**kwargs)
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


def attach_links(embed, message):
    images = []
    others = []
    for attachment in message.attachments:
        fname = (attachment.filename or "").lower()
        if fname.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            images.append(attachment)
        else:
            others.append(attachment)
    if images:
        embed.set_image(url=images[0].url)
    lines = [f"[{a.filename}]({a.url})" for a in (images[1:] + others)]
    if lines:
        embed.add_field(name="Attachments", value="\n".join(lines)[:1024], inline=False)


def message_embed(message, label, color):
    text = (message.content or "").strip()
    embed = discord.Embed(description=text[:4000] if text else "*No text*", color=color)
    name = str(message.author.display_name)
    if label:
        name = f"{name} · {label}"
    embed.set_author(name=name[:256], icon_url=message.author.display_avatar.url)
    attach_links(embed, message)
    return embed


def ticket_header_embed(ticket, status_text):
    subject = ticket.get("subject") or "Support request"
    embed = discord.Embed(
        title=f"Ticket #{int(ticket['num']):04d} · {subject}",
        description=str(ticket.get("issue") or "-")[:4000],
        color=COLOR_AMBER,
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="Opened by", value=f"<@{ticket['user_id']}> · {ticket.get('display_name') or ticket.get('user_name') or ''}", inline=True)
    embed.add_field(name="Status", value=status_text, inline=True)
    embed.set_footer(text="24Brief Support")
    return embed


async def submit_suggestion(interaction, title, details):
    title = str(title or "").strip()[:100] or "Suggestion"
    details = str(details or "").strip()[:1000] or "-"
    channel = await configured_channel("suggestions", ("support",))
    if channel is None:
        await interaction.followup.send("Suggestions are not configured yet. An admin needs to run `/setup`.", ephemeral=True)
        return
    embed = discord.Embed(title=title, description=details, color=COLOR_MAGENTA, timestamp=datetime.now(timezone.utc))
    embed.set_author(name=str(interaction.user.display_name), icon_url=interaction.user.display_avatar.url)
    embed.set_footer(text="Suggestion · 24Brief")
    try:
        posted = await channel.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        await interaction.followup.send(f"I don't have permission to post in <#{channel.id}>.", ephemeral=True)
        return
    receipt = discord.Embed(
        title="Suggestion received",
        description=f"**{title}**\n{details}\n\n[View in server]({posted.jump_url})",
        color=COLOR_MAGENTA,
        timestamp=datetime.now(timezone.utc),
    )
    receipt.set_footer(text="24Brief Support")
    sent = await send_dm(interaction.user, embed=receipt)
    extra = "" if sent else " I couldn't DM you the receipt — enable Direct Messages from server members."
    await interaction.followup.send(f"Thanks! Your suggestion was posted.{extra}", ephemeral=True)


class SuggestionModal(discord.ui.Modal):
    def __init__(self, bot_client):
        super().__init__(title="Submit a Suggestion", timeout=600)
        self.bot_client = bot_client
        self.title_field = discord.ui.Label(text="Title", component=discord.ui.TextInput(max_length=100))
        self.detail_field = discord.ui.Label(text="Describe your suggestion", component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000))
        self.add_item(self.title_field)
        self.add_item(self.detail_field)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await submit_suggestion(interaction, self.title_field.component.value, self.detail_field.component.value)


async def submit_bug_report(interaction, title, steps, env, shot):
    title = str(title or "").strip()[:100] or "Bug report"
    steps = str(steps or "").strip()[:1000] or "-"
    env = str(env or "").strip()[:100] or "-"
    shot = str(shot or "").strip()[:400]
    channel = await configured_channel("bugs", ("suggestions", "support"))
    if channel is None:
        await interaction.followup.send("Bug reports are not configured yet. An admin needs to run `/setup`.", ephemeral=True)
        return
    embed = discord.Embed(title=f"Bug Report · {title}", color=COLOR_RED, timestamp=datetime.now(timezone.utc))
    embed.set_author(name=str(interaction.user.display_name), icon_url=interaction.user.display_avatar.url)
    embed.add_field(name="Steps to reproduce", value=steps, inline=False)
    embed.add_field(name="Browser and device", value=env, inline=False)
    if shot:
        embed.add_field(name="Screenshot", value=shot[:1024], inline=False)
        if shot.lower().split("?")[0].endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            embed.set_image(url=shot)
    embed.set_footer(text="Bug Report · 24Brief")
    try:
        posted = await channel.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        await interaction.followup.send(f"I don't have permission to post in <#{channel.id}>.", ephemeral=True)
        return
    receipt = discord.Embed(
        title="Bug report received",
        description=f"**{title}**\n\nSteps: {steps}\n\nBrowser: {env}\n\n[View in server]({posted.jump_url})",
        color=COLOR_RED,
        timestamp=datetime.now(timezone.utc),
    )
    receipt.set_footer(text="24Brief Support")
    sent = await send_dm(interaction.user, embed=receipt)
    extra = "" if sent else " I couldn't DM you the receipt — enable Direct Messages from server members."
    await interaction.followup.send(f"Thanks! Your bug report was posted.{extra}", ephemeral=True)


class BugReportModal(discord.ui.Modal):
    def __init__(self, bot_client):
        super().__init__(title="Report a Bug", timeout=600)
        self.bot_client = bot_client
        self.title_field = discord.ui.Label(text="What went wrong?", component=discord.ui.TextInput(max_length=100))
        self.steps_field = discord.ui.Label(text="Steps to reproduce", component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000))
        self.env_field = discord.ui.Label(text="Browser and device", component=discord.ui.TextInput(max_length=100))
        self.shot_field = discord.ui.Label(text="Screenshot link (optional)", component=discord.ui.TextInput(max_length=400, required=False))
        self.add_item(self.title_field)
        self.add_item(self.steps_field)
        self.add_item(self.env_field)
        self.add_item(self.shot_field)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await submit_bug_report(
            interaction,
            self.title_field.component.value,
            self.steps_field.component.value,
            self.env_field.component.value,
            self.shot_field.component.value,
        )


async def close_ticket(bot_client, number, closed_by, reason=""):
    by_name = getattr(closed_by, "display_name", None) or getattr(closed_by, "name", None) or "Staff"
    ticket = tickets.close_ticket(number, by_name, reason)
    if ticket is None:
        return False
    thread = await fetch_channel_safe(ticket.get("thread_id"))
    if thread is not None:
        note = f"Ticket #{int(number):04d} closed by {by_name}."
        if reason:
            note += f" Reason: {reason}"
        try:
            await thread.send(note)
        except Exception:
            pass
        if ticket.get("header_id"):
            try:
                header = await thread.fetch_message(int(ticket["header_id"]))
                await header.edit(embed=ticket_header_embed(ticket, "Closed"), view=None)
            except Exception:
                pass
        try:
            await thread.edit(locked=True, archived=True)
        except Exception:
            pass
    user = await get_user_safe(ticket.get("user_id"))
    if user is not None:
        embed = discord.Embed(
            title=f"Ticket #{int(number):04d} closed",
            description=f"Your support ticket **{ticket.get('subject')}** was closed by {by_name}.",
            color=COLOR_AMBER,
            timestamp=datetime.now(timezone.utc),
        )
        if reason:
            embed.add_field(name="Reason", value=reason[:1024], inline=False)
        embed.add_field(name="Need more help?", value="Open a new ticket from the support hub or with `/ticket` anytime.", inline=False)
        embed.set_footer(text="24Brief Support")
        await send_dm(user, embed=embed)
    return True


class TicketModal(discord.ui.Modal):
    def __init__(self, bot_client):
        super().__init__(title="Open a Support Ticket", timeout=600)
        self.bot_client = bot_client
        self.subject_field = discord.ui.Label(text="Subject", component=discord.ui.TextInput(max_length=100))
        self.issue_field = discord.ui.Label(text="Describe your issue", component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000))
        self.add_item(self.subject_field)
        self.add_item(self.issue_field)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        await open_ticket_flow(interaction, self.subject_field.component.value, self.issue_field.component.value)


async def open_ticket_flow(interaction, subject, issue):
    user = interaction.user
    existing = tickets.by_user(user.id)
    if existing is not None:
        await interaction.followup.send(
            f"You already have an open ticket (**#{int(existing['num']):04d}** — {existing.get('subject')}). Reply to the bot in your Direct Messages to talk with staff.",
            ephemeral=True,
        )
        return
    channel = await configured_channel("tickets")
    if channel is None:
        await interaction.followup.send("Tickets are not configured yet. An admin needs to run `/setup`.", ephemeral=True)
        return
    subject = str(subject or "").strip()[:100] or "Support request"
    issue = str(issue or "").strip()[:1000] or "-"
    number = tickets.next_number()
    slug = re.sub(r"[^a-z0-9]+", "-", str(user.name).lower()).strip("-")[:20] or "user"
    try:
        thread = await channel.create_thread(
            name=f"ticket-{number:04d}-{slug}",
            type=discord.ChannelType.public_thread,
            auto_archive_duration=10080,
            reason=f"Ticket #{number:04d} opened by {user}",
        )
    except (discord.Forbidden, discord.HTTPException):
        await interaction.followup.send(f"I couldn't create the ticket thread in <#{channel.id}>. Check my permissions there (Create Public Threads, Send Messages in Threads).", ephemeral=True)
        return
    draft = {
        "num": number,
        "user_id": str(user.id),
        "user_name": str(user.name),
        "display_name": str(user.display_name),
        "subject": subject,
        "issue": issue,
    }
    view = CloseTicketView(interaction.client, number)
    interaction.client.add_view(view)
    ping = ""
    role_id = config.get("staff_role_id")
    if role_id:
        ping = f"<@&{int(role_id)}> New support ticket from {user.mention}."
    try:
        header = await thread.send(content=ping or None, embed=ticket_header_embed(draft, "Open"), view=view)
    except discord.HTTPException:
        header = None
    tickets.open_ticket(number, user, thread.id, channel.id, thread.guild.id, header.id if header else 0, subject, issue)
    opened = discord.Embed(
        title=f"Ticket #{number:04d} opened",
        description=f"**{subject}**\n{issue}\n\nA member of the staff team will respond right here in this Direct Message. Just type below to reply. You can send screenshots and files too.",
        color=COLOR_AMBER,
        timestamp=datetime.now(timezone.utc),
    )
    opened.set_footer(text="24Brief Support")
    dm_ok = await send_dm(user, embed=opened)
    if not dm_ok:
        try:
            await thread.send(f"I couldn't DM <@{user.id}> — they may have Direct Messages from server members disabled.", delete_after=30)
        except Exception:
            pass
    text = f"Ticket **#{number:04d}** created."
    if dm_ok:
        text += " Check your Direct Messages with the bot — staff will reply there."
    else:
        text += " I couldn't DM you: enable **Direct Messages from server members** so staff can reach you."
    await interaction.followup.send(text, ephemeral=True)


class CloseTicketButton(discord.ui.Button):
    def __init__(self, bot_client, number):
        super().__init__(custom_id=f"ticket:close:{int(number)}", label="Close Ticket", style=discord.ButtonStyle.danger)
        self.bot_client = bot_client
        self.number = int(number)

    async def callback(self, interaction):
        if not is_staff(interaction.user):
            await interaction.response.send_message("Only staff can close tickets.", ephemeral=True)
            return
        await interaction.response.defer()
        ok = await close_ticket(self.bot_client, self.number, interaction.user, "")
        if not ok:
            try:
                await interaction.followup.send("This ticket is already closed.", ephemeral=True)
            except Exception:
                pass


class CloseTicketView(discord.ui.View):
    def __init__(self, bot_client, number):
        super().__init__(timeout=None)
        self.add_item(CloseTicketButton(bot_client, number))


class HubButton(discord.ui.Button):
    def __init__(self, bot_client, action, label, style):
        super().__init__(custom_id=f"hub:{action}", label=label, style=style)
        self.bot_client = bot_client
        self.action = action

    async def callback(self, interaction):
        if self.action == "suggestion":
            await interaction.response.send_modal(SuggestionModal(self.bot_client))
        elif self.action == "bug":
            await interaction.response.send_modal(BugReportModal(self.bot_client))
        elif self.action == "ticket":
            await interaction.response.send_modal(TicketModal(self.bot_client))


class SupportHub(discord.ui.LayoutView):
    def __init__(self, bot_client):
        super().__init__(timeout=None)
        container = discord.ui.Container(
            discord.ui.TextDisplay("# 24Brief Support & Development Hub\nWelcome to the official hub for **24Brief**."),
            discord.ui.TextDisplay(
                "• **Suggestion** — Propose a new feature or improvement for our developers.\n"
                "• **Bug Report** — Report a bug with your browser details, reproduction steps, and a screenshot."
            ),
            discord.ui.TextDisplay(
                "Please ensure **Direct Messages from server members** are enabled so the bot can send you confirmation receipts, progress updates, and ticket replies."
            ),
            discord.ui.ActionRow(
                HubButton(bot_client, "suggestion", "Suggestion", discord.ButtonStyle.primary),
                HubButton(bot_client, "bug", "Bug Report", discord.ButtonStyle.danger),
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                "**Need Direct Staff Assistance?**\n"
                "Open a private support **Ticket** below. Our bot will DM you immediately, and our staff team will respond privately right inside your Direct Messages."
            ),
            discord.ui.ActionRow(
                HubButton(bot_client, "ticket", "Ticket", discord.ButtonStyle.secondary),
            ),
            accent_color=discord.Color(0xF6BE00),
        )
        self.add_item(container)


class Bot24(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self.add_view(SupportHub(self))
        for record in list(tickets.data["open"].values()):
            self.add_view(CloseTicketView(self, int(record["num"])))

    async def on_command_error(self, ctx, error):
        while getattr(error, "original", None) is not None:
            error = error.original
        ephemeral = ctx.interaction is not None
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need the **Manage Server** permission to use this command.", ephemeral=ephemeral)
        elif isinstance(error, commands.NoPrivateMessage):
            await ctx.send("This command can only be used inside the server.", ephemeral=ephemeral)
        elif isinstance(error, commands.BadArgument):
            await ctx.send("Invalid argument. Check the command usage with `/help`.", ephemeral=ephemeral)
        else:
            print("Command error:", repr(error), flush=True)
            try:
                await ctx.send("Something went wrong while running that command. Please try again.", ephemeral=ephemeral)
            except Exception:
                pass

    async def setup_hook(self):
        try:
            await self.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="24Brief support"))
        except Exception:
            pass
        try:
            if GUILD_ID:
                guild = discord.Object(id=GUILD_ID)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
            else:
                synced = await self.tree.sync()
            print(f"Slash commands synced: {len(synced)}", flush=True)
        except Exception as exc:
            print("Slash command sync failed:", exc, flush=True)


bot = Bot24()


async def handle_user_dm(message):
    ticket = tickets.by_user(message.author.id)
    if ticket is None:
        await send_dm(
            message.author,
            content="You don't have an open ticket right now. Go to the support hub in the server and press the **Ticket** button (or use `/ticket`), and staff will reply to you right here.",
        )
        return
    thread = await fetch_channel_safe(ticket.get("thread_id"))
    if thread is None:
        await send_dm(message.author, content="Your ticket thread is no longer available. Please open a new ticket from the support hub.")
        return
    embed = message_embed(message, "", COLOR_CYAN)
    try:
        await thread.send(embed=embed)
    except discord.HTTPException:
        try:
            await thread.edit(archived=False)
            await thread.send(embed=embed)
        except discord.HTTPException:
            await send_dm(message.author, content="I couldn't deliver your message to the staff team. Please try again in a moment.")


async def handle_staff_message(message, ticket):
    user = await get_user_safe(ticket.get("user_id"))
    if user is None:
        return
    embed = message_embed(message, "Staff", COLOR_AMBER)
    ok = await send_dm(user, embed=embed)
    if not ok:
        try:
            await message.channel.send(f"I couldn't DM <@{ticket['user_id']}> (they may have Direct Messages from server members disabled).", delete_after=15)
        except Exception:
            pass


@bot.event
async def on_ready():
    names = ", ".join(g.name for g in bot.guilds) or "no servers yet"
    print(f"24Brief bot online as {bot.user} (servers: {names})", flush=True)
    missing = [key for key, value in config["channels"].items() if not value]
    if missing:
        print("Not configured yet:", ", ".join(missing), "-> run /setup in your support channel", flush=True)
    else:
        print("Channels:", ", ".join(f"{k}={v}" for k, v in config["channels"].items()), flush=True)


@bot.event
async def on_message(message):
    if message.author.bot:
        return
    if isinstance(message.channel, discord.DMChannel):
        await handle_user_dm(message)
        return
    if isinstance(message.channel, discord.Thread):
        ticket = tickets.by_thread(message.channel.id)
        if ticket is not None:
            if message.content.startswith(bot.command_prefix):
                await bot.process_commands(message)
                return
            await handle_staff_message(message, ticket)
            return
    await bot.process_commands(message)


@bot.hybrid_command(name="setup", description="Post the support hub in this channel and create the support channels.")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def setup_cmd(ctx):
    if ctx.interaction is not None and not ctx.interaction.response.is_done():
        await ctx.interaction.response.defer(ephemeral=True, thinking=True)
    guild = ctx.guild
    config["channels"]["support"] = ctx.channel.id
    save_config()
    notes = []

    try:
        await ctx.channel.send(view=SupportHub(bot))
    except (discord.Forbidden, discord.HTTPException):
        notes.append("Couldn't post the support hub here (missing Send Messages permission).")

    async def ensure_channel(name, key, topic, private_staff=False):
        current = config["channels"].get(key)
        if current:
            existing = guild.get_channel(int(current))
            if isinstance(existing, discord.TextChannel):
                return existing
        found = discord.utils.get(guild.text_channels, name=name)
        if found is not None:
            config["channels"][key] = found.id
            save_config()
            return found
        overwrites = {}
        if private_staff:
            overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
            role_id = config.get("staff_role_id")
            role = guild.get_role(int(role_id)) if role_id else None
            if role is not None:
                overwrites[role] = staff_overwrite()
        try:
            if overwrites:
                created = await guild.create_text_channel(name, topic=topic, overwrites=overwrites)
            else:
                created = await guild.create_text_channel(name, topic=topic)
        except (discord.Forbidden, discord.HTTPException):
            notes.append(f"Couldn't create #{name} (missing Manage Channels). Create it manually and run `/setchannel target:{key} channel:#channel`.")
            return None
        config["channels"][key] = created.id
        save_config()
        return created

    await ensure_channel("suggestions", "suggestions", "Member suggestions submitted through the 24Brief support hub.")
    await ensure_channel("bug-reports", "bugs", "Bug reports submitted through the 24Brief support hub.")
    await ensure_channel("tickets", "tickets", "Private staff ticket threads created by the 24Brief bot.", private_staff=True)

    if ctx.message is not None:
        try:
            await ctx.message.delete()
        except Exception:
            pass

    lines = [f"24Brief support hub posted in <#{ctx.channel.id}>."]
    for key in ("suggestions", "bugs", "tickets"):
        channel_id = config["channels"].get(key)
        if channel_id:
            lines.append(f"- {key}: <#{channel_id}>")
    if not config.get("staff_role_id"):
        lines.append("Set your staff role with `/setstaff role:@Role` so tickets stay private to staff and they get pinged on new tickets.")
    lines.extend(notes)
    summary = "\n".join(lines)[:1900]
    try:
        if ctx.interaction is not None:
            await ctx.send(summary, ephemeral=True)
        else:
            await ctx.send(summary, delete_after=30)
    except Exception:
        pass


@bot.hybrid_command(name="setstaff", description="Set the staff role that can see and manage support tickets.")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
@app_commands.describe(role="The staff role")
async def setstaff_cmd(ctx, role: discord.Role):
    config["staff_role_id"] = role.id
    save_config()
    notes = []
    tickets_channel = await fetch_channel_safe(config["channels"].get("tickets"))
    if tickets_channel is not None:
        try:
            await tickets_channel.set_permissions(role, overwrite=staff_overwrite())
        except (discord.Forbidden, discord.HTTPException):
            notes.append(f"I couldn't update the permissions on <#{tickets_channel.id}>; give this role access manually.")
    text = f"Staff role set to {role.mention}."
    if notes:
        text += " " + " ".join(notes)
    await ctx.send(text, ephemeral=ctx.interaction is not None)


@bot.hybrid_command(name="setchannel", description="Choose which channel the bot uses for a support feature.")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
@app_commands.describe(target="Which feature: support, suggestions, bugs or tickets", channel="The text channel to use")
async def setchannel_cmd(ctx, target: str, channel: discord.TextChannel):
    key = {"support": "support", "suggestions": "suggestions", "bugs": "bugs", "bug-reports": "bugs", "tickets": "tickets"}.get(str(target).lower())
    if key is None:
        await ctx.send("Usage: `/setchannel target:<support|suggestions|bugs|tickets> channel:#channel`", ephemeral=ctx.interaction is not None)
        return
    config["channels"][key] = channel.id
    save_config()
    await ctx.send(f"{key.capitalize()} channel set to {channel.mention}.", ephemeral=ctx.interaction is not None)


@bot.hybrid_command(name="tickets", description="List open support tickets (staff only).")
@commands.guild_only()
async def tickets_cmd(ctx):
    if not is_staff(ctx.author):
        await ctx.send("Only staff can view tickets.", ephemeral=ctx.interaction is not None)
        return
    open_list = list(tickets.data["open"].values())
    if not open_list:
        await ctx.send("There are no open tickets.", ephemeral=ctx.interaction is not None)
        return
    lines = []
    for t in open_list:
        lines.append(f"**#{int(t['num']):04d}** · {t.get('display_name') or t.get('user_name')} (<@{t['user_id']}>) — {t.get('subject')} · <#{t['thread_id']}>")
    await ctx.send("\n".join(lines)[:1900], ephemeral=ctx.interaction is not None)


@bot.hybrid_command(name="close", description="Close the support ticket in this thread (staff only).")
@commands.guild_only()
@app_commands.describe(reason="Optional reason shared with the member")
async def close_cmd(ctx, reason: str = ""):
    ticket = tickets.by_thread(ctx.channel.id)
    if ticket is None:
        if ctx.interaction is not None:
            await ctx.send("Use this command inside an open ticket thread.", ephemeral=True)
        else:
            await ctx.send("Use this command inside an open ticket thread.", delete_after=10)
        return
    if not is_staff(ctx.author):
        await ctx.send("Only staff can close tickets.", ephemeral=ctx.interaction is not None)
        return
    if ctx.interaction is not None:
        await ctx.interaction.response.defer(ephemeral=True, thinking=True)
    ok = await close_ticket(bot, ticket["num"], ctx.author, reason)
    text = f"Ticket #{int(ticket['num']):04d} closed." if ok else "This ticket is already closed."
    if ctx.interaction is not None:
        await ctx.send(text, ephemeral=True)
    else:
        try:
            await ctx.send(text, delete_after=15)
        except Exception:
            pass


for _name in ("setup", "setstaff", "setchannel"):
    _cmd = bot.tree.get_command(_name)
    if _cmd is not None:
        _cmd.default_permissions = discord.Permissions(manage_guild=True)


@app_commands.describe(title="Short title for your suggestion", details="Describe the feature or improvement you want")
@bot.tree.command(name="suggestion", description="Send a suggestion to the 24Brief developers.")
async def suggestion_cmd(interaction: discord.Interaction, title: app_commands.Range[str, 1, 100], details: app_commands.Range[str, 1, 1000]):
    await interaction.response.defer(ephemeral=True, thinking=True)
    await submit_suggestion(interaction, title, details)


@app_commands.describe(title="What went wrong?", steps="Steps to reproduce the bug", device="Browser and device you used", screenshot="Optional link to a screenshot")
@bot.tree.command(name="bugreport", description="Report a bug in 24Brief.")
async def bugreport_cmd(
    interaction: discord.Interaction,
    title: app_commands.Range[str, 1, 100],
    steps: app_commands.Range[str, 1, 1000],
    device: app_commands.Range[str, 1, 100],
    screenshot: Optional[str] = None,
):
    await interaction.response.defer(ephemeral=True, thinking=True)
    await submit_bug_report(interaction, title, steps, device, screenshot or "")


@app_commands.describe(subject="Short summary of your issue", issue="Describe your issue in detail")
@bot.tree.command(name="ticket", description="Open a private support ticket with the 24Brief staff team.")
async def ticket_cmd(interaction: discord.Interaction, subject: app_commands.Range[str, 1, 100], issue: app_commands.Range[str, 1, 1000]):
    await interaction.response.defer(ephemeral=True, thinking=True)
    await open_ticket_flow(interaction, subject, issue)


@bot.tree.command(name="help", description="Show all 24Brief bot commands.")
async def help_cmd(interaction: discord.Interaction):
    embed = discord.Embed(
        title="24Brief Bot · Commands",
        description="Everything you can do with the 24Brief bot. Members can also use the buttons in the support hub.",
        color=COLOR_AMBER,
    )
    embed.add_field(
        name="Everyone",
        value=(
            "`/suggestion` — submit a suggestion to the developers\n"
            "`/bugreport` — report a bug with steps, browser/device and an optional screenshot link\n"
            "`/ticket` — open a private support ticket; staff reply in your DMs with the bot\n"
            "`/help` — show this command list"
        ),
        inline=False,
    )
    embed.add_field(
        name="Staff",
        value=(
            "`/tickets` — list all open tickets\n"
            "`/close [reason]` — close the ticket in the current thread"
        ),
        inline=False,
    )
    embed.add_field(
        name="Admins",
        value=(
            "`/setup` — post the support hub in the current channel and create the support channels\n"
            "`/setstaff role` — pick the staff role for tickets\n"
            "`/setchannel target channel` — choose the support, suggestions, bugs or tickets channel"
        ),
        inline=False,
    )
    embed.set_footer(text="24Brief Support")
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.error
async def on_app_command_error(interaction, error):
    if isinstance(error, app_commands.CommandInvokeError):
        error = error.original
    if isinstance(error, app_commands.CheckFailure):
        text = "You don't have permission to use this command."
    else:
        text = "Something went wrong while running that command. Please try again."
        print("App command error:", repr(error), flush=True)
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except Exception:
        pass


def main():
    token = resolve_token()
    if not token:
        print("No bot token found.", flush=True)
        print("Run the bot setup or put your token in bot24.json as \"token\", or set DISCORD_BOT_TOKEN.", flush=True)
        sys.exit(1)
    bot.run(token)


if __name__ == "__main__":
    main()
