import requests
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    url: str = "http://x/pydantic-settings"


settings = Settings()


def a():
    return requests.get(settings.url)
