import urllib3


def a():
    return urllib3.PoolManager().request("GET", "http://x/urllib3")
