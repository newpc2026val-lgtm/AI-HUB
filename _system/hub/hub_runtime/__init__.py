"""Business services for Hub. No eager imports; UI boot remains independent."""
from os.path import abspath, dirname

# Portable helpers and assets live beside this package, not relative to the CWD.
CODE_DIR = dirname(dirname(abspath(__file__)))
