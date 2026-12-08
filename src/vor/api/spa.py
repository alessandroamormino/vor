from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class SPAStaticFiles(StaticFiles):
    """Static files with an index.html fallback for client-side routes.

    The fallback only ever serves index.html, so it cannot leak other files, and it never
    applies under /v1 so API typos stay 404s.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or path == "v1" or path.startswith("v1/"):
                raise
            return await super().get_response("index.html", scope)
