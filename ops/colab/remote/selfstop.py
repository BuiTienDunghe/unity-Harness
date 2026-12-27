"""Kernel thread: release the VM after SELFSTOP_S seconds (T3 of cli_facts). Safety net if the PC goes away."""
import os, threading, time
_s = float(os.environ["SELFSTOP_S"])
def _stop():
    time.sleep(_s)
    from google.colab import runtime
    runtime.unassign()
threading.Thread(target=_stop, name="selfstop", daemon=True).start()
print("selfstop armed", _s, flush=True)
