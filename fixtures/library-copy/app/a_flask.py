import flask_restx
from flask import Blueprint, Flask
from flask_restful import Api, Resource

app = Flask(__name__)
bp = Blueprint("b", __name__, url_prefix="/v1")


@app.route("/flask-app")
def a():
    return "1"


@bp.route("/flask-bp")
def b():
    return "1"


app.register_blueprint(bp)


class R(Resource):
    def get(self):
        return 1


Api(app).add_resource(R, "/flask-restful")
x = flask_restx.Api(app)


@x.route("/flask-restx")
class X(flask_restx.Resource):
    def get(self):
        return 1
