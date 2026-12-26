"""Keeps the tests away from any real database."""

import os

# Set before the app is imported. An empty variable takes priority over backend/.env.
os.environ["DATABASE_URL"] = ""
os.environ["DIRECT_DATABASE_URL"] = ""
