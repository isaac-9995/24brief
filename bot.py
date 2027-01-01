import io
import json
import os
import secrets
import sys
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "bot24.json")
TICKETS_PATH = os.path.join(BASE, "tickets24.json")
REPORTS_PATH = os.path.join(BASE, "reports24.json")
DISCORD_JSON_PATH = os.path.join(BASE, "discord.json")


def _fijar_permisos(ruta):
    try:
        os.chmod(ruta, 0o600)
    except OSError:
        pass

COLOR_AMBER = discord.Color(0xF6BE00)
COLOR_MAGENTA = discord.Color(0xC2185B)
COLOR_RED = discord.Color(0xE5484D)
COLOR_CYAN = discord.Color(0x38BDF8)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")

SUPPORT_RESOURCES = ("24Brief", "24Stats")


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
    return cfg


config = load_config()


def save_config():
    data = dict(config)
    if os.environ.get("DISCORD_BOT_TOKEN"):
        data["token"] = None
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    _fijar_permisos(tmp)
    os.replace(tmp, CONFIG_PATH)
    _fijar_permisos(CONFIG_PATH)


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
        _fijar_permisos(tmp)
        os.replace(tmp, self.path)
        _fijar_permisos(self.path)

    def next_number(self):
        return _to_int(self.data.get("seq")) + 1

    def open_ticket(self, number, user, category, subject, issue):
        record = {
            "num": int(number),
            "user_id": str(user.id),
            "user_name": str(user.name),
            "display_name": str(getattr(user, "display_name", user.name)),
            "category": category,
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


def save_report(kind, user, fields):
    item = {
        "id": secrets.token_hex(6),
        "kind": kind,
        "ts": utcnow(),
        "user_id": str(user.id),
        "user_name": str(user.name),
        "display_name": str(getattr(user, "display_name", user.name)),
    }
    item.update(fields)
    data = []
    try:
        with open(REPORTS_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, list):
            data = d
    except Exception:
        pass
    data.append(item)
    data = data[-500:]
    tmp = REPORTS_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        _fijar_permisos(tmp)
        os.replace(tmp, REPORTS_PATH)
        _fijar_permisos(REPORTS_PATH)
    except Exception:
        pass
    return item

STATUS = {"connected": False, "user": None, "error": None}


def staff_guild():
    guild = bot.get_guild(GUILD_ID) if GUILD_ID else None
    if guild is None and bot.guilds:
        guild = bot.guilds[0]
    return guild


def is_staff(user):
    member = user
    if not isinstance(member, discord.Member):
        guild = staff_guild()
        if guild is not None:
            member = guild.get_member(getattr(user, "id", 0))
    if not isinstance(member, discord.Member):
        return False
    try:
        perms = member.guild_permissions
        if perms.administrator or perms.manage_guild or perms.manage_channels or perms.manage_messages:
            return True
    except Exception:
        pass
    role_id = config.get("staff_role_id")
    if role_id:
        return any(getattr(r, "id", None) == int(role_id) for r in getattr(member, "roles", []))
    return False


async def staff_recipients():
    guild = staff_guild()
    if guild is None:
        return []
    found = {}
    for member in guild.members:
        if not member.bot and is_staff(member):
            found[member.id] = member
    if not found:
        try:
            async for member in guild.fetch_members(limit=None):
                if not member.bot and is_staff(member):
                    found[member.id] = member
        except (discord.ClientException, discord.HTTPException):
            pass
    if not found and guild.owner_id:
        try:
            owner = guild.get_member(guild.owner_id) or await guild.fetch_member(guild.owner_id)
            if owner is not None and not owner.bot:
                found[owner.id] = owner
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass
    return list(found.values())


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


async def send_dm(user, **kwargs):
    try:
        await user.send(**kwargs)
        return True
    except (discord.Forbidden, discord.HTTPException):
        return False


async def download_uploads(attachments):
    blobs = []
    for attachment in attachments or ():
        try:
            data = await attachment.read()
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            continue
        blobs.append((attachment.filename or "file", data))
    return blobs


def build_files(blobs):
    return [discord.File(io.BytesIO(data), filename=name) for name, data in blobs]


async def deliver_to_staff(embed, attachments=(), view=None):
    recipients = await staff_recipients()
    if not recipients:
        return 0
    attachments = list(attachments or [])
    blobs = await download_uploads(attachments) if attachments else []
    delivered = 0
    for member in recipients:
        files = build_files(blobs)
        try:
            kwargs = {"embed": embed}
            if view is not None:
                kwargs["view"] = view
            if files:
                kwargs["files"] = files
            await member.send(**kwargs)
            delivered += 1
            continue
        except discord.Forbidden:
            continue
        except discord.HTTPException:
            if not files:
                continue
        fallback = embed.copy()
        links = "\n".join(f"[{a.filename or 'file'}]({a.url})" for a in attachments)
        fallback.add_field(name="Attachments", value=links[:1024], inline=False)
        try:
            if view is not None:
                await member.send(embed=fallback, view=view)
            else:
                await member.send(embed=fallback)
            delivered += 1
        except (discord.Forbidden, discord.HTTPException):
            continue
    return delivered


def resource_options():
    return [discord.SelectOption(label=name, value=name) for name in SUPPORT_RESOURCES]


ROLE_GUIDE = (
    (
        "Development Team Roles",
        (
            ("Isaac", "Creator and main developer of 24Brief; leads development, builds core features, and decides what gets added."),
            ("Sweet_Kid", "Owner of AeroNav, the main partner of 24Brief; provides the charts that power 24Brief."),
            ("Awdev", "Host and second developer of 24Brief; runs the servers, ships features and fixes bugs."),
            ("Assistant Developers", "Newer members of the development team who are on trial or are getting used to 24Brief's code."),
        ),
    ),
    (
        "Staff Team Roles",
        (
            ("Admin miau", "The people in charge of the server and all its workings."),
            ("Mod", "Moderators capable of dishing out consequences if something bad happens."),
            ("ATC24 Staff", "Staff members from ATC24 who are not to be pinged in any scenario."),
        ),
    ),
    (
        "General Member Roles",
        (
            ("Testers", "Help test out new 24Brief features and updates before release."),
        ),
    ),
)


def build_roles_embed(guild):
    by_name = {role.name.lower(): role for role in guild.roles}
    used = set()
    blocks = []
    for heading, entries in ROLE_GUIDE:
        lines = []
        for name, description in entries:
            role = by_name.get(name.lower())
            if role is None or role.id in used:
                continue
            used.add(role.id)
            lines.append(f"• {role.mention} — {description}")
        if lines:
            blocks.append(f"**{heading}:**\n" + "\n".join(lines))
    return discord.Embed(title="📜 24Brief Roles 📜", description="\n\n".join(blocks)[:4096], color=COLOR_AMBER)


def invalid_images(attachments):
    bad = []
    for attachment in attachments:
        name = (attachment.filename or "").lower()
        if name.endswith(IMAGE_EXTS):
            continue
        if (attachment.content_type or "").lower() in IMAGE_TYPES:
            continue
        bad.append(attachment.filename or "file")
    return bad


async def report_modal_error(interaction, exc):
    text = f"Couldn't open the form: `{str(exc)[:300]}`"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except Exception:
        pass


def ticket_staff_embed(ticket):
    subject = ticket.get("subject") or "Support request"
    embed = discord.Embed(
        title=f"Ticket #{int(ticket['num']):04d} · {subject}",
        description=str(ticket.get("issue") or "-")[:4000],
        color=COLOR_AMBER,
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="Category / Resource", value=str(ticket.get("category") or "Other / General")[:1024], inline=True)
    embed.add_field(
        name="Opened by",
        value=f"<@{ticket['user_id']}> · {ticket.get('display_name') or ticket.get('user_name') or ''}"[:1024],
        inline=True,
    )
    embed.set_footer(text="24Brief Support · Reply or close with the buttons below")
    return embed


async def submit_suggestion(interaction, title, resource, details, ref_images, concept_images):
    title = str(title or "").strip()[:100] or "Suggestion"
    resource = str(resource or "").strip()[:100] or "24Brief"
    details = str(details or "").strip()[:1000] or "-"
    ref_images = list(ref_images or [])
    concept_images = list(concept_images or [])
    if not ref_images:
        await interaction.followup.send("Please attach at least one reference picture (PNG, JPG, WEBP or GIF).", ephemeral=True)
        return
    if invalid_images(ref_images + concept_images):
        await interaction.followup.send("Pictures must be **PNG, JPG, WEBP or GIF** images. Please open the form again with valid pictures.", ephemeral=True)
        return
    embed = discord.Embed(title=f"Suggestion · {title}", description=details, color=COLOR_MAGENTA, timestamp=datetime.now(timezone.utc))
    embed.set_author(name=str(interaction.user.display_name), icon_url=interaction.user.display_avatar.url)
    embed.add_field(name="Resource", value=resource, inline=True)
    embed.add_field(name="Submitted by", value=f"<@{interaction.user.id}>", inline=True)
    embed.add_field(name="Reference Pictures", value="\n".join(a.filename or "image" for a in ref_images)[:1024], inline=False)
    if concept_images:
        embed.add_field(name="Visual Concept", value="\n".join(a.filename or "image" for a in concept_images)[:1024], inline=False)
    embed.set_footer(text="Suggestion · 24Brief")
    delivered = await deliver_to_staff(embed, ref_images + concept_images)
    if delivered == 0:
        await interaction.followup.send("I couldn't deliver your suggestion to the staff team right now. Please try again in a moment.", ephemeral=True)
        return
    save_report("suggestion", interaction.user, {
        "title": title,
        "resource": resource,
        "details": details,
        "files": [str(a.filename or "image") for a in ref_images + concept_images],
    })
    receipt = discord.Embed(
        title="Suggestion received",
        description=f"**{title}**\n\nResource: {resource}\n\n{details}",
        color=COLOR_MAGENTA,
        timestamp=datetime.now(timezone.utc),
    )
    receipt.add_field(name="Pictures", value=f"{len(ref_images) + len(concept_images)} attached", inline=True)
    receipt.set_footer(text="24Brief Support")
    sent = await send_dm(interaction.user, embed=receipt)
    extra = "" if sent else " I couldn't DM you the receipt — enable Direct Messages from server members."
    await interaction.followup.send(f"Thanks! Your suggestion was sent to the 24Brief team.{extra}", ephemeral=True)


class SuggestionModal(discord.ui.Modal):
    def __init__(self, bot_client):
        super().__init__(title="Submit a Suggestion", timeout=600)
        self.bot_client = bot_client
        self.title_field = discord.ui.Label(
            text="Suggestion Title",
            description="A short, clear title for your feature idea.",
            component=discord.ui.TextInput(max_length=100),
        )
        self.resource_field = discord.ui.Label(
            text="Resource",
            description="Select the single 24Brief service this suggestion is for.",
            component=discord.ui.Select(placeholder="Choose one resource...", options=resource_options()),
        )
        self.detail_field = discord.ui.Label(
            text="Your Suggestion",
            description="Describe your idea and how it improves the experience.",
            component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000),
        )
        self.ref_field = discord.ui.Label(
            text="Reference Picture (Mandatory)",
            description="Attach 1 to 3 reference images for your suggestion (PNG, JPG, WEBP, GIF).",
            component=discord.ui.FileUpload(required=True, min_values=1, max_values=3),
        )
        self.concept_field = discord.ui.Label(
            text="Visual Concept / Drawn Feature (Optional)",
            description="Optional mockup, sketch, or visual drawing of the feature.",
            component=discord.ui.FileUpload(required=False, min_values=0, max_values=2),
        )
        for item in (self.title_field, self.resource_field, self.detail_field, self.ref_field, self.concept_field):
            self.add_item(item)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        values = self.resource_field.component.values
        await submit_suggestion(
            interaction,
            self.title_field.component.value,
            values[0] if values else "24Brief",
            self.detail_field.component.value,
            self.ref_field.component.values,
            self.concept_field.component.values,
        )


