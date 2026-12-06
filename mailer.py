#!/usr/bin/env python3
"""Job outreach mailer: personalized, throttled emails with a resume attached.

Usage:
  python mailer.py --dry-run            # preview, sends nothing
  python mailer.py --test-to me@x.com   # send ONE email to yourself
  python mailer.py                      # real send (respects daily limit)

When every contact has been emailed, a completion email is sent to your own
address asking you to upload a new sheet.
"""
import argparse, csv, os, random, re, smtplib, ssl, sys, time
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

import yaml
from dotenv import load_dotenv
from jinja2 import Template

ROOT = Path(__file__).parent
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

ALIASES = {
    "email": ["email", "email_id", "email_address", "e_mail", "mail", "mail_id", "work_email"],
    "name": ["name", "full_name", "contact_name", "member_name", "member"],
    "first_name": ["first_name", "firstname"],
    "company": ["company", "company_name", "organization", "organisation", "employer"],
    "about": ["about", "about_company", "about_the_company", "company_description", "description"],
    "role": ["role", "title", "designation", "job_title"],
    "location": ["location", "city"],
}


def load_config():
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_set(path):
    p = ROOT / path
    if not p.exists():
        return set()
    with open(p, encoding="utf-8") as f:
        return {l.strip().lower() for l in f if l.strip()}


def read_log(path):
    """Return (emails already handled, count sent today)."""
    p = ROOT / path
    done, today_count = set(), 0
    if p.exists():
        with open(p, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["status"] == "sent":
                    done.add(r["email"].lower())
                    if r["date"] == str(date.today()):
                        today_count += 1
                elif r["status"] == "bounced":
                    done.add(r["email"].lower())   # never retry refused addresses
    return done, today_count


def append_log(path, email, status, detail=""):
    p = ROOT / path
    new = not p.exists()
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["date", "time", "email", "status", "detail"])
        w.writerow([date.today(), time.strftime("%H:%M:%S"), email, status, detail])


def _norm(h):
    return re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower()).strip("_")


def load_contacts(path):
    with open(ROOT / path, newline="", encoding="utf-8-sig") as f:
        rows = [{_norm(k): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]
    out = []
    for r in rows:
        c = dict(r)
        for std, names in ALIASES.items():
            if not c.get(std):
                for n in names:
                    if r.get(n):
                        c[std] = r[n]
                        break
        out.append(c)
    return out


def build_message(cfg, tpl_subject, tpl_body, contact, sender_addr):
    ctx = {**cfg["profile"], **contact}
    ctx["first_name"] = contact.get("first_name") or (
        contact.get("name", "").split(" ")[0].title() if contact.get("name") else "there")
    about = contact.get("about", "").strip().rstrip(".")
    if len(about) > 1 and about[0].isupper() and about[1].islower():
        about = about[0].lower() + about[1:]
    ctx["about_clean"] = about
    msg = EmailMessage()
    msg["From"] = formataddr((cfg["profile"]["full_name"], sender_addr))
    msg["To"] = contact["email"]
    msg["Subject"] = tpl_subject.render(**ctx).strip()
    msg["List-Unsubscribe"] = f"<mailto:{sender_addr}?subject=unsubscribe>"
    msg.set_content(tpl_body.render(**ctx))
    resume = ROOT / cfg["resume_path"]
    msg.add_attachment(resume.read_bytes(), maintype="application", subtype="pdf", filename=resume.name)
    return msg


def smtp_connect(cfg, user, pwd):
    host, port = cfg["smtp"]["host"], cfg["smtp"]["port"]
    ctxt = ssl.create_default_context()
    server = smtplib.SMTP_SSL(host, port, context=ctxt) if port == 465 else smtplib.SMTP(host, port)
    if port != 465:
        server.starttls(context=ctxt)
    server.login(user, pwd)
    return server


RETRY_DELAYS = (30, 60, 120)   # seconds to wait between retries of a transient failure
KEEPALIVE_SECONDS = 30         # ping Gmail this often while waiting between emails


class Conn:
    """One Gmail login per run, kept alive during the pauses (many logins a day look
    like abuse to Google). Reconnects automatically if Gmail drops the connection."""

    def __init__(self, cfg, user, pwd):
        self.cfg, self.user, self.pwd, self.server = cfg, user, pwd, None

    def close(self):
        if self.server is not None:
            try:
                self.server.quit()
            except Exception:
                pass
            self.server = None

    def keepalive(self):
        if self.server is not None:
            try:
                self.server.noop()
            except Exception:
                self.close()      # reconnect lazily on the next send

    def pause(self, seconds):
        end = time.time() + seconds
        while True:
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(KEEPALIVE_SECONDS, left))
            if end - time.time() > 0:
                self.keepalive()

    def send(self, msg):
        last = None
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                if self.server is None:
                    self.server = smtp_connect(self.cfg, self.user, self.pwd)
                self.server.send_message(msg)
                return
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPAuthenticationError):
                raise
            except (smtplib.SMTPServerDisconnected, ConnectionError, TimeoutError) as e:
                last = e
            except smtplib.SMTPResponseException as e:
                if 400 <= e.smtp_code < 500:
                    last = e      # temporary (e.g. 421 "try reconnecting")
                else:
                    raise
            except OSError as e:
                last = e
            self.close()
            if attempt < len(RETRY_DELAYS):
                print(f"  transient error ({last}); retrying in {RETRY_DELAYS[attempt]}s", flush=True)
                time.sleep(RETRY_DELAYS[attempt])
        raise last


