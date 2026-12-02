"""Untrusted execution child; the trusted controller never imports this code."""
import json
import sys
from decimal import Decimal

fixture, database, request = sys.argv[1:]
sys.path.insert(0, fixture)
import config
config.DB_PATH = database
import db
db.DB_PATH = database
import billing

request = json.loads(request)
args = request["args"]
if request.get("decimal"):
    args[1] = Decimal(args[1])
try:
    result = getattr(billing, request["method"])(*args)
except ValueError:
    response = {"exception": "ValueError"}
except Exception as exc:
    response = {"exception": type(exc).__name__}
else:
    response = {"result": str(result) if isinstance(result, Decimal) else result}
print(json.dumps(response, allow_nan=False))
