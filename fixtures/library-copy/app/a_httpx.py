import httpx


def a():
    return httpx.get("http://x/httpx-get")


async def b():
    async with httpx.AsyncClient() as c:
        return await c.post("http://x/httpx-client")
