#!/usr/bin/env python3
import json
from pathlib import Path
import sys
import time

root = Path(__file__).resolve().parent
config = json.loads((root / "mock-config.json").read_text())
args = sys.argv[1:]
if args == ["auth", "list", "--format", "json", "--standalone"]:
    print(json.dumps(config["auth"]))
elif args == ["models", "--standalone"]:
    print("\n".join(config["catalog"]))
elif args[:5] == ["run", "--standalone", "--agent", "build", "--auto"]:
    model = args[args.index("--model") + 1]
    with (root / "calls").open("a") as calls:
        calls.write(model + "\n")
    status, stdout, stderr = config["responses"].get(model, [0, "MODEL_READY", ""])
    print(stdout)
    print(stderr, file=sys.stderr, flush=True)
    time.sleep(config.get("delays", {}).get(model, 0))
    sys.exit(status)
else:
    sys.exit("Unexpected OpenCode invocation: " + repr(args))