async def submit_bug_report(interaction, resource, user_agent, issue, steps, screenshots):
    resource = str(resource or "").strip()[:100] or "24Brief"
    user_agent = str(user_agent or "").strip()[:400] or "-"
    issue = str(issue or "").strip()[:1000] or "-"
    steps = str(steps or "").strip()[:1000] or "-"
    screenshots = list(screenshots or [])
    if not screenshots:
        await interaction.followup.send("Please attach at least one screenshot (PNG, JPG, WEBP or GIF).", ephemeral=True)
        return
    if invalid_images(screenshots):
        await interaction.followup.send("Screenshots must be **PNG, JPG, WEBP or GIF** images. Please open the form again with valid pictures.", ephemeral=True)
        return
    embed = discord.Embed(title=f"Bug Report · {resource}", color=COLOR_RED, timestamp=datetime.now(timezone.utc))
    embed.set_author(name=str(interaction.user.display_name), icon_url=interaction.user.display_avatar.url)
    embed.add_field(name="Resource", value=resource, inline=True)
    embed.add_field(name="Submitted by", value=f"<@{interaction.user.id}>", inline=True)
    embed.add_field(name="User Agent", value=user_agent[:1024], inline=False)
    embed.add_field(name="The Issue", value=issue[:1024], inline=False)
    embed.add_field(name="Steps to Reproduce", value=steps[:1024], inline=False)
    embed.add_field(name="Screenshots", value="\n".join(a.filename or "image" for a in screenshots)[:1024], inline=False)
    embed.set_footer(text="Bug Report · 24Brief")
    delivered = await deliver_to_staff(embed, screenshots)
    if delivered == 0:
        await interaction.followup.send("I couldn't deliver your bug report to the staff team right now. Please try again in a moment.", ephemeral=True)
        return
    save_report("bug", interaction.user, {
        "resource": resource,
        "user_agent": user_agent,
        "issue": issue,
        "steps": steps,
        "files": [str(a.filename or "image") for a in screenshots],
    })
    receipt = discord.Embed(
        title="Bug report received",
        description=f"**{resource}**\n\n{issue}",
        color=COLOR_RED,
        timestamp=datetime.now(timezone.utc),
    )
    receipt.add_field(name="Steps to Reproduce", value=steps[:1024], inline=False)
    receipt.add_field(name="Screenshots", value=f"{len(screenshots)} attached", inline=True)
    receipt.set_footer(text="24Brief Support")
    sent = await send_dm(interaction.user, embed=receipt)
    extra = "" if sent else " I couldn't DM you the receipt — enable Direct Messages from server members."
    await interaction.followup.send(f"Thanks! Your bug report was sent to the 24Brief team.{extra}", ephemeral=True)


