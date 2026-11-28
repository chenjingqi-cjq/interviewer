import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

log = open(os.path.join(ROOT, "uvicorn-run.log"), "a", encoding="utf-8", buffering=1)
sys.stdout = log
sys.stderr = log

import uvicorn

uvicorn.run("app.main:app", host="127.0.0.1", port=8010)