def send_completion_email(cfg, user, pwd, total):
    msg = EmailMessage()
    msg["From"] = formataddr(("Job Outreach Mailer", user))
    msg["To"] = user
    msg["Subject"] = "Job outreach: all contacts emailed - upload a new sheet"
    msg.set_content(
        f"Hi {cfg['profile']['full_name']},\n\n"
        f"The mailer has finished emailing every contact in data/contacts.csv "
        f"({total} contacts in the sheet).\n\n"
        "To continue, replace data/contacts.csv with a new sheet "
        "(columns: first_name, name, email, company, role, location). "
        "Already-emailed addresses are skipped automatically, and daily sending "
        "restarts on its own the next time the schedule runs.\n"
    )
    with smtp_connect(cfg, user, pwd) as server:
        server.send_message(msg)


def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="preview only, send nothing")
    ap.add_argument("--test-to", help="send a single test email to this address")
    ap.add_argument("--limit", type=int, help="override max emails this run")
    args = ap.parse_args()

    (ROOT / "data").mkdir(exist_ok=True)
    load_dotenv(ROOT / ".env")
    cfg = load_config()
    user, pwd = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")
    if not args.dry_run and not (user and pwd):
        sys.exit("Set SMTP_USER and SMTP_PASSWORD in .env (see .env.example).")
    if not (ROOT / cfg["resume_path"]).exists():
        sys.exit(f"Resume not found at {cfg['resume_path']}")

    tpl_subject = Template((ROOT / cfg["templates"]["subject"]).read_text(encoding="utf-8").strip())
    tpl_body = Template((ROOT / cfg["templates"]["body"]).read_text(encoding="utf-8"))

    contacts = load_contacts(cfg["contacts_csv"])
    optout = read_set(cfg["optout_file"])
    done, sent_today = read_log(cfg["log_file"])

    queue, seen = [], set()
    for c in contacts:
        e = c.get("email", "").lower()
        if not EMAIL_RE.match(e):
            print(f"skip invalid: {e!r}")
            continue
        if e in seen or e in done or e in optout:
            continue
        seen.add(e)
        c["email"] = e
        queue.append(c)

    total_eligible = len(queue)
    real_run = not args.dry_run and not args.test_to
    flag = ROOT / "data" / ".completion_notified"

    if real_run and total_eligible > 0 and flag.exists():
        flag.unlink()   # new contacts were uploaded: re-arm the completion email
    if real_run and total_eligible == 0:
        if not flag.exists():
            send_completion_email(cfg, user, pwd, len(contacts))
            flag.write_text("notified")
            print("All contacts emailed. Completion email sent to yourself.")
        else:
            print("All contacts already emailed. Upload a new sheet to data/contacts.csv.")
        return

    daily_cap = cfg["sending"]["daily_limit"]
    remaining_today = max(0, daily_cap - sent_today)
    max_this_run = min(remaining_today, args.limit or remaining_today)
    print(f"{len(contacts)} contacts | {total_eligible} eligible | sent today: {sent_today} | cap/day: {daily_cap}")

    if args.test_to:
        c = {**(queue[0] if queue else {"first_name": "Test", "company": "TestCo"}), "email": args.test_to}
        queue, max_this_run = [c], 1

    queue = queue[:max_this_run]
    if not queue:
        print("Nothing to send (daily limit reached).")
        return

    if args.dry_run:
        for c in queue[:5]:
            m = build_message(cfg, tpl_subject, tpl_body, c, user or "you@example.com")
            print("=" * 60, f"\nTo: {m['To']}\nSubject: {m['Subject']}\n\n{m.get_body().get_content()}")
        print(f"\n[dry-run] would send {len(queue)} emails. Nothing was sent.")
        return

    lo, hi = cfg["sending"]["min_delay_seconds"], cfg["sending"]["max_delay_seconds"]
    processed, consecutive_fail = 0, 0
    conn = Conn(cfg, user, pwd)
    for i, c in enumerate(queue, 1):
        try:
            conn.send(build_message(cfg, tpl_subject, tpl_body, c, user))
            if not args.test_to:
                append_log(cfg["log_file"], c["email"], "sent")
            processed += 1
            consecutive_fail = 0
            print(f"[{i}/{len(queue)}] sent -> {c['email']}", flush=True)
        except smtplib.SMTPRecipientsRefused as e:
            append_log(cfg["log_file"], c["email"], "bounced", str(e)[:200])
            processed += 1
            consecutive_fail = 0
            print(f"[{i}/{len(queue)}] refused -> {c['email']}", flush=True)
        except Exception as e:
            consecutive_fail += 1
            print(f"[{i}/{len(queue)}] FAILED -> {c['email']}: {e}", flush=True)
            append_log(cfg["log_file"], c["email"], "error", str(e)[:200])
            if consecutive_fail >= 3 or isinstance(e, smtplib.SMTPAuthenticationError):
                print("Stopping after repeated errors. It will try again at the next scheduled run.")
                break
        if i < len(queue):
            conn.pause(random.uniform(lo, hi))
    conn.close()

    if real_run and total_eligible - processed <= 0 and not flag.exists():
        send_completion_email(cfg, user, pwd, len(contacts))
        flag.write_text("notified")
        print("All contacts emailed. Completion email sent to yourself.")
    print("Done. Sending continues automatically on the next scheduled run.")


def main():
    """Run once at a time: a lock file stops two runs (e.g. the 8 AM schedule and a
    manual run) from emailing the same people twice."""
    real = not any(a == "--dry-run" or a.startswith("--test-to") for a in sys.argv[1:])
    lock = ROOT / "data" / ".run.lock"
    if real:
        (ROOT / "data").mkdir(exist_ok=True)
        if lock.exists() and time.time() - lock.stat().st_mtime > 8 * 3600:
            lock.unlink()   # stale lock from a crashed run
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
        except FileExistsError:
            print("Another run is already in progress. Exiting to avoid duplicate emails.")
            return
    try:
        _main()
    finally:
        if real and lock.exists():
            lock.unlink()


if __name__ == "__main__":
    main()