class BugReportModal(discord.ui.Modal):
    def __init__(self, bot_client):
        super().__init__(title="Submit a Bug Report", timeout=600)
        self.bot_client = bot_client
        self.resource_field = discord.ui.Label(
            text="Resource",
            description="Select the single 24Brief service affected by this bug.",
            component=discord.ui.Select(placeholder="Choose one resource...", options=resource_options()),
        )
        self.agent_field = discord.ui.Label(
            text="User Agent",
            description="Open whatismybrowser.com/detect/what-is-my-user-agent or run navigator.userAgent in F12 Console.",
            component=discord.ui.TextInput(max_length=400),
        )
        self.issue_field = discord.ui.Label(
            text="The Issue",
            description="Start with a brief summary on line 1, then explain what happened vs. expected.",
            component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000),
        )
        self.steps_field = discord.ui.Label(
            text="Steps to Reproduce",
            description="Exact steps our developers can follow to reproduce this issue.",
            component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000),
        )
        self.shot_field = discord.ui.Label(
            text="Screenshot / Picture (Mandatory)",
            description="Attach 1 to 3 screenshots showing the bug (PNG, JPG, WEBP, GIF).",
            component=discord.ui.FileUpload(required=True, min_values=1, max_values=3),
        )
        for item in (self.resource_field, self.agent_field, self.issue_field, self.steps_field, self.shot_field):
            self.add_item(item)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        values = self.resource_field.component.values
        await submit_bug_report(
            interaction,
            values[0] if values else "24Brief",
            self.agent_field.component.value,
            self.issue_field.component.value,
            self.steps_field.component.value,
            self.shot_field.component.values,
        )


