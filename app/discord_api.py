"""The few Discord REST calls the web UI needs (login + role lookups)."""
import httpx

from . import config

API = "https://discord.com/api/v10"
OAUTH_SCOPES = "identify guilds.members.read"


def authorize_url(state: str) -> str:
    q = httpx.QueryParams({
        "client_id": config.DISCORD_CLIENT_ID, "response_type": "code", "scope": OAUTH_SCOPES,
        "redirect_uri": f"{config.PUBLIC_URL}/auth/callback", "state": state, "prompt": "none",
    })
    return f"https://discord.com/oauth2/authorize?{q}"


async def exchange_code(code: str) -> str:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(f"{API}/oauth2/token", data={
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": f"{config.PUBLIC_URL}/auth/callback",
        }, auth=(config.DISCORD_CLIENT_ID, config.DISCORD_CLIENT_SECRET))
        r.raise_for_status()
        return r.json()["access_token"]


async def oauth_member(token: str) -> dict | None:
    """The logged-in user's member object in our guild (includes role ids), or None."""
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(f"{API}/users/@me/guilds/{config.GUILD_ID}/member",
                        headers={"Authorization": f"Bearer {token}"})
        return r.json() if r.status_code == 200 else None


async def bot_member_roles(user_id: str) -> list[str] | None:
    """Fresh role ids via the bot token, used before sensitive actions. None = not a member."""
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(f"{API}/guilds/{config.GUILD_ID}/members/{user_id}",
                        headers={"Authorization": f"Bot {config.DISCORD_TOKEN}"})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json().get("roles", [])


async def guild_roles() -> list[dict]:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(f"{API}/guilds/{config.GUILD_ID}/roles",
                        headers={"Authorization": f"Bot {config.DISCORD_TOKEN}"})
        r.raise_for_status()
        roles = [x for x in r.json() if x["name"] != "@everyone" and not x.get("managed")]
        return sorted(roles, key=lambda x: -x["position"])
