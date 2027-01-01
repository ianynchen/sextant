from celery import Celery, shared_task

app = Celery("app")


@app.task(name="celery-task")
def t(x):
    return x


@shared_task(name="celery-shared")
def u(x):
    return x


def a():
    t.delay(1)
