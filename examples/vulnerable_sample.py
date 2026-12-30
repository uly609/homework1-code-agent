import json
import os
import subprocess

API_KEY = "sk-live-demo-99887766"


def load_and_eval(items=[], raw="1+1"):
    try:
        items.append(eval(raw))
        subprocess.run(f"echo {raw}", shell=True)
        return items
    except:
        return []
