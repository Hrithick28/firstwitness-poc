"""Privacy safeguards: face blurring, EXIF metadata removal, and retention expiry (Section 3.9)."""

import io
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional
import cv2
import numpy as np
from PIL import Image
from app.config import MEDIA_RETENTION_HOURS, UPLOAD_DIR


_CASCADE_PATH = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"


def process_uploaded_photo(image_bytes: bytes, original_name: str = "scene.jpg") -> Dict:
    """Strip EXIF metadata, blur detected faces, and return stored file path + retention expiry."""
    # Re-encode via Pillow to drop all EXIF / GPS / camera metadata
    pil_img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    arr = np.array(pil_img)
    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)

    faces_blurred = 0
    if _CASCADE_PATH.exists():
        cascade = cv2.CascadeClassifier(str(_CASCADE_PATH))
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(24, 24))
        for (x, y, w, h) in faces:
            roi = bgr[y : y + h, x : x + w]
            ksize = max(15, (w // 3) | 1)
            bgr[y : y + h, x : x + w] = cv2.GaussianBlur(roi, (ksize, ksize), 30)
            faces_blurred += 1

    # Resize large uploads to keep PoC storage light
    h_img, w_img = bgr.shape[:2]
    max_dim = 1280
    if max(h_img, w_img) > max_dim:
        scale = max_dim / float(max(h_img, w_img))
        bgr = cv2.resize(bgr, (int(w_img * scale), int(h_img * scale)))

    out_name = f"redacted_{uuid.uuid4().hex[:10]}.jpg"
    out_path = UPLOAD_DIR / out_name
    cv2.imwrite(str(out_path), bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 85])

    retention_until = (datetime.now(timezone.utc) + timedelta(hours=MEDIA_RETENTION_HOURS)).isoformat()
    return {
        "stored_filename": out_name,
        "stored_path": str(out_path),
        "faces_blurred": faces_blurred,
        "exif_stripped": True,
        "retention_until_utc": retention_until,
        "original_name": Path(original_name).name,
    }
