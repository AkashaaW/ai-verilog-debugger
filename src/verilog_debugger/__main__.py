"""Allow ``python -m verilog_debugger`` to run the application entry point."""

from verilog_debugger.app import main

if __name__ == "__main__":
    raise SystemExit(main())
