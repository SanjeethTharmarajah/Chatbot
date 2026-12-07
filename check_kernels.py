"""Verifies the kernels package has its data file before you build."""
import importlib.util, os, sys

spec = importlib.util.find_spec("kernels")
if spec is None:
    print("kernels is NOT installed (that's fine if transformers doesn't need it)")
    sys.exit(0)

d = os.path.join(os.path.dirname(spec.origin), "_internals")
files = os.listdir(d) if os.path.isdir(d) else []
print("kernels/_internals:", files)
if "python_depends.json" in files:
    print("OK: python_depends.json found")
    sys.exit(0)
print("MISSING: python_depends.json -> kernels install is broken")
sys.exit(1)