async def close_ticket(bot_client, number, closed_by, reason=""):
    by_name = getattr(closed_by, "display_name", None) or getattr(closed_by, "name", None) or "Staff"
    ticket = tickets.close_ticket(number, by_name, reason)
    if ticket is None:
        return False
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
        self.category_field = discord.ui.Label(
            text="Category / Resource",
            description="Choose what your support ticket is about.",
            component=discord.ui.Select(placeholder="Select a category...", options=resource_options()),
        )
        self.subject_field = discord.ui.Label(
            text="Subject",
            description="Short summary of your inquiry or issue.",
            component=discord.ui.TextInput(max_length=100),
        )
        self.issue_field = discord.ui.Label(
            text="Inquiry / Issue Details",
            description="Provide all details so our staff team can assist you quickly.",
            component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000),
        )
        self.image_field = discord.ui.Label(
            text="Supporting Image (Optional)",
            description="Optionally attach up to 3 screenshots (PNG, JPG, WEBP, GIF).",
            component=discord.ui.FileUpload(required=False, min_values=0, max_values=3),
        )
        for item in (self.category_field, self.subject_field, self.issue_field, self.image_field):
            self.add_item(item)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        values = self.category_field.component.values
        await open_ticket_flow(
            interaction,
            values[0] if values else "24Brief",
            self.subject_field.component.value,
            self.issue_field.component.value,
            self.image_field.component.values,
        )


