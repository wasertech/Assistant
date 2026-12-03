#!/./.venv/bin/xonsh
# Test harness: load xontrib then enter REPL via cmdloop, simulate Ctrl+C.
source ./.assistant/scripts/activate.xsh

# Simulate an in-flight LM call by starting a background thread that sleeps.
import threading, time
stop = threading.Event()
def lm_worker():
    time.sleep(20)
    stop.set()
t = threading.Thread(target=lm_worker, daemon=True)
t.start()

# Now enter the REPL the way the xontrib path should.
from xonsh.events import events
xontrib load assistant
XSH.env["XONSH_INTERACTIVE"] = True
events.on_pre_cmdloop.fire()
print(">>> entering cmdloop")
XSH.shell.shell.cmdloop()
print(">>> cmdloop returned (should NOT happen on Ctrl+C)")
stop.set()
