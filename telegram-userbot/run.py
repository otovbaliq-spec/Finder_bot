"""Railway/server uchun: bot.py va userbot.py ni bitta servisda birga ishga tushiradi."""
import subprocess
import sys
import time

SCRIPTS = ["bot.py", "userbot.py"]


def main():
    procs = {s: subprocess.Popen([sys.executable, s]) for s in SCRIPTS}
    try:
        while True:
            for script, proc in list(procs.items()):
                if proc.poll() is not None:  # tushib qolgan bo'lsa, qayta ishga tushiramiz
                    print(f"⚠️ {script} to'xtadi (kod {proc.returncode}), qayta ishga tushirilmoqda...", flush=True)
                    time.sleep(5)
                    procs[script] = subprocess.Popen([sys.executable, script])
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        for proc in procs.values():
            proc.terminate()


if __name__ == "__main__":
    main()
