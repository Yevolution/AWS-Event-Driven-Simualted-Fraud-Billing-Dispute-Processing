"""Creates lambda.zip, used by both Lambda functions. Run: python build_lambda.py"""

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
FILES = ["encryption.py", "validator.py", "processor.py", "jobs.py", "dispute_system.py",
         "validate_handler.py", "process_handler.py"]

if BUILD.exists():
    shutil.rmtree(BUILD)
# boto3 is already part of Lambda. "cryptography" differs per system, so get the
# version for Lambda (Linux, Python 3.13, x86_64) even when this runs on Windows.
subprocess.run(
    [sys.executable, "-m", "pip", "install", "--quiet", "--target", str(BUILD),
     "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux2014_x86_64",
     "--python-version", "3.13", "--only-binary=:all:",
     "openpyxl>=3.1", "cryptography>=43"],
    check=True,
)
for name in FILES:
    shutil.copy(HERE / name, BUILD)
shutil.make_archive(str(HERE / "lambda"), "zip", BUILD)
print("Created lambda.zip")
