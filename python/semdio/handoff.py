"""Issue a new archive from a reviewed source, without bundling the scan."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from ._atomic import write_atomic
from .exchange import _json, _sha, export_drawing
from .review import Review, source_digest


def issue(
    drawing, review, source, destination, *, labels=(), formats=("csv", "svg", "dxf")
):
    """Publish an approved drawing. Return the archive digest for a separate receipt."""
    digest = source_digest(source)
    audit = Review.loads(review.dumps(), drawing, digest, labels=labels)
    audit.require_approved(drawing, digest)
    target = Path(destination)
    if target.suffix.lower() != ".zip":
        raise ValueError("Expected a ZIP destination")
    with TemporaryDirectory(dir=target.parent) as folder:
        report = export_drawing(drawing, folder, formats=formats)
        contents = {
            name: (Path(folder) / name).read_bytes() for name in report["files"]
        }
        contents["plant.json"] = _json(drawing.plant).encode()
        contents["review.json"] = audit.dumps().encode()
        manifest = {
            "format": "semdio/handoff/1",
            "source_sha256": digest,
            "files": {k: _sha(data) for k, data in contents.items()},
            "limitations": report["limitations"],
        }
        buffer = BytesIO()
        with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
            for name, data in contents.items():
                archive.writestr(name, data)
            archive.writestr("manifest.json", _json(manifest))
        if digest != source_digest(source):
            raise ValueError("Source changed during export")
        audit.require_approved(drawing, digest)
        payload = buffer.getvalue()
        write_atomic(target, payload, exclusive=True)
    return _sha(payload)
