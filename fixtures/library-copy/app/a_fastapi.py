from fastapi import APIRouter, FastAPI

app = FastAPI()
r = APIRouter(prefix="/v1")


@app.get("/fastapi-app")
def a():
    return 1


@r.post("/fastapi-router")
def b():
    return 1


app.include_router(r)
