# Job Outreach Mailer

A small Python tool that sends **personalized job-enquiry / referral-request emails** with your resume attached, a few dozen per day, completely on autopilot.

## What it does

- Reads your contacts from a CSV file and fills in each person's name and company in an email template.
- Attaches your resume PDF to every email.
- Sends in small daily batches with a pause between emails (this protects your Gmail account).
- Remembers who it already emailed, so nobody gets the same email twice and it carries on where it stopped.
- Skips invalid, duplicate and opted-out addresses.
- Can run every day on its own using Windows Task Scheduler.
- When the whole list is done, it emails **you** to say "upload a new sheet".

## What you need

- Python 3.10 or newer
- A Gmail account with **2-Step Verification** turned on
- Your resume as a PDF
- A contact list (CSV)

## Setup (one time)

### Step 1: Get the code and install packages

Open PowerShell in the project folder, then run:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### Step 2: Create a Gmail App Password

1. Go to https://myaccount.google.com/apppasswords (2-Step Verification must be on).
2. Name it `mailer` and click **Create**.
3. Copy the 16-character code. You only see it once.

### Step 3: Add your login

```powershell
copy .env.example .env
notepad .env
```

Fill in both lines (no spaces, no quotes):

```
SMTP_USER=your.address@gmail.com
SMTP_PASSWORD=your16characterapppassword
```

`.env` is private and is never uploaded to GitHub.

### Step 4: Add your details

```powershell
copy config.example.yaml config.yaml
notepad config.yaml
```

Change `full_name`, `headline`, `target_role`, your LinkedIn/GitHub links, and `resume_path` (the name of your resume file). `config.yaml` is private too.

### Step 5: Add your resume

Create a `resume` folder if it doesn't exist and put your PDF inside it. The file name must match `resume_path` in `config.yaml`.

### Step 6: Add your contacts

Save your list as `data/contacts.csv`. Look at `data/contacts.example.csv` for the layout:

| Column | Required | Notes |
|---|---|---|
| `email` | yes | Also accepted: `Email ID`, `Mail ID` |
| `first_name` or `name` | recommended | If only `name` is given, the first word is used |
| `company` | optional | Also accepted: `Company Name`. If blank, the email says "your company" |
| `about` | optional | A one-line description of the company; adds one extra sentence |

Other columns (role, location, ...) are ignored. Do not add phone numbers.

### Step 7: Edit the email wording (optional)

The email text is in `templates/subject.txt` and `templates/body.txt`. Words in double curly brackets, like `{{ first_name }}` and `{{ company }}`, are filled in for each person.

## Try it safely

Run these in order:

```powershell
python diagnose_smtp.py
python mailer.py --dry-run
python mailer.py --test-to your.address@gmail.com
```

1. `diagnose_smtp.py` checks that Gmail accepts your login. It sends nothing.
2. `--dry-run` prints the first 5 emails. It sends nothing.
3. `--test-to` sends one real email to the address you give. Check that it arrives (also look in spam) and that the resume opens.

## Send emails

```powershell
python mailer.py
```

This sends up to `daily_limit` emails (default 40) and then stops. Run it again the next day to continue.

## Run automatically every day (Windows)

`run_daily.bat` runs the mailer and writes its output to `data/run.log`. Register it once with Task Scheduler (open PowerShell and edit the folder path):

```powershell
$dir = "C:\path\to\job-outreach-mailer"
$action = New-ScheduledTaskAction -Execute "$dir\run_daily.bat" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Daily -At 8:00AM
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 6)
Register-ScheduledTask -TaskName "JobOutreachMailer" -Action $action -Trigger $trigger -Settings $settings
```

- Your computer must be on (or asleep) at that time. If it was off, the task runs as soon as it is available.
- Do not also run the mailer by hand while it is running. A lock file stops two runs from sending at once.
- Pause the schedule: `Disable-ScheduledTask -TaskName "JobOutreachMailer"`
- Resume it: `Enable-ScheduledTask -TaskName "JobOutreachMailer"`

## Check progress

```powershell
(Import-Csv data\send_log.csv | Where-Object status -eq "sent").Count
Get-Content data\run.log -Tail 10
```

The first line shows how many emails were sent in total. The second shows the latest activity and any errors.

## When the list is finished

You receive an email titled **"Job outreach: all contacts emailed - upload a new sheet"**. Replace `data/contacts.csv` with a new list. Anyone already emailed is skipped, and sending restarts at the next run.

## Settings (`config.yaml`)

| Setting | Meaning | Suggested |
|---|---|---|
| `daily_limit` | Emails per day | 40 (start with 20-30 on a new account) |
| `min_delay_seconds` / `max_delay_seconds` | Random pause between emails | 80 / 100 |
| `resume_path` | Resume file to attach | `resume/Your_Resume.pdf` |

## Opting people out

Create `data/optout.txt` and add one email address per line. Those people are never emailed.

## Troubleshooting

| Problem | What to do |
|---|---|
| `Connection unexpectedly closed` at LOGIN | Google is refusing the login (often after heavy sending). Stop sending for 24-48 hours, create a new App Password, then re-test with `diagnose_smtp.py`. |
| `Username and Password not accepted` | The App Password is wrong. Create a new one and paste it with no spaces. |
| `Resume not found` | Check the file is in `resume/` and matches `resume_path`. |
| `0 eligible` | Everyone in `contacts.csv` is already in the send log. Add new contacts. |
| `Another run is already in progress` | A run is active. Wait for it to finish. (A stale lock expires after 8 hours.) |

## Privacy: what is and isn't in this repository

Never committed (kept local by `.gitignore`): `.env`, `config.yaml`, everything in `data/` except the example file, `resume/`, PDFs and spreadsheets. Never use `git add -f`.

## Responsible use

- Only email people whose addresses you obtained legitimately. No purchased or scraped lists.
- Keep messages relevant and polite, and honour requests to stop.
- Keep volume modest. Gmail may limit or suspend accounts that send many emails quickly.