async def open_ticket_flow(interaction, category, subject, issue, images=()):
    user = interaction.user
    existing = tickets.by_user(user.id)
    if existing is not None:
        await interaction.followup.send(
            f"You already have an open ticket (**#{int(existing['num']):04d}** — {existing.get('subject')}). Reply to the bot in your Direct Messages to talk with staff.",
            ephemeral=True,
        )
        return
    images = list(images or [])
    if images and invalid_images(images):
        await interaction.followup.send("Supporting images must be **PNG, JPG, WEBP or GIF** images. Please open the form again with valid pictures.", ephemeral=True)
        return
    category = str(category or "").strip()[:100] or "24Brief"
    subject = str(subject or "").strip()[:100] or "Support request"
    issue = str(issue or "").strip()[:1000] or "-"
    number = tickets.next_number()
    draft = {
        "num": number,
        "user_id": str(user.id),
        "user_name": str(user.name),
        "display_name": str(user.display_name),
        "category": category,
        "subject": subject,
        "issue": issue,
    }
    embed = ticket_staff_embed(draft)
    if images:
        embed.add_field(name="Supporting Images", value="\n".join(a.filename or "image" for a in images)[:1024], inline=False)
    view = TicketDmView(interaction.client, number)
    interaction.client.add_view(view)
    delivered = await deliver_to_staff(embed, images, view)
    if delivered == 0:
        await interaction.followup.send("I couldn't deliver your ticket to the staff team right now. Please try again in a moment.", ephemeral=True)
        return
    tickets.open_ticket(number, user, category, subject, issue)
    opened = discord.Embed(
        title=f"Ticket #{number:04d} opened",
        description=f"**{subject}**\n{issue}\n\nA member of the staff team will respond right here in this Direct Message. Just type below to reply. You can send screenshots and files too.",
        color=COLOR_AMBER,
        timestamp=datetime.now(timezone.utc),
    )
    opened.add_field(name="Category / Resource", value=category[:1024], inline=True)
    opened.add_field(name="Status", value="Open", inline=True)
    opened.set_footer(text="24Brief Support")
    dm_ok = await send_dm(user, embed=opened)
    text = f"Ticket **#{number:04d}** created."
    if dm_ok:
        text += " Check your Direct Messages with the bot — staff will reply there."
    else:
        text += " I couldn't DM you: enable **Direct Messages from server members** so staff can reach you."
    await interaction.followup.send(text, ephemeral=True)


