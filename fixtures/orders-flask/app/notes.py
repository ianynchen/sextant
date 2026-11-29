from flask import request
from flask_restful import Api, Resource

api = Api(prefix="/api")


class NoteList(Resource):
    def get(self) -> dict[str, str]:
        return {"page": request.args.get("page", "1")}

    def post(self) -> dict[str, str]:
        return {"status": "created"}


class Note(Resource):
    def get(self, note_id: int) -> dict[str, int]:
        return {"id": note_id}

    def delete(self, note_id: int) -> dict[str, int]:
        return {"id": note_id}


api.add_resource(NoteList, "/notes")
api.add_resource(Note, "/notes/<int:note_id>")
