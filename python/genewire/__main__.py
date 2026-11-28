"""Allow python -m genewire to use the installed console interface."""
from .cli import main

raise SystemExit(main())
