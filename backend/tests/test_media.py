"""Upload validation, storage, orientation and previews (FR01-FR03, AC01, AC03)."""

import hashlib
import io

from PIL import Image

from app.media import to_canonical
from conftest import (
    OCTET_HEADERS,
    PNG_HEADERS,
    make_jpeg,
    make_png,
    media_files,
    png_with_declared_size,
    upload,
)


def error_code(response) -> str:
    return response.json()["error"]["code"]


# --- Valid uploads -----------------------------------------------------------


def test_valid_jpeg_is_stored_byte_exact(client, settings):
    data = make_jpeg()
    response = upload(client, data)
    assert response.status_code == 201
    body = response.json()
    assert body["format"] == "jpeg"
    assert (body["width"], body["height"]) == (64, 48)
    assert body["size_bytes"] == len(data)
    assert body["sha256"] == hashlib.sha256(data).hexdigest()
    assert body["display_name"] == "photo.jpg"
    stored = settings.media_dir / f"{body['id']}.jpg"
    assert stored.read_bytes() == data  # original preserved exactly


def test_valid_png_accepted(client):
    response = upload(client, make_png(), "image.png", PNG_HEADERS)
    assert response.status_code == 201
    assert response.json()["format"] == "png"


def test_octet_stream_and_missing_filename_accepted(client):
    response = upload(client, make_jpeg(), None, OCTET_HEADERS)
    assert response.status_code == 201
    assert response.json()["display_name"] == "upload"


def test_media_can_be_read_back(client):
    media = upload(client, make_jpeg()).json()
    response = client.get(f"/api/media/{media['id']}")
    assert response.status_code == 200
    assert response.json() == media


def test_display_name_is_sanitised(client):
    response = upload(client, make_jpeg(), "../../etc/evil\x00name.jpg")
    assert response.status_code == 201
    assert response.json()["display_name"] == "evilname.jpg"


# --- Orientation, preview and metadata (FR03) ---------------------------


def exif_with(orientation: int | None = None, make: str | None = None) -> Image.Exif:
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    if make:
        exif[0x010F] = make
    return exif


def test_exif_rotation_is_applied_to_dimensions_and_preview(client):
    # Orientation 6 = rotate 90 degrees clockwise to display: 64x48 becomes 48x64.
    media = upload(client, make_jpeg(64, 48, exif_with(orientation=6))).json()
    assert (media["width"], media["height"]) == (48, 64)
    preview = Image.open(io.BytesIO(client.get(f"/api/media/{media['id']}/preview").content))
    assert preview.size == (48, 64)


def test_preview_is_metadata_free_jpeg_while_original_keeps_metadata(client, settings):
    buffer = io.BytesIO()
    comment = b"Private camera comment"
    Image.new("RGB", (64, 48)).save(
        buffer, format="JPEG", exif=exif_with(orientation=1, make="TestCamera"), comment=comment
    )
    data = buffer.getvalue()
    media = upload(client, data).json()

    response = client.get(f"/api/media/{media['id']}/preview")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    preview = Image.open(io.BytesIO(response.content))
    assert len(preview.getexif()) == 0
    assert "icc_profile" not in preview.info
    assert "comment" not in preview.info

    original_path = settings.media_dir / f"{media['id']}.jpg"
    assert original_path.read_bytes() == data
    original = Image.open(original_path)
    assert original.getexif()[0x010F] == "TestCamera"
    assert original.info["comment"] == comment


def test_large_image_preview_is_downscaled(client):
    media = upload(client, make_png(3000, 1000), "wide.png", PNG_HEADERS).json()
    preview = Image.open(io.BytesIO(client.get(f"/api/media/{media['id']}/preview").content))
    assert max(preview.size) == 2048
    assert abs(preview.size[0] / preview.size[1] - 3.0) < 0.01  # aspect ratio kept


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def preview_of(client, media_id: str) -> Image.Image:
    return Image.open(io.BytesIO(client.get(f"/api/media/{media_id}/preview").content)).convert("RGB")


def near(pixel, expected, tolerance=12) -> bool:  # previews are JPEG, so allow small differences
    return all(abs(a - b) <= tolerance for a, b in zip(pixel, expected))