class TicketReplyModal(discord.ui.Modal):
    def __init__(self, bot_client, number):
        super().__init__(title=f"Reply · Ticket #{int(number):04d}", timeout=600)
        self.bot_client = bot_client
        self.number = int(number)
        self.reply_field = discord.ui.Label(
            text="Reply",
            description="Your reply will be sent to the member in Direct Messages.",
            component=discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1000),
        )
        self.add_item(self.reply_field)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not is_staff(interaction.user):
            await interaction.followup.send("Only staff can reply to tickets.", ephemeral=True)
            return
        ticket = tickets.data["open"].get(str(self.number))
        if ticket is None:
            await interaction.followup.send(f"Ticket #{self.number:04d} is already closed.", ephemeral=True)
            return
        user = await get_user_safe(ticket.get("user_id"))
        if user is None:
            await interaction.followup.send(f"I couldn't find the member who opened ticket #{self.number:04d}.", ephemeral=True)
            return
        text = str(self.reply_field.component.value or "").strip()[:1000] or "-"
        by_name = getattr(interaction.user, "display_name", None) or getattr(interaction.user, "name", None) or "Staff"
        embed = discord.Embed(
            title=f"Ticket #{self.number:04d} · Staff reply",
            description=text,
            color=COLOR_AMBER,
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="Replied by", value=str(by_name)[:1024], inline=True)
        embed.add_field(name="Subject", value=str(ticket.get("subject") or "Support request")[:1024], inline=True)
        embed.set_footer(text="24Brief Support · Reply to this message to continue")
        ok = await send_dm(user, embed=embed)
        if ok:
            await interaction.followup.send(f"Your reply was sent to <@{ticket['user_id']}> in Direct Messages.", ephemeral=True)
        else:
            await interaction.followup.send(f"I couldn't DM <@{ticket['user_id']}> — they may have Direct Messages from server members disabled.", ephemeral=True)


class TicketReplyButton(discord.ui.Button):
    def __init__(self, bot_client, number):
        super().__init__(custom_id=f"ticket:reply:{int(number)}", label="Reply", style=discord.ButtonStyle.primary)
        self.bot_client = bot_client
        self.number = int(number)

    async def callback(self, interaction):
        if not is_staff(interaction.user):
            await interaction.response.send_message("Only staff can reply to tickets.", ephemeral=True)
            return
        if str(self.number) not in tickets.data["open"]:
            await interaction.response.send_message(f"Ticket #{self.number:04d} is already closed.", ephemeral=True)
            return
        try:
            await interaction.response.send_modal(TicketReplyModal(self.bot_client, self.number))
        except Exception as exc:
            print("Reply modal open failed:", repr(exc), flush=True)
            await report_modal_error(interaction, exc)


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
        if ok:
            try:
                await interaction.message.edit(view=None)
            except Exception:
                pass
            try:
                await interaction.followup.send(f"Ticket #{self.number:04d} closed. The member was notified in Direct Messages.", ephemeral=True)
            except Exception:
                pass
        else:
            try:
                await interaction.followup.send(f"Ticket #{self.number:04d} is already closed.", ephemeral=True)
            except Exception:
                pass


class TicketDmView(discord.ui.View):
    def __init__(self, bot_client, number):
        super().__init__(timeout=None)
        self.add_item(TicketReplyButton(bot_client, number))
        self.add_item(CloseTicketButton(bot_client, number))


