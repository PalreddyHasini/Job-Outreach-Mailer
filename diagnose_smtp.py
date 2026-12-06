"""Step-by-step Gmail SMTP check. Sends nothing. Run:  python diagnose_smtp.py"""
import os, smtplib, socket, ssl
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
user, pwd = os.getenv("SMTP_USER", ""), os.getenv("SMTP_PASSWORD", "")
print("1) .env check")
print("   SMTP_USER      :", (user[:3] + "***@" + user.split("@")[-1]) if "@" in user else repr(user))
print("   password length:", len(pwd), "(an App Password is 16 characters)")
print("   has spaces/quotes:", any(c in pwd for c in ' "\''))

def step(title, fn):
    print(title)
    try:
        fn(); print("   OK")
    except Exception as e:
        print(f"   FAILED -> {type(e).__name__}: {e}")

def tcp(port):
    socket.create_connection(("smtp.gmail.com", port), timeout=15).close()

def staged(port, ssl_from_start):
    stage = "connecting"
    s = None
    try:
        if ssl_from_start:
            s = smtplib.SMTP_SSL("smtp.gmail.com", port, context=ssl.create_default_context(), timeout=30)
        else:
            s = smtplib.SMTP("smtp.gmail.com", port, timeout=30)
        print("   connected + greeting received")
        stage = "EHLO"; s.ehlo()
        print("   EHLO ok")
        if not ssl_from_start:
            stage = "STARTTLS"; s.starttls(context=ssl.create_default_context()); s.ehlo()
            print("   encrypted (TLS) ok")
        stage = "LOGIN"; s.login(user, pwd)
        print("   LOGIN ok")
    except Exception as e:
        print(f"   dropped/failed at stage [{stage}] -> {type(e).__name__}: {e}")
        raise
    finally:
        if s is not None:
            try: s.quit()
            except Exception: pass

login587 = lambda: staged(587, False)
login465 = lambda: staged(465, True)

step("2) Can this PC reach smtp.gmail.com port 587?", lambda: tcp(587))
step("3) Can this PC reach smtp.gmail.com port 465?", lambda: tcp(465))
step("4) Gmail login on port 587 (what the mailer uses)", login587)
step("5) Gmail login on port 465 (alternative)", login465)
print("\nCopy this output if you need to ask for help.")