def test_transparent_png_is_flattened_onto_white(client):
    # Left half fully transparent but storing red underneath; right half opaque blue.
    image = Image.new("RGBA", (64, 48), (0, 0, 255, 255))
    image.paste((255, 0, 0, 0), (0, 0, 32, 48))
    media = upload(client, png_bytes(image), "alpha.png", PNG_HEADERS).json()
    preview = preview_of(client, media["id"])
    assert near(preview.getpixel((8, 24)), (255, 255, 255))  # white, not the hidden red
    assert near(preview.getpixel((56, 24)), (0, 0, 255))


def test_semi_transparent_png_is_blended_with_white(client):
    image = Image.new("RGBA", (64, 48), (0, 0, 0, 128))  # half-transparent black
    media = upload(client, png_bytes(image), "half.png", PNG_HEADERS).json()
    assert near(preview_of(client, media["id"]).getpixel((32, 24)), (127, 127, 127))


def test_palette_png_transparency_is_flattened_onto_white(client):
    image = Image.new("P", (64, 48), 0)
    image.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762)  # index 0 red, index 1 blue
    image.paste(1, (32, 0, 64, 48))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", transparency=0)  # index 0 is transparent
    media = upload(client, buffer.getvalue(), "palette.png", PNG_HEADERS).json()
    preview = preview_of(client, media["id"])
    assert near(preview.getpixel((8, 24)), (255, 255, 255))
    assert near(preview.getpixel((56, 24)), (0, 0, 255))


def test_canonical_image_is_the_preview_content():
    image = Image.new("LA", (40, 40), (0, 0))  # fully transparent greyscale
    canonical = to_canonical(image)
    assert canonical.mode == "RGB"
    assert canonical.getpixel((20, 20)) == (255, 255, 255)


# --- Rejections (AC01) -------------------------------------------------------


def test_unsupported_format_rejected(client, settings):
    gif = io.BytesIO()
    Image.new("RGB", (40, 40)).save(gif, format="GIF")
    response = upload(client, gif.getvalue(), "x.gif", OCTET_HEADERS)
    assert response.status_code == 415
    assert error_code(response) == "UNSUPPORTED_FORMAT"
    assert media_files(settings) == []


def test_heic_rejected_with_export_guidance(client):
    heic_header = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64
    response = upload(client, heic_header, "IMG_0001.HEIC", OCTET_HEADERS)
    assert response.status_code == 415
    assert "HEIC" in response.json()["error"]["message"]


def test_misleading_extension_rejected(client):
    response = upload(client, make_png(), "holiday.jpg", PNG_HEADERS)
    assert response.status_code == 422
    assert error_code(response) == "FORMAT_MISMATCH"


