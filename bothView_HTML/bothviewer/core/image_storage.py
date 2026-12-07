"""Post-recording compact JPEG derivatives, explicitly selected per session."""
import json
import os
from pathlib import Path
import tempfile
import time

import cv2

MODES = {"lossless": 1, "compact_half": 2, "compact_quarter": 4}


def bayer_to_bgr(image, pixel_format):
    code = {"BayerRG8": cv2.COLOR_BAYER_BG2BGR,
            "BayerGR8": cv2.COLOR_BAYER_GB2BGR,
            "BayerGB8": cv2.COLOR_BAYER_RG2BGR,
            "BayerBG8": cv2.COLOR_BAYER_GR2BGR}.get(pixel_format)
    if code is None:
        raise ValueError("Unsupported Bayer pixel format")
    return cv2.cvtColor(image, code)


def compact_recording_images(folder, mode):
    divisor = MODES[mode]
    if divisor == 1:
        raise ValueError("Compact mode required")
    folder = Path(folder)
    settings = json.loads((folder / "camera_settings.json").read_text(encoding="utf-8"))
    started = time.monotonic()
    result = dict(mode=mode, format="JPEG", jpeg_quality=90, scale=1 / divisor,
                  converted_frames=0, failed_frames=0, original_bytes=0,
                  stored_bytes=0, errors=[])
    for path in sorted((folder / "images").glob("*.pgm")):
        temporary = None
        try:
            if path.is_symlink():
                raise ValueError("Image must not be a symlink")
            destination = path.with_suffix(".jpg")
            if destination.exists():
                raise ValueError("JPEG already exists; original retained")
            image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if image is None or image.ndim != 2 or str(image.dtype) != "uint8":
                raise ValueError("Expected an 8-bit Bayer image")
            color = bayer_to_bgr(image, settings.get("PixelFormat", "BayerRG8"))
            size = (max(1, image.shape[1] // divisor), max(1, image.shape[0] // divisor))
            color = cv2.resize(color, size, interpolation=cv2.INTER_AREA)
            ok, encoded = cv2.imencode(".jpg", color, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if not ok:
                raise ValueError("JPEG encoding failed")
            fd, temporary = tempfile.mkstemp(prefix=".jpeg-save-", dir=path.parent)
            with os.fdopen(fd, "wb") as output:
                output.write(encoded.tobytes())
                output.flush()
                os.fsync(output.fileno())
            check = cv2.imread(temporary, cv2.IMREAD_COLOR)
            if check is None or check.shape != color.shape:
                raise ValueError("JPEG validation failed")
            # Exclusive creation works on NTFS, APFS and exFAT.
            created = False
            try:
                with destination.open("xb") as output:
                    created = True
                    output.write(encoded.tobytes())
                    output.flush()
                    os.fsync(output.fileno())
                check = cv2.imread(str(destination), cv2.IMREAD_COLOR)
                if check is None or check.shape != color.shape:
                    raise ValueError("Stored JPEG validation failed")
            except Exception:
                if created:
                    destination.unlink(missing_ok=True)
                raise
            old_size = path.stat().st_size
            path.unlink()
            result["converted_frames"] += 1
            result["original_bytes"] += old_size
            result["stored_bytes"] += destination.stat().st_size
        except Exception as exc:
            result["failed_frames"] += 1
            if len(result["errors"]) < 20:
                result["errors"].append(dict(filename=path.name, error=str(exc)))
        finally:
            if temporary:
                Path(temporary).unlink(missing_ok=True)
    result["saved_bytes"] = result["original_bytes"] - result["stored_bytes"]
    result["duration_seconds"] = round(time.monotonic() - started, 3)
    return result
