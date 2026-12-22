"""Compatibility entry point for tools that expect src/main.py."""

import flet as ft

from app import main


if __name__ == "__main__":
    ft.run(main)
