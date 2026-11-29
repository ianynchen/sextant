from flask import Blueprint, request
from flask_restx import Api, Namespace, Resource

tags_bp = Blueprint("tags_api", __name__, url_prefix="/api/v2")
api = Api(tags_bp, doc=False)
tags = Namespace("tags")


@tags.route("")
class TagList(Resource):
    def get(self) -> dict[str, str]:
        return {"q": request.args.get("q", "")}

    def post(self) -> dict[str, str]:
        return {"status": "created"}


@tags.route("/<int:tag_id>")
class Tag(Resource):
    def get(self, tag_id: int) -> dict[str, int]:
        return {"id": tag_id}

    def delete(self, tag_id: int) -> dict[str, int]:
        return {"id": tag_id}


api.add_namespace(tags, "/tags")