def test_truncated_jpeg_rejected_as_corrupted(client, settings):
    data = make_jpeg(200, 200)
    response = upload(client, data[: len(data) // 2])
    assert response.status_code == 422
    assert error_code(response) == "CORRUPTED_IMAGE"
    assert media_files(settings) == []


def test_garbage_with_jpeg_signature_rejected(client):
    response = upload(client, b"\xff\xd8\xff" + b"not really an image" * 20)
    assert response.status_code == 422
    assert error_code(response) == "CORRUPTED_IMAGE"


def test_empty_body_rejected(client):
    response = upload(client, b"")
    assert response.status_code == 422
    assert error_code(response) == "VALIDATION_ERROR"


def test_too_small_image_rejected(client):
    response = upload(client, make_jpeg(16, 16))
    assert response.status_code == 422
    assert error_code(response) == "DIMENSIONS_OUT_OF_RANGE"


def test_too_large_dimensions_rejected(client):
    response = upload(client, make_png(6001, 40), "wide.png", PNG_HEADERS)
    assert response.status_code == 422
    assert error_code(response) == "DIMENSIONS_OUT_OF_RANGE"


def test_decompression_bomb_rejected_before_decoding(client, settings):
    bomb = png_with_declared_size(50_000, 50_000)  # ~200 bytes claiming 2.5 gigapixels
    assert len(bomb) < 1000
    response = upload(client, bomb, "bomb.png", PNG_HEADERS)
    assert response.status_code == 422
    assert error_code(response) == "DIMENSIONS_OUT_OF_RANGE"
    assert media_files(settings) == []


def test_maximum_supported_dimensions_accepted(client):
    response = upload(client, make_png(6000, 6000), "max.png", PNG_HEADERS)
    assert response.status_code == 201
    assert (response.json()["width"], response.json()["height"]) == (6000, 6000)


def test_wrong_content_type_rejected(client):
    response = upload(client, make_jpeg(), "photo.jpg", {"Content-Type": "text/plain"})
    assert response.status_code == 415
    assert error_code(response) == "UNSUPPORTED_FORMAT"


def test_unknown_media_returns_404(client):
    response = client.get("/api/media/0123456789abcdef0123456789abcdef")
    assert response.status_code == 404
    assert error_code(response) == "NOT_FOUND"


def test_malformed_media_id_returns_validation_error(client):
    response = client.get("/api/media/not-a-uuid")
    assert response.status_code == 422
    assert error_code(response) == "VALIDATION_ERROR"


def test_16bit_grayscale_png_scales_full_range():
    import numpy as np

    pixels = np.array([[0, 256, 32768, 65535]], dtype=np.uint16)
    buffer = io.BytesIO()
    Image.fromarray(pixels).save(buffer, format="PNG")
    buffer.seek(0)
    with Image.open(buffer) as image:
        assert list(to_canonical(image).get_flattened_data()) == [(0, 0, 0), (1, 1, 1), (128, 128, 128), (255, 255, 255)]


def test_16bit_grayscale_transparency_is_flattened_before_quantisation():
    import numpy as np

    pixels = np.array([[32768, 32769]], dtype=np.uint16)
    buffer = io.BytesIO()
    Image.fromarray(pixels).save(buffer, format="PNG", transparency=32768)
    buffer.seek(0)
    with Image.open(buffer) as image:
        assert list(to_canonical(image).get_flattened_data()) == [(255, 255, 255), (128, 128, 128)]


def test_tiff_is_rejected_even_with_jpeg_filename(client, settings):
    buffer = io.BytesIO()
    Image.new("I", (64, 48)).save(buffer, format="TIFF")
    response = upload(client, buffer.getvalue(), "photo.jpg")
    assert response.status_code == 415
    assert error_code(response) == "UNSUPPORTED_FORMAT"
    assert media_files(settings) == []


def test_preview_database_path_cannot_expose_other_files(client, settings):
    from app.db import connect

    first = upload(client, make_jpeg()).json()
    second = upload(client, make_png(), "second.png", PNG_HEADERS).json()
    conn = connect(settings.db_path)
    try:
        for name in ("../optivaryn.db", second["id"] + ".jpg", first["id"] + ".jpg", "other.preview.jpg"):
            conn.execute("UPDATE media SET preview_name = ? WHERE id = ?", (name, first["id"]))
            response = client.get(f"/api/media/{first['id']}/preview")
            assert response.status_code == 404
            assert error_code(response) == "NOT_FOUND"
    finally:
        conn.close()


def test_preview_symlink_cannot_expose_original(client, settings):
    import pytest

    media = upload(client, make_jpeg()).json()
    original = settings.media_dir / (media["id"] + ".jpg")
    preview = settings.media_dir / (media["id"] + ".preview.jpg")
    preview.unlink()
    try:
        preview.symlink_to(original)
    except (OSError, NotImplementedError):
        pytest.skip("Creating symbolic links is unavailable for this account")
    response = client.get(f"/api/media/{media['id']}/preview")
    assert response.status_code == 404
    assert error_code(response) == "NOT_FOUND"


def test_preview_missing_file_returns_json_404(client, settings):
    media = upload(client, make_jpeg()).json()
    (settings.media_dir / (media["id"] + ".preview.jpg")).unlink()
    response = client.get(f"/api/media/{media['id']}/preview")
    assert response.status_code == 404
    assert error_code(response) == "NOT_FOUND"


def test_preview_supports_range_requests(client):
    media = upload(client, make_jpeg()).json()
    url = f"/api/media/{media['id']}/preview"
    full = client.get(url)
    partial = client.get(url, headers={"Range": "bytes=0-7"})
    assert full.status_code == 200
    assert partial.status_code == 206
    assert partial.content == full.content[:8]
    assert partial.headers["content-type"] == "image/jpeg"
    assert partial.headers["cache-control"] == "no-store"
    assert partial.headers["content-range"] == f"bytes 0-7/{len(full.content)}"
