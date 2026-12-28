import base64
import uuid
from io import BytesIO

from PIL import Image, ImageOps
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

MAX_SIZE = 3 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS floorplan (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    etag TEXT NOT NULL,
    image BLOB NOT NULL
)
"""


def normalize(encoded):
    data = base64.b64decode(encoded, validate=True)
    if len(data) > MAX_SIZE:
        raise ValueError
    with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
        if image.width * image.height > 16_000_000:
            raise ValueError
        image.thumbnail((4096, 4096))
        pixels = ImageOps.exif_transpose(image).convert("RGBA")
        pixels.info.clear()
        output = BytesIO()
        pixels.save(output, "PNG")
        return output.getvalue()


async def update(db, body):
    if body == {"image": None}:
        db.execute("DELETE FROM floorplan")
    else:
        try:
            image = await run_in_threadpool(normalize, body["image"])
        except (KeyError, TypeError, ValueError, OSError, SyntaxError, Image.DecompressionBombError):
            return JSONResponse({"error": "Choose a PNG or JPEG up to 3 MiB and 16 megapixels."}, status_code=400)
        db.execute("INSERT OR REPLACE INTO floorplan VALUES (1, ?, ?)", (f'"{uuid.uuid4()}"', image))
    return JSONResponse({})


def read(db, request):
    row = db.execute("SELECT etag FROM floorplan").fetchone()
    if not row:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    headers = {"Cache-Control": "no-cache", "ETag": row["etag"], "X-Content-Type-Options": "nosniff"}
    if request.headers.get("If-None-Match") == row["etag"]:
        return Response(status_code=304, headers=headers)
    image = db.execute("SELECT image FROM floorplan").fetchone()["image"]
    return Response(image, media_type="image/png", headers=headers)
