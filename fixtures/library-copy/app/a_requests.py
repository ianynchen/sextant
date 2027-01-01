import requests


def a():
    return requests.get("http://x/requests-get")


def b():
    s = requests.Session()
    return s.post("http://x/requests-session")