class HubButton(discord.ui.Button):
    def __init__(self, bot_client, action, label, style):
        super().__init__(custom_id=f"hub:{action}", label=label, style=style)
        self.bot_client = bot_client
        self.action = action

    async def callback(self, interaction):
        if self.action == "suggestion":
            modal = SuggestionModal(self.bot_client)
        elif self.action == "bug":
            modal = BugReportModal(self.bot_client)
        elif self.action == "ticket":
            modal = TicketModal(self.bot_client)
        else:
            return
        try:
            await interaction.response.send_modal(modal)
        except Exception as exc:
            print("Modal open failed:", repr(exc), flush=True)
            await report_modal_error(interaction, exc)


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
        intents.members = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)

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
        self.add_view(SupportHub(self))
        for record in list(tickets.data["open"].values()):
            self.add_view(TicketDmView(self, int(record["num"])))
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
        await message.channel.send(
            "You don't have an open ticket right now. Go to the support hub in the server and press the **Ticket** button (or use `/ticket`), and staff will reply to you right here."
        )
        return
    number = int(ticket["num"])
    text = (message.content or "").strip()
    embed = discord.Embed(
        title=f"Ticket #{number:04d} · {ticket.get('subject') or 'Support request'}",
        description=text[:4000] if text else ("*Attachment*" if message.attachments else "*No text*"),
        color=COLOR_CYAN,
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_author(name=str(message.author.display_name)[:256], icon_url=message.author.display_avatar.url)
    embed.add_field(name="From", value=f"<@{message.author.id}>", inline=True)
    if message.attachments:
        embed.add_field(name="Attachments", value="\n".join(a.filename or "file" for a in message.attachments)[:1024], inline=False)
    embed.set_footer(text="24Brief Support · Use the buttons below to reply or close")
    view = TicketDmView(bot, number)
    delivered = await deliver_to_staff(embed, message.attachments, view)
    if delivered == 0:
        await send_dm(message.author, content="I couldn't deliver your message to the staff team right now. Please try again in a moment.")


@bot.event
async def on_ready():
    STATUS.update(connected=True, user=str(bot.user), error=None)
    names = ", ".join(g.name for g in bot.guilds) or "no servers yet"
    print(f"24Brief bot online as {bot.user} (servers: {names})", flush=True)
    if not config.get("staff_role_id"):
        print("No staff role set; admins and members with Manage Server receive tickets by DM. Set one with /setstaff.", flush=True)


@bot.event
async def on_resumed():
    STATUS["connected"] = True


@bot.event
async def on_disconnect():
    STATUS["connected"] = False


@bot.event
async def on_message(message):
    if message.author.bot:
        return
    if isinstance(message.channel, discord.DMChannel):
        await handle_user_dm(message)
        return
    await bot.process_commands(message)


@bot.hybrid_command(name="setup", description="Post the support hub in this channel.")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def setup_cmd(ctx):
    if ctx.interaction is not None and not ctx.interaction.response.is_done():
        await ctx.interaction.response.defer(ephemeral=True, thinking=True)
    posted = True
    try:
        await ctx.channel.send(view=SupportHub(bot))
    except (discord.Forbidden, discord.HTTPException):
        posted = False
    if ctx.message is not None:
        try:
            await ctx.message.delete()
        except Exception:
            pass
    lines = []
    if posted:
        lines.append(f"24Brief support hub posted in <#{ctx.channel.id}>.")
    else:
        lines.append("Couldn't post the support hub here (missing Send Messages permission).")
    if not config.get("staff_role_id"):
        lines.append("Tickets, suggestions and bug reports are delivered by Direct Message to admins and members with Manage Server. Set a staff role with `/setstaff role:@Role` so those members receive them too. Staff must allow Direct Messages from server members.")
    else:
        lines.append(f"Staff role: <@&{int(config['staff_role_id'])}>. Staff receive tickets by Direct Message — make sure they allow Direct Messages from server members.")
    summary = "\n".join(lines)[:1900]
    try:
        if ctx.interaction is not None:
            await ctx.send(summary, ephemeral=True)
        else:
            await ctx.send(summary, delete_after=30)
    except Exception:
        pass


@bot.hybrid_command(name="setstaff", description="Set the staff role that receives and manages support tickets by DM.")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
@app_commands.describe(role="The staff role")
async def setstaff_cmd(ctx, role: discord.Role):
    config["staff_role_id"] = role.id
    save_config()
    await ctx.send(
        f"Staff role set to {role.mention}. Members with this role receive tickets, suggestions and bug reports in Direct Messages (they must allow DMs from server members).",
        ephemeral=ctx.interaction is not None,
    )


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
        lines.append(
            f"**#{int(t['num']):04d}** · {t.get('display_name') or t.get('user_name')} (<@{t['user_id']}>) — {t.get('subject')} · {t.get('category') or 'Other / General'}"
        )
    await ctx.send("\n".join(lines)[:1900], ephemeral=ctx.interaction is not None)


@bot.hybrid_command(name="close", description="Close an open support ticket and notify the member (staff only).")
@commands.guild_only()
@app_commands.describe(number="Ticket number to close", reason="Optional reason shared with the member")
async def close_cmd(ctx, number: int, reason: str = ""):
    if not is_staff(ctx.author):
        await ctx.send("Only staff can close tickets.", ephemeral=ctx.interaction is not None)
        return
    if ctx.interaction is not None:
        await ctx.interaction.response.defer(ephemeral=True, thinking=True)
    ok = await close_ticket(bot, number, ctx.author, reason)
    text = f"Ticket #{int(number):04d} closed." if ok else f"Ticket #{int(number):04d} is not open."
    if ok:
        if ctx.interaction is not None:
            await ctx.send(text + " The member was notified in Direct Messages.", ephemeral=True)
        else:
            try:
                await ctx.send(text, delete_after=15)
            except Exception:
                pass
    elif ctx.interaction is not None:
        await ctx.send(text, ephemeral=True)
    else:
        try:
            await ctx.send(text, delete_after=15)
        except Exception:
            pass


@bot.hybrid_command(name="roles", description="Post the 24Brief roles guide in this channel.")
@commands.guild_only()
@commands.has_permissions(manage_guild=True)
async def roles_cmd(ctx):
    if ctx.interaction is not None and not ctx.interaction.response.is_done():
        await ctx.interaction.response.defer(ephemeral=True, thinking=True)
    posted = True
    try:
        await ctx.channel.send(embed=build_roles_embed(ctx.guild))
    except (discord.Forbidden, discord.HTTPException):
        posted = False
    if ctx.message is not None:
        try:
            await ctx.message.delete()
        except Exception:
            pass
    text = (
        f"Roles guide posted in <#{ctx.channel.id}>."
        if posted
        else "Couldn't post the roles guide here (missing Send Messages or Embed Links permission)."
    )
    try:
        if ctx.interaction is not None:
            await ctx.send(text, ephemeral=True)
        else:
            await ctx.send(text, delete_after=15)
    except Exception:
        pass


for _name in ("setup", "setstaff", "roles"):
    _cmd = bot.tree.get_command(_name)
    if _cmd is not None:
        _cmd.default_permissions = discord.Permissions(manage_guild=True)


@bot.tree.command(name="suggestion", description="Open the suggestion form for the 24Brief developers.")
async def suggestion_cmd(interaction: discord.Interaction):
    await interaction.response.send_modal(SuggestionModal(bot))


@bot.tree.command(name="bugreport", description="Open the bug report form for 24Brief.")
async def bugreport_cmd(interaction: discord.Interaction):
    await interaction.response.send_modal(BugReportModal(bot))


@bot.tree.command(name="ticket", description="Open the support ticket form for the 24Brief staff team.")
async def ticket_cmd(interaction: discord.Interaction):
    await interaction.response.send_modal(TicketModal(bot))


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
            "`/suggestion` — open the suggestion form for the developers\n"
            "`/bugreport` — open the bug report form with your browser details, steps and screenshots\n"
            "`/ticket` — open the support ticket form; staff reply in your DMs with the bot\n"
            "`/help` — show this command list"
        ),
        inline=False,
    )
    embed.add_field(
        name="Staff",
        value=(
            "`/tickets` — list all open tickets\n"
            "`/close number [reason]` — close a ticket and notify the member in DMs\n"
            "Use the **Reply** and **Close Ticket** buttons on ticket messages in your DMs."
        ),
        inline=False,
    )
    embed.add_field(
        name="Admins",
        value=(
            "`/setup` — post the support hub in the current channel\n"
            "`/roles` — post the roles guide in the current channel\n"
            "`/setstaff role` — pick the staff role that receives tickets and reports by DM"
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
        STATUS["error"] = "missing token"
        print("No bot token found.", flush=True)
        print("Run the bot setup or put your token in bot24.json as \"token\", or set DISCORD_BOT_TOKEN.", flush=True)
        sys.exit(1)
    try:
        bot.run(token)
    except BaseException as exc:
        STATUS.update(connected=False, error=f"{type(exc).__name__}: {str(exc)[:300]}")
        print("Discord bot stopped:", repr(exc), flush=True)
        raise


if __name__ == "__main__":
    main()
