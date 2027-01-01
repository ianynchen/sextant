import aiohttp
from aiohttp import web


async def a():
    async with aiohttp.ClientSession() as s, s.get("http://x/aiohttp-get") as r:
        return await r.json()


async def h(request):
    return web.Response()


app = web.Application()
app.router.add_get("/aiohttp-server", h)
