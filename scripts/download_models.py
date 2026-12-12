"""Download the Kokoro model files into models/ (one time, about 340 MB)."""

import urllib.request
from pathlib import Path

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = ["kokoro-v1.0.onnx", "voices-v1.0.bin"]
MODELS = Path(__file__).resolve().parent.parent / "models"


def main() -> None:
    MODELS.mkdir(exist_ok=True)
    for name in FILES:
        target = MODELS / name
        if target.exists() and target.stat().st_size > 0:
            print(f"{name}: already present ({target.stat().st_size / 1e6:.0f} MB)")
            continue
        partial = target.with_suffix(target.suffix + ".part")
        print(f"{name}: downloading...")
        urllib.request.urlretrieve(BASE + name, partial)
        partial.replace(target)
        print(f"{name}: done ({target.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
