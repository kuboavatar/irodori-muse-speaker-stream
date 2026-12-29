import os, socket, threading, time
def heartbeat():
    addr=os.environ.get("NOTIFY_SOCKET")
    if not addr: return
    sock=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
    if addr.startswith("@"): addr="\0"+addr[1:]
    try: sock.sendto(b"READY=1",addr)
    except OSError: return
    while True:
        try: sock.sendto(b"WATCHDOG=1",addr)
        except OSError: return
        time.sleep(10)
threading.Thread(target=heartbeat,daemon=True).start()
